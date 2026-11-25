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
END
$roles$;
