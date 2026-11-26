-- PinMarket catalog_security Installer v3 -- phase "objects".
-- Executed as a SUPERUSER in ONE transaction (psql --single-transaction):
--   1) preflight (read-only checks)       -> "PRECONDITION FAILED" on any miss; decides the mode:
--        apply   : nothing installed yet   -> v1 objects, then v2 objects, then v3 objects
--        upgrade : exactly the pinned v2   -> the installed v2 state is FIRST verified against the
--                  v2 manifest (VERIFY FAILED before any DDL if it drifted), then only v3 objects are added
--        skip    : same version + checksum -> verification only
--   2) apply (create-if-absent + exact grants; v1 objects are never touched again on upgrade)
--   3) record the installer_state row
--   4) full verification (900_verify.sql)  -> "VERIFY FAILED" rolls EVERYTHING back
-- Nothing here ever repairs pre-existing drifted objects.
SELECT set_config('pm.manifest', :'manifest', false) AS pm_ignored \gset
SELECT set_config('pm.manifest_sha', :'manifest_sha', false) AS pm_ignored \gset
SELECT set_config('pm.manifest_prev_sha', :'manifest_prev_sha', false) AS pm_ignored \gset
SELECT set_config('pm.mode', 'apply', false) AS pm_ignored \gset
SELECT set_config('pm.verify_manifest', '', false) AS pm_ignored \gset
SELECT set_config('pm.verify_manifest_sha', '', false) AS pm_ignored \gset
SELECT set_config('pm.verify_skip', '1', false) AS pm_ignored \gset
SELECT set_config('pm.verify_new_roles', '', false) AS pm_ignored \gset

DO $pre$
DECLARE
    m jsonb := current_setting('pm.manifest')::jsonb;
    v_owner text := m #>> '{names,owner}';
    v_verifier text := m #>> '{names,verifier}';
    v_writer text := m #>> '{names,writer}';
    v_fn jsonb := m -> 'managed_trigger_function';
    v_fn_sig text;
    v_manifest_version int := (m ->> 'installer_version')::int;
    v_state_version int;
    v_state_sha text;
    v_oid oid;
    v_owner_now text;
    v_body_sha text;
    v_seq text;
    r jsonb;
    xr record;
    v_name text;
BEGIN
    -- ---- preflight ------------------------------------------------------
    IF NOT (SELECT rolsuper FROM pg_roles WHERE rolname = current_user) THEN
        RAISE EXCEPTION 'PRECONDITION FAILED: the Installer must run as a superuser';
    END IF;
    IF current_setting('server_version_num')::int < 160000 THEN
        RAISE EXCEPTION 'PRECONDITION FAILED: PostgreSQL >= 16 is required';
    END IF;
    -- installer_state: version / checksum compatibility
    IF to_regclass('catalog_security.installer_state') IS NOT NULL THEN
        EXECUTE 'SELECT installer_version, manifest_sha256 FROM catalog_security.installer_state ORDER BY id DESC LIMIT 1'
           INTO v_state_version, v_state_sha;
        IF v_state_version IS NOT NULL THEN
            IF v_state_version > v_manifest_version THEN
                RAISE EXCEPTION 'PRECONDITION FAILED: installed version % is newer than this package (%)', v_state_version, v_manifest_version;
            ELSIF v_state_version = v_manifest_version AND v_state_sha <> current_setting('pm.manifest_sha') THEN
                RAISE EXCEPTION 'PRECONDITION FAILED: version % is installed with a different manifest checksum (% vs %)',
                    v_state_version, v_state_sha, current_setting('pm.manifest_sha');
            ELSIF v_state_version = v_manifest_version THEN
                PERFORM set_config('pm.mode', 'skip', false);
                RETURN;   -- already installed: verify only
            ELSIF v_state_version = v_manifest_version - 1 THEN
                IF v_state_sha IS DISTINCT FROM current_setting('pm.manifest_prev_sha') THEN
                    RAISE EXCEPTION 'PRECONDITION FAILED: installed version % has manifest checksum % but this package upgrades only the pinned version % manifest (%)',
                        v_state_version, v_state_sha, v_state_version, current_setting('pm.manifest_prev_sha');
                END IF;
                PERFORM set_config('pm.mode', 'upgrade', false);
            ELSE
                RAISE EXCEPTION 'PRECONDITION FAILED: no upgrade path from installed version % to %', v_state_version, v_manifest_version;
            END IF;
        END IF;
    END IF;

    -- ---- heavy preconditions (only when an apply is going to happen) ----
    -- role-level configuration and event triggers must match the manifest BEFORE any DDL (never repaired)
    FOR r IN SELECT jsonb_array_elements(m -> 'roles') LOOP
        FOR xr IN SELECT s.setdatabase, s.setconfig FROM pg_db_role_setting s JOIN pg_roles ro ON ro.oid = s.setrole
                  WHERE ro.rolname = r ->> 'name' LOOP
            IF xr.setdatabase <> 0 OR (SELECT coalesce(array_agg(c ORDER BY c COLLATE "C"), ARRAY[]::text[]) FROM unnest(xr.setconfig) c)
               IS DISTINCT FROM (SELECT coalesce(array_agg(c ORDER BY c COLLATE "C"), ARRAY[]::text[]) FROM jsonb_array_elements_text(r -> 'config') c) THEN
                RAISE EXCEPTION 'PRECONDITION FAILED: role % has unexpected role-level configuration %; not repaired', r ->> 'name', xr.setconfig;
            END IF;
        END LOOP;
    END LOOP;
    FOR xr IN SELECT evtname, evtevent, evtenabled FROM pg_event_trigger
              WHERE evtname NOT IN (SELECT jsonb_array_elements_text(m -> 'event_triggers')) LOOP
        RAISE EXCEPTION 'PRECONDITION FAILED: unapproved event trigger % (event %, enabled %) exists in this database; not removed', xr.evtname, xr.evtevent, xr.evtenabled;
    END LOOP;
    FOR r IN SELECT jsonb_array_elements(m -> 'roles') LOOP
        IF NOT coalesce((r ->> 'optional')::boolean, false)
           AND NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = r ->> 'name') THEN
            RAISE EXCEPTION 'PRECONDITION FAILED: role % is missing (run the roles phase first)', r ->> 'name';
        END IF;
    END LOOP;
    IF to_regclass('public.django_migrations') IS NULL THEN
        RAISE EXCEPTION 'PRECONDITION FAILED: public.django_migrations is missing (run Django migrate first)';
    END IF;
    FOR r IN SELECT jsonb_array_elements(m -> 'required_migrations') LOOP
        IF NOT EXISTS (SELECT 1 FROM public.django_migrations
                        WHERE app = r ->> 'app' AND name = r ->> 'name') THEN
            RAISE EXCEPTION 'PRECONDITION FAILED: migration %.% is not applied', r ->> 'app', r ->> 'name';
        END IF;
    END LOOP;
    FOR r IN SELECT jsonb_array_elements(m -> 'domain_tables') LOOP
        v_name := 'public.' || (r ->> 'name');
        IF to_regclass(v_name) IS NULL THEN
            RAISE EXCEPTION 'PRECONDITION FAILED: domain table % is missing from schema public', v_name;
        END IF;
        SELECT pg_get_userbyid(relowner) INTO v_owner_now FROM pg_class WHERE oid = to_regclass(v_name);
        IF v_owner_now <> v_owner THEN
            RAISE EXCEPTION 'PRECONDITION FAILED: domain table % is owned by % (expected %)', v_name, v_owner_now, v_owner;
        END IF;
    END LOOP;
    -- No role other than the database owner (and superusers) may CREATE in public (shadowing).
    FOR r IN
        SELECT to_jsonb(x) FROM (
            SELECT rolname FROM pg_roles ro
             WHERE NOT ro.rolsuper AND ro.rolname !~ '^pg_'
               AND ro.rolname <> (SELECT pg_get_userbyid(datdba) FROM pg_database WHERE datname = current_database())
               AND has_schema_privilege(ro.oid, 'public', 'CREATE')) x LOOP
        RAISE EXCEPTION 'PRECONDITION FAILED: role % has CREATE on schema public (search_path shadowing risk)', r ->> 'rolname';
    END LOOP;

    -- managed trigger function: exactly one, body hash as manifest, owner owner|writer.
    v_fn_sig := format('%I.%I(%s)', v_fn ->> 'schema', v_fn ->> 'name', v_fn ->> 'args');
    BEGIN
        v_oid := to_regprocedure(v_fn_sig);
    EXCEPTION WHEN others THEN
        v_oid := NULL;
    END;
    IF v_oid IS NULL THEN
        RAISE EXCEPTION 'PRECONDITION FAILED: trigger function % does not exist', v_fn_sig;
    END IF;
    SELECT pg_get_userbyid(proowner), encode(sha256(convert_to(prosrc, 'UTF8')), 'hex')
      INTO v_owner_now, v_body_sha FROM pg_proc WHERE oid = v_oid;
    IF v_body_sha <> v_fn ->> 'body_sha256' THEN
        RAISE EXCEPTION 'PRECONDITION FAILED: body of % differs from the manifest (expected %, found %); refusing to convert it',
            v_fn_sig, v_fn ->> 'body_sha256', v_body_sha;
    END IF;
    IF v_owner_now NOT IN (v_owner, v_writer) THEN
        RAISE EXCEPTION 'PRECONDITION FAILED: % is owned by % (expected % or %)', v_fn_sig, v_owner_now, v_owner, v_writer;
    END IF;

