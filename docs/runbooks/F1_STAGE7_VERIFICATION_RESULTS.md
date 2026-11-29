# F1 Stage 7 — verification results

Baseline: HEAD `b689c78f444b9b2507ad81d626110be0720a4532` (local = origin at the start). All Stage 7 work is **uncommitted** in the working tree (owner: no commit/push yet).

## Executed (PostgreSQL 16.x, local disposable cluster, synthetic schema, pgsodium 3.1.11, no PostGIS/Django) — after O-7.1 / O-7.2
Command per batch (as the cluster superuser, `PINMARKET_INSTALLER_TEST_DESTRUCTIVE=1`): `python -m unittest <modules>` via `/tmp/s5run/runtests.sh` (local helper, not in the repo).
| Batch | Modules | Result |
|---|---|---|
| 1 | `test_installer`, `test_installer_v5` | Ran 134 — OK (skipped=1: real-schema-only test) |
| 2 | `test_key_registry`, `test_command_ledgers` | Ran 133 — OK |
| 3 | `test_signed_command` | Ran 61 — OK (skipped=1: needs Django, CI-only) |
| 4 | `test_stage6_census`, `_hardening`, `_drills`, `_preflight` | Ran 21 — OK |
| Total | | **349 tests run: 347 passed, 2 skipped, 0 failures, 0 errors** |
`test_installer_v5` has 47 tests: 36 from the first pass + 9 `PgsodiumFunctionIdentityTests` (O-7.2) + the O-7.1 least-privilege test + `test_v3_estate_cannot_jump_to_v5`.
Server stability: the local PG16 server was found stopped at the start of this follow-up (it dies periodically in this sandbox) and was restarted; the four final batches ran without interruption (a guard restarts it between batches if needed). All tests used the **synthetic schema**; none used the real Django-migrated schema.

## NOT executed (explicitly open)
* **PostgreSQL 18** (the CI baseline, pgsodium 3.1.11): not available locally; CI cannot run without a push.
* **Real Django-migrated schema** (`real-migrated-database`, `django-tests` jobs, Django adapter e2e with PostGIS/GDAL): not runnable locally.
* **CI run ids / SHAs for this work: none** — nothing was pushed. The CI workflow module lists were updated in the working tree (`test_installer_v5` added to the synthetic and real jobs) so the next push exercises them.
* Full Suite (`catalog-postgres-tests.yml`) for this work: not run.
* Real Staging/Production: never touched.

## Open blockers (status after Stage 7)
| ID | Status |
|---|---|
| B3 / F-A | Contract implemented + PG16-proven; **PG18/real-schema/CI proof pending**; O-7.1 (extension roles impaired) and O-7.2 (pgsodium parameter names) need owner acknowledgement |
| F-B | Implemented + PG16-proven; PG18 must confirm restored texts |
| B2, B11 | Real Staging PostgreSQL/pgsodium settings still unknown (preflight script exists) |
| B5 | Key custody review needs owner sign-off (O-1..O-5) |
| B8 | stable `command_id`: caller inventory only; flag OFF |
| B9 | real-Staging restore/revocation drills not performed |
| B10 | clock sync on real hosts unproven |
| B6, B7, B12, B13 | unchanged, open |
Stage 7 must not be declared closed until the PG18 + real-schema CI and Full Suite pass on the committed SHA.
