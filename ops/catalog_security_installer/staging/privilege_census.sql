-- F1 Stage 6/7: READ-ONLY privilege census for an Installer-v4 / v5 database.  From installed version 5 on, the pgsodium hardening is part of the
-- Installer contract, so the pgsodium PUBLIC exposure is ALWAYS a violation (strict mode is switched on automatically).
-- Usage:  psql -X -v ON_ERROR_STOP=1 -d <db> -f privilege_census.sql      (as a superuser or any role that can read the catalogs)
-- Prints the census, then asserts the invariants below; any violation aborts with a full list and exit code 3.
-- It changes NOTHING (SET TRANSACTION READ ONLY, no DML/DDL). It does not replace `installer verify`; it is an independent second view.
\set QUIET on
BEGIN;
SET TRANSACTION READ ONLY;
-- optional:  psql -v require_pgsodium_hardened=1 ...  turns the pgsodium PUBLIC exposure from a WARNING into a violation
\if :{?require_pgsodium_hardened}
SELECT set_config('pm.census_require_hardened', 'on', true) \gset
\endif
DO $strict$
DECLARE v int;
BEGIN
  IF to_regclass('catalog_security.installer_state') IS NOT NULL THEN
    EXECUTE 'SELECT max(installer_version) FROM catalog_security.installer_state' INTO v;
    IF coalesce(v, 0) >= 5 THEN PERFORM set_config('pm.census_require_hardened', 'on', true); END IF;
  END IF;
END
$strict$;
\pset pager off
\echo '== 1. managed roles'
SELECT rolname, rolcanlogin AS login, rolsuper AS super, rolcreatedb AS createdb, rolcreaterole AS createrole,
       rolreplication AS repl, rolbypassrls AS bypassrls
FROM pg_roles WHERE rolname LIKE 'pinmarket\_%' ORDER BY rolname;
\echo '== 2. memberships involving managed roles'
SELECT g.rolname AS "group", m.rolname AS member, a.admin_option, a.inherit_option, a.set_option
FROM pg_auth_members a JOIN pg_roles g ON g.oid = a.roleid JOIN pg_roles m ON m.oid = a.member
WHERE g.rolname LIKE 'pinmarket\_%' OR m.rolname LIKE 'pinmarket\_%' ORDER BY 1, 2;
\echo '== 3. catalog_security schema'
SELECT n.nspname, pg_get_userbyid(n.nspowner) AS owner, n.nspacl FROM pg_namespace n WHERE n.nspname = 'catalog_security';
\echo '== 4. catalog_security tables (owner, ACL)'
SELECT c.relname, pg_get_userbyid(c.relowner) AS owner, c.relacl
FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
WHERE n.nspname = 'catalog_security' AND c.relkind IN ('r','p','S','v','m') ORDER BY 1;
\echo '== 5. functions: owner, SECURITY DEFINER, search_path, ACL'
SELECT n.nspname||'.'||p.proname||'('||pg_get_function_identity_arguments(p.oid)||')' AS function,
       pg_get_userbyid(p.proowner) AS owner, p.prosecdef AS secdef, p.proconfig, p.proacl
FROM pg_proc p JOIN pg_namespace n ON n.oid = p.pronamespace
WHERE n.nspname = 'catalog_security' OR p.proname = 'catalog_product_category_initial_assignment_fn' ORDER BY 1;
\echo '== 6. EXECUTE on catalog_security functions, by grantee (PUBLIC shown as 0)'
SELECT p.proname, CASE WHEN x.grantee = 0 THEN 'PUBLIC' ELSE pg_get_userbyid(x.grantee) END AS grantee
FROM pg_proc p JOIN pg_namespace n ON n.oid = p.pronamespace, aclexplode(coalesce(p.proacl, acldefault('f', p.proowner))) x
WHERE n.nspname = 'catalog_security' AND x.privilege_type = 'EXECUTE' AND x.grantee <> p.proowner ORDER BY 1, 2;
\echo '== 7. Runtime effective privileges'
SELECT 'schema USAGE catalog_security' AS what, has_schema_privilege('pinmarket_runtime', 'catalog_security', 'USAGE') AS granted
UNION ALL SELECT 'schema CREATE catalog_security', has_schema_privilege('pinmarket_runtime', 'catalog_security', 'CREATE')
UNION ALL SELECT 'schema CREATE public', has_schema_privilege('pinmarket_runtime', 'public', 'CREATE')
UNION ALL SELECT 'EXECUTE '||p.oid::regprocedure::text, has_function_privilege('pinmarket_runtime', p.oid, 'EXECUTE')
  FROM pg_proc p JOIN pg_namespace n ON n.oid = p.pronamespace WHERE n.nspname = 'catalog_security'
UNION ALL SELECT 'ANY privilege on catalog_security.'||c.relname,
       has_table_privilege('pinmarket_runtime', c.oid, 'SELECT,INSERT,UPDATE,DELETE,TRUNCATE,REFERENCES,TRIGGER')
  FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace WHERE n.nspname = 'catalog_security' AND c.relkind IN ('r','p','v','m')
