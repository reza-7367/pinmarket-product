# PinMarket — Geo integration notes v1

Branch: `integration/geo-postgis` (based on `PM/main` @ `5ea60c4`). Source: `reza-7367/pinmarket-geo` @ `825bf59f`.
Nothing here is merged into `main`. No product (catalog) file was taken from the Geo repository.

## What was integrated

| Area | Change |
|---|---|
| Settings | `django.contrib.gis` + `django.contrib.postgres` in `INSTALLED_APPS`; DB engine `django.contrib.gis.db.backends.postgis` (DM-080). The signed-write settings of PM are kept unchanged. |
| Models / migrations | `Store.location` (+ GiST index) → `stores.0015`; `UserAddress.location` → `accounts.0004`. Both depend only on their own app's previous migration; PM changed neither app, so there is no number collision. |
| Code | `common/spatial.py`, `stores/spatial.py`, `common/routing.py` (contract only), `common/geo.py` helpers, `stores/location.py`, `stores/location_views.py`, `stores/forms.py`, `stores/services.py`, `stores/review_services.py`, `common/context_processors.py`, two templates. |
| Tests | The 12 Geo test modules are copied unchanged (tag `geo`); one module was added (`stores/test_location_migration_ops.py`); 16 stale store tests were updated (see below). |
| Docs | `GEO_*` documents, `README_GEO.md`, decision log section A11, next free decision ID = DM-090. |
| CI | `catalog-postgres-tests.yml` and `postgres-privilege-proof.yml` run on PostGIS (image + GDAL/GEOS/PROJ); the privilege proof's `run.sh` enables PostGIS as the administrative principal (P1.5). New `geo-tests.yml` (geo job required; full suite informational). `pgsodium-ed25519-proof.yml` now also triggers on this branch and runs as a matrix: `postgis=false` (control) and `postgis=true` (PostGIS in the same cluster and database) plus a combined-use step. All proof workflows keep `workflow_dispatch`. |

## Not taken from Geo (on purpose)

