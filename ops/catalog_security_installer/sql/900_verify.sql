-- PinMarket catalog_security Installer v2 -- full drift verification.
-- READ-ONLY by construction: this file contains only SELECT/set_config and a
-- DO block that never writes.  `verify` additionally runs it inside
-- `SET TRANSACTION READ ONLY`.  There is NO repair path: any deviation raises
-- "VERIFY FAILED" listing EVERY violation found.
SELECT set_config('pm.manifest', :'manifest', false) AS pm_ignored \gset
SELECT set_config('pm.manifest_sha', :'manifest_sha', false) AS pm_ignored \gset

-- `install` may point this file at the PINNED PREVIOUS manifest (pm.verify_manifest) to verify the installed
-- state before an upgrade, or skip it (pm.verify_skip = '1'); a standalone `verify` uses the package manifest.
DO $verify$
DECLARE
    m jsonb := coalesce(nullif(current_setting('pm.verify_manifest', true), ''), current_setting('pm.manifest'))::jsonb;
    v_expected_sha text := coalesce(nullif(current_setting('pm.verify_manifest_sha', true), ''), current_setting('pm.manifest_sha'));
    v text[] := ARRAY[]::text[];
    r record;
    j jsonb;
    k jsonb;
    t jsonb;
    rid oid;
    n int;
    got text;
    exp text;
    got_a text[];
    exp_a text[];
    v_db_oid oid := (SELECT oid FROM pg_database WHERE datname = current_database());
    v_dbowner text := (SELECT pg_get_userbyid(datdba) FROM pg_database WHERE datname = current_database());
    v_sig text;
    v_state_version int;
    v_state_sha text;
    nm_verifier text := m #>> '{names,verifier}';
    ce jsonb;
    ca jsonb;
    k2 jsonb;
    v_accepted text[] := ARRAY[]::text[];
    ea jsonb;
    fc jsonb;
    fr record;
    v_c text[] := ARRAY[]::text[];