ORDER BY 1;
\echo '== 7b. pgsodium exposure (informational)'
SELECT to_regnamespace('pgsodium') IS NOT NULL AS pgsodium_present,
       CASE WHEN to_regnamespace('pgsodium') IS NULL THEN NULL ELSE has_schema_privilege('public', 'pgsodium', 'USAGE') END AS public_has_usage,
       CASE WHEN to_regnamespace('pgsodium') IS NULL THEN NULL ELSE has_schema_privilege('pinmarket_runtime', 'pgsodium', 'USAGE') END AS runtime_has_usage,
       CASE WHEN to_regnamespace('pgsodium') IS NULL THEN NULL ELSE has_schema_privilege('pinmarket_verifier', 'pgsodium', 'USAGE') END AS verifier_has_usage;
\echo '== 8. D4 state (informational; Runtime INSERT revocation is a SEPARATE final gate and is NOT done)'
SELECT to_regclass('public.catalog_product') IS NOT NULL AS product_table_exists,
       CASE WHEN to_regclass('public.catalog_product') IS NULL THEN NULL
            ELSE has_table_privilege('pinmarket_runtime', 'public.catalog_product', 'INSERT') END AS runtime_has_direct_insert;

\echo '== 9. ASSERTIONS'
DO $census$
DECLARE v text[] := '{}'; r record; fn text;
  runtime_ok text[] := ARRAY['consume_signed_command'];
