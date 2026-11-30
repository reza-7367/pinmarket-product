# catalog_security Installer (F1 provisioning — version history)

**Current contract: Installer v5** (Stage 7). The v1 sections below are historical version documentation, not the current package status. The active v5 contract is `docs/design/F1_STAGE7_INSTALLER_V5_CONTRACT.md`.\n\nVersioned, idempotent, fail-closed SQL Installer that lives **outside Django migrations**
(F1 design §5, decision D-F1-5). Standard library + `psql` only.

**Installer installation does NOT itself enable Product Create.** The current v5 package includes the signed-command verification path, while the Feature Flag remains OFF and D4 remains unexecuted. Historical v1 behavior is described below only for version provenance.

## What version 1 installs
| Area | Result |
|---|---|
| Roles | `pinmarket_owner`, `_migrator`, `_runtime`, `_verifier`, `_initial_history_writer`, `_key_admin` with exact attributes (NOSUPERUSER, NOCREATEDB, NOCREATEROLE, NOREPLICATION, NOBYPASSRLS; LOGIN only migrator/runtime). `pinmarket_key_operator` is optional and created by ops only. Passwords are never set here. |
| Memberships | Closed set: M1 `pinmarket_owner <- pinmarket_migrator (ADMIN FALSE, INHERIT FALSE, SET TRUE)`; M2 (operator) optional. Anything else involving a `pinmarket_*` role is drift. |
| Schema `catalog_security` | owner `pinmarket_verifier`; ACL exactly `{verifier=U/verifier}` (no CREATE for anyone, no USAGE for anyone else yet); contains only `installer_state` (+ identity sequence, pkey) and `installer_state_guard_fn()`. |
| `installer_state` | append-only (UPDATE/DELETE/TRUNCATE rejected by triggers) ledger of `(version, manifest sha256, installed_at, installed_by)`. |
| History trigger function | `public.catalog_product_category_initial_assignment_fn()` becomes `SECURITY DEFINER`, `SET search_path = pg_catalog, public, pg_temp`, owner `pinmarket_initial_history_writer`, `REVOKE ALL ... FROM PUBLIC`. **Body is never rewritten** (hash must equal the migration's). |
| Writer privileges (exact) | `USAGE` on `public`; `SELECT` on `catalog_product`; `INSERT` on `catalog_productcategoryassignment`; `USAGE` on its id sequence. Nothing else. |
| Runtime | receives **no** privilege from the Installer; verify asserts it has no access to `catalog_security`, no EXECUTE on the managed function, no CREATE on `public`, owns nothing, has no memberships. |

Not in v1 (later Installer versions): pgsodium, signed-command functions, ledgers, key tables,
`USAGE` on `catalog_security` for Runtime, verifier/key-admin function grants, the D4 revoke of Runtime INSERT.

## Closure checks added in remediation
* **Roles phase** (`010_roles.sql`) inspects *every* membership involving any `pinmarket_*` role (either direction, including predefined
  roles such as `pg_read_all_data`) and rejects anything outside the manifest closed set, with exact options, before it returns success.
  It never revokes or repairs; the transaction rolls back.
* **Role configuration**: `pg_db_role_setting` (the `pg_roles.rolconfig` source, global and per-database) of every managed role must equal the
  manifest `config` (empty in v1). Checked in roles phase, objects preflight and verify.
* **Event triggers**: any `pg_event_trigger` not in the manifest `event_triggers` allowlist (empty in v1; disabled ones too) fails the
  objects preflight and verify.
* Operational procedure: `docs/runbooks/F1_PROVISIONING_RUNBOOK.md` (not a production-readiness claim).

## Commands
Run from the repository root as a **superuser** (the bootstrap admin), with libpq variables
(`PGHOST`, `PGPORT`, `PGUSER`, `PGPASSWORD`, `PGDATABASE`) or `--dsn "dbname=... host=..."`:

```bash
# order from design 5.2: roles -> Django migrate (migrator -> owner) -> objects
python -m ops.catalog_security_installer install --phase roles
#   ... create the database OWNER pinmarket_owner, CREATE EXTENSION postgis, run `manage.py migrate` as migrator ...
python -m ops.catalog_security_installer install --phase objects     # (or --phase all when migrations are already applied)
python -m ops.catalog_security_installer verify                      # read-only, never repairs
```

Exit codes: `0` ok · `1` VERIFY FAILED (drift; every violation listed) · `2` precondition/package error
(including checksum or version problems) · `3` psql/other failure.

## Contract
* `install` objects phase = ONE transaction: preflight -> apply (create-if-absent + exact grants + trigger-function
  attributes) -> record `installer_state` -> full verification. Any failure rolls everything back.
* Same version + same manifest checksum => no change, verification only. Same version + different checksum, or an older
  package than installed => refused. Newer version => forward apply + one new state row.
* Pre-existing drifted objects are **never repaired**: they make verification fail (and the install roll back).
* `verify` runs `SET TRANSACTION READ ONLY`; its SQL contains no DML/DDL (asserted by a test). There is no repair command.
* Package integrity: `manifest.json` holds the SHA-256 of every file in `sql/`; a mismatch or an extra/missing file
  refuses to run. The manifest checksum (canonical JSON) is what `installer_state` records.
* The manifest is the single source of truth: installer version, file hashes, role attributes, memberships, expected owner,
  `SECURITY DEFINER/INVOKER`, `proconfig`/`search_path`, ACL, body SHA-256 and exact trigger set (name, function, `tgtype`,
  enabled state, columns) for the managed tables, plus the exact privilege census for writer/verifier/key_admin and
  ownership/denied-privilege rules for runtime/migrator.
* Regenerate after changing `sql/` or the migrations' function bodies: `python -m ops.catalog_security_installer.build_manifest`
  (a test fails if `manifest.json` is stale; body hashes are cross-checked against the migration source text).

## Tests
`python -m unittest ops.catalog_security_installer.tests.test_installer -v` (static tests only without a database).
DB tests are **destructive** (drop `pinmarket_*` roles and `pm_f1_*` databases) and need a disposable cluster:
`PINMARKET_INSTALLER_TEST_DESTRUCTIVE=1`, a superuser via libpq variables, and either
`PINMARKET_INSTALLER_FIXTURE=synthetic` (default: minimal tables + the real migration function bodies) or
`real` with `PINMARKET_INSTALLER_TEMPLATE_DB=<Django-migrated database>`.
CI: `.github/workflows/f1-provisioning-installer.yml` (PostgreSQL 18 + PostGIS 3.6 service container, same image as the
other project workflows).

## Requirements / limits
PostgreSQL >= 16 (membership options); superuser to run; `public.django_migrations` must contain
`catalog.0044_legacy_attribute_value_trigger_table_safe_guards`; domain tables in `public` owned by `pinmarket_owner`; no role other than
the database owner (and superusers) may have CREATE on `public`.

## Installer v2 (Stage 3): signing-key registry
v2 adds `catalog_security.public_keys`, `key_audit_log`, `register_public_key`, `transition_key_status` (EXECUTE only for `pinmarket_key_admin`). Contract: `docs/design/F1_STAGE3_KEY_REGISTRY_CONTRACT.md`.
Upgrade v1→v2 is automatic on `install`: the installed state must equal the pinned `manifest_v1.json` and is verified first; any drift aborts before DDL. `manifest_v1.json` must never be edited.

## Installer v3 (Stage 4): command / nonce / outcome ledgers
v3 adds `catalog_security.command_ledger`, `nonce_ledger`, `command_outcomes` and their API (`compute_request_digest`, `lock_command_and_nonce`, `record_command_attempt`, `record_command_outcome`, `find_command`, `find_nonce`), all owned by the new NOLOGIN role `pinmarket_command_ledger`; no role is granted EXECUTE yet. Contract: `docs/design/F1_STAGE4_COMMAND_LEDGER_CONTRACT.md`.
Upgrade v2→v3 is automatic on `install --phase all`: the installed state must equal the pinned `manifest_v2.json` and is verified first; any drift aborts before DDL. `manifest_v1.json` and `manifest_v2.json` must never be edited. Ledger tables are never dropped, recreated or cleaned up by the installer.

## Installer v4 (Stage 5): signed command execution
v4 adds `find_verification_key` (key registry owner), `parse_envelope`, `ed25519_verify`, `key_is_eligible`, `verify_and_parse`, `lock_and_select_authority` and the single Runtime entry point `consume_signed_command` (all verifier-owned, the last SECURITY DEFINER). Runtime receives `USAGE` on `catalog_security` and `EXECUTE` on `consume_signed_command` only. Requires pgsodium (preloaded, `pgsodium.enable_event_trigger = off`); the Installer checks this and an RFC 8032 known-answer test and fails closed. Contract: `docs/design/F1_STAGE5_SIGNED_COMMAND_EXECUTION_CONTRACT.md`.
Upgrade v3->v4 is automatic on `install`: the installed state must equal the pinned `manifest_v3.json` and is verified first. `manifest_v1.json`, `manifest_v2.json` and `manifest_v3.json` must never be edited.
Stage 6 readiness: `docs/runbooks/F1_STAGE6_*.md` and the read-only `staging/privilege_census.sql`.

## Installer v5 (Stage 7): pgsodium hardening in the contract + restore-aware CHECK verification
Contract: `docs/design/F1_STAGE7_INSTALLER_V5_CONTRACT.md`. Upgrade v4 -> v5 is explicit (pinned `manifest_v4.json`, pre-upgrade verification, single transaction, no repair, idempotent re-run). `apply_v5` removes PUBLIC's USAGE/EXECUTE on `pgsodium` and grants the verifier exactly `USAGE` on the schema and `EXECUTE` on `crypto_sign_verify_detached(bytea,bytea,bytea)`; `verify` checks the whole extension ACL dynamically (so a change after `ALTER EXTENSION pgsodium UPDATE` is drift) and accepts exactly five approved `pg_restore` CHECK deparsings. Manifests v1-v4 and the frozen packages under `tests/fixtures/installer_v{2,3,4}` are immutable. `staging/pgsodium_hardening_v1.sql` is superseded.
Tests: `tests/test_installer_v5.py` (upgrade, idempotency, drift, rollback, F-A/F-B positive and negative, real pg_dump/pg_restore).
