# F1 Provisioning Runbook — Historical Installer v1 Notes

 > **HISTORICAL DOCUMENT — DO NOT USE AS THE CURRENT EXECUTION RUNBOOK.** This file describes Installer v1 and contains version-specific statements that predate Stage 7. The current package is Installer v5 and signed-command verification is functionally verified on PostgreSQL 18 / the real Django-migrated schema. For current architecture and preflight use `docs/design/F1_STAGE7_INSTALLER_V5_CONTRACT.md`, `docs/runbooks/F1_STAGE6_STAGING_READINESS_CHECKLIST.md`, and `docs/runbooks/F1_STAGE8_B2_B10_B11_PLATFORM_PREFLIGHT.md`. Real Staging/Production remains untouched; Feature Flag OFF; D4 not executed.

Package: `ops/catalog_security_installer/` (see its `README.md` for the contract). Design reference: frozen F1 design
v4.1 plus `F1_SIGNED_PRODUCT_CREATE_PRODUCTION_PATH_ERRATA_001.md`.

## 1. Who does what
| Responsibility | Who |
|---|---|
| Run `install` / `verify` | **Operator** with a **superuser** connection (the bootstrap admin). Not an application role; not a member of any `pinmarket_*` role. |
| Create the database, set its owner, install PostGIS | **Operator** (superuser). The Installer never creates databases or extensions. |
| Set passwords of the LOGIN roles (`pinmarket_migrator`, `pinmarket_runtime`, optional `pinmarket_key_operator`), pg_hba, `GRANT CONNECT` | **Operator**. The Installer never sets passwords. |
| Run Django migrations | The **migrator** login (`pinmarket_migrator`) with `SET ROLE pinmarket_owner`, so that every migrated object is owned by `pinmarket_owner`. |
| Approve any change to the manifest / SQL | A reviewer other than the author (the manifest checksum is recorded in `installer_state`). |

Connection identity assumptions: libpq variables (`PGHOST`, `PGPORT`, `PGUSER`, `PGPASSWORD`/`.pgpass`, `PGDATABASE`) or
`--dsn`. PostgreSQL **>= 16** (membership options), `psql` on `PATH`, Python 3 (standard library only). The target
database must be owned by `pinmarket_owner`, schema `public` must not grant `CREATE` to anyone except the database owner,
and the database must contain no unapproved event trigger.

## 2. Execution order (exact)
1. **Roles** — `python -m ops.catalog_security_installer install --phase roles`
   Creates missing roles, enforces the closed membership set and role-level configuration. Runs **before** any migration.
2. **Database creation** — as superuser: `CREATE DATABASE <name> OWNER pinmarket_owner;`, then set passwords and `GRANT CONNECT`.
3. **PostGIS** — as superuser in the new database: `CREATE EXTENSION postgis;`.
4. **Django migrations as migrator** — connect as `pinmarket_migrator` with `-c role=pinmarket_owner` and run `manage.py migrate`.
   (CI reference: `ops/catalog_security_installer/tests/ci_migrate.py`, which asserts the identity and fails closed.)
5. **Objects** — `python -m ops.catalog_security_installer install --phase objects` (one transaction: preflight, apply, record, verify).
6. **Verify** — `python -m ops.catalog_security_installer verify` (read-only). Exit code `0` is required before anything depends on the install.

Repeating a command is safe: same version + same manifest checksum is a verification-only no-op.

Never reorder: step 5 needs the migrated tables and the migration `catalog.0044`; step 1 must precede step 4 because the migrator
runs migrations and any unexpected membership of it must already have been rejected.

## 3. What the Installer changes in the legacy history trigger (behavioural effect)
`public.catalog_product_category_initial_assignment_fn()` (created by migration 0038) is changed — attributes only, body untouched — to
`SECURITY DEFINER`, `SET search_path = pg_catalog, public, pg_temp`, owner `pinmarket_initial_history_writer`, `PUBLIC` revoked.

* **Why legacy ORM Product creation starts to work.** Before installation the AFTER INSERT trigger runs as the *invoker*, i.e. as
  `pinmarket_runtime`, which has no write access to the history table (`catalog_productcategoryassignment`), so the trigger's INSERT fails
  with `permission denied` and the whole Product-create transaction rolls back. After installation the trigger body runs with the
  authority of `pinmarket_initial_history_writer`, whose only rights are `SELECT` on `catalog_product` and `INSERT` on the history table (plus
  `USAGE` on `public` and the history id sequence). Runtime itself needs no history privilege. This was demonstrated against the real
  Django-migrated schema in CI (`RealSchemaLegacyProductTests`).