END
$pre$;

-- pre-upgrade verification of the INSTALLED v1 state against the pinned v1 manifest (no DDL has run yet)
SELECT set_config('pm.verify_manifest', CASE WHEN current_setting('pm.mode') = 'upgrade' THEN :'manifest_prev' ELSE '' END, false) AS pm_ignored \gset
SELECT set_config('pm.verify_manifest_sha', CASE WHEN current_setting('pm.mode') = 'upgrade' THEN :'manifest_prev_sha' ELSE '' END, false) AS pm_ignored \gset
SELECT set_config('pm.verify_skip', CASE WHEN current_setting('pm.mode') = 'upgrade' THEN '0' ELSE '1' END, false) AS pm_ignored \gset
-- roles that exist only in the NEW manifest (created by the roles phase) must not count as drift of the OLD state;
-- they are still verified in full by the final verification below.
SELECT set_config('pm.verify_new_roles', coalesce((SELECT string_agg(e ->> 'name', ',')
        FROM jsonb_array_elements(current_setting('pm.manifest')::jsonb -> 'roles') e
       WHERE current_setting('pm.mode') = 'upgrade'
         AND NOT EXISTS (SELECT 1 FROM jsonb_array_elements(:'manifest_prev'::jsonb -> 'roles') o WHERE o ->> 'name' = e ->> 'name')), ''), false) AS pm_ignored \gset
\ir 900_verify.sql
SELECT set_config('pm.verify_new_roles', '', false) AS pm_ignored \gset
SELECT set_config('pm.verify_manifest', '', false) AS pm_ignored \gset
SELECT set_config('pm.verify_manifest_sha', '', false) AS pm_ignored \gset
SELECT set_config('pm.verify_skip', '0', false) AS pm_ignored \gset

DO $apply_v1$
DECLARE
    m jsonb := current_setting('pm.manifest')::jsonb;
    v_owner text := m #>> '{names,owner}';
    v_verifier text := m #>> '{names,verifier}';
    v_writer text := m #>> '{names,writer}';
    v_fn jsonb := m -> 'managed_trigger_function';
    v_fn_sig text;
    v_seq text;
BEGIN
    IF current_setting('pm.mode') <> 'apply' THEN
        RETURN;   -- upgrade/skip: v1 objects are verified, never re-applied
    END IF;
    v_fn_sig := format('%I.%I(%s)', v_fn ->> 'schema', v_fn ->> 'name', v_fn ->> 'args');
    -- ---- apply v1 (create-if-absent) ----
    IF NOT EXISTS (SELECT 1 FROM pg_namespace WHERE nspname = 'catalog_security') THEN
        EXECUTE format('CREATE SCHEMA catalog_security AUTHORIZATION %I', v_verifier);
        EXECUTE 'REVOKE ALL ON SCHEMA catalog_security FROM PUBLIC';
        EXECUTE format('REVOKE CREATE ON SCHEMA catalog_security FROM %I', v_verifier);
    END IF;

    IF to_regprocedure('catalog_security.installer_state_guard_fn()') IS NULL THEN
        EXECUTE $c$
            CREATE FUNCTION catalog_security.installer_state_guard_fn()
            RETURNS trigger LANGUAGE plpgsql
            SET search_path = pg_catalog, pg_temp
            AS $g$
BEGIN
    RAISE EXCEPTION 'catalog_security.installer_state is append-only' USING ERRCODE = '42501';
END;
$g$
        $c$;
        EXECUTE format('ALTER FUNCTION catalog_security.installer_state_guard_fn() OWNER TO %I', v_verifier);
        EXECUTE 'REVOKE ALL ON FUNCTION catalog_security.installer_state_guard_fn() FROM PUBLIC';
    END IF;

    IF to_regclass('catalog_security.installer_state') IS NULL THEN
        EXECUTE $c$
            CREATE TABLE catalog_security.installer_state (
                id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
                installer_version integer NOT NULL CHECK (installer_version > 0),
                manifest_sha256 text NOT NULL CHECK (manifest_sha256 ~ '^[0-9a-f]{64}$'),
                installed_at timestamptz NOT NULL DEFAULT now(),
                installed_by text NOT NULL DEFAULT session_user
            )
        $c$;
        EXECUTE format('ALTER TABLE catalog_security.installer_state OWNER TO %I', v_verifier);
        EXECUTE $c$
            CREATE TRIGGER installer_state_no_update_delete
            BEFORE UPDATE OR DELETE ON catalog_security.installer_state
            FOR EACH ROW EXECUTE FUNCTION catalog_security.installer_state_guard_fn()
        $c$;
        EXECUTE $c$
            CREATE TRIGGER installer_state_no_truncate
            BEFORE TRUNCATE ON catalog_security.installer_state
            FOR EACH STATEMENT EXECUTE FUNCTION catalog_security.installer_state_guard_fn()
        $c$;
    END IF;

    -- writer: exact least-privilege grants (design 4.4 / P8)
    v_seq := pg_get_serial_sequence('public.catalog_productcategoryassignment', 'id');
    IF v_seq IS NULL THEN
        RAISE EXCEPTION 'PRECONDITION FAILED: public.catalog_productcategoryassignment.id has no owned sequence';
    END IF;
    EXECUTE format('GRANT USAGE ON SCHEMA public TO %I', v_writer);
    EXECUTE format('GRANT SELECT ON TABLE public.catalog_product TO %I', v_writer);
    EXECUTE format('GRANT INSERT ON TABLE public.catalog_productcategoryassignment TO %I', v_writer);
    EXECUTE format('GRANT USAGE ON SEQUENCE %s TO %I', v_seq, v_writer);

    -- trigger function: attributes only; the body is never rewritten (D-F1-13 default)
    EXECUTE format('ALTER FUNCTION %s SECURITY DEFINER', v_fn_sig);
    EXECUTE format('ALTER FUNCTION %s SET search_path = pg_catalog, public, pg_temp', v_fn_sig);
    EXECUTE format('ALTER FUNCTION %s OWNER TO %I', v_fn_sig, v_writer);
    EXECUTE format('REVOKE ALL ON FUNCTION %s FROM PUBLIC', v_fn_sig);
