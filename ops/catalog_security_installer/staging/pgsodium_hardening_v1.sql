-- SUPERSEDED (Stage 7): the hardening is now part of the Installer v5 contract (sql/020_objects.sql apply_v5, manifest `extension_acl`).
-- Do NOT run this script against a database that the Installer manages: a v4 estate hardened by hand is reported as drift and the v5 upgrade fails closed.
-- Kept only as the Stage 6 rehearsal evidence.
-- F1 Stage 6 / B3: pgsodium hardening, version 1.  REHEARSAL ARTIFACT - NOT part of the Installer, NOT applied to any real database.
--
-- Problem: the pgsodium extension grants USAGE on schema pgsodium and EXECUTE on its functions to PUBLIC, so every role (incl. pinmarket_runtime)
-- can reach it. The signed-command path needs exactly one thing: pinmarket_verifier calling pgsodium.crypto_sign_verify_detached(bytea,bytea,bytea).
--
-- This script (run as a superuser, once per database, inside one transaction, idempotent):
--   1. removes PUBLIC USAGE on schema pgsodium and PUBLIC EXECUTE on every function in it;
--   2. grants USAGE on the schema and EXECUTE on that single function to pinmarket_verifier only.
-- It refuses to run if pgsodium or the verifier role is missing. It never touches roles or grants of the extension's own roles
-- (pgsodium_keyholder / pgsodium_keyiduser / pgsodium_keymaker keep what the extension gave them explicitly).
-- Consequence to accept: other pgsodium features become unavailable to non-superusers unless granted explicitly. This project uses none.
-- Re-run after any `ALTER EXTENSION pgsodium UPDATE` (the update may re-issue default grants); the census detects drift.
\set ON_ERROR_STOP on
BEGIN;
DO $pre$
BEGIN
  IF to_regnamespace('pgsodium') IS NULL THEN RAISE EXCEPTION 'pgsodium is not installed in this database'; END IF;
  IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'pinmarket_verifier') THEN RAISE EXCEPTION 'role pinmarket_verifier is missing'; END IF;
  IF to_regprocedure('pgsodium.crypto_sign_verify_detached(bytea,bytea,bytea)') IS NULL THEN RAISE EXCEPTION 'pgsodium.crypto_sign_verify_detached(bytea,bytea,bytea) is missing'; END IF;
  IF NOT (SELECT rolsuper FROM pg_roles WHERE rolname = current_user) THEN RAISE EXCEPTION 'run as a superuser'; END IF;
END
$pre$;
REVOKE ALL ON SCHEMA pgsodium FROM PUBLIC;
REVOKE ALL ON ALL FUNCTIONS IN SCHEMA pgsodium FROM PUBLIC;
GRANT USAGE ON SCHEMA pgsodium TO pinmarket_verifier;
GRANT EXECUTE ON FUNCTION pgsodium.crypto_sign_verify_detached(bytea, bytea, bytea) TO pinmarket_verifier;
DO $post$
DECLARE n int;
BEGIN
  IF has_schema_privilege('public', 'pgsodium', 'USAGE') THEN RAISE EXCEPTION 'PUBLIC still has USAGE on pgsodium'; END IF;
  SELECT count(*) INTO n FROM pg_proc p, aclexplode(coalesce(p.proacl, acldefault('f', p.proowner))) x
   WHERE p.pronamespace = 'pgsodium'::regnamespace AND x.grantee = 0 AND x.privilege_type = 'EXECUTE';
  IF n <> 0 THEN RAISE EXCEPTION 'PUBLIC still has EXECUTE on % pgsodium function(s)', n; END IF;
  IF NOT has_function_privilege('pinmarket_verifier', 'pgsodium.crypto_sign_verify_detached(bytea,bytea,bytea)', 'EXECUTE') THEN
    RAISE EXCEPTION 'verifier lost EXECUTE on the verification function';
  END IF;
END
$post$;
COMMIT;
