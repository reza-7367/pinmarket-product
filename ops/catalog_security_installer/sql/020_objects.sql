-- PinMarket catalog_security Installer v4 -- phase "objects".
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
SELECT set_config('pm.from_version', '0', false) AS pm_ignored \gset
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
        PERFORM set_config('pm.from_version', coalesce(v_state_version, 0)::text, false);   -- v5: lets later blocks skip what an earlier version already applied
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
        IF v_owner_now <> v_owner AND NOT coalesce((r ->> 'no_owner_check')::boolean, false) THEN
            RAISE EXCEPTION 'PRECONDITION FAILED: domain table % is owned by % (expected %)', v_name, v_owner_now, v_owner;
        END IF;
        FOR v_seq IN SELECT jsonb_array_elements_text(coalesce(r -> 'columns', '[]'::jsonb)) LOOP
            IF NOT EXISTS (SELECT 1 FROM pg_attribute WHERE attrelid = to_regclass(v_name) AND attname = v_seq
                              AND attnum > 0 AND NOT attisdropped) THEN
                RAISE EXCEPTION 'PRECONDITION FAILED: domain table % has no column %', v_name, v_seq;
            END IF;
        END LOOP;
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
-- upgrade only: event triggers that the NEW manifest approves (e.g. pgsodium's, installed as a v4 prerequisite) must not
-- make the OLD state fail its pre-upgrade verification
SELECT set_config('pm.verify_extra_event_triggers', CASE WHEN current_setting('pm.mode') = 'upgrade'
       THEN coalesce((SELECT string_agg(x, ',') FROM jsonb_array_elements_text(current_setting('pm.manifest')::jsonb -> 'event_triggers') x), '') ELSE '' END, false) AS pm_ignored \gset
SELECT set_config('pm.verify_new_roles', coalesce((SELECT string_agg(e ->> 'name', ',')
        FROM jsonb_array_elements(current_setting('pm.manifest')::jsonb -> 'roles') e
       WHERE current_setting('pm.mode') = 'upgrade'
         AND NOT EXISTS (SELECT 1 FROM jsonb_array_elements(:'manifest_prev'::jsonb -> 'roles') o WHERE o ->> 'name' = e ->> 'name')), ''), false) AS pm_ignored \gset
\ir 900_verify.sql
SELECT set_config('pm.verify_extra_event_triggers', '', false) AS pm_ignored \gset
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
    -- apply-only: a v3 -> v4 upgrade starts from an installed v3 state and must not re-run v3 grants
    IF current_setting('pm.mode') <> 'apply' THEN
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

-- ---------------------------------------------------------------------------------------------
-- v5 (F-A): pgsodium hardening is part of the Installer contract (docs/design/F1_STAGE7_INSTALLER_V5_CONTRACT.md).
--   * PUBLIC loses USAGE/CREATE on schema pgsodium and EXECUTE on every function in it;
--   * the verifier receives exactly USAGE on the schema and EXECUTE on crypto_sign_verify_detached(bytea,bytea,bytea);
--   * the extension's own roles (pgsodium_key*) and everything else the extension granted explicitly are NOT touched;
--   * nothing is granted to the Runtime or any other role.
-- Runs in 'apply' and 'upgrade' mode, BEFORE apply_v4 (whose precondition needs the verifier's effective privilege), in the
-- Installer's single transaction: any failure rolls back everything.  Idempotent (REVOKE / GRANT are).  `verify` compares the
-- resulting ACLs exactly (manifest `extension_acl`) and never repairs.
-- ---------------------------------------------------------------------------------------------
DO $apply_v5$
DECLARE
    m jsonb := current_setting('pm.manifest')::jsonb;
    ea jsonb := m -> 'extension_acl';
    v_verifier text := m #>> '{names,verifier}';
    v_schema text := ea ->> 'schema';
    g jsonb;
BEGIN
    IF current_setting('pm.mode') NOT IN ('apply', 'upgrade') THEN
        RETURN;
    END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_extension WHERE extname = ea ->> 'extension') OR to_regnamespace(v_schema) IS NULL THEN
        RAISE EXCEPTION 'PRECONDITION FAILED: extension % (libsodium) is not installed in this database', ea ->> 'extension';
    END IF;
    IF coalesce(current_setting('pgsodium.enable_event_trigger', true), '<unset>') <> 'off' THEN
        RAISE EXCEPTION 'PRECONDITION FAILED: pgsodium must be preloaded with pgsodium.enable_event_trigger = off (found %)',
            coalesce(current_setting('pgsodium.enable_event_trigger', true), '<unset>');
    END IF;
    IF to_regprocedure(m #>> '{crypto,function}') IS NULL THEN
        RAISE EXCEPTION 'PRECONDITION FAILED: % is missing', m #>> '{crypto,function}';
    END IF;
    EXECUTE format('REVOKE USAGE, CREATE ON SCHEMA %I FROM PUBLIC', v_schema);
    EXECUTE format('REVOKE EXECUTE ON ALL FUNCTIONS IN SCHEMA %I FROM PUBLIC', v_schema);
    FOR g IN SELECT jsonb_array_elements(ea -> 'schema_grants') LOOP
        EXECUTE format('GRANT %s ON SCHEMA %I TO %I', g ->> 'privilege', v_schema, g ->> 'role');
    END LOOP;
    FOR g IN SELECT jsonb_array_elements(ea -> 'function_grants') LOOP
        EXECUTE format('GRANT %s ON FUNCTION %s TO %I', g ->> 'privilege', g ->> 'function', g ->> 'role');
    END LOOP;
END
$apply_v5$;

-- ---------------------------------------------------------------------------------------------
-- v4 objects: signed-command verification and execution (Stage 5).
-- Contract: docs/design/F1_STAGE5_SIGNED_COMMAND_EXECUTION_CONTRACT.md.
--   * ONE Runtime entry point: catalog_security.consume_signed_command (owner = NOLOGIN verifier, SECURITY DEFINER).
--   * The Runtime never touches the ledger tables or the ledger API; the verifier gets only the minimum EXECUTE.
--   * Key tables stay owned by the key registry; the verifier reads key material only through the registry-owned
--     find_verification_key() and never has any privilege on the key tables.
--   * Ed25519 verification = pgsodium crypto_sign_verify_detached (libsodium); the Installer grants nothing on pgsodium,
--     it asserts the verifier's effective privilege and runs a known-answer self-test (RFC 8032 test vector 2).
-- ---------------------------------------------------------------------------------------------
DO $apply_v4$
DECLARE
    m jsonb := current_setting('pm.manifest')::jsonb;
    v_verifier text := m #>> '{names,verifier}';
    v_registry text := m #>> '{names,key_registry}';
    v_ledger text := m #>> '{names,command_ledger}';
    v_runtime text := m #>> '{names,runtime}';
    v_ok boolean;
BEGIN
    IF current_setting('pm.mode') NOT IN ('apply', 'upgrade') THEN
        RETURN;
    END IF;
    IF current_setting('pm.mode') = 'upgrade' AND current_setting('pm.from_version')::int >= 4 THEN
        RETURN;   -- v5: an installed v4 estate is verified against the pinned v4 manifest and its v4 objects are never re-applied
    END IF;

    -- crypto preconditions (fail closed; since v5 the preceding apply_v5 block has already granted the verifier its two pgsodium privileges) -----
    IF NOT EXISTS (SELECT 1 FROM pg_extension WHERE extname = 'pgsodium') THEN
        RAISE EXCEPTION 'PRECONDITION FAILED: extension pgsodium (libsodium) is not installed in this database';
    END IF;
    -- pgsodium's DDL event trigger (pgsodium_trg_mask_update) reads this GUC; it exists only when pgsodium is preloaded and
    -- must be 'off' so that no DDL in this database (Django migrations included) runs pgsodium mask regeneration
    IF coalesce(current_setting('pgsodium.enable_event_trigger', true), '<unset>') <> 'off' THEN
        RAISE EXCEPTION 'PRECONDITION FAILED: pgsodium must be preloaded with pgsodium.enable_event_trigger = off (found %)',
            coalesce(current_setting('pgsodium.enable_event_trigger', true), '<unset>');
    END IF;
    IF to_regprocedure('pgsodium.crypto_sign_verify_detached(bytea,bytea,bytea)') IS NULL THEN
        RAISE EXCEPTION 'PRECONDITION FAILED: pgsodium.crypto_sign_verify_detached(bytea,bytea,bytea) is missing';
    END IF;
    IF NOT has_schema_privilege(v_verifier, 'pgsodium', 'USAGE')
       OR NOT has_function_privilege(v_verifier, 'pgsodium.crypto_sign_verify_detached(bytea,bytea,bytea)', 'EXECUTE') THEN
        RAISE EXCEPTION 'PRECONDITION FAILED: role % cannot execute pgsodium.crypto_sign_verify_detached (the Installer grants nothing on pgsodium)', v_verifier;
    END IF;
    -- RFC 8032 section 7.1, test 2: message 0x72
    SELECT pgsodium.crypto_sign_verify_detached(
               '\x92a009a9f0d4cab8720e820b5f642540a2b27b5416503f8fb3762223ebdb69da085ac1e43e15996e458f3613d0f11d8c387b2eaeb4302aeeb00d291612bb0c00'::bytea,
               '\x72'::bytea,
               '\x3d4017c3e843895a92b70aa74d1b7ebc9c982ccf2ec4968cc0cd55f12af4660c'::bytea)
           AND NOT pgsodium.crypto_sign_verify_detached(
               '\x92a009a9f0d4cab8720e820b5f642540a2b27b5416503f8fb3762223ebdb69da085ac1e43e15996e458f3613d0f11d8c387b2eaeb4302aeeb00d291612bb0c01'::bytea,
               '\x72'::bytea,
               '\x3d4017c3e843895a92b70aa74d1b7ebc9c982ccf2ec4968cc0cd55f12af4660c'::bytea)
      INTO v_ok;
    IF v_ok IS NOT TRUE THEN
        RAISE EXCEPTION 'PRECONDITION FAILED: the Ed25519 known-answer self-test failed';
    END IF;

    -- verifier: the minimum it needs on the domain tables (column-level; row locks need a column UPDATE privilege that
    -- the verifier's code never uses to write) ----------------------------------------------------
    EXECUTE format('GRANT USAGE ON SCHEMA public TO %I', v_verifier);
    EXECUTE format('GRANT INSERT (created_at, created_by_id, category_id, lifecycle_status) ON public.catalog_product TO %I', v_verifier);
    EXECUTE format('GRANT SELECT (id) ON public.catalog_product TO %I', v_verifier);
    EXECUTE format('GRANT SELECT (id, product_id, assignment_type) ON public.catalog_productcategoryassignment TO %I', v_verifier);
    EXECUTE format('GRANT SELECT (id), UPDATE (id) ON public.catalog_category TO %I', v_verifier);
    EXECUTE format('GRANT SELECT (id, is_active), UPDATE (id) ON public.accounts_user TO %I', v_verifier);
    EXECUTE format('GRANT SELECT (id, user_id, role, scope_id, is_active), UPDATE (id) ON public.catalog_catalogroleassignment TO %I', v_verifier);
    EXECUTE format('GRANT SELECT (id, scope_type, category_id) ON public.catalog_catalogscope TO %I', v_verifier);
    EXECUTE format('GRANT SELECT (role, permission_id) ON public.catalog_catalogrolepermission TO %I', v_verifier);
    EXECUTE format('GRANT SELECT (id, code) ON public.catalog_catalogpermission TO %I', v_verifier);
    EXECUTE format('GRANT USAGE ON SCHEMA catalog_security TO %I', v_runtime);

    -- key lookup: owned by the key registry (the verifier never reads the key tables) ------------
    IF to_regprocedure('catalog_security.find_verification_key(text,boolean)') IS NULL THEN
        EXECUTE $c$
            CREATE FUNCTION catalog_security.find_verification_key(p_key_id text, p_lock boolean)
            RETURNS TABLE (public_key bytea, status text, not_before timestamptz, not_after timestamptz,
                           retired_at timestamptz, revoked_at timestamptz)
            LANGUAGE plpgsql VOLATILE SECURITY DEFINER
            SET search_path = pg_catalog, catalog_security, pg_temp
            AS $b_find_verification_key$
BEGIN
    IF p_key_id IS NULL THEN
        RETURN;
    END IF;
    IF p_lock THEN
        -- Global Lock Order L2: key row FOR SHARE (blocks a concurrent status transition until we finish)
        RETURN QUERY
        SELECT k.public_key, k.status, k.not_before, k.not_after, k.retired_at, k.revoked_at
          FROM catalog_security.public_keys k WHERE k.key_id = p_key_id FOR SHARE;
    ELSE
        RETURN QUERY
        SELECT k.public_key, k.status, k.not_before, k.not_after, k.retired_at, k.revoked_at
          FROM catalog_security.public_keys k WHERE k.key_id = p_key_id;
    END IF;
END;
$b_find_verification_key$
        $c$;
        EXECUTE format('ALTER FUNCTION catalog_security.find_verification_key(text,boolean) OWNER TO %I', v_registry);
        EXECUTE 'REVOKE ALL ON FUNCTION catalog_security.find_verification_key(text,boolean) FROM PUBLIC';
    END IF;
    EXECUTE format('GRANT EXECUTE ON FUNCTION catalog_security.find_verification_key(text,boolean) TO %I', v_verifier);

    -- minimum ledger API EXECUTE for the verifier (the Runtime gets none) -------------------------
    EXECUTE format('GRANT EXECUTE ON FUNCTION catalog_security.compute_request_digest(integer,integer,integer,bigint,integer,bigint,integer,bytea) TO %I', v_verifier);
    EXECUTE format('GRANT EXECUTE ON FUNCTION catalog_security.lock_command_and_nonce(uuid,uuid) TO %I', v_verifier);
    EXECUTE format('GRANT EXECUTE ON FUNCTION catalog_security.record_command_attempt(uuid,uuid,text,bytea,timestamptz,timestamptz,integer,bigint,integer,integer,integer,bigint,integer,bigint,integer,bytea) TO %I', v_verifier);
    EXECUTE format('GRANT EXECUTE ON FUNCTION catalog_security.record_command_outcome(uuid,bytea,uuid,integer,bigint,bigint) TO %I', v_verifier);
    EXECUTE format('GRANT EXECUTE ON FUNCTION catalog_security.find_command(uuid) TO %I', v_verifier);
    EXECUTE format('GRANT EXECUTE ON FUNCTION catalog_security.find_nonce(uuid) TO %I', v_verifier);

    -- canonical envelope parser (port of devtools/ed25519_envelope_proof/postgres_parser.sql; the Python codec in
    -- catalog/security/envelope.py is the reference and is differential-tested) --------------------
    IF to_regprocedure('catalog_security.parse_envelope(bytea)') IS NULL THEN
        EXECUTE $c$
            CREATE FUNCTION catalog_security.parse_envelope(p_data bytea)
            RETURNS TABLE (key_id text, operation_code integer, issued_at_us bigint, expires_at_us bigint, command_id uuid,
                           nonce uuid, actor_type integer, actor_id bigint, target_present boolean, target_type integer,
                           target_id bigint, scope_type integer, scope_id bigint, payload_schema_version integer, payload bytea)
            LANGUAGE plpgsql IMMUTABLE
            SET search_path = pg_catalog, pg_temp
            AS $b_parse_envelope$
DECLARE
    v_len integer;
    v_pos integer := 8;
    v_key_len integer;
    v_i integer;
    v_b integer;
    v_acc bigint;
    v_hex text;
    v_payload_len bigint;
    v_target_tag integer;
BEGIN
    IF p_data IS NULL THEN
        RAISE EXCEPTION 'invalid signed command envelope: NULL' USING ERRCODE = '22023';
    END IF;
    v_len := octet_length(p_data);
    -- smallest valid envelope: 8+2+1+2+1(key)+2+8+8+16+16+1+8+1+1+8+2+4+1(payload) = 90
    IF v_len < 90 OR v_len > 1048768 THEN
        RAISE EXCEPTION 'invalid signed command envelope: size' USING ERRCODE = '22023';
    END IF;
    IF substring(p_data FROM 1 FOR 8) <> '\x504d43415453474e'::bytea THEN
        RAISE EXCEPTION 'invalid signed command envelope: domain prefix' USING ERRCODE = '22023';
    END IF;
    IF get_byte(p_data, 8) * 256 + get_byte(p_data, 9) <> 1 THEN
        RAISE EXCEPTION 'invalid signed command envelope: version' USING ERRCODE = '22023';
    END IF;
    IF get_byte(p_data, 10) <> 1 THEN
        RAISE EXCEPTION 'invalid signed command envelope: algorithm' USING ERRCODE = '22023';
    END IF;
    v_key_len := get_byte(p_data, 11) * 256 + get_byte(p_data, 12);
    v_pos := 13;
    IF v_key_len < 1 OR v_key_len > 64 OR v_pos + v_key_len + 2 + 8 + 8 + 16 + 16 + 1 + 8 + 1 + 1 + 8 + 2 + 4 > v_len THEN
        RAISE EXCEPTION 'invalid signed command envelope: key id length' USING ERRCODE = '22023';
    END IF;
    FOR v_i IN 0 .. v_key_len - 1 LOOP
        v_b := get_byte(p_data, v_pos + v_i);
        IF NOT ((v_b BETWEEN 48 AND 57) OR (v_b BETWEEN 65 AND 90) OR (v_b BETWEEN 97 AND 122)
                OR (v_i > 0 AND v_b IN (45, 46, 95))) THEN
            RAISE EXCEPTION 'invalid signed command envelope: key id encoding' USING ERRCODE = '22023';
        END IF;
    END LOOP;
    key_id := convert_from(substring(p_data FROM v_pos + 1 FOR v_key_len), 'UTF8');
    v_pos := v_pos + v_key_len;

    operation_code := get_byte(p_data, v_pos) * 256 + get_byte(p_data, v_pos + 1);
    v_pos := v_pos + 2;
    IF operation_code NOT BETWEEN 1 AND 9 THEN
        RAISE EXCEPTION 'invalid signed command envelope: operation' USING ERRCODE = '22023';
    END IF;

    -- two u63 timestamps
    FOR v_i IN 1 .. 2 LOOP
        IF get_byte(p_data, v_pos) >= 128 THEN
            RAISE EXCEPTION 'invalid signed command envelope: u63 range' USING ERRCODE = '22023';
        END IF;
        v_acc := 0;
        FOR v_b IN 0 .. 7 LOOP
            v_acc := v_acc * 256 + get_byte(p_data, v_pos + v_b);
        END LOOP;
        v_pos := v_pos + 8;
        IF v_i = 1 THEN issued_at_us := v_acc; ELSE expires_at_us := v_acc; END IF;
    END LOOP;
    IF expires_at_us <= issued_at_us OR expires_at_us - issued_at_us > 300000000 OR issued_at_us < 1 THEN
        RAISE EXCEPTION 'invalid signed command envelope: validity interval' USING ERRCODE = '22023';
    END IF;

    v_hex := encode(substring(p_data FROM v_pos + 1 FOR 16), 'hex');
    IF v_hex = repeat('0', 32) THEN
        RAISE EXCEPTION 'invalid signed command envelope: zero command id' USING ERRCODE = '22023';
    END IF;
    command_id := v_hex::uuid;
    v_pos := v_pos + 16;
    v_hex := encode(substring(p_data FROM v_pos + 1 FOR 16), 'hex');
    IF v_hex = repeat('0', 32) THEN
        RAISE EXCEPTION 'invalid signed command envelope: zero nonce' USING ERRCODE = '22023';
    END IF;
    nonce := v_hex::uuid;
    v_pos := v_pos + 16;

    actor_type := get_byte(p_data, v_pos);
    v_pos := v_pos + 1;
    IF actor_type NOT IN (1, 2) THEN
        RAISE EXCEPTION 'invalid signed command envelope: actor type' USING ERRCODE = '22023';
    END IF;
    IF get_byte(p_data, v_pos) >= 128 THEN
        RAISE EXCEPTION 'invalid signed command envelope: u63 range' USING ERRCODE = '22023';
    END IF;
    v_acc := 0;
    FOR v_b IN 0 .. 7 LOOP v_acc := v_acc * 256 + get_byte(p_data, v_pos + v_b); END LOOP;
    v_pos := v_pos + 8;
    actor_id := v_acc;
    IF actor_id < 1 THEN
        RAISE EXCEPTION 'invalid signed command envelope: actor id' USING ERRCODE = '22023';
    END IF;

    v_target_tag := get_byte(p_data, v_pos);
    v_pos := v_pos + 1;
    target_present := (v_target_tag = 1);
    IF v_target_tag = 1 THEN
        IF v_pos + 1 + 8 + 1 + 8 + 2 + 4 + 1 > v_len THEN
            RAISE EXCEPTION 'invalid signed command envelope: truncated' USING ERRCODE = '22023';
        END IF;
        target_type := get_byte(p_data, v_pos);
        v_pos := v_pos + 1;
        IF target_type NOT BETWEEN 1 AND 10 THEN
            RAISE EXCEPTION 'invalid signed command envelope: target type' USING ERRCODE = '22023';
        END IF;
        IF get_byte(p_data, v_pos) >= 128 THEN
            RAISE EXCEPTION 'invalid signed command envelope: u63 range' USING ERRCODE = '22023';
        END IF;
        v_acc := 0;
        FOR v_b IN 0 .. 7 LOOP v_acc := v_acc * 256 + get_byte(p_data, v_pos + v_b); END LOOP;
        v_pos := v_pos + 8;
        target_id := v_acc;
        IF target_id < 1 THEN
            RAISE EXCEPTION 'invalid signed command envelope: target id' USING ERRCODE = '22023';
        END IF;
    ELSIF v_target_tag <> 0 THEN
        RAISE EXCEPTION 'invalid signed command envelope: target tag' USING ERRCODE = '22023';
    END IF;

    IF v_pos + 1 + 8 + 2 + 4 + 1 > v_len THEN
        RAISE EXCEPTION 'invalid signed command envelope: truncated' USING ERRCODE = '22023';
    END IF;
    scope_type := get_byte(p_data, v_pos);
    v_pos := v_pos + 1;
    IF scope_type NOT BETWEEN 1 AND 3 THEN
        RAISE EXCEPTION 'invalid signed command envelope: scope type' USING ERRCODE = '22023';
    END IF;
    IF get_byte(p_data, v_pos) >= 128 THEN
        RAISE EXCEPTION 'invalid signed command envelope: u63 range' USING ERRCODE = '22023';
    END IF;
    v_acc := 0;
    FOR v_b IN 0 .. 7 LOOP v_acc := v_acc * 256 + get_byte(p_data, v_pos + v_b); END LOOP;
    v_pos := v_pos + 8;
    scope_id := v_acc;
    IF scope_id < 1 THEN
        RAISE EXCEPTION 'invalid signed command envelope: scope id' USING ERRCODE = '22023';
    END IF;

    payload_schema_version := get_byte(p_data, v_pos) * 256 + get_byte(p_data, v_pos + 1);
    v_pos := v_pos + 2;
    IF payload_schema_version < 1 THEN
        RAISE EXCEPTION 'invalid signed command envelope: payload schema' USING ERRCODE = '22023';
    END IF;
    v_payload_len := get_byte(p_data, v_pos)::bigint * 16777216 + get_byte(p_data, v_pos + 1)::bigint * 65536
                   + get_byte(p_data, v_pos + 2)::bigint * 256 + get_byte(p_data, v_pos + 3)::bigint;
    v_pos := v_pos + 4;
    IF v_payload_len < 1 OR v_payload_len > 1048576 OR v_pos::bigint + v_payload_len <> v_len THEN
        RAISE EXCEPTION 'invalid signed command envelope: payload length' USING ERRCODE = '22023';
    END IF;
    payload := substring(p_data FROM v_pos + 1 FOR v_payload_len::integer);
    RETURN NEXT;
END;
$b_parse_envelope$
        $c$;
        EXECUTE format('ALTER FUNCTION catalog_security.parse_envelope(bytea) OWNER TO %I', v_verifier);
        EXECUTE 'REVOKE ALL ON FUNCTION catalog_security.parse_envelope(bytea) FROM PUBLIC';
    END IF;

    -- Ed25519 verification wrapper: signature length, canonical S (< group order L) and libsodium's own checks ---------
    IF to_regprocedure('catalog_security.ed25519_verify(bytea,bytea,bytea)') IS NULL THEN
        EXECUTE $c$
            CREATE FUNCTION catalog_security.ed25519_verify(p_signature bytea, p_message bytea, p_public_key bytea)
            RETURNS boolean LANGUAGE plpgsql STABLE
            SET search_path = pg_catalog, pg_temp
            AS $b_ed25519_verify$
DECLARE
    v_s numeric := 0;
    v_i integer;
BEGIN
    IF p_signature IS NULL OR octet_length(p_signature) <> 64 OR p_message IS NULL
       OR p_public_key IS NULL OR octet_length(p_public_key) <> 32 THEN
        RETURN false;
    END IF;
    -- reject a non-canonical scalar S (little-endian bytes 32..63 must encode a value < L); do not rely on the library
    FOR v_i IN REVERSE 63 .. 32 LOOP
        v_s := v_s * 256 + get_byte(p_signature, v_i);
    END LOOP;
    IF v_s >= 7237005577332262213973186563042994240857116359379907606001950938285454250989::numeric THEN
        RETURN false;
    END IF;
    BEGIN
        RETURN coalesce(pgsodium.crypto_sign_verify_detached(p_signature, p_message, p_public_key), false);
    EXCEPTION WHEN others THEN
        RETURN false;
    END;
END;
$b_ed25519_verify$
        $c$;
        EXECUTE format('ALTER FUNCTION catalog_security.ed25519_verify(bytea,bytea,bytea) OWNER TO %I', v_verifier);
        EXECUTE 'REVOKE ALL ON FUNCTION catalog_security.ed25519_verify(bytea,bytea,bytea) FROM PUBLIC';
    END IF;

    -- key eligibility (Frozen section 8): ACTIVE|RETIRING, not revoked, inside [not_before, not_after), issued <= now+30s,
    -- not expired, and for RETIRING issued <= retired_at ----------------------------------------------------------------
    IF to_regprocedure('catalog_security.key_is_eligible(text,timestamp with time zone,timestamp with time zone,timestamp with time zone,timestamp with time zone,bigint,bigint)') IS NULL THEN
        EXECUTE $c$
            CREATE FUNCTION catalog_security.key_is_eligible(
                p_status text, p_not_before timestamptz, p_not_after timestamptz, p_retired_at timestamptz,
                p_revoked_at timestamptz, p_issued_at_us bigint, p_expires_at_us bigint)
            RETURNS boolean LANGUAGE plpgsql VOLATILE
            SET search_path = pg_catalog, pg_temp
            AS $b_key_is_eligible$
DECLARE
    v_now timestamptz := clock_timestamp();
    v_issued timestamptz := timestamptz 'epoch' + p_issued_at_us * interval '1 microsecond';
    v_expires timestamptz := timestamptz 'epoch' + p_expires_at_us * interval '1 microsecond';
BEGIN
    RETURN p_status IN ('ACTIVE', 'RETIRING')
       AND p_revoked_at IS NULL
       AND v_issued <= v_now + interval '30 seconds'
       AND v_issued >= p_not_before
       AND v_expires > v_now
       AND p_not_after > v_now
       AND (p_status <> 'RETIRING' OR (p_retired_at IS NOT NULL AND v_issued <= p_retired_at));
END;
$b_key_is_eligible$
        $c$;
        EXECUTE format('ALTER FUNCTION catalog_security.key_is_eligible(text,timestamptz,timestamptz,timestamptz,timestamptz,bigint,bigint) OWNER TO %I', v_verifier);
        EXECUTE 'REVOKE ALL ON FUNCTION catalog_security.key_is_eligible(text,timestamptz,timestamptz,timestamptz,timestamptz,bigint,bigint) FROM PUBLIC';
    END IF;

    -- verify_and_parse: parse -> key lookup (lock-free or FOR SHARE) -> eligibility -> Ed25519.  Every failure after a
    -- structurally valid parse is the same generic 22000 (no oracle for key existence / status / signature) -------------
    IF to_regprocedure('catalog_security.verify_and_parse(bytea,bytea,boolean)') IS NULL THEN
        EXECUTE $c$
            CREATE FUNCTION catalog_security.verify_and_parse(p_envelope bytea, p_signature bytea, p_lock_key boolean)
            RETURNS TABLE (key_id text, operation_code integer, issued_at_us bigint, expires_at_us bigint, command_id uuid,
                           nonce uuid, actor_type integer, actor_id bigint, target_present boolean, target_type integer,
                           target_id bigint, scope_type integer, scope_id bigint, payload_schema_version integer, payload bytea)
            LANGUAGE plpgsql VOLATILE
            SET search_path = pg_catalog, pg_temp
            AS $b_verify_and_parse$
DECLARE
    e record;
    k record;
BEGIN
    SELECT * INTO e FROM catalog_security.parse_envelope(p_envelope);
    SELECT * INTO k FROM catalog_security.find_verification_key(e.key_id, coalesce(p_lock_key, false));
    IF NOT FOUND
       OR NOT catalog_security.key_is_eligible(k.status, k.not_before, k.not_after, k.retired_at, k.revoked_at,
                                               e.issued_at_us, e.expires_at_us)
       OR NOT catalog_security.ed25519_verify(p_signature, p_envelope, k.public_key) THEN
        RAISE EXCEPTION 'signed command verification failed' USING ERRCODE = '22000';
    END IF;
    RETURN QUERY SELECT e.key_id, e.operation_code, e.issued_at_us, e.expires_at_us, e.command_id, e.nonce,
                        e.actor_type, e.actor_id, e.target_present, e.target_type, e.target_id, e.scope_type,
                        e.scope_id, e.payload_schema_version, e.payload;
END;
$b_verify_and_parse$
        $c$;
        EXECUTE format('ALTER FUNCTION catalog_security.verify_and_parse(bytea,bytea,boolean) OWNER TO %I', v_verifier);
        EXECUTE 'REVOKE ALL ON FUNCTION catalog_security.verify_and_parse(bytea,bytea,boolean) FROM PUBLIC';
    END IF;

    -- Global Lock Order L3 (Category FOR UPDATE) -> L4 (Actor FOR SHARE) -> L5 (every candidate Assignment, PK order,
    -- FOR UPDATE), then the narrowest ACTIVE authority (ENTITY < CATEGORY < GLOBAL, PK tie-break) -------------------------
    IF to_regprocedure('catalog_security.lock_and_select_authority(bigint,bigint)') IS NULL THEN
        EXECUTE $c$
            CREATE FUNCTION catalog_security.lock_and_select_authority(p_actor_id bigint, p_category_id bigint)
            RETURNS TABLE (authority_scope_type integer, authority_scope_id bigint)
            LANGUAGE plpgsql VOLATILE
            SET search_path = pg_catalog, pg_temp
            AS $b_lock_and_select_authority$
DECLARE
    r record;
    v_active boolean;
    v_rank integer;
    v_best integer;
    v_type integer;
    v_scope bigint;
BEGIN
    PERFORM c.id FROM public.catalog_category c WHERE c.id = p_category_id FOR UPDATE;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'Product target Category does not exist' USING ERRCODE = '23503';
    END IF;
    SELECT u.is_active INTO v_active FROM public.accounts_user u WHERE u.id = p_actor_id FOR SHARE;
    IF NOT FOUND OR v_active IS NOT TRUE THEN
        RAISE EXCEPTION 'not authorized' USING ERRCODE = '42501';
    END IF;
    FOR r IN
        SELECT a.id AS assignment_id, a.is_active, s.id AS sid, s.scope_type AS stype
          FROM public.catalog_catalogroleassignment a
          JOIN public.catalog_catalogscope s ON s.id = a.scope_id
          JOIN public.catalog_catalogrolepermission rp ON rp.role = a.role
          JOIN public.catalog_catalogpermission p ON p.id = rp.permission_id AND p.code = 'catalog.edit_draft'
         WHERE a.user_id = p_actor_id
           AND (s.scope_type = 'GLOBAL' OR (s.scope_type IN ('CATEGORY', 'ENTITY') AND s.category_id = p_category_id))
         ORDER BY a.id
           FOR UPDATE OF a
    LOOP
        IF r.is_active THEN
            v_rank := CASE r.stype WHEN 'ENTITY' THEN 1 WHEN 'CATEGORY' THEN 2 WHEN 'GLOBAL' THEN 3 END;
            IF v_rank IS NOT NULL AND (v_best IS NULL OR v_rank < v_best) THEN
                v_best := v_rank;
                v_scope := r.sid;
                v_type := CASE r.stype WHEN 'GLOBAL' THEN 1 WHEN 'CATEGORY' THEN 2 ELSE 3 END;
            END IF;
        END IF;
    END LOOP;
    IF v_best IS NULL THEN
        RAISE EXCEPTION 'not authorized' USING ERRCODE = '42501';
    END IF;
    RETURN QUERY SELECT v_type, v_scope;
END;
$b_lock_and_select_authority$
        $c$;
        EXECUTE format('ALTER FUNCTION catalog_security.lock_and_select_authority(bigint,bigint) OWNER TO %I', v_verifier);
        EXECUTE 'REVOKE ALL ON FUNCTION catalog_security.lock_and_select_authority(bigint,bigint) FROM PUBLIC';
    END IF;

    -- the single Runtime entry point ------------------------------------------------------------
    IF to_regprocedure('catalog_security.consume_signed_command(bytea,bytea)') IS NULL THEN
        EXECUTE $c$
            CREATE FUNCTION catalog_security.consume_signed_command(p_envelope bytea, p_signature bytea)
            RETURNS TABLE (result_entity_type text, result_entity_id bigint, result_history_id bigint, was_replay boolean)
            LANGUAGE plpgsql VOLATILE SECURITY DEFINER
            SET search_path = pg_catalog, pg_temp
            AS $b_consume_signed_command$
DECLARE
    e record;
    c record;
    a record;
    v_digest bytea;
    v_recorded bytea;
    v_product bigint;
    v_history bigint;
BEGIN
    IF current_setting('transaction_isolation') <> 'read committed' THEN
        RAISE EXCEPTION 'signed command execution requires READ COMMITTED' USING ERRCODE = '25000';
    END IF;
    IF p_envelope IS NULL OR p_signature IS NULL THEN
        RAISE EXCEPTION 'invalid signed command input' USING ERRCODE = '22023';
    END IF;

    -- phase 1: lock-free key read + full verification (so unauthenticated bytes never reach a lock) ------------------
    SELECT * INTO e FROM catalog_security.verify_and_parse(p_envelope, p_signature, false);
    IF e.operation_code <> 9 OR e.actor_type <> 1 OR NOT e.target_present OR e.target_type <> 2
       OR e.payload_schema_version <> 1 OR octet_length(e.payload) <> 16
       OR e.payload = '\x00000000000000000000000000000000'::bytea THEN
        RAISE EXCEPTION 'unsupported signed command shape' USING ERRCODE = '22023';
    END IF;

    -- L1: command + nonce advisory locks (ascending numeric order), BEFORE any row lock ------------------------------
    PERFORM catalog_security.lock_command_and_nonce(e.command_id, e.nonce);

    -- L2: re-read the key row FOR SHARE and re-verify (a transition committed meanwhile is honoured; one pending behind
    -- us waits) ----------------------------------------------------------------------------------------------------
    SELECT * INTO e FROM catalog_security.verify_and_parse(p_envelope, p_signature, true);

    v_digest := catalog_security.compute_request_digest(1, e.operation_code, e.actor_type, e.actor_id,
                                                        e.target_type, e.target_id, e.payload_schema_version, e.payload);

    SELECT * INTO c FROM catalog_security.find_command(e.command_id);
    IF FOUND THEN
        -- replay path (RP-2): identity -> digest -> nonce -> CURRENT authorization on the ORIGINAL ledger Category;
        -- no writes of any kind
        IF c.actor_type IS DISTINCT FROM e.actor_type OR c.actor_id IS DISTINCT FROM e.actor_id THEN
            RAISE EXCEPTION 'not authorized' USING ERRCODE = '42501';
        END IF;
        IF c.request_digest IS DISTINCT FROM v_digest THEN
            RAISE EXCEPTION 'command_id conflicts with a different recorded request' USING ERRCODE = '23505';
        END IF;
        IF c.nonce IS DISTINCT FROM e.nonce THEN
            RAISE EXCEPTION 'nonce does not match the recorded command' USING ERRCODE = '23505';
        END IF;
        IF c.outcome_status IS DISTINCT FROM 'SUCCEEDED' OR c.result_entity_id IS NULL OR c.result_history_id IS NULL THEN
            RAISE EXCEPTION 'recorded command has no committed outcome' USING ERRCODE = 'XX000';
        END IF;
        SELECT * INTO a FROM catalog_security.lock_and_select_authority(c.actor_id, c.target_id);
        IF a.authority_scope_type <> e.scope_type OR a.authority_scope_id <> e.scope_id THEN
            RAISE EXCEPTION 'scope_mismatch: signed authority scope is not the current narrowest authority' USING ERRCODE = 'PM001';
        END IF;
        RETURN QUERY SELECT 'PRODUCT'::text, c.result_entity_id, c.result_history_id, true;
        RETURN;
    END IF;

    IF catalog_security.find_nonce(e.nonce) IS NOT NULL THEN
        RAISE EXCEPTION 'nonce was already used by another command' USING ERRCODE = '23505';
    END IF;

    -- L3..L5 -------------------------------------------------------------------------------------------------------
    SELECT * INTO a FROM catalog_security.lock_and_select_authority(e.actor_id, e.target_id);
    IF a.authority_scope_type <> e.scope_type OR a.authority_scope_id <> e.scope_id THEN
        RAISE EXCEPTION 'scope_mismatch: signed authority scope is not the current narrowest authority' USING ERRCODE = 'PM001';
    END IF;

    -- L6: ledger, nonce, Product (+ INITIAL history via the writer trigger), outcome -- all in the caller's transaction --
    v_recorded := catalog_security.record_command_attempt(
        e.command_id, e.nonce, e.key_id, sha256(p_envelope),
        timestamptz 'epoch' + e.issued_at_us * interval '1 microsecond',
        timestamptz 'epoch' + e.expires_at_us * interval '1 microsecond',
        e.scope_type, e.scope_id, 1, e.operation_code, e.actor_type, e.actor_id,
        e.target_type, e.target_id, e.payload_schema_version, e.payload);

    INSERT INTO public.catalog_product (created_at, created_by_id, category_id, lifecycle_status)
    VALUES (clock_timestamp(), e.actor_id, e.target_id, 'ACTIVE')
    RETURNING id INTO v_product;

    SELECT h.id INTO v_history FROM public.catalog_productcategoryassignment h
     WHERE h.product_id = v_product AND h.assignment_type = 'INITIAL';
    IF v_history IS NULL THEN
        RAISE EXCEPTION 'INITIAL Category history was not created' USING ERRCODE = '23514';
    END IF;

    PERFORM catalog_security.record_command_outcome(e.command_id, v_recorded, e.nonce, 3, v_product, v_history);
    RETURN QUERY SELECT 'PRODUCT'::text, v_product, v_history, false;
END;
$b_consume_signed_command$
        $c$;
        EXECUTE format('ALTER FUNCTION catalog_security.consume_signed_command(bytea,bytea) OWNER TO %I', v_verifier);
        EXECUTE 'REVOKE ALL ON FUNCTION catalog_security.consume_signed_command(bytea,bytea) FROM PUBLIC';
    END IF;
    EXECUTE format('GRANT EXECUTE ON FUNCTION catalog_security.consume_signed_command(bytea,bytea) TO %I', v_runtime);
END
$apply_v4$;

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
