-- PinMarket catalog_security Installer v1 -- phase "objects".
-- Executed as a SUPERUSER in ONE transaction (psql --single-transaction):
--   1) preflight (read-only checks)       -> "PRECONDITION FAILED" on any miss
--   2) apply (create-if-absent + exact grants + trigger-function attributes)
--   3) record the installer_state row
--   4) full verification (900_verify.sql)  -> "VERIFY FAILED" rolls EVERYTHING back
-- Re-running with the same version AND manifest checksum skips (2)-(3) and only
-- verifies.  Nothing here ever repairs pre-existing drifted objects.
SELECT set_config('pm.manifest', :'manifest', false) AS pm_ignored \gset
SELECT set_config('pm.manifest_sha', :'manifest_sha', false) AS pm_ignored \gset
SELECT set_config('pm.mode', 'apply', false) AS pm_ignored \gset

DO $apply$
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

    -- ---- apply (create-if-absent; never alters pre-existing drifted objects) ----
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
$apply$;

DO $record$
BEGIN
    IF current_setting('pm.mode') = 'apply' THEN
        INSERT INTO catalog_security.installer_state (installer_version, manifest_sha256)
        VALUES ((current_setting('pm.manifest')::jsonb ->> 'installer_version')::int,
                current_setting('pm.manifest_sha'));
    END IF;
END
$record$;

\ir 900_verify.sql