* **Why direct Runtime INSERT into the history table stays denied.** Runtime is granted nothing on that table by the Installer. The privilege
  is held only by the writer role, which is reachable solely through the trigger function. Runtime also has no `EXECUTE` on the function
  (`PUBLIC` revoked), so it cannot call it directly. Both are asserted in tests; PostgreSQL does not check `EXECUTE` when a trigger fires.
* This is a **database behaviour change** of the legacy path in every database the Installer is run on, even though the application and the
  feature flag are untouched. Run it on staging first and keep the legacy path under observation.
* Runtime's existing `INSERT` on `catalog_product` is **not** removed (decision D4 is a later stage).

## 4. Why there is no automatic rollback or repair command
* `verify` is read-only (`SET TRANSACTION READ ONLY`) and its SQL contains no DML/DDL; there is no `--fix`.
* `install` never alters pre-existing objects that differ from the manifest (roles, memberships, functions, ACLs, triggers): it fails closed.
  A silent repair would hide the very drift (tampering, a manual `GRANT`, a replaced function) that the Installer exists to expose, could
  re-open a privilege boundary during an incident, and could destroy evidence.
* The objects phase is atomic: on any failure PostgreSQL rolls the whole transaction back, so a failed install leaves no half-applied state.
  The roles phase is also one transaction.
* Reverting a *successful* install is a deliberate, reviewed operator action (see section 5), not a command.

## 5. Failure handling and escalation
| Exit code / message | Meaning | Action |
|---|---|---|
| `2` `PRECONDITION FAILED …` | An assumption is false (wrong owner, missing migration, unexpected membership/role setting/event trigger, tampered package, version problem). Nothing was changed. | Read the message, find who/what introduced the deviation, correct the **environment** (not the manifest), re-run. If the cause is unclear, escalate to the security owner before re-running. |
| `1` `VERIFY FAILED (n violations)` | Drift. After a failed `install` nothing was applied; after a standalone `verify` the database is as found. | Treat as a security event: capture the full output, `pg_roles`/`pg_auth_members`/`pg_proc`/ACL state and PostgreSQL logs **before** touching anything. Identify the change and its author. Escalate to the security owner and the architect. Fix only through a reviewed change followed by a clean `verify`. |
| `3` psql / connection error | Infrastructure problem, not a verdict. | Fix connectivity/credentials and retry once; never treat as success. |
| Checksum mismatch of the package | The files differ from the manifest. | Re-obtain the package from the reviewed commit; never edit `sql/` or `manifest.json` by hand. |

Recovery guidance:
* Do not "make verify green" by editing the manifest to match the database. The database must be brought to the manifest, by a reviewed action.
* If installation fails in the objects phase, the database is unchanged; fix the precondition and re-run.
* If a **successful** install has to be undone (incident, rollback of the release): stop the application's Product-create traffic, take a
  backup, and have two engineers review a manual reversal (restore `SECURITY INVOKER`/owner of the one function, drop `catalog_security`);
  there is intentionally no script. Record the action; the next `verify` will fail until the state is reinstalled, which is the correct signal.
* Escalation order: operator on duty → F1 architect → security owner (any `VERIFY FAILED` that is not explained by a change you made).

## 6. Known limitations (do not rely on this Installer for more than it claims)
`verify` needs a superuser; ops tasks (database creation, passwords, `pg_hba`, `GRANT CONNECT`, optional operator account) are outside it;
direct `UPDATE` of system catalogs by a superuser can defeat any in-database check; pgsodium, signed commands, ledgers and the D4 revocation are
not part of version 1; it has only been exercised on disposable CI/local clusters.

## Upgrade to Installer v2 (key registry)
1. Run `verify` with the currently installed package; it must be clean (exit 0).
2. Run `install`; it upgrades only from exactly pinned v1. Exit 1 = drift (nothing changed; investigate, do not repair silently), exit 2 = precondition/package failure.
3. Run `verify` again. Key operators are granted `pinmarket_key_admin` membership (ADMIN FALSE, INHERIT FALSE, SET TRUE) by the DBA, outside the Installer.
\n\n## Current-version pointer (2026-11-30)\n\nThis historical v1 document is retained for provenance only. Do not follow its old version-specific claims (including statements that pgsodium/signed commands are not implemented) as current status. The active installer contract is v5: `docs/design/F1_STAGE7_INSTALLER_V5_CONTRACT.md`. Current Staging preflight and sequencing must follow `docs/runbooks/F1_STAGE6_STAGING_READINESS_CHECKLIST.md` and `docs/runbooks/F1_STAGE8_B2_B10_B11_PLATFORM_PREFLIGHT.md`. The approved B5 signing boundary is a dedicated non-human signer process; no Django Web Worker may read or hold the seed. No Staging provisioning is authorized by this notice.\n