END
$apply_v1$;


-- ---------------------------------------------------------------------------------------------
-- v2 objects: signing-key registry (Stage 3).  Contract: docs/design/F1_STAGE3_KEY_REGISTRY_CONTRACT.md
-- No cryptography here; schema + lifecycle only.  create-if-absent, never altering existing objects.
-- ---------------------------------------------------------------------------------------------
DO $apply_v2$
DECLARE
    m jsonb := current_setting('pm.manifest')::jsonb;
    v_verifier text := m #>> '{names,verifier}';
    v_key_admin text := m #>> '{names,key_admin}';
    v_registry text := m #>> '{names,key_registry}';
BEGIN
    IF current_setting('pm.mode') <> 'apply' THEN
        RETURN;   -- upgrade/skip: v2 objects are verified (against the pinned v2 manifest), never re-applied
    END IF;

    -- Schema ownership: the schema owner can DROP any object in the schema and CREATE look-alike tables, so it must be
    -- an identity that never runs complex code.  v1 made the verifier (which will own the Stage 5 verification code)
    -- the schema owner; the key registry role (three pinned API functions only) takes over, the verifier keeps USAGE.
    IF (SELECT pg_get_userbyid(nspowner) FROM pg_namespace WHERE nspname = 'catalog_security') = v_verifier THEN
        EXECUTE format('ALTER SCHEMA catalog_security OWNER TO %I', v_registry);
        EXECUTE format('GRANT USAGE ON SCHEMA catalog_security TO %I', v_verifier);
    END IF;

    -- generic append-only guard (UPDATE/DELETE/TRUNCATE) -------------------------------------
    IF to_regprocedure('catalog_security.append_only_guard_fn()') IS NULL THEN
        EXECUTE $c$
            CREATE FUNCTION catalog_security.append_only_guard_fn()
            RETURNS trigger LANGUAGE plpgsql
            SET search_path = pg_catalog, pg_temp
            AS $b_append_only_guard_fn$
BEGIN
    RAISE EXCEPTION '%.% is append-only', TG_TABLE_SCHEMA, TG_TABLE_NAME USING ERRCODE = '42501';
END;
$b_append_only_guard_fn$
        $c$;
        EXECUTE format('ALTER FUNCTION catalog_security.append_only_guard_fn() OWNER TO %I', v_verifier);
        EXECUTE 'REVOKE ALL ON FUNCTION catalog_security.append_only_guard_fn() FROM PUBLIC';
    END IF;

    -- public_keys row guard: identity/material/validity immutable, legal transition graph only ---
    IF to_regprocedure('catalog_security.public_keys_guard_fn()') IS NULL THEN
        EXECUTE $c$
            CREATE FUNCTION catalog_security.public_keys_guard_fn()
            RETURNS trigger LANGUAGE plpgsql
            SET search_path = pg_catalog, pg_temp
            AS $b_public_keys_guard_fn$
BEGIN
    IF current_user <> 'pinmarket_key_registry' THEN
        RAISE EXCEPTION 'signing-key registry rows may be changed only by the key API (current_user=%)', current_user
            USING ERRCODE = '42501';
    END IF;
    IF TG_OP = 'DELETE' THEN
        RAISE EXCEPTION 'signing-key registry rows are append-only' USING ERRCODE = '42501';
    END IF;
    IF NEW.key_id IS DISTINCT FROM OLD.key_id
       OR NEW.algorithm IS DISTINCT FROM OLD.algorithm
       OR NEW.public_key IS DISTINCT FROM OLD.public_key
       OR NEW.not_before IS DISTINCT FROM OLD.not_before
       OR NEW.not_after IS DISTINCT FROM OLD.not_after
       OR NEW.registered_at IS DISTINCT FROM OLD.registered_at THEN
        RAISE EXCEPTION 'key identity, algorithm, public key, validity bounds and registration time are immutable'
            USING ERRCODE = '42501';
    END IF;
    IF NEW.status IS NOT DISTINCT FROM OLD.status THEN
        RAISE EXCEPTION 'only a status transition may update a signing-key row' USING ERRCODE = '42501';
    END IF;
    IF NOT ((OLD.status = 'PENDING' AND NEW.status IN ('ACTIVE', 'REVOKED'))
         OR (OLD.status = 'ACTIVE' AND NEW.status IN ('RETIRING', 'REVOKED'))
         OR (OLD.status = 'RETIRING' AND NEW.status = 'REVOKED')) THEN
        RAISE EXCEPTION 'invalid signing-key lifecycle transition: % -> %', OLD.status, NEW.status
            USING ERRCODE = '23514';
    END IF;
    IF (NEW.status <> 'ACTIVE' AND NEW.activated_at IS DISTINCT FROM OLD.activated_at)
       OR (NEW.status <> 'RETIRING' AND NEW.retired_at IS DISTINCT FROM OLD.retired_at)
       OR (NEW.status <> 'REVOKED' AND NEW.revoked_at IS DISTINCT FROM OLD.revoked_at) THEN
        RAISE EXCEPTION 'lifecycle timestamps change only with their own transition' USING ERRCODE = '23514';
    END IF;
    RETURN NEW;
END;
$b_public_keys_guard_fn$
        $c$;
        EXECUTE format('ALTER FUNCTION catalog_security.public_keys_guard_fn() OWNER TO %I', v_verifier);
        EXECUTE 'REVOKE ALL ON FUNCTION catalog_security.public_keys_guard_fn() FROM PUBLIC';
    END IF;

    -- INSERT identity guard: only the key API (current_user = key registry role) may insert into the key tables
    IF to_regprocedure('catalog_security.key_registry_insert_guard_fn()') IS NULL THEN
        EXECUTE $c$
            CREATE FUNCTION catalog_security.key_registry_insert_guard_fn()
            RETURNS trigger LANGUAGE plpgsql
            SET search_path = pg_catalog, pg_temp
            AS $b_key_registry_insert_guard_fn$
BEGIN
    IF current_user <> 'pinmarket_key_registry' THEN
        RAISE EXCEPTION '%.% may be written only by the key API (current_user=%)', TG_TABLE_SCHEMA, TG_TABLE_NAME, current_user
            USING ERRCODE = '42501';
    END IF;
    RETURN NEW;
END;
$b_key_registry_insert_guard_fn$
        $c$;
        EXECUTE format('ALTER FUNCTION catalog_security.key_registry_insert_guard_fn() OWNER TO %I', v_verifier);
        EXECUTE 'REVOKE ALL ON FUNCTION catalog_security.key_registry_insert_guard_fn() FROM PUBLIC';
    END IF;

    -- deferred pairing check: every key INSERT/status change needs its audit row in the SAME transaction
    IF to_regprocedure('catalog_security.public_keys_audit_pairing_fn()') IS NULL THEN
        EXECUTE $c$
            CREATE FUNCTION catalog_security.public_keys_audit_pairing_fn()
            RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER
            SET search_path = pg_catalog, pg_temp
            AS $b_public_keys_audit_pairing_fn$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM catalog_security.key_audit_log a
                    WHERE a.txid = txid_current()
                      AND a.key_id = NEW.key_id
                      AND a.new_status = NEW.status
                      AND a.operation = CASE TG_OP WHEN 'INSERT' THEN 'REGISTER' ELSE 'TRANSITION' END) THEN
        RAISE EXCEPTION 'signing-key change of % has no paired key_audit_log row in this transaction', NEW.key_id
            USING ERRCODE = '23514';
    END IF;
    RETURN NULL;
