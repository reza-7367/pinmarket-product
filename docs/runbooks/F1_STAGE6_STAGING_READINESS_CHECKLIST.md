# F1 Stage 6 — Staging Readiness Checklist (signed Product Create)

> **Status: READINESS ONLY. Nothing here has been executed against Staging.** Feature Flag
> `CATALOG_SIGNED_PRODUCT_CREATE_ENABLED` stays **OFF** throughout this document. **D4 (Runtime INSERT revocation) is out of scope**
> and is a separate, later gate. No production deployment is covered. Every step marked **[APPROVAL]** needs explicit owner approval.
> Source of truth: Frozen Design v4.1, Amendment 001, Stage 5 signed-command contract, and the current Stage 7 Installer v5 contract. The legacy `F1_PROVISIONING_RUNBOOK.md` is historical v1 material; do not use its old version-specific instructions as the current execution guide. See `F1_STAGE8_B2_B10_B11_PLATFORM_PREFLIGHT.md` and the current Installer v5 contract.
> Reference revision: **no final Staging candidate selected**. At approval time record the exact candidate commit SHA and manifest SHA-256. The historical 32f2508 reference is not deployment evidence.

## 0. Hard preconditions (all must be true, or Staging does not start)

**Current package is Installer v5, not v4.** Before any approved provisioning step, complete the read-only B2/B10/B11 protocol in `F1_STAGE8_B2_B10_B11_PLATFORM_PREFLIGHT.md`. The preflight script mechanism passing in CI is not evidence that the real provider/hosts pass.

| # | Precondition | How to check | Owner |
|---|---|---|---|
| P0.1 | PostgreSQL >= 16 (current CI baseline: PG18); exact server/extension tuple recorded; `pgsodium` available and loadable through `shared_preload_libraries` | `SELECT * FROM pg_available_extensions WHERE name='pgsodium'`; `SHOW shared_preload_libraries` | Platform/DBA |
| P0.2 | `pgsodium.enable_event_trigger = off` can be set at server level (the Installer refuses otherwise) | `SHOW pgsodium.enable_event_trigger` | DBA |
| P0.3 | PostGIS present (the application schema needs it) | `SELECT postgis_version()` | DBA |
| P0.4 | Staging is a **copy-shaped** environment: separate cluster/database, separate credentials, no production data, no production keys | Written confirmation | Owner |
| P0.5 | A restorable backup / PITR point exists; pre-install and installed-state restore expectations are distinguished; B9 restore/revocation rehearsal is complete on a disposable target, including post-marker key-revocation reconciliation | Backup ID recorded in the change record | DBA |
| P0.6 | Every application host and dedicated signing-component host is NTP-synchronised and has median skew < 1 s against the Staging DB | `staging/clock_check.py --samples 7 --max-skew 1.0` on every host plus `chronyc tracking` / provider evidence | Platform |
| P0.7 | Full project Django suite is green on the exact commit to be deployed (see Blocker B1) | CI run id | Dev |
| P0.8 | The Installer package on the Staging host equals the reviewed commit (`manifest.json` SHA-256 recorded) | `sha256sum ops/catalog_security_installer/manifest.json` and `git rev-parse HEAD` | Dev |
| P0.9 | Roles' passwords and connection settings are in the Staging secret store (see `F1_STAGE6_SECRETS_AND_CONFIGURATION.md`) | Review | Security |

## 1. Execution order (exact; stop on the first failure)
All commands run from the repository root at the reviewed commit. "SU" = bootstrap superuser connection (never an application role).