BEGIN
  IF to_regnamespace('catalog_security') IS NULL THEN RAISE EXCEPTION 'catalog_security schema is missing'; END IF;
  -- roles
  FOR r IN SELECT * FROM pg_roles WHERE rolname LIKE 'pinmarket\_%' LOOP
    IF r.rolsuper OR r.rolcreatedb OR r.rolcreaterole OR r.rolreplication OR r.rolbypassrls THEN v := v || (r.rolname||' has a forbidden attribute'); END IF;
    IF r.rolcanlogin AND r.rolname NOT IN ('pinmarket_migrator','pinmarket_runtime','pinmarket_key_operator') THEN v := v || (r.rolname||' can LOGIN (must be NOLOGIN)'); END IF;
  END LOOP;
  FOREACH fn IN ARRAY ARRAY['pinmarket_key_registry','pinmarket_command_ledger','pinmarket_verifier','pinmarket_initial_history_writer','pinmarket_key_admin','pinmarket_owner'] LOOP
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = fn) THEN v := v || (fn||' is missing');
    ELSIF fn <> 'pinmarket_owner' AND (SELECT rolcanlogin FROM pg_roles WHERE rolname = fn) THEN v := v || (fn||' is not NOLOGIN'); END IF;
  END LOOP;
  -- ownership: registry and ledger objects belong to their NOLOGIN owners, never to Runtime/Verifier
  FOR r IN SELECT c.relname, pg_get_userbyid(c.relowner) AS o FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
           WHERE n.nspname = 'catalog_security' AND c.relkind IN ('r','p') LOOP
    IF r.relname IN ('public_keys','key_audit_log') AND r.o <> 'pinmarket_key_registry' THEN v := v || (r.relname||' owner is '||r.o); END IF;
    IF r.relname IN ('command_ledger','nonce_ledger','command_outcomes') AND r.o <> 'pinmarket_command_ledger' THEN v := v || (r.relname||' owner is '||r.o); END IF;
    IF r.o IN ('pinmarket_runtime','pinmarket_migrator') THEN v := v || (r.relname||' is owned by '||r.o); END IF;
  END LOOP;
  -- Runtime: exactly one EXECUTE, no table access, no CREATE
  FOR r IN SELECT p.oid, p.proname FROM pg_proc p JOIN pg_namespace n ON n.oid = p.pronamespace WHERE n.nspname = 'catalog_security' LOOP
    IF has_function_privilege('pinmarket_runtime', r.oid, 'EXECUTE') AND NOT r.proname = ANY (runtime_ok) THEN v := v || ('Runtime can EXECUTE '||r.proname); END IF;
    IF r.proname = 'consume_signed_command' AND NOT has_function_privilege('pinmarket_runtime', r.oid, 'EXECUTE') THEN v := array_append(v, 'Runtime cannot EXECUTE consume_signed_command'); END IF;
  END LOOP;
  FOR r IN SELECT c.relname FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
           WHERE n.nspname = 'catalog_security' AND c.relkind IN ('r','p','v','m','S')
             AND (has_table_privilege('pinmarket_runtime', c.oid, 'SELECT,INSERT,UPDATE,DELETE,TRUNCATE,REFERENCES,TRIGGER')
                  OR (c.relkind = 'S' AND has_sequence_privilege('pinmarket_runtime', c.oid, 'USAGE,SELECT,UPDATE'))) LOOP
    v := v || ('Runtime has privileges on catalog_security.'||r.relname);
  END LOOP;
  IF has_schema_privilege('pinmarket_runtime', 'catalog_security', 'CREATE') THEN v := array_append(v, 'Runtime has CREATE on catalog_security'); END IF;
  IF has_schema_privilege('pinmarket_runtime', 'public', 'CREATE') THEN v := array_append(v, 'Runtime has CREATE on public'); END IF;
  -- pgsodium: the extension itself grants USAGE on its schema and EXECUTE on its functions to PUBLIC. That is NOT an Installer grant and is
  -- reported as a WARNING (Staging finding B3), not hidden and not silently accepted. An explicit grant to Runtime (while PUBLIC has none) is a violation.
  IF to_regnamespace('pgsodium') IS NOT NULL AND has_schema_privilege('pinmarket_runtime', 'pgsodium', 'USAGE') THEN
    IF has_schema_privilege('public', 'pgsodium', 'USAGE') AND coalesce(current_setting('pm.census_require_hardened', true), '') = 'on' THEN
      v := array_append(v, 'pgsodium is PUBLIC-accessible and hardening is required (run pgsodium_hardening_v1.sql)');
    ELSIF has_schema_privilege('public', 'pgsodium', 'USAGE') THEN
      RAISE WARNING 'pgsodium schema USAGE is granted to PUBLIC by the extension; Runtime can reach pgsodium through PUBLIC (finding B3: decide on a reviewed DBA hardening step)';
    ELSE
      v := array_append(v, 'Runtime has an explicit USAGE grant on pgsodium');
    END IF;
  END IF;
  -- no PUBLIC EXECUTE on any catalog_security function
  FOR r IN SELECT p.proname FROM pg_proc p JOIN pg_namespace n ON n.oid = p.pronamespace,
           aclexplode(coalesce(p.proacl, acldefault('f', p.proowner))) x
           WHERE n.nspname = 'catalog_security' AND x.grantee = 0 AND x.privilege_type = 'EXECUTE' LOOP
    v := v || ('PUBLIC can EXECUTE '||r.proname);
  END LOOP;
  IF to_regnamespace('pgsodium') IS NOT NULL AND coalesce(current_setting('pm.census_require_hardened', true), '') = 'on' THEN
    FOR r IN SELECT p.proname FROM pg_proc p, aclexplode(coalesce(p.proacl, acldefault('f', p.proowner))) x
             WHERE p.pronamespace = 'pgsodium'::regnamespace AND x.grantee = 0 AND x.privilege_type = 'EXECUTE' LOOP
      v := array_append(v, 'PUBLIC can EXECUTE pgsodium.'||r.proname);
    END LOOP;
  END IF;
  -- SECURITY DEFINER functions: pinned search_path, NOLOGIN non-superuser owner
  FOR r IN SELECT p.oid::regprocedure AS f, p.proconfig, pg_get_userbyid(p.proowner) AS o, ro.rolcanlogin, ro.rolsuper
           FROM pg_proc p JOIN pg_namespace n ON n.oid = p.pronamespace JOIN pg_roles ro ON ro.oid = p.proowner
           WHERE p.prosecdef AND (n.nspname = 'catalog_security' OR p.proname = 'catalog_product_category_initial_assignment_fn') LOOP
    IF r.proconfig IS NULL OR NOT EXISTS (SELECT 1 FROM unnest(r.proconfig) c WHERE c LIKE 'search_path=%') THEN v := v || (r.f::text||' has no pinned search_path'); END IF;
    IF r.proconfig IS NOT NULL AND EXISTS (SELECT 1 FROM unnest(r.proconfig) c WHERE c LIKE 'search_path=%' AND (c ~ '(^|[=, ])(\$user|"\$user")' OR c ~ 'public.*pg_catalog')) THEN
      v := v || (r.f::text||' search_path order is unsafe: '||array_to_string(r.proconfig, ';'));
    END IF;
    IF r.rolcanlogin OR r.rolsuper THEN v := v || (r.f::text||' is owned by a LOGIN or superuser role '||r.o); END IF;
  END LOOP;
  -- Verifier has no DML on the key registry or ledgers
  FOR r IN SELECT c.relname FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
           WHERE n.nspname = 'catalog_security' AND c.relkind IN ('r','p')
             AND c.relname IN ('public_keys','key_audit_log','command_ledger','nonce_ledger','command_outcomes')
             AND has_table_privilege('pinmarket_verifier', c.oid, 'INSERT,UPDATE,DELETE,TRUNCATE') LOOP
    v := v || ('Verifier has DML on catalog_security.'||r.relname);
  END LOOP;
  IF cardinality(v) > 0 THEN
    RAISE EXCEPTION E'PRIVILEGE CENSUS FAILED (% violation(s)):\n  - %', cardinality(v), array_to_string(v, E'\n  - ');
  END IF;
  RAISE NOTICE 'PRIVILEGE CENSUS PASSED';
END
$census$;
ROLLBACK;