All `catalog/*` files (Geo's copies are an older baseline: catalog migrations stop at 0034, tests create `Product` without a category), Geo's older copies of shared documents, and Geo's `tests.yml` as-is.

## CI evidence (GitHub Actions, exact commits)

Code under test is identical in `422de48` and `b9b0f27`; the commits after `422de48` only change the pgsodium workflow file.

| Check | Commit | Result |
|---|---|---|
| `geo-tests` — geo job (required), PostgreSQL 18 + PostGIS 3.6 | `422de48` | **64 tests OK** |
| `geo-tests` — full suite (informational) | `422de48` | **779 tests OK, 0 failures** (before the test fixes: 16 errors) |
| `Catalog and Measurement PostgreSQL Tests` (manual dispatch, scope `full`) | `422de48` | **367 tests OK** |
| `Disposable PostgreSQL Privilege Proof` (manual dispatch) | `422de48` | **passed** end to end on `postgis/postgis:18-3.6` (P0–P8) |
| `pgsodium Ed25519 Compatibility Proof`, control (`postgis=false`) | `b9b0f27` | **passed** (105 PASS lines) |
| `pgsodium Ed25519 Compatibility Proof`, `postgis=true`: pgsodium 3.1.11 + PostGIS **3.7.0** in the same PG18 cluster and the same database | `b9b0f27` | **passed** (107 PASS lines). The PASS set equals the control's plus the two combined-use lines; no assertion differs. |

### Final verification — commit `ae89e36` (all code, migrations, tests and workflows; the later commit only adds this table)

Includes `stores.0016` / `accounts.0005` (CHECK … NOT VALID, DM-092), the required full suite (DM-093) and the proof-SQL alias fix (DM-094, unchanged since `4af981e`). The first run on `36823a2` failed in `geo-tests` because four legacy Geo tests created one-sided coordinates that DM-092 now forbids; `ae89e36` adapts those tests without weakening their assertions (see that commit).

| Check | Result on `ae89e36` | Run |
|---|---|---|
| `geo-tests` — geo job (**required**) | **80 tests OK** (PostgreSQL 18.6 / PostGIS 3.6.4) | `45238184303` / `45238209064` |
| `geo-tests` — full suite (**required**, DM-093) | **798 tests OK**, 0 failures | same |
| `Catalog and Measurement PostgreSQL Tests` | **367 tests OK** | `45238184329` |
| `Disposable PostgreSQL Privilege Proof` (manual dispatch on this SHA) | **passed** P0–P8, PostgreSQL 18.6 / PostGIS 3.6.4 (first dispatch hung >9 min in the apt step and was cancelled; re-dispatch passed) | `45288313225` |
| `pgsodium Ed25519 Compatibility Proof` control and `postgis=true` (manual dispatch on this SHA) | **both passed**; combined step: pgsodium 3.1.11 + PostGIS 3.6.4, one cluster, one database | `45286926074` |

The privilege proof and pgsodium proof also passed on `36823a2`, which contains the same migrations and workflows (`45236141897`, `45236467661`); `ae89e36` changed tests only.

### Earlier verification — commit `25ecbcd` (code under test; this notes file was committed afterwards)

Pinned stack (printed and asserted by every job; any other PostGIS series fails the job — DM-091): **PostGIS 3.6.4** everywhere. Django jobs and the privilege proof: PostgreSQL **18.6** (Debian, `postgis/postgis:18-3.6`). pgsodium job: PostgreSQL **18.7** (Ubuntu PGDG), PostGIS **3.6.4** (PGDG package `3.6.4+dfsg-2.pgdg24.04+1`, installed by version because PGDG also offers 3.7.0), pgsodium **3.1.11** (commit `a8b8a27`), libsodium **1.0.22**.

| Check | Result on `25ecbcd` |
|---|---|
| `geo-tests` — geo job (required) | **74 tests OK** (64 before; +14 new, −1 replaced, 3 new validator tests are untagged) |
| `geo-tests` — full suite (informational, DM-085) | **792 tests OK**, 0 failures (779 + 13 net) |
| `Catalog and Measurement PostgreSQL Tests` (push run) | **367 tests OK** |
| `Disposable PostgreSQL Privilege Proof` | **passed** P0–P8 on PostgreSQL 18.6 + PostGIS 3.6.4 |
| `pgsodium Ed25519 Compatibility Proof`, control (`postgis=false`) | **passed** (105 PASS lines) |
| `pgsodium Ed25519 Compatibility Proof`, `postgis=true` (pgsodium 3.1.11 + PostGIS **3.6.4**, one cluster, one database) | **passed** (107 PASS lines), including the combined-use step |

Runs: geo `45145262237`, catalog `45145262322`, privilege `45145262294`, pgsodium `45145262349`. The combined test now passes on 3.6.4 as well as on 3.7.0 (earlier run `b9b0f27`), so the earlier "3.6 + pgsodium not shown" limitation is closed. Minor difference that remains: the Django jobs run PostgreSQL 18.6 (Debian) and the pgsodium job 18.7 (Ubuntu); the pgsodium job's PostGIS runs GEOS 3.15.0 at runtime but was compiled against 3.12.1 (PGDG packaging).

Earlier failing runs, kept for traceability: the privilege proof failed at P3 on `ce7b544` (proof SQL files missing; fixed by the owner in `8ce8add`); the pgsodium proof failed on `e88eaf2`/`cab4776` in **both** modes (ambiguous column in the proof SQL, below) and on `70f6b07`/`422de48`/`409b540` in the new combined-use step only (mistakes in my own new assertions: wrong expected row count, wrong function signature, unqualified type name under a fixed `search_path`).

### What the combined test shows, and what it does not

Shown: in one PostgreSQL 18 cluster and one database, pgsodium and PostGIS are installed together; the complete Ed25519 envelope proof (external-signature verification, tamper / unknown key / wrong key / malformed signature rejection, Runtime least privilege, signed role commands, replay and nonce reservation, concurrent replay races) passes unchanged; a generated `geography` column with a GiST index, `ST_DWithin` and KNN, and Ed25519 verification run in one transaction; both pgsodium and PostGIS objects resolve under a fixed `search_path` when schema-qualified.

Not shown: real production topology, managed-database availability of both extensions, and any workload behaviour. The privilege proof runs on the Django migrations and PostGIS but does not contain pgsodium; the two proofs are separate processes, each run against PostGIS.

### Changes to security-proof files (owner review requested)

One file under `devtools/` was changed since the owner's restore commit `8ce8add`: `postgres_product_create_proof.sql` (`git diff 8ce8add HEAD -- devtools/` lists only this file; +5/−3 lines):

```diff
-    SELECT assignment_id, authority_scope_id, authority_scope_type,
-           authority_target_type, authority_target_id
+    -- Qualified with the candidate alias: this function's own OUT columns are named
+    -- authority_scope_type / authority_scope_id, so the bare names are ambiguous in PL/pgSQL.
+    SELECT cand.assignment_id, cand.authority_scope_id, cand.authority_scope_type,
+           cand.authority_target_type, cand.authority_target_id
       INTO v_assignment_id, v_authority_scope_id, v_authority_scope_type,
            v_authority_target_type, v_authority_target_id
     FROM proof_envelope_v1.lock_product_create_assignment_candidates(
         p_actor_id, p_category_id
-    );
+    ) AS cand;
```

Audit (independent of CI colour): after removing `--` comments, the `cand.` qualifiers and `AS cand`, the old and new files are **textually identical** (whitespace-normalised). Counts of `GRANT`, `REVOKE`, `SECURITY DEFINER`, `search_path`, `RAISE EXCEPTION` and `SET ROLE` are equal in both (1/7/6/9/18/2). The `FROM … AS cand` form returns the same rows as before, `IF NOT FOUND` is unchanged. The other call site of the same candidates function (in `apply_signed_product_create_command`, OUT columns `result_*`) is not ambiguous and was not touched. Conclusion: only the ambiguous column references were qualified; no assertion, privilege, grant, security condition or proof logic changed. The file as restored in `8ce8add` failed identically without PostGIS, so it could not pass on PostgreSQL 18; the fixed file passes (pgsodium proof, both modes, `25ecbcd`). **Approved by the owner on 2026-11-23 as a pure alias/qualification fix (DM-094).** The version in `8ce8add` could not run to completion on PostgreSQL 18 (ambiguous column reference); the corrected version keeps the same assertions, grants and privilege semantics (verified at `25ecbcd`).

## The 16 full-suite failures (all resolved without removing or relaxing anything)

One root cause: DM-039 (and DM-023) replaced the single opening / closing / "24 hours" fields with seven mandatory weekly-hours rows, and `create_store` and `StoreRegisterForm` enforce them. Sixteen tests still used the legacy shape.

| Tests | Cause | Fix |
|---|---|---|
| `stores.test_admin_review` (14, all in `setUp`) | `create_store` raised because no `weekly_hours_data` was passed | `setUp` passes `closed_weekly_hours()`, the same helper `stores/tests.py` already uses |
| `orders.tests.FieldRuleTests.test_store_requires_hours_or_24h` | posted legacy `opening_time`/`closing_time`/`works_24h` fields; also no coordinates | now asserts the 7-day rule: missing status invalid; all `OPEN_24H` valid; all `REGULAR` with times valid; `REGULAR` without times invalid |
| `orders.tests.PageLayoutTests.test_store_register_has_cancel_and_hours_selects` | looked for the removed picker ids `open_h` / `close_m` | asserts the weekly-schedule markup for all 7 days |

Product code and form behaviour were not touched. The informational job's label no longer claims failures; it stays informational (DM-085) until you decide otherwise.

## Migrations: `stores.0015`, `accounts.0004`

| Aspect | Finding | Evidence |
|---|---|---|
| Order / graph | `stores.0015` depends only on `stores.0014`; `accounts.0004` only on `accounts.0003`; no cross-app dependency; no number collision with PM | static check; `makemigrations --check` passed in the catalog workflow on PostGIS |
| Existing rows | backfilled correctly: valid coordinates give the expected point, `NULL`/`NULL` gives `NULL`; row counts and latitude/longitude unchanged; reverse then forward preserves data | existing Geo tests (reverse to 0014 / forward to 0015 and 0004 with rows) |
| Table rewrite | **measured**: `relfilenode` changes, so the whole table is rewritten, in both apps | `stores/test_location_migration_ops.py` |
| Locking | **measured**: `AccessExclusiveLock` is held until the migration transaction ends, so reads and writes of the table wait. (The same test also reversed the migration inside its transaction, so it proves the lock is held after the forward step, not that only the forward step takes it.) | same file |
| Out-of-range / incomplete coordinates | **fixed (DM-090)**: the generated expression is `CASE WHEN lat ∈ [-90,90] AND lng ∈ [-180,180] THEN geography point ELSE NULL END`. Out-of-range, one-sided and NaN values give `location = NULL` (before: PostGIS wrapped 95/200 to 85/−160). The Decimal columns are never altered, no row is deleted. `0,0` is a valid WGS84 point, so the database stores it; user input of `0,0` is rejected by the write paths because it is outside Iran. | `stores/test_location_coordinate_guard.py` (matrix of 14 cases for stores and addresses, edges ±90/±180, just-over values, NaN, update-to-invalid, spatial query excludes invalid rows) |
| Migration on mixed data | reverse to `0014`/`0003` removes only the derived column (row counts and Decimals identical), forward gives point for valid and NULL for invalid / incomplete / NULL rows; Decimals identical afterwards | `CoordinateMigrationDataTests` (14 rows per app) |
| How the change was made | `stores.0015` and `accounts.0004` were **edited in place** (nothing is deployed; PR is draft; adding `0016`/`0005` would have created two columns' worth of rewrite and extra numbering risk). Consequence: a developer database that already applied the old `0015`/`0004` must run `migrate stores 0014 && migrate accounts 0003` and migrate forward again (reversible; data kept). `makemigrations --check` passes in CI. | geo job |
| Direct writes | the generated column cannot be written (`UPDATE ... SET location` fails) | same file |
| Database CHECK (DM-092) | `stores.0016` / `accounts.0005`: `ADD CONSTRAINT … CHECK … NOT VALID` — no scan or rewrite, short `ACCESS EXCLUSIVE`; enforced for new INSERT/UPDATE; legacy rows untouched; **not validated by decision**; reversible (DROP CONSTRAINT) | `CoordinateCheckConstraintTests`, `CoordinateMigrationDataTests` |
| Not tested | migration duration on a large table; running the migration against a copy of production data | — |

### Pre-flight report before migrating a populated database

Read-only, changes nothing, works before `0015`/`0004` are applied:

```
python manage.py report_invalid_coordinates --limit 20        # counts + samples per table and category
python manage.py report_invalid_coordinates --fail-on-invalid  # exit code 1 if any row is incomplete/out of range
```

It prints, for `stores_store` and `accounts_useraddress`: total rows, `incomplete` (only one of lat/lng set), `out_of_range` (outside −90..90 / −180..180, NaN included) and `zero_zero` (informational: valid point, but outside Iran), with sample `id / latitude / longitude`. Rows in the first two categories get `location = NULL` after the migration. Covered by `InvalidCoordinateReportCommandTests`. Not yet run against real data: the repository holds no production database.

### Write paths (no new invalid data)

Reviewed: store registration/edit form (`stores/forms.py`), `stores/services.py`, `stores/review_services.py`, `stores/location_views.py`, address form (`accounts/forms.py`), checkout form and view (`orders`). All require both coordinates (or none for addresses) and `in_iran`, which is stricter than WGS84 (so `0,0`, 95/200 and one-sided values are rejected; address form tested). **Gap found and closed:** the Django admin (`StoreAdminForm`, `fields = "__all__"`) and any `full_clean()` had no coordinate check; `Store.clean()` and `UserAddress.clean()` now call `validate_coordinate_pair` (pair completeness, finite, WGS84 range; non-field error so ModelForms without these fields cannot break). Raw SQL, `QuerySet.update()`, `bulk_create` and fixtures bypass `clean()`, but not the database CHECK; raw SQL can no longer write invalid coordinates because of the CHECK constraints of DM-092 (`NOT VALID`); `update()`/`bulk_create` hit the same constraint.

## Decisions

Approved by the owner on 2026-11-23: DM-090 (NULL generated column), DM-091 (PostGIS 3.6.4 target; the pgsodium + PostGIS part is closed), DM-092 (coordinate CHECK constraints, `NOT VALID`, **not validated**), DM-093 (full suite required), DM-094 (proof SQL alias fix).

Still open (not architecture, security or test defects):
1. **Operational:** rehearse `stores.0015/0016` and `accounts.0004/0005` on a copy of a large real database (duration of the table rewrite and of the `ACCESS EXCLUSIVE` lock are measured only on small tables); then audit and clean legacy coordinates with `report_invalid_coordinates`, and only then run `VALIDATE CONSTRAINT stores_store_lat_lng_wgs84_chk` / `accounts_useraddress_lat_lng_wgs84_chk`. **Not done and not claimed.**
2. **Infrastructure:** the Managed PostgreSQL decision (availability of PostGIS 3.6.x and pgsodium together, minor-version pin).
3. GitHub branch protection: marking `full suite (required, DM-093)` (and the other checks) as required status checks is a repository setting, not changed by this branch.

Note on the NOT VALID constraints: PostgreSQL applies a CHECK to the new version of every updated row, so until a legacy invalid row is fixed, *any* UPDATE of that row (even renaming a store) fails with an integrity error. This is intended (tested) and is why the report command must be run and the data fixed before or soon after deployment.

## Migration baseline and graph check (owner instruction, 2026-11-24)

**Rule from now on:** `stores.0015`, `stores.0016`, `accounts.0004` and `accounts.0005` are the fixed baseline for further development (including Product work). They are never rewritten, deleted or renumbered. Every new migration is created from the real latest number and real dependency of its app at that moment (`makemigrations`, then check that the app has exactly one leaf), never by copying a number from another branch. No new migration was created in this step.

Graph check on `ae89e36` (static analysis of all `*/migrations/0*.py`; the same `makemigrations --check` and full migrate run in CI on PostgreSQL 18 + PostGIS 3.6.4):

| Check | Result |
|---|---|
| Migration files changed relative to `main` (`5ea60c4`) | **only four added files**: `stores/0015`, `stores/0016`, `accounts/0004`, `accounts/0005`; no existing migration modified, deleted or renumbered |
| Dependencies | `stores.0015 → stores.0014`, `stores.0016 → stores.0015`, `accounts.0004 → accounts.0003`, `accounts.0005 → accounts.0004`; no cross-app dependency; no missing target |
| Duplicate numbers per app | none |
| Leaf nodes (one per app, so no merge migration needed) | accounts `0005`, cart `0001`, catalog `0044`, measurement `0003`, orders `0005`, stores `0016` |

Note: `0015` and `0004` were edited in place during this branch (DM-090) before anything was merged or deployed; they are not historical migrations of `main`. After this point that is no longer allowed. A developer database that applied an earlier draft of them must go back to `stores 0014` / `accounts 0003` and migrate forward again. If Product work on `main` adds `stores` or `accounts` migrations before this branch is merged, they will collide with `0015`/`0016` and `0004`/`0005`; the branch must then be rebased and renumbered **before** any deployment (GEO-RISK-02).

## Status of the open items (none of these is done)

| Item | Status |
|---|---|
| Migration rehearsal on a copy of a large real database (rewrite time, `ACCESS EXCLUSIVE` duration) | **NOT DONE** — measured only on small test tables |
| Audit of real coordinates (`report_invalid_coordinates`) and cleanup of legacy rows | **NOT DONE** — no production data was available |
| `VALIDATE CONSTRAINT` of `stores_store_lat_lng_wgs84_chk` and `accounts_useraddress_lat_lng_wgs84_chk` | **NOT DONE**, deliberately; only after audit and cleanup |
| Production infrastructure decision (Managed PostgreSQL, PostGIS 3.6.x + pgsodium together, minor-version pin) | **OPEN** — CI proves coexistence only on a self-managed PostgreSQL 18 |
| GitHub branch protection (required status checks, including `full suite (required, DM-093)`) | **NOT DONE** — repository setting outside this branch |
| Merge of PR #1 | **NOT DONE** — PR is a draft; `main` unchanged |

## Still open

- No deployment rehearsal, no migration on production-sized data (table rewrite and ACCESS EXCLUSIVE lock are measured only on small tables), no performance measurement beyond the existing Geo performance tests.
- PR #1 is a draft; nothing was merged and `main` is unchanged.