END;
$b_public_keys_audit_pairing_fn$
        $c$;
        EXECUTE format('ALTER FUNCTION catalog_security.public_keys_audit_pairing_fn() OWNER TO %I', v_registry);
        EXECUTE 'REVOKE ALL ON FUNCTION catalog_security.public_keys_audit_pairing_fn() FROM PUBLIC';
    END IF;

    -- tables ---------------------------------------------------------------------------------
    IF to_regclass('catalog_security.public_keys') IS NULL THEN
        EXECUTE $c$
            CREATE TABLE catalog_security.public_keys (
                key_id text NOT NULL,
                algorithm text NOT NULL DEFAULT 'Ed25519',
                public_key bytea NOT NULL,
                status text NOT NULL DEFAULT 'PENDING',
                not_before timestamptz NOT NULL,
                not_after timestamptz NOT NULL,
                registered_at timestamptz NOT NULL DEFAULT clock_timestamp(),
                activated_at timestamptz,
                retired_at timestamptz,
                revoked_at timestamptz,
                CONSTRAINT public_keys_pkey PRIMARY KEY (key_id),
                CONSTRAINT public_keys_public_key_key UNIQUE (public_key),
                CONSTRAINT public_keys_key_id_format CHECK (key_id ~ '^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$'),
                CONSTRAINT public_keys_algorithm_check CHECK (algorithm = 'Ed25519'),
                CONSTRAINT public_keys_public_key_shape CHECK (octet_length(public_key) = 32
                    AND public_key <> '\x0000000000000000000000000000000000000000000000000000000000000000'::bytea),
                CONSTRAINT public_keys_status_check CHECK (status IN ('PENDING', 'ACTIVE', 'RETIRING', 'REVOKED')),
                CONSTRAINT public_keys_validity_check CHECK (not_after > not_before),
                CONSTRAINT public_keys_state_timestamps CHECK (
                       (status = 'PENDING'  AND activated_at IS NULL     AND retired_at IS NULL     AND revoked_at IS NULL)
                    OR (status = 'ACTIVE'   AND activated_at IS NOT NULL AND retired_at IS NULL     AND revoked_at IS NULL)
                    OR (status = 'RETIRING' AND activated_at IS NOT NULL AND retired_at IS NOT NULL AND revoked_at IS NULL)
                    OR (status = 'REVOKED'  AND revoked_at IS NOT NULL   AND (retired_at IS NULL OR activated_at IS NOT NULL))),
                CONSTRAINT public_keys_timestamp_order CHECK (
                       (activated_at IS NULL OR activated_at >= registered_at)
                   AND (retired_at   IS NULL OR retired_at   >= activated_at)
                   AND (revoked_at   IS NULL OR revoked_at   >= registered_at))
            )
        $c$;
        EXECUTE format('ALTER TABLE catalog_security.public_keys OWNER TO %I', v_registry);
    END IF;

    IF to_regclass('catalog_security.key_audit_log') IS NULL THEN
        EXECUTE $c$
            CREATE TABLE catalog_security.key_audit_log (
                audit_id bigint GENERATED ALWAYS AS IDENTITY,
                key_id text NOT NULL,
                operation text NOT NULL,
                old_status text,
                new_status text NOT NULL,
                reason text NOT NULL,
                public_key_sha256 bytea NOT NULL,
                operator_session_user text NOT NULL,
                client_addr inet,
                backend_pid integer NOT NULL,
                txid bigint NOT NULL,
                occurred_at timestamptz NOT NULL,
                CONSTRAINT key_audit_log_pkey PRIMARY KEY (audit_id),
                CONSTRAINT key_audit_log_key_id_fkey FOREIGN KEY (key_id)
                    REFERENCES catalog_security.public_keys (key_id) ON DELETE RESTRICT,
                CONSTRAINT key_audit_log_reason_check CHECK (char_length(reason) BETWEEN 1 AND 500 AND btrim(reason) <> ''),
                CONSTRAINT key_audit_log_sha256_check CHECK (octet_length(public_key_sha256) = 32),
                CONSTRAINT key_audit_log_transition_shape CHECK (
                       (operation = 'REGISTER' AND old_status IS NULL AND new_status = 'PENDING')
                    OR (operation = 'TRANSITION' AND (
                           (old_status = 'PENDING'  AND new_status IN ('ACTIVE', 'REVOKED'))
                        OR (old_status = 'ACTIVE'   AND new_status IN ('RETIRING', 'REVOKED'))
                        OR (old_status = 'RETIRING' AND new_status = 'REVOKED'))))
            )
        $c$;
        EXECUTE format('ALTER TABLE catalog_security.key_audit_log OWNER TO %I', v_registry);
        EXECUTE 'CREATE INDEX key_audit_log_key_id_idx ON catalog_security.key_audit_log (key_id, audit_id)';
    END IF;

    -- triggers -------------------------------------------------------------------------------
    IF NOT EXISTS (SELECT 1 FROM pg_trigger WHERE tgrelid = 'catalog_security.public_keys'::regclass AND NOT tgisinternal) THEN
        EXECUTE 'CREATE TRIGGER public_keys_guard BEFORE UPDATE OR DELETE ON catalog_security.public_keys FOR EACH ROW EXECUTE FUNCTION catalog_security.public_keys_guard_fn()';
        EXECUTE 'CREATE TRIGGER public_keys_insert_guard BEFORE INSERT ON catalog_security.public_keys FOR EACH ROW EXECUTE FUNCTION catalog_security.key_registry_insert_guard_fn()';
        EXECUTE 'CREATE TRIGGER public_keys_no_truncate BEFORE TRUNCATE ON catalog_security.public_keys FOR EACH STATEMENT EXECUTE FUNCTION catalog_security.append_only_guard_fn()';
        EXECUTE 'CREATE CONSTRAINT TRIGGER public_keys_audit_pairing AFTER INSERT OR UPDATE ON catalog_security.public_keys DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION catalog_security.public_keys_audit_pairing_fn()';
    END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_trigger WHERE tgrelid = 'catalog_security.key_audit_log'::regclass AND NOT tgisinternal) THEN
        EXECUTE 'CREATE TRIGGER key_audit_log_no_update_delete BEFORE UPDATE OR DELETE ON catalog_security.key_audit_log FOR EACH ROW EXECUTE FUNCTION catalog_security.append_only_guard_fn()';
        EXECUTE 'CREATE TRIGGER key_audit_log_insert_guard BEFORE INSERT ON catalog_security.key_audit_log FOR EACH ROW EXECUTE FUNCTION catalog_security.key_registry_insert_guard_fn()';
        EXECUTE 'CREATE TRIGGER key_audit_log_no_truncate BEFORE TRUNCATE ON catalog_security.key_audit_log FOR EACH STATEMENT EXECUTE FUNCTION catalog_security.append_only_guard_fn()';
    END IF;

    -- key administration API (the ONLY write path; EXECUTE for key_admin only) ---------------
    IF to_regprocedure('catalog_security.register_public_key(text,bytea,timestamptz,timestamptz,text)') IS NULL THEN
        EXECUTE $c$
            CREATE FUNCTION catalog_security.register_public_key(
                p_key_id text, p_public_key bytea, p_not_before timestamptz, p_not_after timestamptz, p_reason text)
            RETURNS bigint LANGUAGE plpgsql SECURITY DEFINER
            SET search_path = pg_catalog, catalog_security, pg_temp
            AS $b_register_public_key$
DECLARE
    v_now timestamptz := clock_timestamp();
    v_audit_id bigint;