BEGIN
    IF coalesce(current_setting('pm.verify_skip', true), '0') = '1' THEN
        RETURN;
    END IF;
    -- deterministic, schema-qualified pg_describe_object() output
    PERFORM set_config('search_path', 'pg_catalog', true);
    ---------------------------------------------------------------- roles
    FOR j IN SELECT jsonb_array_elements(m -> 'roles') LOOP
        SELECT * INTO r FROM pg_roles WHERE rolname = j ->> 'name';
        IF NOT FOUND THEN
            IF NOT coalesce((j ->> 'optional')::boolean, false) THEN
                v := v || format('role %s: missing', j ->> 'name');
            END IF;
        ELSE
            IF r.rolsuper OR r.rolcreatedb OR r.rolcreaterole OR r.rolreplication OR r.rolbypassrls THEN
                v := v || format('role %s: privileged attribute set (super=%s createdb=%s createrole=%s replication=%s bypassrls=%s)',
                                 r.rolname, r.rolsuper, r.rolcreatedb, r.rolcreaterole, r.rolreplication, r.rolbypassrls);
            END IF;
            IF r.rolcanlogin IS DISTINCT FROM (j ->> 'login')::boolean THEN
                v := v || format('role %s: login expected %s got %s', r.rolname, j ->> 'login', r.rolcanlogin);
            END IF;
        END IF;
    END LOOP;
    FOR r IN SELECT rolname FROM pg_roles WHERE rolname LIKE 'pinmarket\_%' LOOP
        IF NOT EXISTS (SELECT 1 FROM jsonb_array_elements(m -> 'roles') e WHERE e ->> 'name' = r.rolname)
           AND r.rolname <> ALL (string_to_array(coalesce(current_setting('pm.verify_new_roles', true), ''), ',')) THEN
            v := v || format('role %s: unexpected pinmarket_* role', r.rolname);
        END IF;
    END LOOP;

    ---------------------------------------------------- role configuration
    FOR j IN SELECT jsonb_array_elements(m -> 'roles') LOOP
        FOR r IN SELECT s.setdatabase, s.setconfig FROM pg_db_role_setting s JOIN pg_roles ro ON ro.oid = s.setrole
                  WHERE ro.rolname = j ->> 'name' LOOP
            SELECT coalesce(array_agg(c ORDER BY c COLLATE "C"), ARRAY[]::text[]) INTO got_a FROM unnest(r.setconfig) c;
            SELECT coalesce(array_agg(c ORDER BY c COLLATE "C"), ARRAY[]::text[]) INTO exp_a FROM jsonb_array_elements_text(j -> 'config') c;
            IF r.setdatabase <> 0 OR got_a IS DISTINCT FROM exp_a THEN
                v := v || format('role %s: role-level configuration (database oid %s) expected %s got %s', j ->> 'name', r.setdatabase, exp_a, got_a);
            END IF;
        END LOOP;
        IF jsonb_array_length(j -> 'config') > 0 AND EXISTS (SELECT 1 FROM pg_roles WHERE rolname = j ->> 'name')
           AND NOT EXISTS (SELECT 1 FROM pg_db_role_setting s JOIN pg_roles ro ON ro.oid = s.setrole
                            WHERE ro.rolname = j ->> 'name' AND s.setdatabase = 0) THEN
            v := v || format('role %s: expected role-level configuration is missing', j ->> 'name');
        END IF;
    END LOOP;

    ------------------------------------------------------------ event triggers
    FOR r IN SELECT evtname::text AS name, evtevent::text AS event, evtenabled::text AS enabled FROM pg_event_trigger
              WHERE evtname NOT IN (SELECT jsonb_array_elements_text(m -> 'event_triggers'))
                AND evtname <> ALL (string_to_array(coalesce(current_setting('pm.verify_extra_event_triggers', true), ''), ',')) LOOP
        v := v || format('event trigger %s (event %s, enabled %s): not approved by the manifest', r.name, r.event, r.enabled);
    END LOOP;

    ---------------------------------------------------------- memberships
    FOR r IN
        SELECT gr.rolname AS role, mr.rolname AS member, am.admin_option AS a, am.inherit_option AS i, am.set_option AS s
          FROM pg_auth_members am
          JOIN pg_roles gr ON gr.oid = am.roleid
          JOIN pg_roles mr ON mr.oid = am.member
         WHERE gr.rolname LIKE 'pinmarket\_%' OR mr.rolname LIKE 'pinmarket\_%'
    LOOP
        IF NOT EXISTS (SELECT 1 FROM jsonb_array_elements(m -> 'memberships') e
                        WHERE e ->> 'role' = r.role AND e ->> 'member' = r.member
                          AND (e ->> 'admin')::boolean = r.a AND (e ->> 'inherit')::boolean = r.i
                          AND (e ->> 'set')::boolean = r.s) THEN
            v := v || format('membership %s -> %s (admin=%s inherit=%s set=%s): not in the closed membership set',
                             r.role, r.member, r.a, r.i, r.s);
        END IF;
    END LOOP;
    FOR j IN SELECT jsonb_array_elements(m -> 'memberships') LOOP
        IF (j ->> 'required')::boolean AND NOT EXISTS (
            SELECT 1 FROM pg_auth_members am
              JOIN pg_roles gr ON gr.oid = am.roleid JOIN pg_roles mr ON mr.oid = am.member
             WHERE gr.rolname = j ->> 'role' AND mr.rolname = j ->> 'member') THEN
            v := v || format('membership %s -> %s: required but missing', j ->> 'role', j ->> 'member');
        END IF;
    END LOOP;

    ----------------------------------------------------- schema + objects
    SELECT pg_get_userbyid(nspowner) AS owner INTO r FROM pg_namespace WHERE nspname = 'catalog_security';
    IF NOT FOUND THEN
        v := v || 'schema catalog_security: missing'::text;
    ELSE
        IF r.owner IS DISTINCT FROM coalesce(m #>> '{schema,owner}', nm_verifier) THEN
            v := v || format('schema catalog_security: owner expected %s got %s', coalesce(m #>> '{schema,owner}', nm_verifier), r.owner);
        END IF;
        exp := coalesce((SELECT string_agg(x, ',' ORDER BY x COLLATE "C") FROM jsonb_array_elements_text(m #> '{schema,acl}') x), 'NULL');
        SELECT string_agg(a::text, ',' ORDER BY a::text COLLATE "C") INTO got
          FROM unnest((SELECT nspacl FROM pg_namespace WHERE nspname = 'catalog_security')) a;
        IF coalesce(got, 'NULL') IS DISTINCT FROM exp THEN
            v := v || format('schema catalog_security: ACL expected {%s} got {%s}', exp, coalesce(got, 'NULL'));
        END IF;
    END IF;
    -- exact set of relations (tables, sequences, indexes) in catalog_security
    SELECT coalesce(array_agg(c.relname ORDER BY c.relname COLLATE "C"), ARRAY[]::text[]) INTO got_a
      FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace WHERE n.nspname = 'catalog_security';
    SELECT coalesce(array_agg(x ORDER BY x COLLATE "C"), ARRAY[]::text[]) INTO exp_a
      FROM jsonb_array_elements_text(m #> '{schema,relations}') x;
    IF got_a IS DISTINCT FROM exp_a THEN
        v := v || format('schema catalog_security: relations expected %s got %s', exp_a, got_a);
    END IF;
    FOR j IN SELECT jsonb_array_elements(m #> '{schema,table_acls}') LOOP
        SELECT pg_get_userbyid(c.relowner) AS owner,
               (SELECT coalesce(string_agg(a::text, ',' ORDER BY a::text COLLATE "C"), 'NULL') FROM unnest(c.relacl) a) AS acl
          INTO r FROM pg_class c WHERE c.oid = to_regclass(j ->> 'name');
        IF NOT FOUND OR r.owner IS NULL THEN
            v := v || format('table %s: missing', j ->> 'name');
        ELSE
            IF r.owner <> coalesce(j ->> 'owner', nm_verifier) THEN
                v := v || format('table %s: owner expected %s got %s', j ->> 'name', coalesce(j ->> 'owner', nm_verifier), r.owner);
            END IF;
            IF coalesce(r.acl, 'NULL') <> coalesce((SELECT string_agg(x, ',' ORDER BY x COLLATE "C") FROM jsonb_array_elements_text(j -> 'acl') x), 'NULL') THEN
                v := v || format('table %s: ACL drift (got %s)', j ->> 'name', coalesce(r.acl, 'NULL'));
            END IF;
        END IF;
    END LOOP;
    -- exact set of functions in catalog_security
    SELECT coalesce(array_agg(p.proname ORDER BY p.proname COLLATE "C"), ARRAY[]::text[]) INTO got_a
      FROM pg_proc p JOIN pg_namespace n ON n.oid = p.pronamespace WHERE n.nspname = 'catalog_security';
    SELECT coalesce(array_agg(f ->> 'name' ORDER BY f ->> 'name' COLLATE "C"), ARRAY[]::text[]) INTO exp_a
      FROM jsonb_array_elements(m -> 'functions') f WHERE f ->> 'schema' = 'catalog_security';
    IF got_a IS DISTINCT FROM exp_a THEN
        v := v || format('schema catalog_security: functions expected %s got %s', exp_a, got_a);
    END IF;

    ------------------------------------------------- public schema / tables
    FOR r IN
        SELECT ro.rolname FROM pg_roles ro
         WHERE NOT ro.rolsuper AND ro.rolname !~ '^pg_' AND ro.rolname <> v_dbowner
           AND has_schema_privilege(ro.oid, 'public', 'CREATE')
    LOOP
        v := v || format('schema public: role %s has CREATE (search_path shadowing risk)', r.rolname);
    END LOOP;
    FOR j IN SELECT jsonb_array_elements(m -> 'domain_tables') LOOP
        IF to_regclass('public.' || (j ->> 'name')) IS NULL THEN
            v := v || format('table public.%s: missing', j ->> 'name');
        ELSE
            SELECT pg_get_userbyid(relowner) INTO got FROM pg_class WHERE oid = to_regclass('public.' || (j ->> 'name'));
            IF got <> m #>> '{names,owner}' AND NOT coalesce((j ->> 'no_owner_check')::boolean, false) THEN
                v := v || format('table public.%s: owner expected %s got %s', j ->> 'name', m #>> '{names,owner}', got);
            END IF;
            FOR v_sig IN SELECT jsonb_array_elements_text(coalesce(j -> 'columns', '[]'::jsonb)) LOOP
                IF NOT EXISTS (SELECT 1 FROM pg_attribute WHERE attrelid = to_regclass('public.' || (j ->> 'name')) AND attname = v_sig
                                  AND attnum > 0 AND NOT attisdropped) THEN
                    v := v || format('table public.%s: required column %s is missing', j ->> 'name', v_sig);
                END IF;
            END LOOP;
        END IF;
    END LOOP;

    ------------------------------------------------------------ functions
    FOR j IN SELECT jsonb_array_elements(m -> 'functions') LOOP
        v_sig := format('%s.%s', j ->> 'schema', j ->> 'name');
        SELECT count(*) INTO n FROM pg_proc p JOIN pg_namespace ns ON ns.oid = p.pronamespace
         WHERE ns.nspname = j ->> 'schema' AND p.proname = j ->> 'name';
        IF n <> 1 THEN
            v := v || format('function %s: expected exactly 1 definition, found %s', v_sig, n);
            CONTINUE;
        END IF;
        SELECT p.oid AS oid, pg_get_userbyid(p.proowner) AS owner, p.prosecdef AS secdef,
               coalesce(to_jsonb(p.proconfig), '[]'::jsonb) AS config,
               (SELECT coalesce(array_agg(a::text ORDER BY a::text COLLATE "C"), ARRAY[]::text[]) FROM unnest(p.proacl) a) AS acl,
               l.lanname AS lang, pg_get_function_identity_arguments(p.oid) AS args,
               pg_get_function_result(p.oid) AS result,
               encode(sha256(convert_to(p.prosrc, 'UTF8')), 'hex') AS body,
               p.provolatile::text AS vol, p.proisstrict AS is_strict
          INTO r
          FROM pg_proc p JOIN pg_namespace ns ON ns.oid = p.pronamespace JOIN pg_language l ON l.oid = p.prolang
         WHERE ns.nspname = j ->> 'schema' AND p.proname = j ->> 'name';
        IF r.owner <> j ->> 'owner' THEN
            v := v || format('function %s: owner expected %s got %s', v_sig, j ->> 'owner', r.owner);
        END IF;
        IF r.secdef IS DISTINCT FROM (j ->> 'security_definer')::boolean THEN
            v := v || format('function %s: SECURITY DEFINER expected %s got %s', v_sig, j ->> 'security_definer', r.secdef);
        END IF;
        IF r.config IS DISTINCT FROM (j -> 'config') THEN
            v := v || format('function %s: proconfig (search_path) expected %s got %s', v_sig, j -> 'config', r.config);
        END IF;
        SELECT coalesce(array_agg(x ORDER BY x COLLATE "C"), ARRAY[]::text[]) INTO exp_a FROM jsonb_array_elements_text(j -> 'acl') x;
        IF r.acl IS DISTINCT FROM exp_a THEN
            v := v || format('function %s: ACL expected %s got %s', v_sig, exp_a, r.acl);
        END IF;
        IF r.lang <> j ->> 'language' OR r.args <> j ->> 'args' OR r.result <> j ->> 'returns' THEN
            v := v || format('function %s: signature/language drift (lang=%s args=%s returns=%s)', v_sig, r.lang, r.args, r.result);
        END IF;
        IF (j ? 'volatility' AND r.vol IS DISTINCT FROM j ->> 'volatility')
           OR (j ? 'strict' AND r.is_strict IS DISTINCT FROM (j ->> 'strict')::boolean) THEN
            v := v || format('function %s: volatility/strictness drift (volatility=%s strict=%s)', v_sig, r.vol, r.is_strict);
        END IF;
        IF r.body <> j ->> 'body_sha256' THEN
            v := v || format('function %s: body hash expected %s got %s', v_sig, j ->> 'body_sha256', r.body);
        END IF;
    END LOOP;

    ---------------------------------------------- table structure (columns, constraints, indexes)
    FOR j IN SELECT jsonb_array_elements(coalesce(m -> 'table_defs', '[]'::jsonb)) LOOP
        rid := to_regclass(j ->> 'name');
        IF rid IS NULL THEN
            v := v || format('table %s: missing (structure check)', j ->> 'name');
            CONTINUE;
        END IF;
        k := (SELECT coalesce(jsonb_agg(jsonb_build_object(
                    'name', a.attname::text, 'type', format_type(a.atttypid, a.atttypmod), 'notnull', a.attnotnull,
                    'default', pg_get_expr(d.adbin, d.adrelid), 'identity', a.attidentity::text, 'generated', a.attgenerated::text)
                    ORDER BY a.attname::text COLLATE "C"), '[]'::jsonb)
                FROM pg_attribute a LEFT JOIN pg_attrdef d ON d.adrelid = a.attrelid AND d.adnum = a.attnum
               WHERE a.attrelid = rid AND a.attnum > 0 AND NOT a.attisdropped);
        IF k IS DISTINCT FROM (j -> 'columns') THEN
            v := v || format('table %s: column definitions drift expected %s got %s', j ->> 'name', j -> 'columns', k);
        END IF;
        k := (SELECT coalesce(jsonb_agg(jsonb_build_object('name', c.conname::text, 'type', c.contype::text, 'def', pg_get_constraintdef(c.oid))
                    ORDER BY c.conname::text COLLATE "C"), '[]'::jsonb)
                FROM pg_constraint c WHERE c.conrelid = rid AND c.contype IN ('p', 'u', 'c', 'f'));
        -- v5 (F-B): the ONLY tolerated difference is an exact, versioned, reviewed alternative deparsing (pg_restore re-parenthesises nested AND).
        -- A constraint is accepted only if: same name, type 'c', its actual definition is literally listed as equivalent for that (table, name),
        -- and the canonical definition of the allow-list entry is literally the one this manifest expects.  Anything else stays drift.
        k2 := '[]'::jsonb;
        FOR ce IN SELECT x FROM jsonb_array_elements(k) x LOOP
            ca := (SELECT a FROM jsonb_array_elements(coalesce(current_setting('pm.manifest')::jsonb -> 'restore_equivalent_constraints', '[]'::jsonb)) a
                    WHERE a ->> 'table' = j ->> 'name' AND a ->> 'name' = ce ->> 'name' AND ce ->> 'type' = 'c'
                      AND ce ->> 'def' <> a ->> 'def' AND (a -> 'equivalent_defs') ? (ce ->> 'def')
                      AND EXISTS (SELECT 1 FROM jsonb_array_elements(j -> 'constraints') x2 WHERE x2 ->> 'name' = ce ->> 'name' AND x2 ->> 'def' = a ->> 'def')
                    LIMIT 1);
            IF ca IS NOT NULL THEN
                v_accepted := v_accepted || format('%s.%s', j ->> 'name', ce ->> 'name');
                ce := jsonb_set(ce, '{def}', to_jsonb(ca ->> 'def'));
            END IF;
            k2 := k2 || jsonb_build_array(ce);
        END LOOP;
        IF k2 IS DISTINCT FROM (j -> 'constraints') THEN
            v := v || format('table %s: constraint definitions drift expected %s got %s', j ->> 'name', j -> 'constraints', k);
        END IF;
        k := (SELECT coalesce(jsonb_agg(jsonb_build_object('name', ic.relname::text, 'def', pg_get_indexdef(i.indexrelid))
                    ORDER BY ic.relname::text COLLATE "C"), '[]'::jsonb)
                FROM pg_index i JOIN pg_class ic ON ic.oid = i.indexrelid
               WHERE i.indrelid = rid AND NOT EXISTS (SELECT 1 FROM pg_constraint c WHERE c.conindid = i.indexrelid));
        IF k IS DISTINCT FROM (j -> 'indexes') THEN
            v := v || format('table %s: index definitions drift expected %s got %s', j ->> 'name', j -> 'indexes', k);
        END IF;
        IF EXISTS (SELECT 1 FROM pg_class c WHERE c.oid = rid AND (c.relrowsecurity OR c.relforcerowsecurity OR c.relkind <> 'r' OR c.relispartition)) THEN
            v := v || format('table %s: unexpected row-level security / kind / partitioning', j ->> 'name');
        END IF;
    END LOOP;

    ------------------------------------------------------------- triggers
    FOR t IN SELECT jsonb_array_elements(m -> 'triggers') LOOP
        IF to_regclass(t ->> 'table') IS NULL THEN
            v := v || format('triggers on %s: table missing', t ->> 'table');
            CONTINUE;
        END IF;
        FOR r IN
            SELECT tg.tgname::text AS name,
                   jsonb_build_object(
                       'function', pn.nspname || '.' || pp.proname,
                       'type', tg.tgtype::int,
                       'enabled', tg.tgenabled::text,
                       'columns', coalesce((SELECT jsonb_agg(a.attname ORDER BY k.ord)
                                              FROM unnest(tg.tgattr::int2[]) WITH ORDINALITY k(attnum, ord)
                                              JOIN pg_attribute a ON a.attrelid = tg.tgrelid AND a.attnum = k.attnum), '[]'::jsonb),
                       'args', tg.tgnargs::int,
                       'deferrable', tg.tgdeferrable, 'initdeferred', tg.tginitdeferred) AS def
              FROM pg_trigger tg
              JOIN pg_proc pp ON pp.oid = tg.tgfoid
              JOIN pg_namespace pn ON pn.oid = pp.pronamespace
             WHERE tg.tgrelid = to_regclass(t ->> 'table') AND NOT tg.tgisinternal
        LOOP
            k := (SELECT e FROM jsonb_array_elements(t -> 'expected') e WHERE e ->> 'name' = r.name);
            IF k IS NULL THEN
                v := v || format('trigger %s on %s: unexpected trigger', r.name, t ->> 'table');
            ELSIF (k - 'name') IS DISTINCT FROM (r.def - CASE WHEN k ? 'deferrable' THEN ARRAY[]::text[] ELSE ARRAY['deferrable', 'initdeferred'] END) THEN
                v := v || format('trigger %s on %s: definition drift expected %s got %s', r.name, t ->> 'table', (k - 'name'),
                                 (r.def - CASE WHEN k ? 'deferrable' THEN ARRAY[]::text[] ELSE ARRAY['deferrable', 'initdeferred'] END));
            END IF;
        END LOOP;
        FOR k IN SELECT jsonb_array_elements(t -> 'expected') LOOP
            IF NOT EXISTS (SELECT 1 FROM pg_trigger tg WHERE tg.tgrelid = to_regclass(t ->> 'table')
                              AND NOT tg.tgisinternal AND tg.tgname = k ->> 'name') THEN
                v := v || format('trigger %s on %s: missing', k ->> 'name', t ->> 'table');
            END IF;
        END LOOP;
    END LOOP;

    ------------------------------------- ownership and exact privilege census
    FOR j IN SELECT jsonb_array_elements(m -> 'role_state') LOOP
        SELECT oid INTO rid FROM pg_roles WHERE rolname = j ->> 'role';
        CONTINUE WHEN rid IS NULL;
        -- objects owned in this database (shared-dependency records)
        SELECT coalesce(array_agg(d ORDER BY d COLLATE "C"), ARRAY[]::text[]) INTO got_a FROM (
            SELECT pg_describe_object(classid, objid, objsubid) AS d
              FROM pg_shdepend
             WHERE dbid = v_db_oid AND refclassid = 'pg_authid'::regclass AND refobjid = rid AND deptype = 'o') s;
        SELECT coalesce(array_agg(x ORDER BY x COLLATE "C"), ARRAY[]::text[]) INTO exp_a FROM jsonb_array_elements_text(j -> 'owned') x;
        IF got_a IS DISTINCT FROM exp_a THEN
            v := v || format('role %s: owned objects expected %s got %s', j ->> 'role', exp_a, got_a);
        END IF;
        -- explicit (non-owner) privileges granted to the role, across all object kinds
        SELECT coalesce(array_agg(x ORDER BY x COLLATE "C"), ARRAY[]::text[]) INTO got_a FROM (
            SELECT format('%s %s.%s:%s', CASE c.relkind WHEN 'S' THEN 'sequence' ELSE 'table' END, n.nspname, c.relname, a.privilege_type) AS x
              FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace, aclexplode(c.relacl) a
             WHERE a.grantee = rid AND a.grantee <> c.relowner AND n.nspname NOT IN ('pg_catalog', 'information_schema', 'pg_toast')
            UNION ALL
            SELECT format('column %s.%s.%s:%s', n.nspname, c.relname, att.attname, a.privilege_type)
              FROM pg_attribute att JOIN pg_class c ON c.oid = att.attrelid JOIN pg_namespace n ON n.oid = c.relnamespace,
                   aclexplode(att.attacl) a
             WHERE a.grantee = rid AND n.nspname NOT IN ('pg_catalog', 'information_schema', 'pg_toast')
            UNION ALL
            SELECT format('schema %s:%s', ns.nspname, a.privilege_type)
              FROM pg_namespace ns, aclexplode(ns.nspacl) a
             WHERE a.grantee = rid AND a.grantee <> ns.nspowner AND ns.nspname NOT IN ('pg_catalog', 'information_schema', 'pg_toast')
            UNION ALL
            SELECT format('function %s.%s(%s):%s', ns.nspname, p.proname, CASE WHEN ns.nspname = 'pgsodium' THEN oidvectortypes(p.proargtypes) ELSE pg_get_function_identity_arguments(p.oid) END, a.privilege_type)
              FROM pg_proc p JOIN pg_namespace ns ON ns.oid = p.pronamespace, aclexplode(p.proacl) a
             WHERE a.grantee = rid AND a.grantee <> p.proowner AND ns.nspname NOT IN ('pg_catalog', 'information_schema')
            UNION ALL
            SELECT format('database %s:%s', d.datname, a.privilege_type)
              FROM pg_database d, aclexplode(d.datacl) a
             WHERE a.grantee = rid AND a.grantee <> d.datdba AND d.datname = current_database()
        ) s;
        IF j ? 'privileges' THEN
            SELECT coalesce(array_agg(x ORDER BY x COLLATE "C"), ARRAY[]::text[]) INTO exp_a FROM jsonb_array_elements_text(j -> 'privileges') x;
            IF got_a IS DISTINCT FROM exp_a THEN
                v := v || format('role %s: privileges expected %s got %s', j ->> 'role', exp_a, got_a);
            END IF;
        END IF;
        -- required effective privileges (e.g. the Runtime's single entry point)
        IF j ? 'required' THEN
            FOR v_sig IN SELECT jsonb_array_elements_text(j -> 'required') LOOP
                IF v_sig LIKE 'schema %:USAGE' THEN
                    IF to_regnamespace(regexp_replace(v_sig, '^schema (.*):USAGE$', '\1')) IS NULL
                       OR NOT has_schema_privilege(rid, regexp_replace(v_sig, '^schema (.*):USAGE$', '\1'), 'USAGE') THEN
                        v := v || format('role %s: required %s is missing', j ->> 'role', v_sig);
                    END IF;
                ELSIF v_sig LIKE 'function %:EXECUTE' THEN
                    IF NOT (v_sig = ANY (got_a)) THEN
                        v := v || format('role %s: required %s is missing', j ->> 'role', v_sig);
                    END IF;
                ELSE
                    v := v || format('role %s: unknown required kind %s in manifest', j ->> 'role', v_sig);
                END IF;
            END LOOP;
        END IF;
        -- negative effective-privilege checks (membership / PUBLIC aware)
        IF j ? 'denied' THEN
            FOR k IN SELECT jsonb_array_elements(j -> 'denied') LOOP
                got := NULL;
                CASE k ->> 'kind'
                    WHEN 'schema' THEN
                        IF to_regnamespace(k ->> 'object') IS NOT NULL AND has_schema_privilege(rid, k ->> 'object', k ->> 'privilege') THEN got := 'schema'; END IF;
                    WHEN 'table' THEN
                        IF to_regclass(k ->> 'object') IS NOT NULL AND has_table_privilege(rid, k ->> 'object', k ->> 'privilege') THEN got := 'table'; END IF;
                    WHEN 'function' THEN
                        IF to_regprocedure(k ->> 'object') IS NOT NULL AND has_function_privilege(rid, k ->> 'object', k ->> 'privilege') THEN got := 'function'; END IF;
                    ELSE
                        v := v || format('role %s: unknown denied-kind %s in manifest', j ->> 'role', k ->> 'kind');
                END CASE;
                IF got IS NOT NULL THEN
                    v := v || format('role %s: effective %s privilege %s on %s must be denied', j ->> 'role', got, k ->> 'privilege', k ->> 'object');
                END IF;
            END LOOP;
        END IF;
    END LOOP;

    -- PUBLIC: schema / table / function ACLs are compared exactly above; the
    -- effective `denied` checks (has_*_privilege) also account for PUBLIC grants.

    ------------------------------------------------------ v5 (F-A): exact extension ACL (pgsodium)
    IF m ? 'extension_acl' THEN
        ea := m -> 'extension_acl';
        IF to_regnamespace(ea ->> 'schema') IS NULL THEN
            v := v || format('extension_acl: schema %s is missing', ea ->> 'schema');
        ELSE
            -- schema: every non-owner grantee (PUBLIC included) must be exactly the manifest's list
            SELECT coalesce(array_agg(x ORDER BY x COLLATE "C"), ARRAY[]::text[]) INTO got_a FROM (
                SELECT format('%s:%s', CASE a.grantee WHEN 0 THEN 'PUBLIC' ELSE pg_get_userbyid(a.grantee) END, a.privilege_type) AS x
                  FROM pg_namespace ns, aclexplode(coalesce(ns.nspacl, acldefault('n', ns.nspowner))) a
                 WHERE ns.nspname = ea ->> 'schema' AND a.grantee <> ns.nspowner) s;
            SELECT coalesce(array_agg(format('%s:%s', e ->> 'role', e ->> 'privilege') ORDER BY format('%s:%s', e ->> 'role', e ->> 'privilege') COLLATE "C"), ARRAY[]::text[])
              INTO exp_a FROM jsonb_array_elements(ea -> 'schema_grants') e;
            IF got_a IS DISTINCT FROM exp_a THEN
                v := v || format('extension_acl: schema %s privileges expected %s got %s', ea ->> 'schema', exp_a, got_a);
            END IF;
            -- functions (ALL of them, so a function added by ALTER EXTENSION ... UPDATE is covered): only the owner, the extension's own roles,
            -- superusers, and the verifier on exactly the manifest's function(s); PUBLIC never
            FOR r IN
                SELECT CASE a.grantee WHEN 0 THEN 'PUBLIC' ELSE pg_get_userbyid(a.grantee) END AS grantee, count(*) AS n,
                       (array_agg(p.proname::text ORDER BY p.proname::text COLLATE "C"))[1:3] AS sample
                  FROM pg_proc p, aclexplode(coalesce(p.proacl, acldefault('f', p.proowner))) a
                 WHERE p.pronamespace = to_regnamespace(ea ->> 'schema') AND a.grantee <> p.proowner
                   AND NOT (a.grantee <> 0 AND (
                        pg_get_userbyid(a.grantee) IN (SELECT jsonb_array_elements_text(ea -> 'extension_roles'))
                        OR EXISTS (SELECT 1 FROM pg_roles sr WHERE sr.oid = a.grantee AND sr.rolsuper)
                        OR (a.privilege_type = 'EXECUTE' AND EXISTS (
                              SELECT 1 FROM jsonb_array_elements(ea -> 'function_grants') fg
                               WHERE fg ->> 'role' = pg_get_userbyid(a.grantee) AND fg ->> 'privilege' = 'EXECUTE'
                                 AND to_regprocedure(fg ->> 'function') = p.oid))))
                 GROUP BY 1
            LOOP
                v := v || format('extension_acl: %s functions in schema %s grant an unexpected privilege to %s (e.g. %s)', r.n, ea ->> 'schema', r.grantee, r.sample);
            END LOOP;
            -- relations (tables / views / sequences): PUBLIC never; others only the extension's own roles / superusers
            FOR r IN
                SELECT CASE a.grantee WHEN 0 THEN 'PUBLIC' ELSE pg_get_userbyid(a.grantee) END AS grantee, count(*) AS n,
                       (array_agg(c.relname::text ORDER BY c.relname::text COLLATE "C"))[1:3] AS sample
                  FROM pg_class c, aclexplode(coalesce(c.relacl, acldefault((CASE c.relkind WHEN 'S' THEN 's' ELSE 'r' END)::"char", c.relowner))) a
                 WHERE c.relnamespace = to_regnamespace(ea ->> 'schema') AND c.relkind IN ('r', 'v', 'm', 'S', 'f', 'p') AND a.grantee <> c.relowner
                   AND NOT (a.grantee <> 0 AND (
                        pg_get_userbyid(a.grantee) IN (SELECT jsonb_array_elements_text(ea -> 'extension_roles'))
                        OR EXISTS (SELECT 1 FROM pg_roles sr WHERE sr.oid = a.grantee AND sr.rolsuper)))
                 GROUP BY 1
            LOOP
                v := v || format('extension_acl: %s relations in schema %s grant an unexpected privilege to %s (e.g. %s)', r.n, ea ->> 'schema', r.grantee, r.sample);
            END LOOP;
            -- default privileges that would hand future objects to PUBLIC
            IF EXISTS (SELECT 1 FROM pg_default_acl d, aclexplode(d.defaclacl) a
                        WHERE d.defaclnamespace = to_regnamespace(ea ->> 'schema') AND a.grantee = 0) THEN
                v := v || format('extension_acl: a default privilege in schema %s grants to PUBLIC', ea ->> 'schema');
            END IF;
        END IF;
    END IF;

    ------------------------------------------------------ cryptography (pgsodium)
    IF m ? 'crypto' THEN
        IF NOT EXISTS (SELECT 1 FROM pg_extension WHERE extname = m #>> '{crypto,extension}') THEN
            v := v || format('crypto: extension %s is not installed', m #>> '{crypto,extension}');
        ELSIF coalesce(current_setting(m #>> '{crypto,guc}', true), '<unset>') <> m #>> '{crypto,guc_value}' THEN
            v := v || format('crypto: %s must be %s (found %s)', m #>> '{crypto,guc}', m #>> '{crypto,guc_value}',
                             coalesce(current_setting(m #>> '{crypto,guc}', true), '<unset>'));
        ELSIF to_regprocedure(m #>> '{crypto,function}') IS NULL THEN
            v := v || format('crypto: function %s is missing', m #>> '{crypto,function}');
        ELSE
            IF NOT has_schema_privilege(m #>> '{names,verifier}', 'pgsodium', 'USAGE')
               OR NOT has_function_privilege(m #>> '{names,verifier}', m #>> '{crypto,function}', 'EXECUTE') THEN
                v := v || format('crypto: role %s cannot execute %s', m #>> '{names,verifier}', m #>> '{crypto,function}');
            END IF;
            -- v5 (O-7.2): identity = schema + name + argument TYPES in order (never argument names); plus the security properties
            fc := m #> '{crypto,function_contract}';
            IF fc IS NOT NULL THEN
                SELECT p.prokind AS kind, p.prorettype::regtype::text AS rt, p.proretset AS retset, p.prosecdef AS secdef, l.lanname AS lang,
                       coalesce(p.proconfig, ARRAY[]::text[]) AS config, pg_get_userbyid(p.proowner) AS owner_name, ro.rolsuper AS owner_super,
                       EXISTS (SELECT 1 FROM pg_depend d JOIN pg_extension e ON e.oid = d.refobjid
                                WHERE d.classid = 'pg_proc'::regclass AND d.objid = p.oid AND d.refclassid = 'pg_extension'::regclass
                                  AND d.deptype = 'e' AND e.extname = fc ->> 'extension') AS ext_member
                  INTO fr
                  FROM pg_proc p JOIN pg_namespace n ON n.oid = p.pronamespace JOIN pg_language l ON l.oid = p.prolang JOIN pg_roles ro ON ro.oid = p.proowner
                 WHERE n.nspname = fc ->> 'schema' AND p.proname = fc ->> 'name'
                   AND oidvectortypes(p.proargtypes) = array_to_string(ARRAY(SELECT jsonb_array_elements_text(fc -> 'arg_types')), ', ');
                IF NOT FOUND THEN
                    v_c := v_c || format('crypto: function %s.%s(%s) not found with exactly these argument types', fc ->> 'schema', fc ->> 'name',
                                         array_to_string(ARRAY(SELECT jsonb_array_elements_text(fc -> 'arg_types')), ', '));
                ELSE
                    IF fr.kind <> fc ->> 'kind' THEN v_c := v_c || format('crypto: function kind expected %s got %s', fc ->> 'kind', fr.kind); END IF;
                    IF fr.lang <> fc ->> 'language' THEN v_c := v_c || format('crypto: function language expected %s got %s', fc ->> 'language', fr.lang); END IF;
                    IF fr.rt <> fc ->> 'return_type' THEN v_c := v_c || format('crypto: function return type expected %s got %s', fc ->> 'return_type', fr.rt); END IF;
                    IF fr.retset <> (fc ->> 'returns_set')::boolean THEN v_c := v_c || 'crypto: function returns-set property differs'::text; END IF;
                    IF fr.secdef <> (fc ->> 'security_definer')::boolean THEN v_c := v_c || format('crypto: function security_definer expected %s got %s', fc ->> 'security_definer', fr.secdef); END IF;
                    IF to_jsonb(fr.config) <> fc -> 'config' THEN v_c := v_c || format('crypto: function config (search_path / GUC overrides) expected %s got %s', fc -> 'config', to_jsonb(fr.config)); END IF;
                    IF (fc ->> 'owner_must_be_superuser')::boolean AND NOT fr.owner_super THEN v_c := v_c || format('crypto: function owner %s is not a superuser', fr.owner_name); END IF;
                    IF NOT fr.ext_member THEN v_c := v_c || format('crypto: function is not a member of extension %s', fc ->> 'extension'); END IF;
                END IF;
                IF array_length(v_c, 1) > 0 THEN
                    v := v || v_c;
                END IF;
            END IF;
            IF array_length(v_c, 1) IS NULL THEN   -- the function is only ever CALLED once its signature and properties are proven (a look-alike is never executed)
            IF NOT (pgsodium.crypto_sign_verify_detached(
                       '\x92a009a9f0d4cab8720e820b5f642540a2b27b5416503f8fb3762223ebdb69da085ac1e43e15996e458f3613d0f11d8c387b2eaeb4302aeeb00d291612bb0c00'::bytea,
                       '\x72'::bytea, '\x3d4017c3e843895a92b70aa74d1b7ebc9c982ccf2ec4968cc0cd55f12af4660c'::bytea)
                    AND NOT pgsodium.crypto_sign_verify_detached(
                       '\x92a009a9f0d4cab8720e820b5f642540a2b27b5416503f8fb3762223ebdb69da085ac1e43e15996e458f3613d0f11d8c387b2eaeb4302aeeb00d291612bb0c01'::bytea,
                       '\x72'::bytea, '\x3d4017c3e843895a92b70aa74d1b7ebc9c982ccf2ec4968cc0cd55f12af4660c'::bytea)) THEN
                v := v || 'crypto: the Ed25519 known-answer self-test failed'::text;
            END IF;
            END IF;
        END IF;
    END IF;

    ------------------------------------------------------ installer_state
    IF to_regclass('catalog_security.installer_state') IS NULL THEN
        v := v || 'installer_state: missing'::text;
    ELSE
        SELECT installer_version, manifest_sha256 INTO v_state_version, v_state_sha
          FROM catalog_security.installer_state ORDER BY id DESC LIMIT 1;
        IF v_state_version IS NULL THEN
            v := v || 'installer_state: no rows (never installed)'::text;
        ELSIF v_state_version <> (m ->> 'installer_version')::int OR v_state_sha <> v_expected_sha THEN
            v := v || format('installer_state: latest row is version %s / %s, package is version %s / %s',
                             v_state_version, v_state_sha, m ->> 'installer_version', v_expected_sha);
        END IF;
    END IF;

    IF array_length(v_accepted, 1) > 0 AND array_length(v, 1) IS NULL THEN
        RAISE NOTICE 'VERIFY NOTE: % CHECK constraint(s) accepted in their approved restore-normalised form: %', array_length(v_accepted, 1), v_accepted;
    END IF;
    IF array_length(v, 1) > 0 THEN
        RAISE EXCEPTION USING
            MESSAGE = format('VERIFY FAILED (%s violation(s))', array_length(v, 1)),
            DETAIL = array_to_string(v, E'\n');
    END IF;
    RAISE NOTICE 'VERIFY OK';
END
$verify$;