| Step | Action | Who | Acceptance (must be observed and recorded) |
|---|---|---|---|
| 1 | Record state: `git rev-parse HEAD`, manifest SHA, `SELECT version()`, `SHOW shared_preload_libraries`, `SHOW pgsodium.enable_event_trigger`, `SELECT * FROM pg_extension` | Operator | Values match P0 |
| 2 | **[APPROVAL]** Take the backup/PITR marker (P0.5). Record its id | DBA | Marker id in the change record |
| 3 | Run `python -m ops.catalog_security_installer verify` on the **current** Staging DB (if previously installed) | SU | Exit 0 for the installed version, or "not installed" |
| 4 | **[APPROVAL]** `python -m ops.catalog_security_installer install --phase roles` (first install) — creates roles incl. `pinmarket_key_registry`, `pinmarket_command_ledger` (NOLOGIN) | SU | Exit 0; roles census (section 3) matches |
| 5 | Set passwords of LOGIN roles from the secret store; `GRANT CONNECT`; create DB `OWNER pinmarket_owner`; `CREATE EXTENSION postgis;` then `CREATE EXTENSION pgsodium;` | SU | `\du`, `\dx` as expected |
| 6 | Run Django migrations as `pinmarket_migrator` with `role=pinmarket_owner` (`ops/catalog_security_installer/tests/ci_migrate.py` is the reference) | Operator | Migration list identical to the reviewed commit; no migration is edited |
| 7 | **[APPROVAL]** `python -m ops.catalog_security_installer install --phase objects` (installs/upgrades to v5 in one transaction) | SU | Exit 0; `installer_state` has a new row with version 5 and the recorded manifest SHA |
| 8 | `python -m ops.catalog_security_installer verify` | SU | Exit 0 |
| 9 | `psql -X -v ON_ERROR_STOP=1 -f ops/catalog_security_installer/staging/privilege_census.sql` | SU | Prints `PRIVILEGE CENSUS PASSED`; save the full output |
| 10 | Run the reviewed, versioned `ops/catalog_security_installer/staging/provision_runtime_v1.sql` as specified by its runbook. It grants only the approved legacy ORM access; **no new privilege is invented in Staging** | DBA | Census item 8 still shows Runtime's pre-existing INSERT (D4 not done) |
| 11 | After separate approval, rehearse the Staging-only key ceremony from `F1_STAGE6_SECRETS_AND_CONFIGURATION.md` §3 using two operators plus an observer. Store the private seed only in the Secret Manager for the dedicated signer identity; register only the public key as `pinmarket_key_admin`; transition PENDING -> ACTIVE | Key operator | `public_keys` row ACTIVE; `key_audit_log` rows present |
| 12 | Deploy the application with `CATALOG_SIGNED_PRODUCT_CREATE_ENABLED=0`; deploy the separately isolated signing component only under its own non-human identity. Private seed and signing secret are not available to Django Web Workers or Runtime DB identity | Operator | App boots; legacy Product create still works (proof S-1) |
| 13 | Run the Staging proof plan (`F1_STAGE6_STAGING_PROOF_PLAN.md`) **with the flag OFF** and the adapter exercised only through the test harness/management command, not through user traffic | QA | All proofs pass; stop criteria not triggered |
| 14 | **[APPROVAL]** Only after step 13 passes and the owner explicitly says so: a separate decision on turning the flag ON in Staging. **Not part of this checklist.** | Owner | — |

## 2. Acceptance criteria for "Staging Ready"
1. `installer verify` exit 0 and census passed, outputs archived.
2. All proofs S-1..S-12 of the proof plan pass on the Staging database, outputs archived.
3. Legacy ORM Product creation works before and after the Installer (history trigger path unchanged in effect).
4. Rollback drill R-1..R-3 and the complete B9 protocol `F1_STAGE8_B9_RESTORE_REVOCATION_REHEARSAL.md` pass on a **disposable restored copy**, not on Staging itself; post-marker key revocation remains effective.
5. Secret inventory complete; no secret in git, logs, CI output or shell history.
6. Flag OFF and Runtime INSERT intact, both re-verified at the end.

## 3. What the census must show (summary of the invariants asserted by `privilege_census.sql`)
* Managed roles: no SUPERUSER/CREATEDB/CREATEROLE/REPLICATION/BYPASSRLS; LOGIN only for `pinmarket_migrator`, `pinmarket_runtime` (and the optional `pinmarket_key_operator`); `pinmarket_key_registry`, `pinmarket_command_ledger`, `pinmarket_verifier`, `pinmarket_initial_history_writer`, `pinmarket_key_admin` are NOLOGIN.
* Key tables owned by `pinmarket_key_registry`; ledger tables by `pinmarket_command_ledger`; nobody else, never Runtime/Migrator/Verifier.
* Runtime: USAGE on `catalog_security` and EXECUTE on `consume_signed_command` only; no privilege on any `catalog_security` table or sequence; no CREATE on `catalog_security` or `public`; no USAGE on `pgsodium`.
* No `PUBLIC` EXECUTE on any `catalog_security` function.
* Every SECURITY DEFINER function has a pinned `search_path` starting with `pg_catalog` and a NOLOGIN non-superuser owner.
* Verifier has no INSERT/UPDATE/DELETE/TRUNCATE on key or ledger tables.

## 4. Known blockers and open items
See `F1_STAGE6_STAGING_READINESS_REPORT.md` section "Staging blockers" (single maintained list).


## Stage 8 B9 — additional recovery gate (proposal only)

Before signed-command traffic can be enabled after any database restore, the approved recovery process must reconcile the restored key registry against the latest independent revocation authority and prove post-marker revoked keys remain rejected. The readiness authorization must be external to the restored database and bound to the exact target, restore marker, release and authority head.

DM-108 Option A (independent append-only journal + signed snapshot + external restore gate) is currently a proposal only, not owner-approved or implemented. Do not create provider resources, keys or credentials from it. See `docs/design/F1_STAGE8_B9_INDEPENDENT_REVOCATION_AUTHORITY_PROPOSAL.md` and B9 proof cases S-14..S-17.
