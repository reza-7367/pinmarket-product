-- Read-only inventory for the actual migrated PinMarket PostgreSQL schema.
-- Run as Runtime and Migrator logins; inspect NOLOGIN Owner/Verifier via SET ROLE.
-- This script does not create roles, alter grants, or write application data.
BEGIN TRANSACTION READ ONLY;

SELECT 'session_identity' AS section,
       current_database() AS database_name,
       session_user,
       current_user,
       current_setting('transaction_read_only') AS transaction_read_only;

SELECT 'role_attributes' AS section,
       r.rolname, r.rolcanlogin, r.rolsuper, r.rolcreatedb, r.rolcreaterole,
       r.rolreplication, r.rolbypassrls, r.rolinherit, r.rolconfig
FROM pg_roles r
WHERE r.rolname IN (session_user, current_user)
   OR pg_has_role(current_user, r.oid, 'MEMBER')
   OR pg_has_role(r.oid, current_user, 'MEMBER')
ORDER BY r.rolname;

SELECT 'role_memberships' AS section,
       granted.rolname AS granted_role,
       member.rolname AS member_role,
       m.admin_option, m.inherit_option, m.set_option
FROM pg_auth_members m
JOIN pg_roles granted ON granted.oid = m.roleid
JOIN pg_roles member ON member.oid = m.member
WHERE member.rolname = current_user
   OR pg_has_role(current_user, granted.oid, 'MEMBER')
ORDER BY granted.rolname, member.rolname;

SELECT 'database_privileges' AS section,
       d.datname,
       pg_get_userbyid(d.datdba) AS database_owner,
       d.datallowconn,
       d.datistemplate,
       has_database_privilege(session_user, d.oid, 'CONNECT') AS session_can_connect,
       has_database_privilege(session_user, d.oid, 'CREATE') AS session_can_create,
       has_database_privilege(session_user, d.oid, 'TEMPORARY') AS session_can_temp,
       has_database_privilege(current_user, d.oid, 'CONNECT') AS effective_can_connect,
       has_database_privilege(current_user, d.oid, 'CREATE') AS effective_can_create,
       has_database_privilege(current_user, d.oid, 'TEMPORARY') AS effective_can_temp
FROM pg_database d
WHERE d.datname = current_database();

SELECT 'database_acl_entries' AS section,
       d.datname,
       CASE WHEN acl.grantee = 0 THEN 'PUBLIC' ELSE pg_get_userbyid(acl.grantee) END AS grantee,
       pg_get_userbyid(acl.grantor) AS grantor,
       acl.privilege_type, acl.is_grantable
FROM pg_database d
CROSS JOIN LATERAL aclexplode(COALESCE(d.datacl, acldefault('d', d.datdba))) acl
WHERE d.datname = current_database()
ORDER BY grantee, acl.privilege_type;

SELECT 'schema_privileges' AS section,
       n.nspname,
       has_schema_privilege(current_user, n.oid, 'USAGE') AS can_usage,
       has_schema_privilege(current_user, n.oid, 'CREATE') AS can_create,
       pg_get_userbyid(n.nspowner) AS owner
FROM pg_namespace n
WHERE n.nspname NOT IN ('pg_catalog', 'information_schema')
  AND (n.nspname = 'public' OR n.nspname LIKE 'catalog%' OR n.nspname LIKE 'measurement%')
ORDER BY n.nspname;

SELECT 'table_privileges' AS section,
       n.nspname AS schema_name, c.relname AS relation_name,
       c.relkind, pg_get_userbyid(c.relowner) AS relation_owner,
       has_table_privilege(current_user, c.oid, 'SELECT') AS can_select,
       has_table_privilege(current_user, c.oid, 'INSERT') AS can_insert,
       has_table_privilege(current_user, c.oid, 'UPDATE') AS can_update,
       has_table_privilege(current_user, c.oid, 'DELETE') AS can_delete,
       has_table_privilege(current_user, c.oid, 'TRUNCATE') AS can_truncate,
       has_table_privilege(current_user, c.oid, 'REFERENCES') AS can_references,
       has_table_privilege(current_user, c.oid, 'TRIGGER') AS can_trigger,
       has_table_privilege(current_user, c.oid, 'MAINTAIN') AS can_maintain,
       c.relrowsecurity AS row_level_security,
       c.relforcerowsecurity AS force_row_level_security
FROM pg_class c
JOIN pg_namespace n ON n.oid = c.relnamespace
WHERE c.relkind IN ('r', 'p', 'v', 'm', 'f')
  AND (n.nspname = 'public' OR n.nspname LIKE 'catalog%' OR n.nspname LIKE 'measurement%')
ORDER BY n.nspname, c.relname;

SELECT 'sequence_privileges' AS section,
       n.nspname AS schema_name, c.relname AS sequence_name,
       pg_get_userbyid(c.relowner) AS sequence_owner,
       has_sequence_privilege(current_user, c.oid, 'USAGE') AS can_usage,
       has_sequence_privilege(current_user, c.oid, 'SELECT') AS can_select,
       has_sequence_privilege(current_user, c.oid, 'UPDATE') AS can_update
