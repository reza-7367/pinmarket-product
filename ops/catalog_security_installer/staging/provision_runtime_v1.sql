-- F1 Stage 6 / B4: Runtime provisioning for the signed Product-create adapter, version 1 (versioned, idempotent operations procedure).
-- Run as a superuser against a database where Installer v4 is installed and verified. NOT part of the Installer.
-- Adds only the adapter's required read access plus Django's DB-backed session and navigation reads:
--   * USAGE on schema public
--   * SELECT on seven Catalog/identity tables used for authority hints and Product lookup
--   * SELECT on stores_storemembership and stores_store, used by the shared navigation context processor
--   * SELECT/INSERT/UPDATE/DELETE on django_session, solely for Django session load/save/expiry
-- No domain-table DML, no sequence privilege, nothing on catalog_security or pgsodium. Removes nothing; D4 remains a separate gate.
-- Fails closed if any required table is missing or Installer v4 is not installed.
\set ON_ERROR_STOP on
BEGIN;
DO $pre$
DECLARE t text;
BEGIN
  IF NOT (SELECT rolsuper FROM pg_roles WHERE rolname = current_user) THEN RAISE EXCEPTION 'run as a superuser'; END IF;
  IF to_regclass('catalog_security.installer_state') IS NULL
     OR (SELECT max(installer_version) FROM catalog_security.installer_state) < 4 THEN
    RAISE EXCEPTION 'Installer v4 must be installed and verified first';
  END IF;
  IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'pinmarket_runtime' AND rolcanlogin) THEN RAISE EXCEPTION 'pinmarket_runtime (LOGIN) is missing'; END IF;
  FOREACH t IN ARRAY ARRAY['accounts_user','catalog_category','catalog_product','catalog_catalogpermission','catalog_catalogrolepermission',
                           'catalog_catalogroleassignment','catalog_catalogscope','stores_storemembership','stores_store','django_session'] LOOP
    IF to_regclass('public.'||t) IS NULL THEN RAISE EXCEPTION 'required table public.% is missing', t; END IF;
  END LOOP;
END
$pre$;
GRANT USAGE ON SCHEMA public TO pinmarket_runtime;
GRANT SELECT ON public.accounts_user, public.catalog_category, public.catalog_product, public.catalog_catalogpermission,
                public.catalog_catalogrolepermission, public.catalog_catalogroleassignment, public.catalog_catalogscope,
                public.stores_storemembership, public.stores_store
  TO pinmarket_runtime;
-- Django uses django.contrib.sessions.backends.db; keep this infrastructure exception isolated to the session table.
GRANT SELECT, INSERT, UPDATE, DELETE ON public.django_session TO pinmarket_runtime;
DO $post$
DECLARE t text;
BEGIN
  FOREACH t IN ARRAY ARRAY['accounts_user','catalog_category','catalog_product','catalog_catalogpermission','catalog_catalogrolepermission',
                           'catalog_catalogroleassignment','catalog_catalogscope'] LOOP
    IF NOT has_table_privilege('pinmarket_runtime', 'public.'||t, 'SELECT') THEN RAISE EXCEPTION 'Runtime lacks SELECT on %', t; END IF;
  END LOOP;
  FOREACH t IN ARRAY ARRAY['stores_storemembership','stores_store'] LOOP
    IF NOT has_table_privilege('pinmarket_runtime', 'public.'||t, 'SELECT') THEN RAISE EXCEPTION 'Runtime lacks SELECT on %', t; END IF;
  END LOOP;
  IF has_table_privilege('pinmarket_runtime', 'public.stores_storemembership', 'INSERT,UPDATE,DELETE,TRUNCATE')
     OR has_table_privilege('pinmarket_runtime', 'public.stores_store', 'INSERT,UPDATE,DELETE,TRUNCATE') THEN
    RAISE EXCEPTION 'Runtime must remain read-only on store navigation tables';
  END IF;
  IF NOT has_table_privilege('pinmarket_runtime', 'public.django_session', 'SELECT,INSERT,UPDATE,DELETE') THEN
    RAISE EXCEPTION 'Runtime lacks required Django DB-session privileges';
  END IF;
  IF has_schema_privilege('pinmarket_runtime', 'public', 'CREATE') THEN RAISE EXCEPTION 'Runtime must not have CREATE on public'; END IF;
END
$post$;
COMMIT;