BEGIN
    IF NOT pg_has_role(session_user, 'pinmarket_key_admin', 'MEMBER') THEN
        RAISE EXCEPTION 'key administration requires membership of pinmarket_key_admin' USING ERRCODE = '42501';
    END IF;
    IF p_key_id IS NULL OR p_key_id !~ '^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$' THEN
        RAISE EXCEPTION 'invalid key_id' USING ERRCODE = '22023';
    END IF;
    IF p_public_key IS NULL OR octet_length(p_public_key) <> 32
       OR p_public_key = '\x0000000000000000000000000000000000000000000000000000000000000000'::bytea THEN
        RAISE EXCEPTION 'public key must be exactly 32 non-zero bytes (Ed25519)' USING ERRCODE = '22023';
    END IF;
    IF p_not_before IS NULL OR p_not_after IS NULL OR p_not_after <= p_not_before OR p_not_after <= v_now THEN
        RAISE EXCEPTION 'validity window must be non-empty and end in the future' USING ERRCODE = '22023';
    END IF;
    IF p_reason IS NULL OR char_length(p_reason) NOT BETWEEN 1 AND 500 OR btrim(p_reason) = '' THEN
        RAISE EXCEPTION 'a reason of 1..500 characters is required' USING ERRCODE = '22023';
    END IF;

    INSERT INTO catalog_security.public_keys (key_id, public_key, not_before, not_after, registered_at)
    VALUES (p_key_id, p_public_key, p_not_before, p_not_after, v_now);

    INSERT INTO catalog_security.key_audit_log
        (key_id, operation, old_status, new_status, reason, public_key_sha256,
         operator_session_user, client_addr, backend_pid, txid, occurred_at)
    VALUES (p_key_id, 'REGISTER', NULL, 'PENDING', p_reason, sha256(p_public_key),
            session_user, inet_client_addr(), pg_backend_pid(), txid_current(), clock_timestamp())
    RETURNING audit_id INTO v_audit_id;
    RETURN v_audit_id;
END;
$b_register_public_key$
        $c$;
        EXECUTE format('ALTER FUNCTION catalog_security.register_public_key(text,bytea,timestamptz,timestamptz,text) OWNER TO %I', v_registry);
        EXECUTE 'REVOKE ALL ON FUNCTION catalog_security.register_public_key(text,bytea,timestamptz,timestamptz,text) FROM PUBLIC';
        EXECUTE format('GRANT EXECUTE ON FUNCTION catalog_security.register_public_key(text,bytea,timestamptz,timestamptz,text) TO %I', v_key_admin);
    END IF;

    IF to_regprocedure('catalog_security.transition_key_status(text,text,text)') IS NULL THEN
        EXECUTE $c$
            CREATE FUNCTION catalog_security.transition_key_status(p_key_id text, p_new_status text, p_reason text)
            RETURNS bigint LANGUAGE plpgsql SECURITY DEFINER
            SET search_path = pg_catalog, catalog_security, pg_temp
            AS $b_transition_key_status$
DECLARE
    v_now timestamptz := clock_timestamp();
    v_key catalog_security.public_keys%ROWTYPE;
    v_audit_id bigint;
BEGIN
    IF NOT pg_has_role(session_user, 'pinmarket_key_admin', 'MEMBER') THEN
        RAISE EXCEPTION 'key administration requires membership of pinmarket_key_admin' USING ERRCODE = '42501';
    END IF;
    IF p_key_id IS NULL OR p_new_status IS NULL
       OR p_new_status NOT IN ('ACTIVE', 'RETIRING', 'REVOKED') THEN
        RAISE EXCEPTION 'invalid key_id or target status' USING ERRCODE = '22023';
    END IF;
    IF p_reason IS NULL OR char_length(p_reason) NOT BETWEEN 1 AND 500 OR btrim(p_reason) = '' THEN
        RAISE EXCEPTION 'a reason of 1..500 characters is required' USING ERRCODE = '22023';
    END IF;

    SELECT * INTO v_key FROM catalog_security.public_keys WHERE key_id = p_key_id FOR UPDATE;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'unknown signing key' USING ERRCODE = 'P0002';
    END IF;
    IF NOT ((v_key.status = 'PENDING' AND p_new_status IN ('ACTIVE', 'REVOKED'))
         OR (v_key.status = 'ACTIVE' AND p_new_status IN ('RETIRING', 'REVOKED'))
         OR (v_key.status = 'RETIRING' AND p_new_status = 'REVOKED')) THEN
        RAISE EXCEPTION 'invalid signing-key lifecycle transition: % -> %', v_key.status, p_new_status
            USING ERRCODE = '23514';
    END IF;
    IF p_new_status = 'ACTIVE' AND v_key.not_after <= v_now THEN
        RAISE EXCEPTION 'an expired key cannot be activated' USING ERRCODE = '22023';
    END IF;

    UPDATE catalog_security.public_keys
       SET status = p_new_status,
           activated_at = CASE WHEN p_new_status = 'ACTIVE' THEN v_now ELSE activated_at END,
           retired_at   = CASE WHEN p_new_status = 'RETIRING' THEN v_now ELSE retired_at END,
           revoked_at   = CASE WHEN p_new_status = 'REVOKED' THEN v_now ELSE revoked_at END
     WHERE key_id = p_key_id;

    INSERT INTO catalog_security.key_audit_log
        (key_id, operation, old_status, new_status, reason, public_key_sha256,
         operator_session_user, client_addr, backend_pid, txid, occurred_at)
    VALUES (p_key_id, 'TRANSITION', v_key.status, p_new_status, p_reason, sha256(v_key.public_key),
            session_user, inet_client_addr(), pg_backend_pid(), txid_current(), clock_timestamp())
    RETURNING audit_id INTO v_audit_id;
    RETURN v_audit_id;
END;
$b_transition_key_status$
        $c$;
        EXECUTE format('ALTER FUNCTION catalog_security.transition_key_status(text,text,text) OWNER TO %I', v_registry);
        EXECUTE 'REVOKE ALL ON FUNCTION catalog_security.transition_key_status(text,text,text) FROM PUBLIC';
        EXECUTE format('GRANT EXECUTE ON FUNCTION catalog_security.transition_key_status(text,text,text) TO %I', v_key_admin);
    END IF;

    -- the only privilege the key administrator needs on the schema
    EXECUTE format('GRANT USAGE ON SCHEMA catalog_security TO %I', v_key_admin);
    -- the registry role (sole owner of the key tables and of the API functions) must resolve names in the schema
    EXECUTE format('GRANT USAGE ON SCHEMA catalog_security TO %I', v_registry);
END
$apply_v2$;

-- ---------------------------------------------------------------------------------------------
-- v3 objects: semantic command / nonce / outcome ledgers (Stage 4).
-- Contract: docs/design/F1_STAGE4_COMMAND_LEDGER_CONTRACT.md.  No cryptography, no verify/consume, no Runtime
-- privilege.  Sole owner and writer of everything below = NOLOGIN role pinmarket_command_ledger (never the verifier,
-- never the key registry): the identity that owns a table can write it, so it must not be one that runs complex code.
-- ---------------------------------------------------------------------------------------------
DO $apply_v3$
DECLARE
    m jsonb := current_setting('pm.manifest')::jsonb;
    v_ledger text := m #>> '{names,command_ledger}';
BEGIN
    IF current_setting('pm.mode') NOT IN ('apply', 'upgrade') THEN
        RETURN;
    END IF;

    EXECUTE format('GRANT USAGE ON SCHEMA catalog_security TO %I', v_ledger);

    -- pure semantic digest (D-F1-6): SHA-256("PMCATSEM" || u16 version || u16 operation || u8 actor_type || u64 actor_id
    --   || u8 target_present [|| u8 target_type || u64 target_id] || u16 payload_schema_version || u32 payload_len || payload)
    IF to_regprocedure('catalog_security.compute_request_digest(integer,integer,integer,bigint,integer,bigint,integer,bytea)') IS NULL THEN
        EXECUTE $c$
            CREATE FUNCTION catalog_security.compute_request_digest(
                p_digest_version integer, p_operation integer, p_actor_type integer, p_actor_id bigint,
                p_target_type integer, p_target_id bigint, p_payload_schema_version integer, p_payload bytea)
            RETURNS bytea LANGUAGE plpgsql IMMUTABLE
            SET search_path = pg_catalog, pg_temp
            AS $b_compute_request_digest$