FROM pg_class c
JOIN pg_namespace n ON n.oid = c.relnamespace
WHERE c.relkind = 'S'
  AND (n.nspname = 'public' OR n.nspname LIKE 'catalog%' OR n.nspname LIKE 'measurement%')
ORDER BY n.nspname, c.relname;

SELECT 'sequence_definitions' AS section,
       s.schemaname AS schema_name, s.sequencename AS sequence_name,
       s.sequenceowner AS sequence_owner, s.data_type,
       s.start_value, s.min_value, s.max_value, s.increment_by,
       s.cycle, s.cache_size,
       tblns.nspname AS owned_table_schema, tbl.relname AS owned_table,
       att.attname AS owned_column,
       dep.deptype AS ownership_dependency_type
FROM pg_sequences s
JOIN pg_class seq ON seq.relname = s.sequencename
JOIN pg_namespace seqns ON seqns.oid = seq.relnamespace
                         AND seqns.nspname = s.schemaname
LEFT JOIN pg_depend dep ON dep.classid = 'pg_class'::regclass
                        AND dep.objid = seq.oid
                        AND dep.refclassid = 'pg_class'::regclass
                        AND dep.deptype IN ('a', 'i')
LEFT JOIN pg_class tbl ON tbl.oid = dep.refobjid
LEFT JOIN pg_namespace tblns ON tblns.oid = tbl.relnamespace
LEFT JOIN pg_attribute att ON att.attrelid = tbl.oid
                           AND att.attnum = dep.refobjsubid
WHERE s.schemaname = 'public' OR s.schemaname LIKE 'catalog%'
   OR s.schemaname LIKE 'measurement%'
ORDER BY s.schemaname, s.sequencename, owned_table, owned_column;

SELECT 'foreign_keys' AS section,
       ns.nspname AS schema_name, rel.relname AS table_name,
       con.conname,
       pg_get_constraintdef(con.oid, true) AS definition,
       con.condeferrable, con.condeferred, con.convalidated,
       con.confupdtype AS on_update_action,
       con.confdeltype AS on_delete_action
FROM pg_constraint con
JOIN pg_class rel ON rel.oid = con.conrelid
JOIN pg_namespace ns ON ns.oid = rel.relnamespace
WHERE con.contype = 'f'
  AND (ns.nspname = 'public' OR ns.nspname LIKE 'catalog%' OR ns.nspname LIKE 'measurement%')
ORDER BY ns.nspname, rel.relname, con.conname;

SELECT 'unique_exclusion_primary_indexes' AS section,
       schemaname, tablename, indexname, indexdef
FROM pg_indexes
WHERE (schemaname = 'public' OR schemaname LIKE 'catalog%' OR schemaname LIKE 'measurement%')
  AND (indexdef ILIKE '%UNIQUE%' OR indexdef ILIKE '%EXCLUDE%')
ORDER BY schemaname, tablename, indexname;

SELECT 'constraints' AS section,
       ns.nspname AS schema_name, rel.relname AS table_name,
       con.conname, con.contype,
       pg_get_constraintdef(con.oid, true) AS definition,
       con.condeferrable, con.condeferred, con.convalidated
FROM pg_constraint con
JOIN pg_class rel ON rel.oid = con.conrelid
JOIN pg_namespace ns ON ns.oid = rel.relnamespace
WHERE ns.nspname = 'public' OR ns.nspname LIKE 'catalog%' OR ns.nspname LIKE 'measurement%'
ORDER BY ns.nspname, rel.relname, con.conname;

SELECT 'triggers' AS section,
       ns.nspname AS schema_name, rel.relname AS table_name,
       trg.tgname, trg.tgenabled,
       pg_get_triggerdef(trg.oid, true) AS definition,
       proc.proname AS function_name,
       pg_get_userbyid(proc.proowner) AS function_owner,
       proc.prosecdef AS security_definer,
       proc.proconfig AS function_settings
FROM pg_trigger trg
JOIN pg_class rel ON rel.oid = trg.tgrelid
JOIN pg_namespace ns ON ns.oid = rel.relnamespace
JOIN pg_proc proc ON proc.oid = trg.tgfoid
WHERE NOT trg.tgisinternal
  AND (ns.nspname = 'public' OR ns.nspname LIKE 'catalog%' OR ns.nspname LIKE 'measurement%')
ORDER BY ns.nspname, rel.relname, trg.tgname;

SELECT 'trigger_function_definitions' AS section,
       ns.nspname AS schema_name, proc.proname,
       pg_get_function_identity_arguments(proc.oid) AS arguments,
       pg_get_userbyid(proc.proowner) AS function_owner,
       proc.prosecdef AS security_definer,
       proc.proconfig AS function_settings,
       pg_get_functiondef(proc.oid) AS function_definition
FROM pg_proc proc
JOIN pg_namespace ns ON ns.oid = proc.pronamespace
WHERE proc.oid IN (SELECT DISTINCT tgfoid FROM pg_trigger WHERE NOT tgisinternal)
  AND (ns.nspname = 'public' OR ns.nspname LIKE 'catalog%'
       OR ns.nspname LIKE 'measurement%')
