-- PinMarket catalog_security Installer v1 -- phase "roles".
-- Executed by `python -m ops.catalog_security_installer install --phase roles|all`
-- as a SUPERUSER, in ONE transaction (psql --single-transaction).
--
-- Contract (F1 design sections 4.1/4.2): create MISSING roles with the exact
-- manifest attributes and the closed M1 membership. An existing role with a
-- different attribute, or an existing membership with different options, is
-- NEVER altered: the script fails closed.  Passwords are never set here.
SELECT set_config('pm.manifest', :'manifest', false) AS pm_ignored \gset

DO $roles$
DECLARE
    m jsonb := current_setting('pm.manifest')::jsonb;
    r jsonb;
    rec pg_roles%ROWTYPE;
    am pg_auth_members%ROWTYPE;
    v_login boolean;
    x record;
    v_bad text[] := ARRAY[]::text[];
    v_exp text[];
    v_got text[];
BEGIN
    IF NOT (SELECT rolsuper FROM pg_roles WHERE rolname = current_user) THEN
        RAISE EXCEPTION 'PRECONDITION FAILED: the Installer must run as a superuser (current_user=%)', current_user;
    END IF;
    IF current_setting('server_version_num')::int < 160000 THEN
        RAISE EXCEPTION 'PRECONDITION FAILED: PostgreSQL >= 16 is required (membership options), server_version_num=%',
            current_setting('server_version_num');
    END IF;

    FOR r IN SELECT jsonb_array_elements(m -> 'roles') LOOP
        v_login := (r ->> 'login')::boolean;
        SELECT * INTO rec FROM pg_roles WHERE rolname = r ->> 'name';
        IF NOT FOUND AND coalesce((r ->> 'optional')::boolean, false) THEN
            CONTINUE;   -- optional roles (M2 operator) are created by ops, never by the Installer
        ELSIF NOT FOUND THEN
            EXECUTE format(
                'CREATE ROLE %I %s NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS',
                r ->> 'name', CASE WHEN v_login THEN 'LOGIN' ELSE 'NOLOGIN' END);
        ELSIF rec.rolsuper OR rec.rolcreatedb OR rec.rolcreaterole OR rec.rolreplication
              OR rec.rolbypassrls OR rec.rolcanlogin IS DISTINCT FROM v_login THEN
            RAISE EXCEPTION 'PRECONDITION FAILED: existing role % has drifted attributes (super=%, createdb=%, createrole=%, replication=%, bypassrls=%, login=%; expected login=%); refusing to alter it',
                rec.rolname, rec.rolsuper, rec.rolcreatedb, rec.rolcreaterole, rec.rolreplication,
                rec.rolbypassrls, rec.rolcanlogin, v_login;
        END IF;
    END LOOP;

    FOR r IN SELECT jsonb_array_elements(m -> 'memberships') LOOP
        -- Optional memberships (M2) are never created by the Installer.
        CONTINUE WHEN NOT (r ->> 'required')::boolean;
        SELECT a.* INTO am
          FROM pg_auth_members a
          JOIN pg_roles g ON g.oid = a.roleid
          JOIN pg_roles s ON s.oid = a.member
         WHERE g.rolname = r ->> 'role' AND s.rolname = r ->> 'member';
        IF NOT FOUND THEN
            EXECUTE format('GRANT %I TO %I WITH ADMIN FALSE, INHERIT FALSE, SET TRUE',
                           r ->> 'role', r ->> 'member');
        ELSIF am.admin_option IS DISTINCT FROM (r ->> 'admin')::boolean
              OR am.inherit_option IS DISTINCT FROM (r ->> 'inherit')::boolean
              OR am.set_option IS DISTINCT FROM (r ->> 'set')::boolean THEN
            RAISE EXCEPTION 'PRECONDITION FAILED: existing membership % -> % has drifted options; refusing to alter it',
                r ->> 'role', r ->> 'member';
        END IF;
    END LOOP;

    -- ---- closure checks (fail closed; the whole transaction rolls back, nothing is repaired) ----
    -- 1) every membership involving ANY pinmarket_* role (either direction, any predefined role such as
    --    pg_read_all_data) must be in the manifest's closed set with the exact options.
    FOR x IN
        SELECT gr.rolname AS role, mr.rolname AS member, am2.admin_option AS a, am2.inherit_option AS i, am2.set_option AS s
          FROM pg_auth_members am2
          JOIN pg_roles gr ON gr.oid = am2.roleid
          JOIN pg_roles mr ON mr.oid = am2.member
         WHERE gr.rolname LIKE 'pinmarket\_%' OR mr.rolname LIKE 'pinmarket\_%'
    LOOP
        IF NOT EXISTS (SELECT 1 FROM jsonb_array_elements(m -> 'memberships') e
                        WHERE e ->> 'role' = x.role AND e ->> 'member' = x.member
                          AND (e ->> 'admin')::boolean = x.a AND (e ->> 'inherit')::boolean = x.i
                          AND (e ->> 'set')::boolean = x.s) THEN
            v_bad := v_bad || format('%s -> %s (admin=%s inherit=%s set=%s)', x.role, x.member, x.a, x.i, x.s);
        END IF;
    END LOOP;
    IF array_length(v_bad, 1) > 0 THEN
        RAISE EXCEPTION 'PRECONDITION FAILED: unexpected membership(s) involving pinmarket_* roles (not repaired, transaction rolled back): %',
            array_to_string(v_bad, '; ');
    END IF;

    -- 2) role-level configuration (ALTER ROLE ... SET, global or per-database) must equal the manifest.
    FOR r IN SELECT jsonb_array_elements(m -> 'roles') LOOP
        FOR x IN SELECT s.setdatabase, s.setconfig FROM pg_db_role_setting s JOIN pg_roles ro ON ro.oid = s.setrole
                  WHERE ro.rolname = r ->> 'name' LOOP
            SELECT coalesce(array_agg(c ORDER BY c COLLATE "C"), ARRAY[]::text[]) INTO v_got FROM unnest(x.setconfig) c;
            SELECT coalesce(array_agg(c ORDER BY c COLLATE "C"), ARRAY[]::text[]) INTO v_exp
              FROM jsonb_array_elements_text(r -> 'config') c;
            IF x.setdatabase <> 0 OR v_got IS DISTINCT FROM v_exp THEN
                RAISE EXCEPTION 'PRECONDITION FAILED: role % has unexpected role-level configuration (database oid %, settings %, expected %); not repaired',
                    r ->> 'name', x.setdatabase, v_got, v_exp;
            END IF;
        END LOOP;
        IF jsonb_array_length(r -> 'config') > 0 AND NOT EXISTS (
            SELECT 1 FROM pg_db_role_setting s JOIN pg_roles ro ON ro.oid = s.setrole
             WHERE ro.rolname = r ->> 'name' AND s.setdatabase = 0) AND EXISTS (SELECT 1 FROM pg_roles WHERE rolname = r ->> 'name') THEN
            RAISE EXCEPTION 'PRECONDITION FAILED: role % lacks its expected role-level configuration; not repaired', r ->> 'name';
        END IF;
    END LOOP;
END
$roles$;