DECLARE
    v_target bytea;
BEGIN
    IF p_digest_version IS DISTINCT FROM 1 THEN
        RAISE EXCEPTION 'unknown request-digest version' USING ERRCODE = '22023';
    END IF;
    IF p_operation IS NULL OR p_operation NOT BETWEEN 1 AND 65535
       OR p_actor_type IS NULL OR p_actor_type NOT BETWEEN 1 AND 255
       OR p_actor_id IS NULL OR p_actor_id < 1
       OR p_payload_schema_version IS NULL OR p_payload_schema_version NOT BETWEEN 1 AND 65535
       OR p_payload IS NULL OR octet_length(p_payload) NOT BETWEEN 1 AND 1048576 THEN
        RAISE EXCEPTION 'invalid semantic request fields' USING ERRCODE = '22023';
    END IF;
    IF p_target_type IS NULL AND p_target_id IS NULL THEN
        v_target := '\x00'::bytea;
    ELSIF p_target_type IS NOT NULL AND p_target_id IS NOT NULL AND p_target_type BETWEEN 1 AND 255 AND p_target_id >= 1 THEN
        v_target := '\x01'::bytea || substring(int4send(p_target_type) from 4) || int8send(p_target_id);
    ELSE
        RAISE EXCEPTION 'invalid semantic request target' USING ERRCODE = '22023';
    END IF;
    RETURN sha256(convert_to('PMCATSEM', 'UTF8')
        || substring(int4send(p_digest_version) from 3)
        || substring(int4send(p_operation) from 3)
        || substring(int4send(p_actor_type) from 4)
        || int8send(p_actor_id)
        || v_target
        || substring(int4send(p_payload_schema_version) from 3)
        || int4send(octet_length(p_payload))
        || p_payload);
END;
$b_compute_request_digest$
        $c$;
        EXECUTE format('ALTER FUNCTION catalog_security.compute_request_digest(integer,integer,integer,bigint,integer,bigint,integer,bytea) OWNER TO %I', v_ledger);
        EXECUTE 'REVOKE ALL ON FUNCTION catalog_security.compute_request_digest(integer,integer,integer,bigint,integer,bigint,integer,bytea) FROM PUBLIC';
    END IF;

    -- INSERT identity guard (only the ledger API identity may write) ----------------------------
    IF to_regprocedure('catalog_security.command_ledger_insert_guard_fn()') IS NULL THEN
        EXECUTE $c$
            CREATE FUNCTION catalog_security.command_ledger_insert_guard_fn()
            RETURNS trigger LANGUAGE plpgsql
            SET search_path = pg_catalog, pg_temp
            AS $b_command_ledger_insert_guard_fn$
BEGIN
    IF current_user <> 'pinmarket_command_ledger' THEN
        RAISE EXCEPTION '%.% may be written only by the ledger API (current_user=%)', TG_TABLE_SCHEMA, TG_TABLE_NAME, current_user
            USING ERRCODE = '42501';
    END IF;
    RETURN NEW;
END;
$b_command_ledger_insert_guard_fn$
        $c$;
        EXECUTE format('ALTER FUNCTION catalog_security.command_ledger_insert_guard_fn() OWNER TO %I', v_ledger);
        EXECUTE 'REVOKE ALL ON FUNCTION catalog_security.command_ledger_insert_guard_fn() FROM PUBLIC';
    END IF;

    -- tables (no ON DELETE CASCADE anywhere; no cleanup) -----------------------------------------
    IF to_regclass('catalog_security.command_ledger') IS NULL THEN
        EXECUTE $c$
            CREATE TABLE catalog_security.command_ledger (
                command_id uuid NOT NULL,
                digest_version smallint NOT NULL,
                request_digest bytea NOT NULL,
                operation smallint NOT NULL,
                actor_type smallint NOT NULL,
                actor_id bigint NOT NULL,
                target_type smallint,
                target_id bigint,
                payload_schema_version integer NOT NULL,
                payload bytea NOT NULL,
                recorded_at timestamptz NOT NULL DEFAULT clock_timestamp(),
                recorded_txid bigint NOT NULL DEFAULT txid_current(),
                recorded_backend_pid integer NOT NULL DEFAULT pg_backend_pid(),
                recorded_session_user text NOT NULL DEFAULT session_user,
                CONSTRAINT command_ledger_pkey PRIMARY KEY (command_id),
                CONSTRAINT command_ledger_command_digest_key UNIQUE (command_id, request_digest),
                CONSTRAINT command_ledger_command_id_nonzero CHECK (command_id <> '00000000-0000-0000-0000-000000000000'::uuid),
                CONSTRAINT command_ledger_digest_version_check CHECK (digest_version = 1),
                CONSTRAINT command_ledger_digest_shape CHECK (octet_length(request_digest) = 32),
                CONSTRAINT command_ledger_operation_check CHECK (operation BETWEEN 1 AND 9),
                CONSTRAINT command_ledger_actor_check CHECK (actor_type IN (1, 2) AND actor_id >= 1),
                CONSTRAINT command_ledger_target_check CHECK (
                    (target_type IS NULL AND target_id IS NULL)
                    OR (target_type BETWEEN 1 AND 255 AND target_id >= 1)),
                CONSTRAINT command_ledger_payload_check CHECK (
                    payload_schema_version BETWEEN 1 AND 65535 AND octet_length(payload) BETWEEN 1 AND 1048576),
                CONSTRAINT command_ledger_digest_matches_semantics CHECK (request_digest = catalog_security.compute_request_digest(
                    digest_version, operation, actor_type, actor_id, target_type, target_id, payload_schema_version, payload))
            )
        $c$;
        EXECUTE format('ALTER TABLE catalog_security.command_ledger OWNER TO %I', v_ledger);
    END IF;
    IF to_regclass('catalog_security.nonce_ledger') IS NULL THEN
        EXECUTE $c$
            CREATE TABLE catalog_security.nonce_ledger (
                nonce uuid NOT NULL,
                command_id uuid NOT NULL,
                request_digest bytea NOT NULL,
                key_id text NOT NULL,
                envelope_digest bytea NOT NULL,
                issued_at timestamptz NOT NULL,
                expires_at timestamptz NOT NULL,
                scope_type smallint NOT NULL,
                scope_id bigint NOT NULL,
                recorded_at timestamptz NOT NULL DEFAULT clock_timestamp(),
                recorded_txid bigint NOT NULL DEFAULT txid_current(),
                recorded_backend_pid integer NOT NULL DEFAULT pg_backend_pid(),
                recorded_session_user text NOT NULL DEFAULT session_user,
                CONSTRAINT nonce_ledger_pkey PRIMARY KEY (nonce),
                CONSTRAINT nonce_ledger_command_id_key UNIQUE (command_id),
                CONSTRAINT nonce_ledger_nonce_command_key UNIQUE (nonce, command_id),
                CONSTRAINT nonce_ledger_command_fkey FOREIGN KEY (command_id, request_digest)
                    REFERENCES catalog_security.command_ledger (command_id, request_digest) ON DELETE RESTRICT,
                CONSTRAINT nonce_ledger_nonce_nonzero CHECK (nonce <> '00000000-0000-0000-0000-000000000000'::uuid),
                CONSTRAINT nonce_ledger_key_id_format CHECK (key_id ~ '^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$'),
                CONSTRAINT nonce_ledger_envelope_digest_shape CHECK (octet_length(envelope_digest) = 32),
                CONSTRAINT nonce_ledger_window_check CHECK (expires_at > issued_at),
                CONSTRAINT nonce_ledger_scope_check CHECK (scope_type BETWEEN 1 AND 3 AND scope_id >= 0)
            )
        $c$;
        EXECUTE format('ALTER TABLE catalog_security.nonce_ledger OWNER TO %I', v_ledger);
    END IF;
    IF to_regclass('catalog_security.command_outcomes') IS NULL THEN
        EXECUTE $c$
            CREATE TABLE catalog_security.command_outcomes (
                command_id uuid NOT NULL,
                request_digest bytea NOT NULL,
                nonce uuid NOT NULL,
                outcome_status text NOT NULL,
                result_schema_version smallint NOT NULL,
                result_entity_type smallint NOT NULL,
                result_entity_id bigint NOT NULL,
                result_history_id bigint NOT NULL,
                committed_at timestamptz NOT NULL DEFAULT clock_timestamp(),
                committed_txid bigint NOT NULL DEFAULT txid_current(),
                committed_backend_pid integer NOT NULL DEFAULT pg_backend_pid(),
                committed_session_user text NOT NULL DEFAULT session_user,
                CONSTRAINT command_outcomes_pkey PRIMARY KEY (command_id),
                CONSTRAINT command_outcomes_nonce_key UNIQUE (nonce),
                CONSTRAINT command_outcomes_command_fkey FOREIGN KEY (command_id, request_digest)
                    REFERENCES catalog_security.command_ledger (command_id, request_digest) ON DELETE RESTRICT,
                CONSTRAINT command_outcomes_nonce_fkey FOREIGN KEY (nonce, command_id)
                    REFERENCES catalog_security.nonce_ledger (nonce, command_id) ON DELETE RESTRICT,
                CONSTRAINT command_outcomes_status_check CHECK (outcome_status = 'SUCCEEDED'),
                CONSTRAINT command_outcomes_result_schema_check CHECK (result_schema_version = 1),
                CONSTRAINT command_outcomes_result_check CHECK (
                    result_entity_type BETWEEN 1 AND 255 AND result_entity_id >= 1 AND result_history_id >= 1)
            )
        $c$;
        EXECUTE format('ALTER TABLE catalog_security.command_outcomes OWNER TO %I', v_ledger);
    END IF;

    -- completeness: a command can never commit without its nonce attempt and its outcome (same transaction) ----
    IF to_regprocedure('catalog_security.command_ledger_complete_fn()') IS NULL THEN
        EXECUTE $c$
            CREATE FUNCTION catalog_security.command_ledger_complete_fn()
            RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER
            SET search_path = pg_catalog, catalog_security, pg_temp
            AS $b_command_ledger_complete_fn$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM catalog_security.nonce_ledger n WHERE n.command_id = NEW.command_id)
       OR NOT EXISTS (SELECT 1 FROM catalog_security.command_outcomes o WHERE o.command_id = NEW.command_id) THEN
        RAISE EXCEPTION 'command % cannot commit without its nonce attempt and its outcome', NEW.command_id
            USING ERRCODE = '23514';
    END IF;
    RETURN NULL;