ORDER BY ns.nspname, proc.proname, arguments;

SELECT 'function_execute_privileges' AS section,
       ns.nspname AS schema_name, proc.proname, pg_get_function_identity_arguments(proc.oid) AS arguments,
       pg_get_userbyid(proc.proowner) AS function_owner,
       proc.prosecdef AS security_definer,
       has_function_privilege(current_user, proc.oid, 'EXECUTE') AS can_execute,
       proc.proconfig AS function_settings
FROM pg_proc proc
JOIN pg_namespace ns ON ns.oid = proc.pronamespace
WHERE ns.nspname = 'public' OR ns.nspname LIKE 'catalog%' OR ns.nspname LIKE 'measurement%'
ORDER BY ns.nspname, proc.proname, arguments;


SELECT 'table_acl_entries' AS section,
       n.nspname AS schema_name, c.relname AS relation_name,
       CASE WHEN acl.grantee = 0 THEN 'PUBLIC' ELSE pg_get_userbyid(acl.grantee) END AS grantee,
       pg_get_userbyid(acl.grantor) AS grantor,
       acl.privilege_type, acl.is_grantable
FROM pg_class c
JOIN pg_namespace n ON n.oid = c.relnamespace
CROSS JOIN LATERAL aclexplode(
    COALESCE(
        c.relacl,
        CASE
            WHEN c.relkind = 'S' THEN acldefault('S'::"char", c.relowner)
            ELSE acldefault('r'::"char", c.relowner)
        END
    )
) acl
WHERE c.relkind IN ('r', 'p', 'v', 'm', 'f', 'S')
  AND (n.nspname = 'public' OR n.nspname LIKE 'catalog%' OR n.nspname LIKE 'measurement%')
ORDER BY n.nspname, c.relname, grantee, acl.privilege_type;

SELECT 'schema_acl_entries' AS section,
       n.nspname AS schema_name,
       CASE WHEN acl.grantee = 0 THEN 'PUBLIC' ELSE pg_get_userbyid(acl.grantee) END AS grantee,
       pg_get_userbyid(acl.grantor) AS grantor,
       acl.privilege_type, acl.is_grantable
FROM pg_namespace n
CROSS JOIN LATERAL aclexplode(COALESCE(n.nspacl, acldefault('n', n.nspowner))) acl
WHERE n.nspname = 'public' OR n.nspname LIKE 'catalog%' OR n.nspname LIKE 'measurement%'
ORDER BY n.nspname, grantee, acl.privilege_type;


SELECT 'column_acl_entries' AS section,
       n.nspname AS schema_name, c.relname AS relation_name, a.attname AS column_name,
       CASE WHEN acl.grantee = 0 THEN 'PUBLIC' ELSE pg_get_userbyid(acl.grantee) END AS grantee,
       pg_get_userbyid(acl.grantor) AS grantor,
       acl.privilege_type, acl.is_grantable
FROM pg_attribute a
JOIN pg_class c ON c.oid = a.attrelid
JOIN pg_namespace n ON n.oid = c.relnamespace
CROSS JOIN LATERAL aclexplode(a.attacl) acl
WHERE a.attnum > 0 AND NOT a.attisdropped AND a.attacl IS NOT NULL
  AND c.relkind IN ('r', 'p', 'v', 'm', 'f')
  AND (n.nspname = 'public' OR n.nspname LIKE 'catalog%' OR n.nspname LIKE 'measurement%')
ORDER BY n.nspname, c.relname, a.attname, grantee, acl.privilege_type;

SELECT 'function_acl_entries' AS section,
       n.nspname AS schema_name, p.proname,
       pg_get_function_identity_arguments(p.oid) AS arguments,
       CASE WHEN acl.grantee = 0 THEN 'PUBLIC' ELSE pg_get_userbyid(acl.grantee) END AS grantee,
       pg_get_userbyid(acl.grantor) AS grantor,
       acl.privilege_type, acl.is_grantable
FROM pg_proc p
JOIN pg_namespace n ON n.oid = p.pronamespace
CROSS JOIN LATERAL aclexplode(COALESCE(p.proacl, acldefault('f', p.proowner))) acl
WHERE n.nspname = 'public' OR n.nspname LIKE 'catalog%' OR n.nspname LIKE 'measurement%'
ORDER BY n.nspname, p.proname, arguments, grantee, acl.privilege_type;

SELECT 'default_privileges' AS section,
       pg_get_userbyid(d.defaclrole) AS grantor_role,
       COALESCE(n.nspname, '<all schemas>') AS schema_name,
       d.defaclobjtype,
       d.defaclacl
FROM pg_default_acl d
LEFT JOIN pg_namespace n ON n.oid = d.defaclnamespace
WHERE n.nspname IS NULL OR n.nspname = 'public'
   OR n.nspname LIKE 'catalog%' OR n.nspname LIKE 'measurement%'
ORDER BY grantor_role, schema_name, d.defaclobjtype;

COMMIT;
