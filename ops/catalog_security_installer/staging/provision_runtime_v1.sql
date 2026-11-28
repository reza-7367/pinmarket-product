-- F1 Stage 6 / B4: Runtime provisioning for the signed Product-create adapter, version 1 (versioned, idempotent operations procedure).
-- Run as a superuser against a database where Installer v4 is installed and verified.  NOT part of the Installer (the Installer never
-- grants Runtime anything on domain tables).  It ADDS the minimum READ access the Django adapter needs and NOTHING else:
--   * USAGE on schema public (the Runtime login needs it for any ORM access; it already holds it in every environment that runs the legacy path)
--   * SELECT on exactly the tables the adapter's read-only authority hint and the final Product lookup read
-- It grants no INSERT/UPDATE/DELETE/TRUNCATE/REFERENCES/TRIGGER, no sequence privilege, nothing on catalog_security or pgsodium, and it
-- removes nothing (D4 / Runtime INSERT revocation is a separate gate and is NOT done here).  Privileges Runtime already holds for the
-- legacy ORM path are neither granted nor revoked here.  It fails closed if a listed table is missing or Installer v4 is not installed.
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
                           'catalog_catalogroleassignment','catalog_catalogscope'] LOOP
    IF to_regclass('public.'||t) IS NULL THEN RAISE EXCEPTION 'required table public.% is missing', t; END IF;
  END LOOP;
END
$pre$;
GRANT USAGE ON SCHEMA public TO pinmarket_runtime;
GRANT SELECT ON public.accounts_user, public.catalog_category, public.catalog_product, public.catalog_catalogpermission,
                public.catalog_catalogrolepermission, public.catalog_catalogroleassignment, public.catalog_catalogscope
  TO pinmarket_runtime;
DO $post$
DECLARE t text;
BEGIN
  FOREACH t IN ARRAY ARRAY['accounts_user','catalog_category','catalog_product','catalog_catalogpermission','catalog_catalogrolepermission',
                           'catalog_catalogroleassignment','catalog_catalogscope'] LOOP
    IF NOT has_table_privilege('pinmarket_runtime', 'public.'||t, 'SELECT') THEN RAISE EXCEPTION 'Runtime lacks SELECT on %', t; END IF;
  END LOOP;
  IF has_schema_privilege('pinmarket_runtime', 'public', 'CREATE') THEN RAISE EXCEPTION 'Runtime must not have CREATE on public'; END IF;
END
$post$;
COMMIT;