END;
$b_command_ledger_complete_fn$
        $c$;
        EXECUTE format('ALTER FUNCTION catalog_security.command_ledger_complete_fn() OWNER TO %I', v_ledger);
        EXECUTE 'REVOKE ALL ON FUNCTION catalog_security.command_ledger_complete_fn() FROM PUBLIC';
    END IF;

    -- triggers --------------------------------------------------------------------------------
    IF NOT EXISTS (SELECT 1 FROM pg_trigger WHERE tgrelid = 'catalog_security.command_ledger'::regclass AND NOT tgisinternal) THEN
        EXECUTE 'CREATE TRIGGER command_ledger_no_update_delete BEFORE UPDATE OR DELETE ON catalog_security.command_ledger FOR EACH ROW EXECUTE FUNCTION catalog_security.append_only_guard_fn()';
        EXECUTE 'CREATE TRIGGER command_ledger_insert_guard BEFORE INSERT ON catalog_security.command_ledger FOR EACH ROW EXECUTE FUNCTION catalog_security.command_ledger_insert_guard_fn()';
        EXECUTE 'CREATE TRIGGER command_ledger_no_truncate BEFORE TRUNCATE ON catalog_security.command_ledger FOR EACH STATEMENT EXECUTE FUNCTION catalog_security.append_only_guard_fn()';
        EXECUTE 'CREATE CONSTRAINT TRIGGER command_ledger_complete AFTER INSERT ON catalog_security.command_ledger DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION catalog_security.command_ledger_complete_fn()';
    END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_trigger WHERE tgrelid = 'catalog_security.nonce_ledger'::regclass AND NOT tgisinternal) THEN
        EXECUTE 'CREATE TRIGGER nonce_ledger_no_update_delete BEFORE UPDATE OR DELETE ON catalog_security.nonce_ledger FOR EACH ROW EXECUTE FUNCTION catalog_security.append_only_guard_fn()';
        EXECUTE 'CREATE TRIGGER nonce_ledger_insert_guard BEFORE INSERT ON catalog_security.nonce_ledger FOR EACH ROW EXECUTE FUNCTION catalog_security.command_ledger_insert_guard_fn()';
        EXECUTE 'CREATE TRIGGER nonce_ledger_no_truncate BEFORE TRUNCATE ON catalog_security.nonce_ledger FOR EACH STATEMENT EXECUTE FUNCTION catalog_security.append_only_guard_fn()';
    END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_trigger WHERE tgrelid = 'catalog_security.command_outcomes'::regclass AND NOT tgisinternal) THEN
        EXECUTE 'CREATE TRIGGER command_outcomes_no_update_delete BEFORE UPDATE OR DELETE ON catalog_security.command_outcomes FOR EACH ROW EXECUTE FUNCTION catalog_security.append_only_guard_fn()';
        EXECUTE 'CREATE TRIGGER command_outcomes_insert_guard BEFORE INSERT ON catalog_security.command_outcomes FOR EACH ROW EXECUTE FUNCTION catalog_security.command_ledger_insert_guard_fn()';
        EXECUTE 'CREATE TRIGGER command_outcomes_no_truncate BEFORE TRUNCATE ON catalog_security.command_outcomes FOR EACH STATEMENT EXECUTE FUNCTION catalog_security.append_only_guard_fn()';
    END IF;

    -- advisory locks (Global Lock Order rank R1 / L1): numeric order, READ COMMITTED only ---------
    IF to_regprocedure('catalog_security.lock_command_and_nonce(uuid,uuid)') IS NULL THEN
        EXECUTE $c$
            CREATE FUNCTION catalog_security.lock_command_and_nonce(p_command_id uuid, p_nonce uuid)
            RETURNS void LANGUAGE plpgsql
            SET search_path = pg_catalog, pg_temp
            AS $b_lock_command_and_nonce$
DECLARE
    v_k_command bigint;
    v_k_nonce bigint;
BEGIN
    IF p_command_id IS NULL OR p_nonce IS NULL THEN
        RAISE EXCEPTION 'command_id and nonce are required' USING ERRCODE = '22023';
    END IF;
    IF current_setting('transaction_isolation') <> 'read committed' THEN
        RAISE EXCEPTION 'ledger locking requires READ COMMITTED' USING ERRCODE = '25000';
    END IF;
    v_k_command := hashtextextended('PMCMD:' || p_command_id::text, 0);
    v_k_nonce := hashtextextended('PMNON:' || p_nonce::text, 0);
    IF v_k_command < v_k_nonce THEN
        PERFORM pg_advisory_xact_lock(v_k_command);
        PERFORM pg_advisory_xact_lock(v_k_nonce);
    ELSIF v_k_nonce < v_k_command THEN
        PERFORM pg_advisory_xact_lock(v_k_nonce);
        PERFORM pg_advisory_xact_lock(v_k_command);
    ELSE
        PERFORM pg_advisory_xact_lock(v_k_command);
    END IF;
END;
$b_lock_command_and_nonce$
        $c$;
        EXECUTE format('ALTER FUNCTION catalog_security.lock_command_and_nonce(uuid,uuid) OWNER TO %I', v_ledger);
        EXECUTE 'REVOKE ALL ON FUNCTION catalog_security.lock_command_and_nonce(uuid,uuid) FROM PUBLIC';
    END IF;

    -- ledger API: the only write/read paths (EXECUTE is NOT granted to anyone in this version; Stage 5 grants the
    -- verification function's owner) ------------------------------------------------------------
    IF to_regprocedure('catalog_security.record_command_attempt(uuid,uuid,text,bytea,timestamptz,timestamptz,integer,bigint,integer,integer,integer,bigint,integer,bigint,integer,bytea)') IS NULL THEN
        EXECUTE $c$
            CREATE FUNCTION catalog_security.record_command_attempt(
                p_command_id uuid, p_nonce uuid, p_key_id text, p_envelope_digest bytea,
                p_issued_at timestamptz, p_expires_at timestamptz, p_scope_type integer, p_scope_id bigint,
                p_digest_version integer, p_operation integer, p_actor_type integer, p_actor_id bigint,
                p_target_type integer, p_target_id bigint, p_payload_schema_version integer, p_payload bytea)
            RETURNS bytea LANGUAGE plpgsql SECURITY DEFINER
            SET search_path = pg_catalog, catalog_security, pg_temp
            AS $b_record_command_attempt$
DECLARE
    v_digest bytea;
BEGIN
    IF current_setting('transaction_isolation') <> 'read committed' THEN
        RAISE EXCEPTION 'ledger writes require READ COMMITTED' USING ERRCODE = '25000';
    END IF;
    -- the digest is ALWAYS computed here from the semantic fields; a caller-supplied digest does not exist
    INSERT INTO catalog_security.command_ledger
        (command_id, digest_version, request_digest, operation, actor_type, actor_id, target_type, target_id,
         payload_schema_version, payload)
    VALUES (p_command_id, p_digest_version,
            catalog_security.compute_request_digest(p_digest_version, p_operation, p_actor_type, p_actor_id,
                                                    p_target_type, p_target_id, p_payload_schema_version, p_payload),
            p_operation, p_actor_type, p_actor_id, p_target_type, p_target_id, p_payload_schema_version, p_payload)
    RETURNING request_digest INTO v_digest;
    INSERT INTO catalog_security.nonce_ledger
        (nonce, command_id, request_digest, key_id, envelope_digest, issued_at, expires_at, scope_type, scope_id)
    VALUES (p_nonce, p_command_id, v_digest, p_key_id, p_envelope_digest, p_issued_at, p_expires_at, p_scope_type, p_scope_id);
    RETURN v_digest;
END;
$b_record_command_attempt$
        $c$;
        EXECUTE format('ALTER FUNCTION catalog_security.record_command_attempt(uuid,uuid,text,bytea,timestamptz,timestamptz,integer,bigint,integer,integer,integer,bigint,integer,bigint,integer,bytea) OWNER TO %I', v_ledger);
        EXECUTE 'REVOKE ALL ON FUNCTION catalog_security.record_command_attempt(uuid,uuid,text,bytea,timestamptz,timestamptz,integer,bigint,integer,integer,integer,bigint,integer,bigint,integer,bytea) FROM PUBLIC';
    END IF;

    IF to_regprocedure('catalog_security.record_command_outcome(uuid,bytea,uuid,integer,bigint,bigint)') IS NULL THEN
        EXECUTE $c$
            CREATE FUNCTION catalog_security.record_command_outcome(
                p_command_id uuid, p_request_digest bytea, p_nonce uuid,
                p_result_entity_type integer, p_result_entity_id bigint, p_result_history_id bigint)
            RETURNS void LANGUAGE plpgsql SECURITY DEFINER
            SET search_path = pg_catalog, catalog_security, pg_temp
            AS $b_record_command_outcome$
BEGIN
    IF current_setting('transaction_isolation') <> 'read committed' THEN
        RAISE EXCEPTION 'ledger writes require READ COMMITTED' USING ERRCODE = '25000';
    END IF;
    INSERT INTO catalog_security.command_outcomes
        (command_id, request_digest, nonce, outcome_status, result_schema_version,
         result_entity_type, result_entity_id, result_history_id)
    VALUES (p_command_id, p_request_digest, p_nonce, 'SUCCEEDED', 1,
            p_result_entity_type, p_result_entity_id, p_result_history_id);
END;
$b_record_command_outcome$
        $c$;
        EXECUTE format('ALTER FUNCTION catalog_security.record_command_outcome(uuid,bytea,uuid,integer,bigint,bigint) OWNER TO %I', v_ledger);
        EXECUTE 'REVOKE ALL ON FUNCTION catalog_security.record_command_outcome(uuid,bytea,uuid,integer,bigint,bigint) FROM PUBLIC';
    END IF;

    IF to_regprocedure('catalog_security.find_command(uuid)') IS NULL THEN
        EXECUTE $c$
            CREATE FUNCTION catalog_security.find_command(p_command_id uuid)
            RETURNS TABLE (request_digest bytea, digest_version smallint, operation smallint, actor_type smallint, actor_id bigint,
                           target_type smallint, target_id bigint, nonce uuid, outcome_status text,
                           result_entity_type smallint, result_entity_id bigint, result_history_id bigint)
            LANGUAGE plpgsql STABLE SECURITY DEFINER
            SET search_path = pg_catalog, catalog_security, pg_temp
            AS $b_find_command$
BEGIN
    RETURN QUERY
    SELECT c.request_digest, c.digest_version, c.operation, c.actor_type, c.actor_id, c.target_type, c.target_id,
           n.nonce, o.outcome_status, o.result_entity_type, o.result_entity_id, o.result_history_id
      FROM catalog_security.command_ledger c
      LEFT JOIN catalog_security.nonce_ledger n ON n.command_id = c.command_id
      LEFT JOIN catalog_security.command_outcomes o ON o.command_id = c.command_id
     WHERE c.command_id = p_command_id;
END;
$b_find_command$
        $c$;
        EXECUTE format('ALTER FUNCTION catalog_security.find_command(uuid) OWNER TO %I', v_ledger);
        EXECUTE 'REVOKE ALL ON FUNCTION catalog_security.find_command(uuid) FROM PUBLIC';
    END IF;

    IF to_regprocedure('catalog_security.find_nonce(uuid)') IS NULL THEN
        EXECUTE $c$
            CREATE FUNCTION catalog_security.find_nonce(p_nonce uuid)
            RETURNS uuid LANGUAGE plpgsql STABLE SECURITY DEFINER
            SET search_path = pg_catalog, catalog_security, pg_temp
            AS $b_find_nonce$
DECLARE
    v_command uuid;
BEGIN
    SELECT n.command_id INTO v_command FROM catalog_security.nonce_ledger n WHERE n.nonce = p_nonce;
    RETURN v_command;
END;
$b_find_nonce$
        $c$;
        EXECUTE format('ALTER FUNCTION catalog_security.find_nonce(uuid) OWNER TO %I', v_ledger);
        EXECUTE 'REVOKE ALL ON FUNCTION catalog_security.find_nonce(uuid) FROM PUBLIC';
    END IF;
END
$apply_v3$;

DO $record$
BEGIN
    IF current_setting('pm.mode') IN ('apply', 'upgrade') THEN
        INSERT INTO catalog_security.installer_state (installer_version, manifest_sha256)
        VALUES ((current_setting('pm.manifest')::jsonb ->> 'installer_version')::int,
                current_setting('pm.manifest_sha'));
    END IF;
END
$record$;

\ir 900_verify.sql
