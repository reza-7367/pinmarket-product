# Catalog Implementation Status

**Project:** PinMarket  
**Scope:** Product Catalog, Catalog Governance, and directly required measurement/taxonomy infrastructure.  
**Active audit branch:** `feature/f1-provisioning-installer`  
**Last updated:** 2026-12-05  
**Purpose:** Durable handoff record. This file distinguishes implemented work, locally verified results, and pending work. Git commits and migrations remain the source of truth for code changes.

**Current C8.1 execution checkpoint — 2026-12-05 (baseline before direct-DML trigger reconciliation: 6829ad73bfc3c9400e5f3c23b5ac348b09d7fc96)**

C8.1 remains **OPEN / BLOCKING**. Focused PostgreSQL 18.6 / PostGIS 3.6.4 evidence:

- **PASS:** schedule rows 2, 4, 5, 7, 8 and 11, with exact runs #18, #19, #22, #24, #25 and #28.
- **PASS:** row 10, three same-ReviewRequest schedules in Actions run #16 (47545642030).
- **CLOSED by scoped structural proof:** rows 1, 3 and 9. These are limited application-service proofs, not global database lock-graph closure.
- **BLOCKED:** rows 6 and 12 pending the Category Transfer/verifier/Runtime prerequisites.
- **Still OPEN:** actual-schema FK/key-share/deferred-constraint, trigger, unique-index and sequence wait graph; direct-DML dispositions; signed verifier integration; and effective privileges under an actual non-owner Runtime login.

Django checks and makemigrations --check --dry-run passed in the focused runs. The non-fatal gis.W001 warning from runner GDAL 3.8.4 remains. Full Catalog/Measurement regression and Full Suite were intentionally not run for these focused schedules.

**Next work:** continue the remaining actual-schema FK/key-share/deferred-constraint, trigger, unique-index and sequence wait inventory, then complete signed verifier integration and effective privileges under an actual non-owner Runtime login. Migration 0049 and its focused MODEL-scope direct-DML proof have closed the newly identified AttributeValueChoice trigger inversion at the tested scope. Preserve all prior PASS evidence; do not repeat completed schedules. Do not start C8.2 Category Transfer implementation until C8.1 and verifier/Scope/bootstrap prerequisites are closed. This checkpoint supersedes older interim notes in this document that describe these focused schedules as pending or unexecuted.

## 2026-12-05 — C8.1 direct-DML attribute-value trigger lock-order proof

**Source finding:** Catalog migration 0043's typed attribute-value guard acquired owner/Product revision locks through a joined `FOR UPDATE OF` query and then acquired the CategoryRevision lock. The supported service path in `catalog/services/attribute_values.py::_lock_attribute_owner_revision_chain()` and the publication priority use the parent-first order CategoryRevision → ProductRevision → dependent ModelRevision/VariantRevision. The trigger did not explicitly encode that same sequential order for direct INSERT/UPDATE/DELETE paths, leaving a potential lock-order inversion outside the service path.

**Correction:** Catalog migration 0048 redefines the existing guard function. It discovers the parent IDs without retaining row locks, then locks CategoryRevision → ProductRevision → the dependent owner revision, and revalidates the parent/category pins after locking. The same ordered protocol is applied to PRODUCT, MODEL, and VARIANT value tables. No existing migration was rewritten.

**Focused validation:** `catalog.test_attribute_trigger_lock_order.CatalogAttributeTriggerLockOrderTests.test_direct_model_value_insert_obeys_publication_parent_to_child_lock_order` passed on PostgreSQL 18.6 / PostGIS 3.6.4 in GitHub Actions run [47561078279](https://github.com/reza-7367/pinmarket-product/actions/runs/47561078279), tested commit `816bb9c19f6ce6e858623a2ecc1fbae5a589350b`: **1 test, OK**. Django checks and `makemigrations --check --dry-run` passed. Full Catalog/Measurement regression and Full Suite were skipped. The runner emitted the existing non-fatal GDAL 3.8.4 `gis.W001` warning.

**Evidence boundary:** The new schedule directly exercises MODEL-scope direct DML against the ProductRevision → ModelRevision lock prefix. PRODUCT and VARIANT trigger branches were aligned by the same migration and source-reviewed, but were not each given a separate two-connection schedule. This proof does not close FK/key-share/deferred checks, other triggers, unique-index waits, sequences, direct-DML privilege dispositions, or actual non-owner Runtime privileges. C8.1 remains OPEN / BLOCKING; C8.2 remains blocked.


---

## Current SaleUnit implementation checkpoint — 2026-12-05

**DM-118 implementation: code migration and populated-data CI proof completed for the focused migration test.** This is the live checkpoint and supersedes older pending-SaleUnit statements and checkpoints later in this historical status file where they conflict.

- `catalog.SaleUnit` is the canonical owner. Catalog migration 0046 creates the Catalog model, copies Commerce rows with primary-key and relation verification, changes both ProductVariant and ProductVariantRevision foreign keys, and replaces the Measurement-referencing revision trigger.
- Measurement migration 0004 and Commerce migration 0003 remove the former registries. Their reverse paths restore legacy rows from Catalog while preserving IDs and MeasurementUnit links.
- Catalog migration 0047 restores the database-level immutable MeasurementUnit identity guard on Catalog SaleUnit.
- Measurement admin no longer references SaleUnit. SaleUnit administration is registered under Catalog. Commerce tests assert Catalog ownership. Catalog measurement-pin and migration tests own SaleUnit invariant coverage. measurement/tests.py no longer imports or tests the removed Measurement SaleUnit model.
- Relevant implementation history includes the ownership migration, rollback preservation, Catalog identity guard, Catalog SaleUnit invariant tests, removal of obsolete Measurement SaleUnit tests, and the focused migration test commits.
- **Focused populated-data migration proof passed in GitHub Actions on PostgreSQL 18** at commit `47fe82b6a0d5d793bba80f3a3bdffa86693e9c9a`: `catalog.test_saleunit_ownership_migration` — 1/1 passed. The test applies the pre-transfer migration state, creates fixture rows alongside the canonical seeded registry, captures the complete Commerce source table, verifies the full Catalog target rows equal the source (including primary keys, MeasurementUnit IDs, and active flags), checks ProductVariant and ProductVariantRevision references and exact MeasurementUnitRevision pin preservation, then rolls back and verifies both legacy registries and references are restored. This is an observed CI result: [run 47520868595](https://github.com/reza-7367/pinmarket-product/actions/runs/47520868595).
- Previously observed local PostgreSQL evidence: migrations through Catalog 0047, Commerce 0003, and Measurement 0004 are applied; catalog_saleunit exists; old commerce_saleunit and measurement_saleunit tables are absent; both ProductVariant foreign keys target catalog_saleunit and are validated; the revision trigger function references catalog_saleunit and not measurement_saleunit.
- Focused local PostgreSQL tests previously passed: `catalog.test_measurement_pins` — 8/8; `measurement.tests` — 27/27; `commerce.tests` — 1/1. These results are separate from the CI populated-data migration proof.
- **Scope limitations:** this is targeted migration verification, not the full Catalog/Measurement regression batch, Full Suite, production migration, or production deployment. No changes were made to Stores, Cart, or Orders. The five pre-existing Commerce `models.E034` index-name errors remain outside the SaleUnit migration scope.

**Focused Catalog/Measurement regression batch: PASSED** on PostgreSQL 18 at commit `c91c92375db7d1fa320e9245cbe462b05b93f1d5`, GitHub Actions run [47522263636](https://github.com/reza-7367/pinmarket-product/actions/runs/47522263636). The run completed Django system checks, `makemigrations --check --dry-run`, and targeted modules `catalog.test_measurement_pins measurement.tests commerce.tests` successfully. The Full Catalog/Measurement regression step was skipped as intended; no Full Suite was run. The Catalog pin module now also exercises database rejection of new ProductVariantRevision rows when either the Catalog SaleUnit or its MeasurementUnit is inactive. The run's exact commit is the tested code baseline; later commits in this branch are documentation-only.

**Remaining SaleUnit work:** no further repeat of the populated-data migration review or this focused batch is required absent a relevant code change. Continue with the next Catalog Blueprint stage after reviewing its exact requirements. Review unrelated Installer workflow results separately; do not change Commerce models or the Installer workflow to silence its independent legacy `models.E034` findings. Do not reset the development database.


## Architecture decision update — DM-117 (2026-12-05)

**OWNER-APPROVED / BINDING:** Inventory and warehouse management are an independent bounded context and dedicated Django app (`inventory/`) inside the PinMarket modular monolith, separate from Commerce. See `docs/decisions/DM-117_INVENTORY_INDEPENDENT_DOMAIN_DECISION.md`.

- Commerce owns StoreProduct, StoreOffer, and CommercialPackage; Inventory owns stock locations, balances, and stock movements.
- Stock is associated with a stock-holding context/location and canonical ProductVariant, not with StoreOffer or StoreProduct. Inventory can operate before an offer exists.
- The existing `commerce.Inventory` and `commerce.InventoryMovement` models are transitional implementation state. They have **not** been moved, migrated, or cut over by this documentation decision.
- The existing SaleUnit ownership decision remains unchanged; its dependency direction must be reconciled before Inventory schema/API implementation.
- No Stores, Cart, or Orders code changes are authorized. No runtime code, migrations, tests, or Actions were run as part of this documentation update.
- Any earlier Commerce Foundation completion statement that includes Inventory/InventoryMovement describes the historical code state only, not the approved target ownership.


## Architecture update — DM-118 and shared Retail/Wholesale Commerce (2026-12-05)

**DM-118 APPROVED / BINDING:** Catalog owns the canonical SaleUnit identity assigned to ProductVariant. Measurement owns generic MeasurementUnit definitions and conversion. Commerce owns offers, CommercialPackage, prices, and retail/wholesale commercial terms. Inventory consumes Catalog's ProductVariant/SaleUnit contract and remains independent of Commerce.

**Owner-confirmed market requirement:** Retail stores selling to end customers (B2C) and wholesalers selling to stores/businesses (B2B) share the same Catalog, Commerce, and Inventory apps. Retail and wholesale are market modes within Commerce; they do not get duplicated domain apps or product/stock registries. The current StoreProduct/StoreOffer implementation is store-centric; wholesaler identity/onboarding and the exact B2B offer/party contract remain detailed-design work.

**Historical pre-implementation gap — SUPERSEDED:** At the time this DM-118 architecture note was first written, `commerce.SaleUnit` remained the implementation owner and a Catalog reference still pointed at the removed Measurement model. That state was subsequently resolved by Catalog migrations 0046/0047, Commerce migration 0003 and Measurement migration 0004, with the populated-data forward/rollback proof recorded in the current SaleUnit checkpoint at the top of this file and in `docs/README.md`. Do not treat the following historical gap as current work or repeat the ownership migration audit absent a new relevant code change.

The DM-118 decision itself remains binding; the earlier statement that no model/migration changes were executed describes only the original decision-documentation batch, not the later implementation.

## Current Catalog security and acceptance checkpoint — 2026-12-05

**Disposition: Catalog governance foundations exist, but the global PostgreSQL lock/privilege boundary is OPEN and BLOCKING. Do not begin verifier DDL or a Django signed-command adapter until this gate is reconciled.**

### Category Transfer — implementation boundary

- The data model and history foundations exist: `ProductCategoryTransfer`, `ProductCategoryTransferDecision`, and append-only `ProductCategoryAssignment`; the relevant migrations are Catalog 0038, 0039, and 0041.
- Database guards enforce owner-only transfer/decision writes, exact SOURCE/TARGET CATEGORY-scoped active `CATALOG_ADMIN` authority with `catalog.permission_manage`, submitter/reviewer separation, distinct reviewers, and target hierarchy/leaf constraints. Two valid approvals advance the transfer aggregate to APPROVED; they do **not** themselves change `Product.category`.
- `catalog/services/category_transfer.py` currently exposes only `lock_category_transfer_endpoints()` and `validate_published_leaf_category()`. No application SUBMIT, DECIDE/REJECT, STALE, or APPLY service is exported. `catalog/test_category_transfer.py` primarily exercises model/trigger guards and those primitives, not a Django signed-command service or an actual least-privilege Runtime login.
- The independent disposable PostgreSQL Ed25519 proof exercised Category Transfer operations 6 (APPLY), 7 (SUBMIT), and 8 (SOURCE/TARGET DECIDE/REJECT), run 44979444345. This is **synthetic proof evidence only**; it is not integration against the actual Django Catalog schema and does not close the Runtime-login gate.
- The signed event registry and Django semantic Audit/Outbox helper are implemented in source, including Category Transfer event shapes and persisted-row semantic checks. This does not implement the real-schema signed verifier or prove verifier-side parity for all production event families.

### Global lock graph and Runtime privilege boundary

The required PostgreSQL two-connection schedule list has been reconciled and subsequently updated with focused execution evidence. See `docs/reports/CATALOG_LOCK_ORDER_SCHEDULE_COVERAGE_2026-12-05.md` for the 12-row matrix and exact CI runs. The earlier statement that no test was run describes the initial source-inventory review only; it is superseded by the focused execution checkpoint at the top of this status file.

- Service-level lock-order corrections, including deterministic multi-object Assignment locking, have PostgreSQL regression evidence. Run 45010691417 passed the full Catalog/Measurement regression on tested source commit `e13121e4353d8421f94d1bb30bd0d0e75d4e4773`; this is evidence for that tested code baseline, not proof that the complete database lock graph is closed.
- The static migration/trigger inventory covers the Catalog and Measurement migration families. The lock-order plan still identifies trigger-acquired owner locks, FK/deferred constraints, unique-index conflicts, sequence privileges, and direct-SQL child-first lock paths that require actual-schema/effective-privilege and adversarial concurrency proof.
- The disposable PostgreSQL inventory harness was validated against a migrated schema, and synthetic protected-table DML-denial proofs passed. Neither proves effective privileges of an actual non-owner Runtime login against the full Django schema.
- **Global lock graph remains OPEN / BLOCKING.** Do not write production verifier DDL, add grants, or weaken owner-only triggers to make ORM writes pass before the final lock/privilege model and independent-connection tests are reviewed.

### Remaining signed-operation gates

- Operation 1: generic semantic Audit + Outbox append remains OPEN / CRITICAL; the synthetic proof is only a fixed/no-op fixture, not the full event registry.
- Operations 4/5: signed CATEGORY/ENTITY Scope creation are not implemented in the disposable verifier and remain blocked; the Django Scope service alone is not a database authorization boundary.
- Operations 6/7/8: Category Transfer synthetic proof passes, but actual-schema verifier, typed Django adapter, Runtime-login tests, retry/rollback and concurrency integration remain open.
- GLOBAL Scope / first-admin bootstrap still lacks a proven owner/migrator-only database execution boundary and Runtime denial.
- Outbox delivery/claim/retry worker is not implemented; dispatch remains disabled.

### Required next sequence

1. Close the global lock-order/implicit-wait graph and define the direct-DML disposition for every trigger-sensitive Catalog/Measurement table.
2. Reconcile the effective privilege matrix for the intended non-owner Runtime, verifier owner, and migrator identities. Do not infer real grants from the synthetic harness.
3. Freeze the signer/Actor binding and actual-schema verifier provisioning contract under the already approved database-only SQL-compromise threat model. Full Django-process compromise is outside that model; the signature does not independently authenticate the browser session.
4. Implement and prove the fixed verifier operations and owner/migrator bootstrap against the actual Django schema, then add typed Django adapters. Category Transfer must use the verifier only; no ORM fallback and no second Audit/Outbox append.
5. Run the focused adversarial PostgreSQL schedules and then the coherent Catalog/Measurement regression milestone. No Full Suite is required for each isolated correction.

**Source documents:** `docs/design/CATALOG_LOCK_ORDER_RECONCILIATION_PLAN_V1.md`, `docs/reports/CATALOG_PROTECTED_WRITE_PATH_AUDIT_v2.md`, `docs/design/CATALOG_GOVERNANCE_PROTECTED_OPERATION_CONTRACT_v1.md`, `docs/design/CATALOG_SIGNED_EVENT_REGISTRY_v1.md`, and `docs/status/CATALOG_IMPLEMENTATION_STATUS.md`.

**Verification for this checkpoint:** read-only source/document reconciliation. No code, SQL, migration, role/grant, key/secret, database, signer, Runtime configuration, merge, deployment, test, or GitHub Actions workflow was changed or run.

---

## Working rules

- Implement only catalog/product-related scope in this phase.
- Keep Cart, Order, Payment, Commission, Settlement, Shipping redesign, Store/Vendor architecture, user authentication, and location architecture out of scope unless a catalog dependency is explicitly required.
- Preserve the development database. Do not reset/drop it.
- Work in small stages: implementation, local checks/tests, then next stage.
- Do not mark a stage verified without an observed local test result.
- Keep work on the existing branch; do not create another branch.

## Mandatory testing policy (agreed development workflow)

This policy applies to every subsequent implementation and correction. The goal is to avoid wasteful full-suite reruns after every small fix without weakening regression coverage.

1. **Targeted tests — after each correction:** run the failing test(s) and the smallest directly relevant test set for the changed behavior.
2. **Focused regression — after targeted tests pass:** run the related module/workflow tests, including relevant authorization, security, transaction, concurrency, migration, and database-constraint coverage.
3. **Full regression — at the end of each coherent implementation batch/milestone:** run the complete `catalog` and `measurement` suites against PostgreSQL, together with `manage.py check` and `makemigrations --check --dry-run` where applicable.

Important safeguards:
- Do not rerun the entire suite after every isolated fix when targeted and focused coverage is sufficient; accumulate related changes and run full regression once the batch is ready.
- Changes involving permissions, security boundaries, transaction semantics, locking, concurrency, migrations, or database triggers may require broader tests immediately. Select coverage based on the actual risk, not merely the size of the code diff.
- SQLite is not a substitute for PostgreSQL verification. PostgreSQL-specific behavior must be exercised on PostgreSQL.
- A test is considered passed only when its actual execution result is observed (for CI, inspect the completed workflow/job logs). Never infer success from a started run, a cancelled/superseded run, or a migration-apply-only proof.
- Record the exact test scope, database backend, result, and commit SHA. Do not describe targeted/focused success as full-suite verification.
- If a full regression run is still in progress, continue independent work where safe; do not start redundant full-suite runs just to check progress.

## Implemented foundations

| Area | Status | Implementation evidence |
|---|---|---|
| Measurement registry | DONE | Commits `2339b64a7d3946c42a597e54182ab87087108642`, `2989b1d2c5bc06577342e6c6e14b37026eb342e9`; migration in measurement app |
| Catalog identities and revision lifecycle | DONE | Commits `55f41fa38697a58c3cc2a6f2e5a9ddfb07d4cb68`, `f220e105fd9007f687a5789c08dceca46e8998b3`, `0b633e3cafc02288427bbd2aacb22b7b3a084c7d`; catalog migration `0001` |
| Versioned taxonomy/category revisions | DONE | Commit `99ec3e8b20aa51375d119ab4de520b8b6d178349`; catalog migration `0002` |
| AttributeDefinition identity and revisions | DONE | Commits `6560af573e51a750b436b7565477b9a5bbf0761f`, `7260c01a19cc8cb53402bad94913f57bbcb12a0f`, `5bf2d51f188a78542fee41a2e638333b7dd830eb`; catalog migration `0003` |
| CategoryAttribute configuration and inheritance | DONE | Commits `05bca9878cef457a29fe5ec83c7c71dfa6cee96b`, `86ce76880e852d63562d9b04f34da340ae526970`, `79e31cbeb80da0349852232dd3690ecc192de61c`, `610ce15f8bcd088b88f1bd80231ed67ad4b46444`, `2ee921037579a690ee0c048524adac9e9ee3610a`, `adaa63ab70ee980f4537a4f17bda0754afa045a0`, `a0c3ce27430d6ac1825d980a5ee452fff3ede8d5`; migrations `0004` and `0005` |
| AttributeChoice identity/revisions and category choice restrictions | IMPLEMENTED; initial local test pass | Commit `82618aa36d771114d85ba7dea28d1dc71b26fb16`; catalog migration `0006` |

## Verified local results

Latest user-provided local output (2026-11-19):

- `python manage.py check`: **clean** (`System check identified no issues`).
- `python manage.py test catalog measurement --verbosity 2`: **48 tests passed**.
- Migration `0006` was applied successfully to the disposable test database used by the test run; that test database was destroyed by Django's test runner.
- `python manage.py makemigrations catalog` generated migration `0007` containing only:
  - `AlterModelOptions` for `AttributeChoice`
  - `AlterModelOptions` for `AttributeChoiceRevision`
- After generating `0007`, `python manage.py makemigrations --check --dry-run`: **No changes detected**.

## Current checkpoint / next action

**Pending local verification after migration 0007 is added to the branch.**

1. Pull the latest branch commit containing migration `0007` and this checkpoint.
2. Run:
   ```bash
   python manage.py check
   python manage.py makemigrations --check --dry-run
   python manage.py test catalog measurement --verbosity 2
   ```
3. Confirm the test run still passes all 48 tests with migration `0007` present.
4. Then proceed to the next Catalog Blueprint implementation stage only after reviewing its exact requirements.

Do not claim migration `0007` has been applied or tested until the above post-commit test run is observed.

## Known baseline caveat

The broader pre-existing full project test suite had unrelated legacy failures/errors before this catalog work. Do not expand scope to fix them unless a failure directly blocks Catalog implementation. The current verified test scope is `catalog measurement`, not the entire project suite.

## Decision and design references

- `CATALOG_COMMERCE_RELATIONAL_SCHEMA_BLUEPRINT_v1.md`
- `DECISION_LOG_EN_final.md`
- `CATALOG_COMMERCE_ACCEPTANCE_TEST_MATRIX_v1.md`
- `ARCHITECTURE_DECISION_QUEUE_v1.md`

For exact schema and lifecycle rules, consult these repository documents before implementing the next stage. This status file is a progress ledger, not a replacement for the architecture specifications.


## Branch reconciliation — Stage A: GTIN database hardening (2026-11-20)

**Target branch:** `architecture/reconciliation-v3.2`  
**Source:** reviewed additive implementation from `feature/catalog-product-relationship`  
**Commits:**
- `d26d574a0d6eab4d5d664caf4e24339ba6d959e3` — Catalog migration `0016_gtin_workflow_hardening`.
- `314f8002727f2d9aed88e923d49cb4de99016bf5` — Catalog migration `0017_gtin_approval_state_guard`.
- `a6b5c145d64e28daa89bf07b4b2b696f97cdd4d9` — adversarial GTIN workflow tests in `catalog/test_gtin.py`.

**Source implemented on this branch; local verification pending.**

- Migration 0016 hardens request intent/state transitions, assignment lineage, current-pointer integrity and append-only audit events. Its reverse SQL restores the previous 0015 trigger/function definitions rather than leaving those protections removed.
- Migration 0017 adds approval-time database validation and row locking for initial assignment, revoke, reassignment and correction, preventing stale prior assignments and duplicate current claims.
- GTIN tests now include direct-SQL attempts to bypass the workflow, stale approval, incorrect supersedes lineage, duplicate claims, and package-revision publication behavior.
- Existing GTIN service lock behavior was already present on the target branch and was not redundantly changed.

**Verification status:** No local `manage.py check`, migration check, migration round-trip or GTIN test output has yet been attributed to these three target-branch commits. Do not mark this stage locally verified until the target branch is pulled and those checks pass. No development or production database migration was run.

**Next stage:** review and port Measurement revisioning (`measurement.0002`, `measurement.0003`, Catalog `0018`) after resolving the intended dependency ordering between Measurement `0003` and Catalog `0018`.


### Stage A verification follow-up — GTIN numeral validation

- Local user run on 2026-11-20: `manage.py check` and `makemigrations --check --dry-run` passed; all 17 Catalog migrations through `0017_gtin_approval_state_guard` applied successfully to Django's disposable test database.
- Initial `catalog.test_gtin` run: 34 passed, 1 failed. The failure showed Python regex `\\d` accepted Devanagari numerals beyond the explicitly supported ASCII, Persian, and Arabic digit sets.
- Corrected `catalog/services/gtin.py` to validate ASCII digits after the existing explicit Persian/Arabic translation, using `[0-9]` rather than Unicode-aware `\\d`.
- Commits: `4a67cfed792865254542f057b326c1516f0ee3da` (fixture compatibility); `2c2bfdb492beeaea843429adbc0d0ca9ef232688` (GTIN numeral validation).
- **Verification completed (2026-11-20):** user ran `python manage.py test catalog.test_gtin --verbosity 2`; **35 tests passed**. The disposable test database was destroyed by Django. Stage A is locally verified. No development or production migration was run.


## Branch reconciliation — Stage B: Measurement revisioning and Catalog pins (2026-11-20)

**Target branch:** `architecture/reconciliation-v3.2`  
**Source:** reviewed additive Measurement revisioning and Catalog exact-revision pin implementation from `feature/catalog-product-relationship`.

**Implemented remotely; local verification pending.**

Measurement foundation:
- `measurement/models.py` now models MeasurementUnit identity separately from immutable MeasurementUnitRevision records; active/current revision pointers and conversion are revision-based.
- Added `measurement/services.py` for atomic unit creation, revision creation/publication, activation/deactivation, and exact Decimal conversion.
- Updated Measurement admin to manage unit identities and draft/published revisions through services.
- Added `measurement.0002_measurement_unit_revisions`: backfills each existing unit into published revision 1, moves name/symbol/conversion factor to revision rows, adds revision counters/current pointers, and installs PostgreSQL guards for identity immutability, revision sequencing, publication pointers, and SaleUnit identity.
- Added `measurement.0003_base_unit_transition_guard`: tightens the database rule so an active dimension base unit cannot be deactivated while still allowing an initially inactive base-unit identity to be activated through the intended lifecycle.
- Replaced Measurement tests with revision lifecycle, conversion, immutability, base-unit, and PostgreSQL direct-write coverage.

Catalog exact pins:
- `catalog/migrations/0018_measurement_revision_pins` adds exact MeasurementUnitRevision references and provenance to ProductVariantRevision and AttributeDefinitionRevision, backfills existing rows with `BACKFILLED_CURRENT_STATE`, then enforces non-null/paired references and PostgreSQL ownership/current-publication guards.
- `catalog/models/revisions.py` now validates and stores exact revision pins; `catalog/services/revisions.py` captures the current published measurement revision when creating variant and attribute-definition revisions.
- Added `catalog/test_measurement_pins.py` for historical pin stability, cross-unit and stale-pin rejection, and non-DECIMAL attribute rejection.

**Migration dependency decision:** Catalog `0018` depends on Catalog `0017` and Measurement `0002`. Measurement `0003` remains a sibling follow-up after Measurement `0002`; no unnecessary direct dependency was added.

**Key commits:**
- `04968fcbeb67bd80f918b7f1d4ed3f914c07985b` — Measurement revision models.
- `407b87c0b95ace99cb679a335bea3f809c72f48b` — Measurement lifecycle services.
- `0f72aa0adf161821f7d4dd56cad3cbbdbf16eef4` — Measurement admin.
- `558021e37cb72a97b1d805b0c28b43b6a0029f9f` — Measurement migration 0002.
- `2ba25ac901cbdd5ceb017e8054ff5803663db583` — Measurement migration 0003.
- `e58f2ca932bdc6992e5d32a5eca8c140b4c623e3` — Measurement tests.
- `70466502583fe6282b648b220e99a588f5c19749` — Catalog revision model pins.
- `f444cc338f36b591b331f14cd066090bdbc4a51f` — Catalog model export.
- `a094bb5f2b5bf850a1709cf4fb1edcaee37dca73` — Catalog revision service pins.
- `ec06ef63c3f5ba155e02061f334cbc9050c64062` — Catalog migration 0018.
- `14963467023d852e619368895151a6c196d6b49e` — Catalog pin tests.

**Verification gate (not yet run locally):**
1. Pull `architecture/reconciliation-v3.2`.
2. Run `python manage.py check`.
3. Run `python manage.py makemigrations --check --dry-run`.
4. Run `python manage.py test measurement catalog.test_measurement_pins catalog.test_gtin --verbosity 2`.
5. Confirm the complete test output, including PostgreSQL-specific guards where the configured test database is PostgreSQL. Django's test runner may apply the migrations to its disposable test database; do not run `migrate` against the development database.

Do not mark Stage B verified until the user supplies the local result. If any failure occurs, fix it before proceeding to Stage C.


### Stage B verification feedback and corrective patch (2026-11-20)

The first local PostgreSQL run reported 68 tests with 7 errors. Analysis identified two independent defects in the newly added Catalog pin tests/services:

1. The test fixture created a PUBLISHED ProductRevision without first creating a PUBLISHED ProductVariantRevision. This violated the existing deferred Catalog publication-integrity trigger, so PostgreSQL raised `A ProductRevision requires at least one published ProductVariantRevision` at constraint-check time. The fixture now follows the established GTIN test pattern: create a draft product revision, create and publish a variant revision, set the variant current pointer, then publish the product revision. The publication invariant itself is unchanged.
2. The attribute pin service used `select_for_update().select_related("current_published_revision")` on a nullable FK. PostgreSQL rejects FOR UPDATE on the nullable side of an outer join. It now locks the MeasurementUnit identity first, then separately locks its exact current MeasurementUnitRevision row. Also validates DECIMAL data type before unit lookup, so a TEXT attribute with a unit produces the intended ValidationError rather than an unrelated DB error.

**Corrective commits:**
- `13db8e5b52770d67ac6843c29e4085b5a5bc3260` — PostgreSQL-safe row locking and early attribute type validation.
- `d8db4e850fb1b6d3b222baceb39d8d7281f4bf92` — fixture respects Catalog publication invariants.

**Status:** corrective patch committed remotely; local rerun required. Stage B remains unverified until all targeted tests pass.

### Stage B verification completed — Measurement revisioning and exact Catalog pins (2026-11-20)

User-provided local PostgreSQL test result after the corrective commits:
- Command: `python manage.py test measurement catalog.test_measurement_pins catalog.test_gtin --verbosity 2`
- **68 tests passed in 68.828 seconds.**
- Django destroyed the disposable `test_pm_dev` test database after the run.
- This verifies the targeted Measurement lifecycle, Catalog measurement revision pins, and GTIN hardening test scope on the user's configured PostgreSQL test backend.
- No development or production database migration was run.
- Stage B is now **LOCALLY VERIFIED**.

### Stage C — Media subsystem audit (2026-11-20)

The media subsystem exists on the source branch `feature/catalog-product-relationship` but has not yet been ported to `architecture/reconciliation-v3.2`. It is therefore not implemented on the target branch and no Stage C test result is claimed.

Initial source-branch audit identified the following blockers to porting unchanged:

1. **Incorrect raw-SQL table name in a test:** `media_assets/tests.py::test_database_rejects_direct_ready_insert` inserts into `media_mediaasset`; Django's default table for this model is `media_assets_mediaasset`. Correct the test to use the actual model table name (preferably derived from `MediaAsset._meta.db_table`) and ensure it genuinely exercises the PostgreSQL guard.
2. **Pixel-limit check occurs too late:** `_image_payload()` calls `ImageOps.exif_transpose()` before checking the 40-million-pixel limit. Read and validate image dimensions immediately after opening/header parsing and before EXIF transpose or any pixel decode/transform. Add an oversized-image regression test.
3. **Migration file is structurally duplicated:** `media_assets/migrations/0001_initial.py` contains four module-level `Migration` class declarations and repeated SQL/migration operation blocks. Only the final class binding is active at import time. Consolidate into one canonical migration class with one forward/reverse SQL definition; preserve the final effective schema and all guards.
4. **Filesystem/transaction compensation is incomplete for commit failure:** the current cleanup catches errors raised inside the decorated function body, but the `@transaction.atomic` decorator commits after that body returns. A database commit failure can therefore occur after the inner cleanup block has exited, leaving private files without database rows. Restructure the transaction boundary so commit exceptions are caught outside the atomic block and both saved keys are removed; add rollback/commit-failure coverage using a controllable storage/test seam.
5. **Coverage is not yet established:** media subsystem tests and Catalog media usage tests were not part of the 68-test Stage B run. They must be run after the corrected media implementation is ported.

The media subsystem remains a private quarantine and rights-review foundation, not a complete production media platform. Public delivery, asynchronous processing, external malware scanning, CDN/provider integration, retention/deletion workers, expiry/revocation workflows, non-image assets, StoreProduct integration, and legacy media transfer remain explicitly deferred unless separately approved.

**Next action:** port the reviewed media foundation to the target branch only after applying the above corrections and checking migration/model consistency. Then run the targeted media and Catalog media tests on the local PostgreSQL test database. Do not run migrations against the development or production database.

### Stage C implementation ported — pending local verification (2026-11-20)

The reviewed Media foundation and Catalog media-usage integration have now been ported from `feature/catalog-product-relationship` to `architecture/reconciliation-v3.2`, with the audit corrections below. This is a code-port milestone only; Stage C is **NOT locally verified** yet.

Ported:
- `media_assets` app: private filesystem storage, immutable MediaAsset/MediaDerivative/audit models, quarantine ingestion, independent rights review, PostgreSQL integrity guards, and focused tests.
- `catalog.CatalogMediaUsage`: exact references to Product, ProductModel, ProductVariant, or VariantPackage revisions; approved derivative binding; draft-only edits; permission checks; audit events; PostgreSQL guard migration.
- Catalog media permission grant migration for Catalog Editor.
- Registered `media_assets.apps.MediaAssetsConfig` in `INSTALLED_APPS`.

Audit corrections included:
1. `media_assets/migrations/0001_initial.py` was consolidated to exactly one `Migration` class, one forward SQL definition, and one reverse SQL definition. Migration state now includes all 15 model constraints across MediaAsset and MediaDerivative (including SHA-256, content type, source kind, and positive dimensions).
2. The direct-READY-insert test now derives and quotes `MediaAsset._meta.db_table`; it no longer assumes the incorrect `media_mediaasset` table name.
3. Image dimensions are checked from the image header before `verify()`, EXIF transpose, or pixel decoding. Added an oversized-image regression test that asserts EXIF transpose is never reached.
4. Ingestion uses an outermost `atomic(durable=True)` transaction; the Catalog wrapper performs an inexpensive permission preflight before image decoding and repeats the permission check under row locks inside that transaction. The guarded try surrounds the complete transaction, so commit/exit exceptions trigger filesystem compensation. Cleanup attempts both files independently and logs storage-cleanup failures without masking the original exception. A simulated atomic-exit failure test covers rollback and file cleanup.
5. Added `media_assets/migrations/__init__.py`, registered the app, and exported Catalog media models/services.

Important verification boundary:
- No migration has been run against the user's development or production database.
- The local PostgreSQL test suite has not yet been run for this newly ported Stage C code. Static source review has been performed, but it is not a substitute for executing Django checks and PostgreSQL tests.
- The Stage C migration graph should be validated with `makemigrations --check --dry-run` and `showmigrations --plan` before any migration application.
- Do not apply migrations to the main database as part of this verification.

Required local verification commands (test database only):
```bash
cd ~/Desktop/PM

git pull --ff-only origin architecture/reconciliation-v3.2

python manage.py check
python manage.py makemigrations --check --dry-run
python manage.py showmigrations media_assets catalog

python manage.py test media_assets catalog.test_media --verbosity 2

git status --short
```

Expected migration topology:
- `media_assets.0001_initial` depends on the configured user model.
- `catalog.0030_catalog_media_usage` depends on `catalog.0029_catalog_identity_lifecycle`, `media_assets.0001_initial`, and the configured user model.
- `catalog.0031_catalog_editor_media_permission` depends on `catalog.0030_catalog_media_usage`.


### Stage C verification failure and prerequisite restoration — 2026-11-20

The first local verification attempt reached `manage.py check` successfully, but migration graph loading failed with:

`NodeNotFoundError: Migration catalog.0030_catalog_media_usage dependencies reference nonexistent parent node ('catalog', '0029_catalog_identity_lifecycle')`.

This was not a PostgreSQL schema failure and no test database migration began. The target branch had Catalog migrations `0018` and `0030`, but omitted the complete prerequisite sequence `0019`–`0029`. The missing sequence is substantive, not a disposable numbering gap: it establishes scoped Catalog permissions, immutable role assignments, audit/outbox, review workflow, publication groups, ProductRelationship identities/revisions, brand revision pins, publication-context guards, and Product/Model/Variant identity lifecycle.

**Correction approach:** do not create a no-op `0029` or weaken `0030`'s dependency. Restore the prerequisite schema and its application layer in order.

Ported to `architecture/reconciliation-v3.2`:
- Catalog migrations `0019` through `0029`, preserving their original dependency chain and PostgreSQL guards.
- Governance, publication-group, ProductRelationship, and identity-lifecycle model modules.
- Authorization, audit, review, publication, relationship, and lifecycle services.
- Catalog identity lifecycle fields and checks on Product, ProductModel, and ProductVariant.
- Exact BrandRevision reference on ProductRevision and service support for creating that pin.
- Lifecycle enforcement in revision and variant-package creation/publication paths. Lock ordering is Product → Model → Variant before dependent operations, so retirement and creation do not acquire the identity chain in reverse order.
- Model/service exports, governed test helpers, Catalog admin bootstrap command, and focused governance/review/publication/relationship/lifecycle tests.
- Expanded brand revision/alias tests.

**Verification status:** prerequisite restoration is implemented remotely but **not locally verified**. The prior failed run did not execute the requested media tests. Do not mark Stage C or the prerequisite stages verified until the target branch passes local Django checks and PostgreSQL-backed tests. No development or production database migration has been run.

**Next local verification (test database only):**
```bash
cd ~/Desktop/PM

git pull --ff-only origin architecture/reconciliation-v3.2

python manage.py check
python manage.py makemigrations --check --dry-run
python manage.py showmigrations media_assets catalog

python manage.py test catalog media_assets measurement --verbosity 2

git status --short
```

The test runner may migrate its disposable test database; it must not be replaced with a manual `migrate` against the development database. If a test fails, retain the complete traceback and stop before any main-database migration.


#### Governance publication fixture reconciliation

The pre-governance Catalog tests used direct revision publication in fixtures. Those fixtures would conflict with the newly restored database publication-context guards. Existing Catalog identity, typed-attribute, brand, variant-package, GTIN, and measurement-pin tests have therefore been reconciled to publish fixtures through the real review → independent approval → publication-group services. Existing adversarial direct-write tests were retained, and the additional non-DECIMAL measurement-pin regression test was preserved. The old direct-publish functions are no longer exported from `catalog.services`; the supported publication entry point is the governed publication-group workflow.

This fixture reconciliation is code-complete but remains **pending local execution**. It does not establish that the tests pass.

### Stage C verification reconciliation — 2026-11-20

The first complete PostgreSQL-backed run of `catalog media_assets measurement` discovered 248 tests and executed the entire requested scope. Django applied the migrations only to the disposable `test_pm_dev` database and destroyed that database at the end of the run. The run exposed three failing test methods (five subtest assertions in the publication-entrypoint test, plus two errors):

- Missing `ValidationError` import in the non-DECIMAL measurement-pin regression test.
- The media transaction-failure test monkeypatch did not accept Django's nested `atomic(using=...)` call.
- Five obsolete direct-publication service names were still importable from their internal modules.

These were corrected on the target branch:
- `8231cbb8d03e938fd3680313274f12b8dbfdfb50` — import fix.
- `d75cc1f473b5284c83dbb9c2dee253b074bfea25` — atomic test seam accepts nested arguments and only injects failure at the durable outer transaction exit.
- `3edecae416a437d9192e6f65416dffab99fe21eb`, `8fd5d31c12724c6fd85d10d1de4ddf1e29c8f9e6`, `32125f0b554421250312a64895908bc091f4ee9a` — remove the obsolete direct-publication entry points from revisions, brands, and variant packages.
- `3b3b5068b1322d0500abd1bff73536dbba7c3ee3`, `bc2f274d9b6e389640a80bc2120ae7f74f9842ef` — remove unused imports.

**Observed post-fix local verification (user-provided):**
```
python manage.py test \
  catalog.test_measurement_pins.CatalogMeasurementRevisionPinTests.test_non_decimal_attribute_cannot_pin_a_measurement_unit \
  media_assets.tests.MediaIngestionTests.test_files_are_compensated_when_atomic_exit_fails \
  catalog.test_publication.CatalogPublicationGroupTests.test_legacy_direct_publication_service_entrypoints_are_not_exported \
  --verbosity 2

Ran 3 tests in 10.882s
OK
```

The three previously failing test methods now pass in isolation. No other failure was reported by the original 248-test run. However, the complete 248-test suite has **not** been rerun after these corrections, so a fully green suite is not claimed. The latest user-observed checks also report `manage.py check` clean and `makemigrations --check --dry-run` with no changes. The main development database was not migrated; the local `git status --short` output was empty.

**Current verification classification:** Stage C implementation and migration graph have passed the initial broad execution apart from the corrected tests; the known failures have targeted green reruns. Full-suite post-fix confirmation remains deferred to the agreed later regression gate.

### Next hardening stage — controlled follow-ups

Proceed in small, non-destructive slices on `architecture/reconciliation-v3.2`:

1. Review the Catalog lifecycle migration's reverse behavior and its explicit refusal to reverse once lifecycle requests exist; verify the intended clean-database forward/reverse path only on a disposable test database.
2. Expand adversarial database-boundary tests for Catalog lifecycle, publication, relationship, and media permission races where a concrete uncovered invariant is found.
3. Reassess TEXT `text_pattern` enforcement. Python regex syntax and PostgreSQL regex syntax are not identical; do not add a database regex guard until a portable, explicitly constrained pattern contract is defined. Current enforcement remains in Python by design.
4. Keep the full post-fix 248-test run as a later regression gate; do not repeat it after each small change.

No development/production migration, PR merge, deployment, media public-serving, legacy media transfer, or out-of-scope StoreProduct/Commerce integration is authorized by this status update.

### Stage D hardening — lifecycle concurrency regression added (2026-11-20)

Read-only review confirmed that lifecycle submission/final approval and Product/Model/Variant creation use the same parent-first identity lock order. Existing lifecycle tests covered state transitions and direct-SQL guards but used `TestCase`; unlike the ProductRelationship race test, they did not exercise an independent-connection race between parent retirement and child creation.

Added `CatalogIdentityLifecycleConcurrencyTests.test_retirement_lock_prevents_child_creation_after_retirement_commits` in `catalog/test_identity_lifecycle.py`:
- Uses PostgreSQL-only `TransactionTestCase` and independent worker connections.
- Holds the Product row lock during the second (final) retirement approval.
- Starts concurrent ProductModel creation while retirement owns the lock.
- Releases retirement and asserts the serialized result: the Product is RETIRED, the lifecycle request is APPLIED, and no child Model is created after retirement commits.
- Ensures the held lock is released even if a test orchestration assertion fails.

Commits:
- `6bb0fdf7b92aea7709df14b9ce920e9eaac88d0a` — initial concurrency regression.
- `2ad10f069f97a40cc03587e504f5153a6454b628` — import cleanup and guaranteed lock release on assertion failure.

**Verification:** superseded by the deterministic lock-wait test below. No main-database migration or schema change was introduced by this test.

### Lifecycle race test strengthened — deterministic lock-wait assertion (2026-11-20)

Post-pass review found that the first version of the lifecycle concurrency test signaled that the child worker had started, but could release the retirement transaction before the child SQL statement had actually reached PostgreSQL. The final-state assertions were valid, but the test did not strictly prove overlapping lock contention.

Updated the test to:
- Open the child worker's independent PostgreSQL connection and capture its backend PID.
- Keep the final retirement transaction paused while the child attempts ProductModel creation.
- Poll `pg_stat_activity` and require the child backend to report `wait_event_type = 'Lock'` before releasing retirement.
- Fail if the child never demonstrably blocks on the Product row lock.

Commits:
- `10a02e0d71c9f27e1342ff555cc7cc675fe4ca84` — deterministic PostgreSQL lock-wait assertion.
- `dccafee90786241fca1ce6830f9027940dc3ac27` — use `SELECT pg_backend_pid()` for driver-independent backend PID lookup and always signal worker startup on errors.

**Verification passed:** user pulled the latest branch and ran `python manage.py test catalog.test_identity_lifecycle.CatalogIdentityLifecycleConcurrencyTests --verbosity 2`; result: `Ran 1 test in 4.334s`, `OK`. The disposable `test_pm_dev` database was destroyed by Django's test runner. The test now confirms actual PostgreSQL lock contention before releasing the retirement transaction.



### Lifecycle migration reverse-safety review (2026-11-20)

Read-only inspection of `catalog/migrations/0029_catalog_identity_lifecycle.py` confirmed:
- `refuse_reverse_with_lifecycle_requests` blocks reversing while any Product, ProductModel, or ProductVariant lifecycle review request exists, preserving the lifecycle audit trail even for completed/withdrawn/rejected requests.
- The reverse SQL restores the pre-lifecycle review-request and review-decision guards, and removes lifecycle-specific triggers/functions; Django's default atomic migration behavior on PostgreSQL means a later refusal from the reverse `RunPython` rolls the earlier reverse SQL and schema operations back as one transaction.
- Forward migration data validation also rejects legacy RETIRE/RECOVER requests that target revisions rather than identities.

This was a static code review only. No migration was applied, reversed, faked, or tested against the development database. A clean disposable-database forward/reverse exercise remains optional follow-up; do not attempt reversal on a database containing lifecycle history.


### Identity lifecycle lock-order hardening (2026-11-20)

A lock-order inversion was found during adversarial review of concurrent lifecycle submission and approval:
- Submission locks the identity chain before locking the submitter's role-assignment rows.
- Approval previously locked the review request and reviewer role-assignment rows before locking the identity chain.
- If the same privileged account concurrently submitted a lifecycle request and approved another request for the same identity, these paths could wait on each other's identity/assignment locks.

Updated `decide_catalog_review` for identity-target requests to read the immutable target, lock the identity chain first, then lock/reload the review request, and only then perform permission checks (which may lock role assignments). Revision-target review decisions retain their existing request-first flow. The already-held identity row is reused during final lifecycle application.

Commit: `a6044d4b8607dc82c7961fb09cefffeebad1c64c`.

**Verification completed (user-provided local PostgreSQL test result, 2026-11-20):** after pulling this commit, the user ran the targeted `catalog.test_identity_lifecycle`, `catalog.test_review_workflow`, and `catalog.test_publication` test scope. Result: `Ran 47 tests in 203.529s`, `OK`. Django destroyed the disposable `test_pm_dev` test database. This verifies the targeted lifecycle, review-workflow, and publication test modules after the lock-order change. It does not constitute a rerun of the broader 248-test suite. This change is application transaction ordering only; no schema or migration change.


### Publication/lifecycle lock-order hardening — 2026-11-20

After the lifecycle/review/publication test modules passed (47 tests), a further read-only lock-order audit found that publication-group creation and publication acquired CatalogRoleAssignment locks during permission checks before locking the dependent Product/Model/Variant identity chain. Lifecycle submission uses the opposite order (identity chain before role assignments), creating a potential deadlock under concurrent publication and lifecycle operations when they contend on the same role assignment and identity.

Updated `catalog/services/publication.py`:
- Publication-group creation now validates/locks dependencies and Catalog identities before checking publish permissions.
- Group publication now locks/validates dependencies before permission checks.
- Both paths therefore acquire dependent identity locks before `CatalogRoleAssignment` locks, matching the lifecycle submission/approval order.
- No schema or migration change.

Commit: `5490bbcf9bde03b553bec902884d088af126afc3`.

**Verification pending:** run the focused Catalog publication and lifecycle/review test modules locally after pulling this commit. Do not claim this additional lock-order change is verified until that result is observed.


**Verification completed (user-provided local PostgreSQL test result, 2026-11-20):** after pulling the publication/lifecycle lock-order fix, the user reran the focused modules `catalog.test_publication`, `catalog.test_identity_lifecycle`, and `catalog.test_review_workflow`. Result:
```
Ran 47 tests in 187.471s
OK
Destroying test database for alias 'default' ('test_pm_dev')...
```
The latest publication/lifecycle lock-order change is now **LOCALLY VERIFIED** within these focused modules. The test runner destroyed the disposable `test_pm_dev` database. This is not a rerun of the broader 248-test suite; no full-suite pass is claimed. No development or production database migration was run.


### Follow-up adversarial audit — GTIN actor validation and Catalog media/relationship boundaries (2026-11-20)

A further read-only audit covered the GTIN service, ProductRelationship model/service/tests, media ingestion and rights-review wrappers, and CatalogMediaUsage model plus PostgreSQL trigger.

**GTIN actor hardening found and patched:**
- catalog.services.gtin._actor() previously required an authenticated actor with a primary key but did not reject is_active=False.
- Updated it to require an active authenticated user, consistent with the other Catalog domain services.
- Added GTINWorkflowTests.test_inactive_user_cannot_submit_gtin_change_request, asserting that an inactive requester is rejected before either a GTINIdentifier or GTINChangeRequest is created.
- Commits:
  - c13e64b35eece1b0bc9385b4357d5b1205889aca — service validation.
  - f37af1a52d6b97477c984c1c0039aee07a1333c2 — regression test.
- **Local verification pending.** Run the new test first, then the full catalog.test_gtin module if it passes. No migration or schema change.

**Additional audit observations (no code changes):**
- ProductRelationship has typed endpoint shape constraints, exact identity/revision ownership validation, canonical ordering for symmetric relationship types, stale-endpoint publication checks, PostgreSQL replacement-cycle/duplicate guards, and a concurrent reverse-replacement test. Static inspection found no new defect in this slice.
- Media ingestion checks upload byte limits and image header dimensions before decode/transform, verifies stored checksums before rights review, and compensates storage objects on transaction/commit failure. Catalog media rights review is permission-gated by its Catalog wrapper; CatalogMediaUsage's PostgreSQL trigger locks the owner revision and prevents edits after review submission or publication. Static inspection found no new defect in this slice.
- **MERGE remains a governance-only placeholder:** the review workflow supports two-person approval of a MERGE request, but no identity/revision merge execution service or merge semantics appear in the current Catalog Blueprint. Approval currently transitions the request to APPROVED; it does not perform a merge. Do not expose this as a completed merge operation until merge semantics, redirects/aliasing, relationship rewrites, historical reference handling, and audit behavior are explicitly designed and implemented.

No full-suite rerun is requested at this stage. No development/production migration, PR merge, or deployment was performed.

### Full post-hardening regression gate — passed (2026-11-20)

User-provided local PostgreSQL test result after the GTIN active-actor hardening and the preceding lifecycle/publication lock-order fixes:

```
python manage.py test catalog media_assets measurement --verbosity 2

Ran 252 tests in 1153.055s
OK
Destroying test database for alias 'default' ('test_pm_dev')...
```

**Result: all 252 tests passed.** This is the full post-fix regression gate for the current `catalog`, `media_assets`, and `measurement` test scope. It supersedes the earlier notes that deferred a full post-fix run after the initial 248-test failure. The latest GTIN module's 38-test pass is included in this broader 252-test result.

The test runner destroyed the disposable PostgreSQL test database. No development or production database migration, PR merge, or deployment was performed. The user supplied only the final test summary in this report; this entry does not independently assert the output of `manage.py check` or `makemigrations --check --dry-run`.

### Final local verification — checks, migration state, and full PostgreSQL suite (2026-11-20)

User supplied the complete local command output for:

```
python manage.py check
python manage.py makemigrations --check --dry-run
python manage.py test catalog media_assets measurement --verbosity 2
```

Observed results:
- Django system check: `System check identified no issues (0 silenced).`
- Migration state check: `No changes detected`.
- Full requested test scope: `Found 252 test(s)`; **252 tests passed in 1153.055 seconds; `OK`**.
- The test runner created `test_pm_dev`, applied the required migration graph to that disposable database (including Catalog `0001`–`0031`, Media Assets `0001`, and Measurement `0001`–`0003`), then destroyed it successfully.
- The full output includes passing PostgreSQL guard tests, the deterministic lifecycle lock-wait concurrency regression, and the ProductRelationship concurrent reverse-replacement regression.

**Final local status: GREEN.** Checks, migration drift check, and all 252 tests passed on the user's local PostgreSQL-backed test environment. This does not mean migrations were applied to the development database: the only migration execution shown was by Django's disposable test database. No PR merge or deployment was performed.


### Stage D — Typed-choice database cardinality guard (2026-11-20)

**Audit finding:** Migration `0009_attribute_value_integrity` replaced the earlier attribute-choice trigger but did not carry forward its cardinality checks. The service layer still enforced these rules, while direct PostgreSQL writes could bypass both the one-selection limit for `SINGLE_CHOICE` and `AttributeDefinitionRevision.max_choices` for `MULTIPLE_CHOICE`.

**Corrective commits on `architecture/reconciliation-v3.2`:**
- `13d4f3017baf65a298de7f3d88b911eb7349811e` — direct-PostgreSQL regression coverage for both cardinality rules.
- `14e1b471607269585edd215712eb361af8ff154e` — migration `0032_attribute_choice_cardinality_guard`.

The new PostgreSQL INSERT trigger locks the owning typed-value row before counting existing selections, serializing concurrent additions to the same value. It enforces the SINGLE_CHOICE cardinality independently of `max_choices`, and enforces any configured `max_choices` for all choice types. Existing service validation remains in place for useful application errors.

**Verification completed (user-provided local PostgreSQL result, 2026-11-20):** after pulling through commit `b6335777ceed2f8e57f560f52a2b59d4591a0b9f`, the user ran:
```bash
python manage.py test catalog.test_attribute_values --verbosity 2
```
Observed result:
```
Found 13 test(s).
...
test_concurrent_direct_inserts_cannot_exceed_max_choices ... ok

Ran 13 tests in 94.388s

OK
Destroying test database for alias 'default' ('test_pm_dev')...
```
All 13 focused tests passed on the local PostgreSQL-backed test environment. This includes direct-write enforcement for SINGLE_CHOICE and max_choices, plus the two-connection concurrency regression. Migration `catalog.0032_attribute_choice_cardinality_guard` applied successfully to the disposable test database and that database was destroyed. No development or production migration was run. This focused run does not independently re-run `manage.py check` or `makemigrations --check --dry-run`; those checks were previously observed clean before this test-only concurrency commit.

### Follow-up audit — TEXT pattern enforcement boundary (2026-11-20)

A source-level recheck corrected the earlier audit wording:

- `AttributeValueBase.clean()` validates submitted TEXT values with Python `re.fullmatch(revision.text_pattern, value)`.
- The `set_attribute_value` service calls model validation, so its normal application path enforces the pattern and rejects non-matching values.
- `AttributeDefinitionRevision.clean()` syntax-checks the pattern with Python `re.compile()`.
- The PostgreSQL trigger in `0009_attribute_value_integrity` enforces `text_min_length` and `text_max_length`, but does not evaluate `text_pattern`. A direct SQL write can therefore bypass the pattern rule.

The actual gap is database-boundary enforcement, not missing application validation. A regression test has now been added to prove that the service rejects a non-matching value and accepts a matching value.

**Commit:** `4402540e3e7f2de1e754bfbcf6e6390c777ff221` — service-level TEXT pattern regression test.

**Local verification completed (user-provided PostgreSQL result, 2026-11-20):** after pulling through commit `ad4c42ba8c781b90fdc02671cf59e68d396410e4`, the user ran `python manage.py test catalog.test_attribute_values --verbosity 2`. The focused module discovered 14 tests and completed with `Ran 14 tests in 98.627s`, `OK`. Both the new service-level TEXT pattern regression and the previously added two-connection choice-cardinality concurrency regression passed. All migrations, including `catalog.0032_attribute_choice_cardinality_guard`, applied to the disposable `test_pm_dev` database, which Django destroyed at the end. No development/production migration was run.

**Disposition:** Keep the current Python full-match behavior explicit. Do not add an ad-hoc PostgreSQL regex predicate until a portable pattern contract is defined (supported syntax, full-string semantics, escaping/Unicode behavior, and invalid-pattern rejection). No schema or migration change was made. Direct-SQL pattern enforcement remains an acknowledged limitation.


### Follow-up adversarial audit — dedicated MERGE request permission (2026-11-20)

A permission-boundary defect was found in `submit_catalog_revision`:
- The permission registry defines `catalog.merge_request` separately and grants it only through the `CATALOG_ADMIN` permission bundle.
- The service previously checked only `catalog.submit_review` for every revision action, allowing a `CATALOG_EDITOR` to submit a two-person `MERGE` request without the dedicated permission.

Corrected on `architecture/reconciliation-v3.2`:
- `6d13c231d650eaf50dffdacd49d6b58fe06d155d` — use `catalog.merge_request` for MERGE requests and retain `catalog.submit_review` for PUBLISH requests.
- `eac3fd532cfe819295d8fcca193a3d26160cfb14` — add a regression proving an Editor cannot submit MERGE and route existing two-approval MERGE workflow tests through a Catalog Admin.

**Verification pending:** the focused `catalog.test_review_workflow` module must be run locally against PostgreSQL after pulling these commits. This patch changes service authorization and tests only; no migration or database schema change. MERGE remains a governance-only placeholder: the dedicated permission now gates request submission, but no merge execution behavior is implemented or implied.


### Follow-up adversarial audit — Catalog scope/role lock-order inversion (2026-11-20)

A PostgreSQL deadlock path was found between existing-scope lookup and role grant/revocation:
- `grant_catalog_role` and `revoke_catalog_role` lock the `CatalogScope` row before locking the actor's `CatalogRoleAssignment` row(s).
- `get_or_create_catalog_scope` previously locked the actor's assignment first, then selected the existing scope `FOR UPDATE`.
- Concurrent calls by the same administrator for the same existing scope could therefore hold scope/assignment locks in opposite order.

Corrected on `architecture/reconciliation-v3.2`:
- `69041201e54cf62f09057d0b226b05d7fa72d78b` — existing-scope lookup now locks the scope before checking/locking the actor's permission assignment. For a scope that does not yet exist, authorization remains before creation; the unique scope constraint and `get_or_create` serialize competing creators.
- `2550fe6ddd25eb75295d656c800a493d683ed46a` — add a PostgreSQL `TransactionTestCase` using independent connections and `pg_stat_activity` to prove the scope lookup is blocked on the scope row before the grant proceeds, then assert both operations complete without deadlock.

**Verification pending:** run `catalog.test_governance.CatalogScopeAssignmentLockOrderTests` and the `catalog.test_governance` module locally after pulling the current branch. No schema/migration change. No development or production database migration was run.


### Follow-up adversarial audit — ProductRevision/BrandRevision publication lock inversion (2026-11-20)

A second publication lock-order inversion was identified:
- `publish_catalog_publication_group` locks all member revision rows (including a draft BrandRevision) before locking the dependent Product identity chain.
- `create_product_revision` previously locked the Product identity first and then selected the pinned BrandRevision `FOR UPDATE`.
- When a ProductRevision pinned to a draft BrandRevision is being published in a group while another ProductRevision is concurrently created against that same BrandRevision, the two transactions could hold Product and BrandRevision locks in opposite order and deadlock.

Corrected on `architecture/reconciliation-v3.2`:
- `23b9fcf3c16c90ce5277874d265768b80b4350b9` — lock the optional BrandRevision before the Product identity in `create_product_revision`, matching publication's revision-before-identity ordering.
- `cc366e6624c90900758abc51dce19b6e15d6a712` — add a PostgreSQL `TransactionTestCase` that pauses concurrent ProductRevision creation at the BrandRevision lock while publication proceeds to the Product identity lock.
- `626b84be4b0f5149ef920928c39b5ec6a1b21c6e` — complete the concurrency test imports.

**Verification pending:** run `catalog.test_publication.ProductRevisionPublicationLockOrderTests` and then `catalog.test_publication` locally after pulling the branch. No schema/migration change. No development or production database migration was run.


### Integration security gate — draft-writing services are not yet authorization boundaries (2026-11-20)

Read-only route/service audit found that the Catalog app currently has no `views.py`, `admin.py`, or Catalog URL routes, and `FreshMarket/urls.py` does not expose Catalog endpoints. The exported `catalog.services` package nevertheless exposes several draft-writing functions (for example, Product/Model/Variant revision creation, attribute/brand/package revision creation, attribute-value writes, and ProductRelationship revision creation) that validate domain integrity but do not themselves check a Catalog role permission. Some accept `actor=None`.

This is **not currently an externally reachable HTTP authorization bypass**, because no Catalog UI/API route is wired. It is an integration blocker: do not expose these functions directly from a view, API, admin action, or task without an explicit service-boundary authorization layer. Before Catalog endpoints are introduced, define the permission mapping for each write operation (including category/entity scope resolution and actor requirements) and enforce it at the callable application-service boundary. Do not retrofit broad checks into low-level internal helpers without first separating trusted internal composition from authorized entrypoints; current tests and internal workflows intentionally use some of these helpers as building blocks.

No code change or schema change was made for this observation. The existing `submit_catalog_revision`, lifecycle, publication, role-management, and media wrappers continue to enforce their own explicit permission checks.


### Follow-up adversarial audit — Catalog permission registry INSERT bypass (2026-11-20)

A database-boundary gap was found in migration `0020_catalog_scope_assignment_guards`:
- Permission registry and role-permission bundle triggers rejected UPDATE and DELETE, but did not reject INSERT.
- A direct database INSERT could therefore add a new permission or bind an existing powerful permission (for example, `catalog.publish`) to `CATALOG_EDITOR`, despite the registry being documented as immutable until a controlled versioned migration.

Corrected on `architecture/reconciliation-v3.2`:
- `76074873a86ead60b7372a4916addff45dd2bf2b` — migration `0033_freeze_permission_registry_inserts` extends both immutable triggers to reject INSERT as well as UPDATE/DELETE. Its reverse restores the previous trigger event scope.
- `7307a246cd947e05ef2950eef9729d41040d515c` — extend the direct-SQL governance regression to prove new permission rows and new role-permission bindings are rejected.

Migration `0031` had already installed the Catalog Editor media permission before this new guard; no existing migration needs to insert registry rows after `0033`. Future permission-bundle changes must be explicit versioned migrations that deliberately manage the guard within the migration transaction.

**Verification pending:** run the focused `catalog.test_governance` module and confirm `makemigrations --check --dry-run` after pulling. This adds one schema-level trigger migration; do not apply it to the development/production database. Django's test runner may apply it only to its disposable PostgreSQL test database.


**Related authorization boundary retained for follow-up:** `CatalogRoleAssignment` database guards currently make assignment identity immutable and enforce append-only revocation, but the PostgreSQL trigger does not independently authorize INSERT. The supported production path is `grant_catalog_role` (scope-aware permission check, row locks, and audit/outbox) or the explicit superuser-only bootstrap command. Because Catalog has no public route/admin surface yet, no exposed endpoint currently bypasses that service. Do not add a role-assignment creation endpoint or use direct ORM/bulk/raw INSERT outside those controlled paths; if stronger database-level actor enforcement is required, it needs an explicit DB execution-context/privilege design rather than a superficial trigger.


### Verification follow-up — focused governance/publication suite (2026-11-20)

The user's first local run after the lock-order and permission-registry changes completed `check` and `makemigrations --check --dry-run` successfully, but 3 of 51 tests errored (48 passed):
1. Two MERGE workflow tests attempted to submit a sensitive MERGE request as the ordinary Editor, although the new `catalog.merge_request` permission correctly rejects that actor. The tests now submit those positive-path MERGE cases as the already-authorized Catalog Admin; the explicit Editor-denial regression remains unchanged.
2. The publication concurrency fixture restores canonical permission rows after `TransactionTestCase` flushes. The initial INSERT guard rejected this legitimate restoration. The migration trigger now permits INSERT only for the fixed, versioned canonical permission vocabulary and exact role bundles; arbitrary permission codes and privilege-escalating role bindings remain rejected. This avoids a caller-settable database bypass flag. Reverse SQL restores the prior UPDATE/DELETE-only guard behavior. The fixture helper continues to restore only the canonical registry/bundles.

Corrective commits:
- `426fbe745ac0ca82f6bb2d75c8db96690eedf330` — use the authorized Admin actor for the two positive MERGE workflow tests.
- `6433d085d43b137701b752a866fe351535d54e25` — constrain database INSERT exceptions to canonical permission and role-bundle definitions.
- `073406b2fed49a015d8d8261a586619dca8c9067` — align the test fixture restoration with the canonical DB whitelist.

**Verification pending:** rerun `check`, `makemigrations --check --dry-run`, and the same 51-test focused suite. No development or production migration was applied; the prior test database was disposable and destroyed normally.


### Stage D verification — review, governance, and publication regression gate (2026-11-21)

**Observed user-provided local PostgreSQL result on the target branch:**

Commands:
```bash
python manage.py check
python manage.py makemigrations --check --dry-run
python manage.py test \
    catalog.test_review_workflow \
    catalog.test_governance \
    catalog.test_publication \
    --verbosity 2
git status --short
```

Results:
- `python manage.py check`: **clean**; no system-check issues.
- `makemigrations --check --dry-run`: **No changes detected**.
- Django discovered and ran **51 tests** across Review Workflow, Governance, and Publication; **all 51 passed** in 168.710 seconds.
- The previously problematic Product revision creation / Brand publication lock-order concurrency regression passed.
- Django applied migrations to the disposable `test_pm_dev` test database and destroyed it after the run.
- `git status --short` produced no output, indicating a clean working tree at the time of the report.
- No migration was applied to the development or production database.

**Classification:** this 51-test scope is **LOCALLY VERIFIED**. This result does not claim that the full 248-test Catalog/Media/Measurement suite has been rerun after its earlier corrective patches.

**Next action:** continue read-only reconciliation against the approved Blueprint, Decision Log, Acceptance Test Matrix, and Architecture Decision Queue. Do not begin another implementation feature or schema change without satisfying the recorded implementation stop line and obtaining the required separate approval. PR #4 remains Draft and unmerged.


### Stage D — Catalog service authorization boundary hardening (2026-11-21)

**Implementation status:** implemented remotely; local verification pending.

The Catalog write-service boundary is being hardened so exported service operations cannot rely on an optional actor or an eventual HTTP-layer check.

Implemented in this increment:
- Added require_catalog_permission(...) to the central Catalog authorization service. It is deny-by-default and locks the matching role-assignment row while authorizing.
- Added catalog.edit_draft enforcement to the core revision/identity write services in catalog/services/revisions.py.
- Category-scoped writes use the exact Category/CategoryRevision or exact ProductRevision context available to the operation rather than silently granting global authority.
- Identity creation operations without a safe category context remain global-permission operations rather than guessing a category from mutable/current state.
- Existing atomic boundaries and lock-order hardening are preserved.

This increment intentionally does not yet claim the entire service surface is authorized. Remaining Stage D work covers:
1. attribute-value writes;
2. Brand and VariantPackage writes;
3. ProductRelationship endpoint-scope authorization;
4. GTIN request/review authorization;
5. internal audit primitive exposure;
6. focused positive/negative authorization tests, including category-scope isolation.

**Verification gate:** no local test result is claimed yet for this increment. Do not mark Stage D locally verified until the focused authorization tests and the existing affected Catalog tests pass on PostgreSQL. No development/production migration is required or authorized for this stage.


### Stage D continuation — service-surface authorization and audit boundary (2026-11-21)

Implemented remotely:
- Attribute-value mutation services now require catalog.edit_draft on the exact owning ProductRevision/ProductModelRevision/ProductVariantRevision.
- Brand creation/revision/alias writes now require catalog.edit_draft.
- VariantPackage and PackageType writes now require catalog.edit_draft; package-revision writes authorize against the exact parent ProductVariantRevision rather than the mutable VariantPackage identity.
- ProductRelationship draft creation now requires catalog.edit_draft on both exact source and target revisions.
- GTIN request operations now require catalog.edit_draft on the exact parent ProductVariantRevision(s); reassignment requires both source and target scopes.
- GTIN approval/rejection now requires catalog.review, and approval additionally requires catalog.approve, on every involved exact parent VariantRevision; the existing requester/reviewer separation remains enforced.
- The low-level audit event primitive is no longer exported from catalog.services.__init__; internal service modules retain direct access. This prevents it from becoming an accidental public write API.

**Remaining:** focused authorization regression tests and a final service-surface review for actorless/optional write entry points. Stage D remains NOT LOCALLY VERIFIED until those tests pass on PostgreSQL.


### Stage D continuation — authorization regression coverage (2026-11-21)

Added focused regression coverage in `catalog/test_service_authorization.py` for:
- actor-required/default-deny behavior on Catalog identity creation;
- category-scoped Editor isolation between an assigned Category scope and an unrelated Category scope.

Existing Catalog service tests were aligned to provide governed actors to the newly protected write services; no test-only authorization bypass was introduced.

The adversarial source review then corrected two revision-service authorization-context ordering defects in `catalog/services/revisions.py`; the exact `ProductRevision` is now loaded before permission evaluation in both protected ModelRevision and VariantRevision creation paths.

**Current implementation status:** all Stage D service-authorization increments recorded in this document are implemented remotely on `architecture/reconciliation-v3.2`. The remaining gate is local PostgreSQL verification of the complete focused authorization surface. No development/production migration is required or authorized for this stage.


### Stage D adversarial source review — authorization context ordering correction (2026-11-21)

A source-level recheck of the newly protected revision services found two ordering defects that would have failed before the permission check could evaluate its intended exact revision context:
- `create_product_model_revision` referenced `product_revision` before loading it.
- `create_product_variant_revision` likewise referenced `product_revision` before loading it.

Corrected remotely on `architecture/reconciliation-v3.2`:
- `351c8103f7b924efb55c0f28c51180b40eab4e8b` — load the exact `ProductRevision` before the authorization check in both services.

This is a code-ordering correction only; no migration/schema change. The next local gate must exercise these protected revision-creation paths on PostgreSQL, together with the existing focused Stage D suites. Stage D remains **NOT LOCALLY VERIFIED** until that gate passes.

The same review found no separate relationship update/replace/delete service: the current public relationship write surface is `create_product_relationship_revision`, so its dual exact-endpoint scope check is the relevant authorization boundary for the present implementation.


## Stage D continuation — VariantPackage scope inheritance — 2026-11-21

A source-level authorization review found one remaining scope-model defect in the VariantPackage surface: VariantPackage and VariantPackageRevision authorization previously resolved only to the package identity, with no inherited category context. This could make a package revision authorization fail closed for category-scoped editors even when the parent ProductVariantRevision belongs to their assigned category, while also failing to express the approved rule that package authorization inherits the exact parent VariantRevision/category scope.

Remediation on architecture/reconciliation-v3.2:
- catalog/services/authorization.py now derives VariantPackage category scope through its parent ProductVariant → current published ProductVariantRevision → ProductRevision → CategoryRevision chain.
- VariantPackageRevision now derives category scope through its exact ProductVariantRevision → ProductRevision → CategoryRevision chain.
- Added focused regression coverage proving that a category-scoped editor can create the VariantPackage in its assigned parent-Variant category, while an editor assigned only to an unrelated category is denied both for the package identity and for its VariantPackageRevision.

This is a remote implementation increment only. The focused PostgreSQL verification gate remains pending; no migration was added or authorized.


## Documentation reconciliation — acceptance matrix — 2026-11-21

`CATALOG_COMMERCE_ACCEPTANCE_TEST_MATRIX_v1.md` was reconciled with current evidence. The historical 14-failure statement is now explicitly treated as an old snapshot rather than current baseline evidence; the matrix now points to the implementation-status record for executed-vs-unexecuted verification. The Stage D authorization increment is recorded as having focused regression coverage in code, while its PostgreSQL execution remains pending.

## Category authority architecture decision — 2026-11-21

A read-only source audit confirmed that current Product category is presently inferred from `current_published_revision` → `ProductRevision.category_revision`; Product identity itself has no Category FK. ProductModel, ProductVariant, and VariantPackage authorization also inherit category through their published revision chain. This leaves draft-only Product identities without a category scope and allows an ordinary ProductRevision to point at a different CategoryRevision without a dedicated source/destination transfer workflow.

Approved architecture decision:
- `CATALOG_IDENTITY_CATEGORY_AUTHORITY_DECISION_v1.md` — Product identity owns the authoritative current Category; ProductRevision retains an immutable historical CategoryRevision pin; category reassignment is a distinct two-sided governed operation with append-only history.
- `CATALOG_GOVERNANCE_PROTECTED_OPERATION_CONTRACT_v1.md` now references this decision and no longer treats draft-only category resolution as an open policy question.

**Implementation status: NOT IMPLEMENTED.** No model, migration, application code, database, or test was changed or executed for this decision. Required next work is a complete creation-path/data-backfill inventory, category-transfer request/approval contract, PostgreSQL signed-operation design, then staged implementation and verification. Existing products without published revisions must be backfilled only from unambiguous evidence; ambiguous identities require explicit quarantine/resolution, never arbitrary latest-draft selection. This decision does not authorize a development/production migration, merge, or deployment.


## Product category creation and backfill audit — 2026-11-21

Completed source-level audit and recorded in `CATALOG_PRODUCT_CATEGORY_CREATION_AND_BACKFILL_AUDIT_v1.md`.

Confirmed findings:
- Product identity has no Category FK today; category authority is inferred from the current published ProductRevision chain.
- `create_product()` currently creates a category-less Product identity.
- `create_product_revision()` accepts a caller-selected CategoryRevision and does not compare it with an identity-level Product category (none exists today). This is the exact implicit-transfer path that must be closed.
- ProductModel, ProductVariant, and VariantPackage authorization currently derive category through published revision pointers, leaving draft-only Product identities without a stable category scope.
- Direct ORM Product/ProductRevision construction was found in several Catalog tests. Catalog currently has no public views/admin/routes; repository-wide production-writer inventory remains a required pre-implementation check.
- No live database was queried; row counts and actual backfill classification remain unknown.

The audit defines the read-only PostgreSQL inventory, deterministic backfill classes, quarantine rules, category-transfer workflow baseline, security/lock-order requirements, and staged implementation sequence.

**Status:** source-level audit completed; live-data inventory NOT RUN; category authority/transfer implementation NOT IMPLEMENTED. No code, migration, database row, role/scope, or live environment was changed. No migration, merge, or deployment is authorized by this entry.

**Superseding implementation note (2026-11-22):** The bullets above are a historical snapshot from 2026-11-21, not the current branch state. Subsequent branch work added identity-level `Product.category`, the Product-category assignment history table and INITIAL trigger, and changed `create_product()` to require a Category. The signed `PRODUCT_CREATE` work described later in this status is the next write-boundary step. This note describes repository code/migration state only; it does not claim that any migration was applied to a live database.


### Category authority follow-through — creation/backfill and transfer contract — 2026-11-21

Additional architecture work completed:
- `CATALOG_PRODUCT_CATEGORY_CREATION_AND_BACKFILL_AUDIT_v1.md` records the source-level Product writer inventory, the category-less `create_product()` path, the revision-level implicit reclassification path, repository-wide tracked-Python scan results, deterministic backfill classes, quarantine rules, and staged implementation gates.
- `CATALOG_GOVERNANCE_PROTECTED_OPERATION_CONTRACT_v1.md` now specifies the Product Category transfer operation: separate transfer aggregate, exact source/target CATEGORY-scoped CATALOG_ADMIN approvals, two distinct reviewers, requester separation, stale-source rejection, Product serialization, append-only history, and atomic Audit/Outbox effects.
- GLOBAL CATALOG_ADMIN authority is explicitly not a substitute for either category-side approval in the ordinary transfer workflow. Emergency override, if ever needed, must be a separate governed operation.

**Evidence boundary:** this remains a source-level design audit. No live Product rows were queried and no backfill class counts are claimed. The PostgreSQL inventory has not been run. No application code, migration, database row, scope, role assignment, or live environment was changed.

### CI verification — isolated PostgreSQL baseline

Added `.github/workflows/catalog-postgres-tests.yml` (commit `5581476`) to run Django checks, migration-state check, and Catalog + Measurement tests against a disposable PostgreSQL 18 service. The first run is `44898514713`; at the latest status check, setup, dependency installation, `manage.py check`, and `makemigrations --check --dry-run` had passed, while the Catalog/Measurement test step was still running. No test-suite result is claimed until the run completes.

## Product category inventory utility — 2026-11-21

**Implemented on `architecture/reconciliation-v3.2`:**
- `catalog/management/commands/inventory_product_categories.py` provides `inventory_product_categories`.
- PostgreSQL-only and fail-closed; refuses to run inside an existing transaction.
- Opens a transaction and makes `SET TRANSACTION READ ONLY` its first SQL statement after `BEGIN`; all inventory reads happen inside that transaction.
- Supports JSON (default) and CSV output, stdout or an optional local output path.
- Reports Product IDs, current pointer, ProductRevision IDs/statuses, CategoryRevision IDs/statuses, Category IDs, per-product classification/reason, and snapshot/database-alias metadata. It does not export user/actor fields, credentials, or free-text product content.
- Classification is conservative:
  - **A:** current ProductRevision pointer is valid and published, its CategoryRevision is published, and that Category identity has a valid current published revision.
  - **B:** no current ProductRevision pointer, and all ProductRevisions consistently identify exactly one Category identity.
  - **C:** no evidence, conflicting Category identities, invalid current pointer, or invalid category publication pointer. No arbitrary revision selection.
- Added pure classification tests and a non-PostgreSQL refusal test in `catalog/test_category_inventory.py`.

**Safety boundary:** The command has not been executed against any local, Codespace, staging, or production database. No database rows, schema, migrations, or application write paths were changed. Its report is diagnostic only; it does not perform backfill or approve any Category transfer.

**Verification (latest observation, 2026-11-21):**
- Earlier runs `44898514713`, `44899276305`, `44899294258`, and `44899308373` were cancelled as newer commits superseded them; these are not test failures.
- Current PostgreSQL workflow run: `44899343551`, testing code commit `1945e9648b6c97e9314804a151c25932cf11e59c`. Job `django-postgres-tests` is still `in_progress`; PostgreSQL container initialization was in progress at last inspection.
- The latest branch HEAD is documentation-only commit `a6d47dce7f56d06bbe4c316841c512424cf1aafc`, which records this utility and does not alter the code under test.
- No local test result is claimed.

**Next gate:** obtain a completed PostgreSQL CI run, correct any failures, then ask for one explicit local/Codespace command execution to generate the real inventory report. Review Class A/B/C counts and every Class C reason before designing the schema migration/backfill. Do not make Product.category non-null or run a backfill before that review.



### Product category inventory — PostgreSQL CI result and integration coverage — 2026-11-21

The PostgreSQL 18 GitHub Actions run `44900456300` completed successfully against commit `932b576d85892f5ad1fcfe3054821e8da9c5474a`:
- `python manage.py check`: passed.
- `python manage.py makemigrations --check --dry-run`: passed.
- Catalog + Measurement test suites: **265 tests passed** in 719.858 seconds.
- The inventory classification adversarial tests were included in that run.
- This is remote disposable-PostgreSQL CI evidence; it is not a local/Codespace live-database inventory execution.

After that run, added `ProductCategoryInventoryPostgreSQLIntegrationTests` in `catalog/test_category_inventory.py`. It creates a Product with no revisions in the disposable test database, invokes the real management command, parses the JSON report, asserts Class C/no-evidence classification and row preservation, and captures SQL to assert `SET TRANSACTION READ ONLY` is the first statement issued inside the command's transaction.

**Verification status of the new integration test:** committed on the branch in `41baab42132fba4e95e037054f656de7dfacc9d7`; it was added after run `44900456300` and is therefore awaiting a fresh PostgreSQL CI execution. Do not count it as tested yet.

The inventory command remains unexecuted against the user's local/Codespace/staging/production database. No live data counts, schema changes, migrations, or backfill are claimed.


### Category transfer — hierarchy concurrency source audit — 2026-11-21

The transfer contract now formalizes target leaf eligibility and its concurrency boundary:
- A current child is determined from another Category identity's current published CategoryRevision; compare `parent_revision.category_id` with the target Category identity, not the exact parent revision ID, because immutable historical pins may point to an older revision of the same parent.
- Malformed current pointers or published Category identities with no current pointer make the hierarchy state unprovable and block leaf decisions. Draft-only identities with no published revisions are not current children.
- Transfer commit must revalidate under locks; submission-time leaf eligibility is not sufficient.
- The signed event registry now reserves a dedicated `catalog.productcategorytransfer` aggregate and exact submitted/source-approved/target-approved/rejected/committed event schemas.

**Concrete source gap found:** current `create_category_revision()` locks the child Category identity but does not lock the parent Category identity referenced by `parent_revision_id`. Current publication dependency validation checks the pinned parent revision's status but does not lock the parent Category identity as a hierarchy serialization point. Therefore the new leaf/transfer concurrency contract is **not yet implemented**. Before transfer code is written, the parent-edge creation and publication paths must be updated under a reviewed lock protocol; direct ORM/SQL bypass must also be closed. The current publication order remains revision rows before identity rows, and ProductRevision creation remains BrandRevision → Product identity; the transfer protocol must not introduce an inverse wait cycle.

No Category transfer code, migration, or database change was made by this audit.

### Current PostgreSQL CI after inventory integration test addition

Run `44901452288` tests commit `41baab42132fba4e95e037054f656de7dfacc9d7`, which adds the real PostgreSQL management-command integration test. At the latest status check it remained `in_progress` in the Catalog/Measurement test step. The prior run `44900456300` succeeded with **265 tests** in 719.858 seconds, but did not include the new integration test. Do not claim the new test passed until run `44901452288` completes.


### Category hierarchy serialization — implementation added — 2026-11-21

The source-audit gap has been addressed in the branch (pending the current Catalog/Measurement PostgreSQL CI run):

- `create_category_revision()` now discovers the exact parent Category identity, locks the child + parent Category identities in ascending stable PK order, re-reads the pinned parent revision after acquiring locks, and rejects an owner change requiring a retry.
- `publish_catalog_publication_group()` still locks all member revision rows first; it now then locks every Category identity referenced by each CategoryRevision and its exact parent revision, in stable PK order, before changing current-published pointers.
- Migration `0035_category_parent_edge_serialization` installs a PostgreSQL trigger that independently locks old/new child and parent Category identities in stable order for direct INSERT/UPDATE parent-edge writes and rejects cycles in the revision-pinned parent chain.
- Added PostgreSQL-backed tests for direct-SQL cycle rejection and for publication acquiring Category identity locks before changing the current pointer.
- The trigger migration was successfully applied in the disposable PostgreSQL privilege-boundary workflow `44902063742`; that workflow proves migration application, not the new hierarchy tests.

The test workflow for current code is `44902132579`, testing commit `25d8b57801ba4cce63391fbce75deeaa11e2066d`. At the latest check it was still in progress during runner/container initialization. The previous inventory integration run `44901452288` was cancelled when newer commits superseded it; its cancellation is not a test failure. The earlier Catalog/Measurement run `44900456300` remains the last completed full suite (265 passed), but it predates the inventory integration test and hierarchy serialization changes.

No live database migration has been run. Migration 0035 exists only in the repository and was applied only in disposable CI.


### Category lock-order refinement and concurrency test — 2026-11-21

A second lock-order review found that relationship publication can lock Product-family identities during dependency validation. The Category identity locks have therefore been moved to the correct point: after PublicationGroup/ReviewRequest/member revision locks, but **before** dependency validation can lock relationship endpoint revisions and Product-family identities. The resulting order is documented in the protected-operation contract and is compatible with the intended future transfer order (Category identities → Product identity → transfer aggregate → exact authority assignments).

Additional PostgreSQL tests now cover:
- Direct SQL attempts to create a Category parent cycle are rejected by migration 0035's database trigger and rolled back.
- Category publication locks the affected child/parent Category identities before updating the Category current-published pointer.
- A child CategoryRevision creation on a separate database connection blocks while the referenced parent Category identity is locked, then completes after that lock is released.

Latest code-test workflow: `44902429619`, commit `d59349816521c30c0dbe52443a5aad91cbbf2478`; it was pending at the latest check. The earlier run `44902330249` was superseded by this commit and should not be used as final verification. The migration-only disposable PostgreSQL proof `44902063742` successfully applied migration 0035 and completed its separate privilege-boundary checks; it does not include the Catalog test suite.

**Remaining caution:** the category parent-edge trigger enforces locking/cycle checks for direct INSERT/UPDATE parent-edge writes, while the application publication service enforces the matching lock order for current-pointer changes. The broader Catalog least-privilege database boundary and a dedicated PostgreSQL verifier for category transfer/current-pointer writes remain separate readiness work; no claim is made that the future transfer operation is implemented or production-authorized.


The transfer workflow lock order has also been normalized across Submission, Decision, and Commit: read immutable IDs optimistically, lock source/target Category identities in ascending PK order, lock Product, then re-read/lock the transfer aggregate and exact authority assignments. This avoids a Product→Category inversion against publication and the future Category→Product transfer serialization boundary. ProductRevision creation continues to lock BrandRevision before Product and must validate category membership without taking Category locks after Product.

### Publication-time Category serialization correction — 2026-11-21

A fresh adversarial review of the actual publish_catalog_publication_group() body found that the Category identity lock block existed in create_catalog_publication_group() but was absent from the final publication transaction. The earlier lock-order note therefore overstated the protection at commit time.

Corrected on this branch:
- Commit c1afcbf57b8d1c5254aecc554b12d4bceac64d1f adds stable-PK locking of every Category identity represented by a CategoryRevision being published and each pinned parent Category identity.
- The locks are acquired after PublicationGroup/member/review/revision locks and before _validate_dependencies(), which can acquire Product-family identity locks.
- The existing PostgreSQL-backed test CategoryHierarchySerializationTests.test_category_publication_locks_child_and_parent_identities_before_pointer_update captures SQL and asserts that Category identity locks precede the current-pointer update. This test now exercises the corrected publication path.

**Verification:** code change was read back from GitHub. Fresh full PostgreSQL CI run 44903600893 is pending against commit c1afcbf57b8d1c5254aecc554b12d4bceac64d1f; no passing result is claimed yet. The prior run 44902550421 tests the pre-correction commit and cannot verify this fix.

**Boundary:** this correction serializes the application publication path and retains the migration 0027 database guard requiring an exact approved PublicationGroup context for Category current-pointer changes. It does not close the broader Runtime database least-privilege/signed-verifier gap identified in CATALOG_PROTECTED_WRITE_PATH_AUDIT_v2.md; do not treat a caller-settable transaction GUC as a cryptographic authorization credential. No live database, migration, backfill, merge, or deployment was performed.


### PostgreSQL CI correction — hierarchy concurrency test import (2026-11-21)

- Completed run `44903600893` tested commit `c1afcbf57b8d1c5254aecc554b12d4bceac64d1f`: Django system checks and migration-drift check passed; **269 tests ran, with 1 error**.
- The sole failure was `catalog.test_publication.CategoryParentEdgeLockConcurrencyTests.test_child_revision_waits_for_parent_category_identity_lock`: `NameError: CategoryRevision is not defined` at the test's ORM query. This was a missing test import, not a reported lock/concurrency assertion failure.
- Corrected `catalog/test_publication.py` by importing `CategoryRevision`; commit: `7704dd2ea16d42ee1bfe37a72f9e5cbb10e7f144`. GitHub read-back confirms the import is present.
- New PostgreSQL workflow run `44904648301` was automatically triggered for that commit and is currently `in_progress`. No success is claimed until its completed job logs are inspected.
- Under the agreed testing policy, the failing test is the targeted correction. The push workflow currently runs the full Catalog/Measurement suite automatically; this run is therefore also the milestone regression attempt, not a manually repeated run. Future workflow refinement may add explicit focused-test dispatch, but no redundant run should be started while this run is active.


### Product Category identity — current source-level audit confirmation (2026-11-21)

The follow-up source inspection confirms the identity-level category gap and identifies the exact application seams; this is still a design/audit result, not an implemented schema change:

- `catalog/models/identity.py::Product` currently has no `category` FK. Category exists as a separate identity with its own current published revision pointer.
- `catalog/services/revisions.py::create_product()` currently creates a category-less Product. Its signature must become category-aware and reject missing/ineligible categories for every new Product.
- `create_product_revision()` locks the Product, then accepts a caller-selected `category_revision_id` without comparing its Category identity to an authoritative Product.category (which does not yet exist). After the schema change it must reject any CategoryRevision whose `category_id` differs from the locked Product.category; mismatch must never transfer the Product.
- `catalog/services/authorization.py::_catalog_object_scope()` currently derives Product category from `current_published_revision -> category_revision`; ProductModel and ProductVariant similarly derive category through their current published revision chains, and VariantPackage derives through its parent Variant. A draft-only Product therefore has no category scope. These current-authorization paths must move to the owning Product.category identity, including descendant identities; historical revision pins remain immutable provenance and must not silently move current authorization.
- Direct ORM Product fixture creation exists in `catalog/test_publication.py`, `test_gtin.py`, `test_identity_lifecycle.py`, `test_service_authorization.py`, `test_relationships.py`, `test_variant_packages.py`, and `test_measurement_pins.py`. These fixtures will need explicit Category identities when service/model invariants are introduced. The existing Product creation service is not imported by the legacy Commerce apps according to the earlier repository-wide audit; the current Catalog management commands are inventory and privileged bootstrap only.
- The existing read-only inventory command remains the mandatory data gate. Do not infer actual A/B/C counts from fixtures or source inspection. After the command's PostgreSQL CI run passes, obtain a user-run read-only inventory from the actual local development database, inspect every Class C reason, and only then finalize staged expand/backfill/quarantine/contract migrations.

**Implementation remains intentionally blocked on the actual data inventory and on closing/reviewing the signed database write boundary.** No Product.category migration, backfill, or transfer implementation has been applied.


### Inventory command preflight gap found during final audit — pending correction

A comparison of `inventory_product_categories.py` against the approved backfill audit checklist found one remaining reporting gap: the command validates Product/Category current pointers and revision evidence, but it does not yet calculate/report whether the candidate Category identity is a valid current leaf, nor explicitly expose draft-revision category disagreement as a conflict field. The audit checklist requires non-leaf/current-hierarchy anomalies to be visible before any backfill decision. Therefore:

- Do not ask the user to run the current inventory command yet, even after the current CI run passes.
- Extend the read-only report and tests to include current-leaf eligibility, fail-closed handling of malformed published Category pointers/hierarchy evidence, and an explicit flag/list for ProductRevision category disagreement (without letting draft evidence override a valid current published pointer).
- Preserve the command's PostgreSQL-only, first-statement READ ONLY, sanitized-error, no-mutation contract.
- Run targeted inventory classification/integration tests first; include the command in the next full PostgreSQL Catalog/Measurement regression before requesting the local report.


### Category inventory hardening and CategoryRevision ownership — implementation batch

- Inventory leaf eligibility is now unknown (null) when the candidate is absent or the complete current Category hierarchy is malformed; backfill remains fail-closed.
- Current hierarchy analysis detects cycles and reports deterministic malformed-category reason codes.
- Inventory uses PostgreSQL REPEATABLE READ, READ ONLY as its first transaction statement, so Product and Category hierarchy reads share one MVCC snapshot.
- JSON report schema version is 2; CSV list/dict evidence is represented as JSON.
- Django clean()/save() checks now reject CategoryRevision owner reassignment for Draft and Published revisions. PostgreSQL already enforced this invariant through the trigger installed by migration 0002; PostgreSQL tests cover model save, QuerySet.update, and raw SQL. No duplicate migration was added.
- Targeted coverage added for cycles, unknown leaf status, reason codes, and owner immutability.
- CI supports targeted labels and explicit full regression; the in-flight workflow is not cancelled by a newer push.
- Prior run 44905839754 tested SHA 74eb84ad86fc909ee9dd9b5df28c99ff6fc94c3a: 277 tests ran, with one failure in test_malformed_category_hierarchy_fails_backfill_closed (False returned instead of None). This batch corrects that failure; it is not a passing run.
- No new migration is required for CategoryRevision owner immutability: migration 0002 already installs the database trigger. No local/production migration, inventory, or backfill has been run.


### PostgreSQL targeted verification — 2026-11-21

- Commit c760ced4491052e1c540b6a6a74c705cd3f41bf2 passed the targeted PostgreSQL run 44907630101: Django checks passed, migration drift check passed, and all 22 tests in catalog.test_category_inventory passed, including the cycle, malformed-hierarchy, REPEATABLE READ/READ ONLY integration, and CSV JSON serialization checks.
- The CategoryRevision owner immutability model-save, QuerySet.update, and raw-SQL tests each passed in the targeted publication test execution recorded in run 44907500834. That run as a whole was unsuccessful because it still contained the earlier inventory diagnostics KeyError; do not count it as a clean combined pass.
- The disposable PostgreSQL privilege-proof workflow for c760ced4491052e1c540b6a6a74c705cd3f41bf2 completed successfully (run 44907630034), including application of the repository migrations in the disposable proof database.
- The full Catalog + Measurement regression has not yet been run successfully against this exact HEAD. It is the next verification gate.


### PublicationGroup database-context GUC — security boundary remains open

- Migration 0027 uses the transaction-local pinmarket.catalog_publication_group_id setting as a selector for revision publication and current-pointer trigger checks.
- The setting is caller-settable. Matching an approved DRAFT PublicationGroup/member proves only that the selected request is eligible under the trigger's narrow consistency check; it does not prove the trusted publication service ran or that its dependency/permission validation and Audit/Outbox side effects occurred.
- The existing negative relationship test uses the GUC with invalid NULL publisher metadata; it is not a valid-metadata spoof-resistance test.
- The protected-write audit now records this as an explicit production blocker. Direct Runtime DML must be revoked and the complete publication operation must move behind the signed verifier before the database boundary can be considered secure.
- No production privilege change or signed publication verifier was implemented in this documentation update.


### Product Category Inventory — schema v4 PostgreSQL verification (2026-11-21)

**Verified commit:** `5519293a26c9b003c377afe62e9887895f709db7`  
**GitHub Actions run:** `44911353051` — completed successfully.

Verification on disposable PostgreSQL 18:
- `python manage.py check`: passed.
- `python manage.py makemigrations --check --dry-run`: passed; no model/migration drift.
- Targeted tests `catalog.test_category_inventory` and `catalog.test_category_inventory_postgres`: passed.
- Full `python manage.py test catalog measurement --verbosity 2`: **286 tests passed** in 572.312 seconds.

Inventory report schema v4 now covers:
- Conservative Product classification A/B/C and deterministic reason codes.
- Current Category pointer, hierarchy cycle/integrity, and leaf eligibility; unknown hierarchy state fails closed.
- Exact CategoryRevision pins, current-published-version drift, and cross-Category identity disagreement without rewriting historical pins.
- ProductModelRevision → Product, ProductVariantRevision → Product/Model, and VariantPackageRevision → Variant/Product revision-chain integrity.
- Affected Product identities receive explicit backfill-block reasons; classification evidence remains visible.
- PostgreSQL-only execution in one `REPEATABLE READ, READ ONLY` transaction, with `SET TRANSACTION` as the first SQL statement; JSON and CSV outputs remain diagnostic-only.

The PostgreSQL integration fixture now creates its own MeasurementDimension, MeasurementUnit revision, and SaleUnit through the Measurement service. It no longer depends on migration-seeded rows surviving TransactionTestCase flushes.

**Important boundary:** this verifies the command and its schema against disposable CI PostgreSQL only. The command has **not** been run against the user's development database. No Product.category migration, live-data backfill, production write, merge, or deployment has occurred.

**Next gate:** prepare and request one read-only inventory execution against the local development PostgreSQL database. Review every A/B/C result and all relationship/hierarchy anomalies before designing any Product.category expand/backfill/quarantine migration. Product identity-level Category FK, category-aware Product creation/authorization, and the independent Category Transfer workflow remain unimplemented. The signed PostgreSQL write boundary also remains a separate security blocker; the proof-only HMAC result must not be represented as asymmetric key separation.


### Signed PostgreSQL governance proof — role mutation increment (2026-11-21)

**Implementation commit:** `6bc6f05ee7fdb2a6503d1604ed5b42760f6a84fb` (signed role command concurrency coverage and operation dispatch hardening).  
**Proof workflow:** GitHub Actions run `44936911536` — **SUCCESS**, PostgreSQL 18.7 / pgsodium 3.1.11.  
**Evidence:** [workflow run](https://github.com/reza-bagheri66/PM/actions/runs/44936911536).

The disposable PostgreSQL proof now connects signed `ROLE_GRANT` and `ROLE_REVOKE` commands through the fixed `consume_signed_command(envelope_bytes, signature_bytes)` API to current database authorization re-evaluation, protected assignment mutation, Audit append, Outbox append, and durable replay outcome in one transaction.

Verified in the successful run:
- 17 Python codec/payload tests passed; PostgreSQL canonical parsing and Ed25519 signature checks passed.
- Nine command reservations, nine nonce reservations, and nine durable outcomes were consistent.
- Five signed role mutations committed with exactly five paired Audit/Outbox events and outcome linkage.
- Exact retry returned the same durable outcome without repeating the mutation or duplicating events.
- Two independent PostgreSQL sessions racing the same signed role grant produced one mutation and one exact replay response.
- Failure injection after mutation, after Audit, and after Outbox rolled back the whole transaction.
- A newly signed grant was rejected after the database permission authority was revoked.
- Runtime was restricted to the atomic consume API and could not directly read protected authority/replay/Audit/Outbox tables or invoke verifier/mutation helpers.

**Strict boundary:** this is a disposable PostgreSQL proof schema, not the production Django Catalog schema or ORM services. Only `ROLE_GRANT` and `ROLE_REVOKE` have this end-to-end disposable mutation proof. Generic `AUDIT_OUTBOX_APPEND` remains a fixed synthetic replay fixture/no-op; it is not a production event operation. Production database grants, Django integration, migrations, signer custody, retention cleanup, monitoring, and deployment remain unverified. No development or production database was modified.

### Full Catalog/Measurement regression — completed successfully (2026-11-21)

- Workflow run `44936815101`, tested code commit `054f26d437b9376675456f313890eb9da1fdb74e`: **SUCCESS**.
- PostgreSQL service: PostgreSQL 18; Django runtime: Python 3.12.
- `python manage.py check`: passed; no issues (0 silenced).
- `python manage.py makemigrations --check --dry-run`: passed; no changes detected.
- Full Catalog and Measurement regression: **290 tests passed** in 590.232 seconds.
- The workflow job and full regression step completed successfully; test logs were inspected after completion.

**Scope qualification:** the run tested code commit `054f26d437b9376675456f313890eb9da1fdb74e`. The current branch head at the time of this status update is `a59a8ad0beda336f3b65c78a9e824d1a59817467`; the intervening commits are documentation-only. This CI result is not evidence of local-development-database verification, production migration, live-data backfill, deployment, or production readiness. PR #2 remains open, Draft, and unmerged.



### Local disposable PostgreSQL privilege proof — passed (2026-11-21)

**User-run local execution on the Ubuntu development workstation; tested checkout:** `b1749c9` (`architecture/reconciliation-v3.2`).

Command:
```bash
bash devtools/postgres_privilege_proof/run.sh
```

Observed result: **PASS** — `RESULT: disposable PostgreSQL privilege proof passed.`

- PostgreSQL 18 Alpine ran in a uniquely labeled disposable container, bound only to `127.0.0.1`, with database files in tmpfs and no persistent volume.
- All current Django migrations for accounts, admin, auth, cart, catalog, contenttypes, measurement, media_assets, orders, sessions, and stores applied successfully to the fresh `pinmarket_proof` database.
- Migration identity was confirmed as `session_user=pinmarket_migrator` and `current_user=pinmarket_owner`.
- Django ORM `bulk_create` and `QuerySet.update` were denied under Runtime, including the legacy-GUC spoof attempt.
- Direct Runtime DML/DDL, privileged role assumption, verifier-key reads, and verifier routine replacement were denied.
- Forged/altered/expired/unsupported signed commands were rejected; signed grant, domain event, and revoke behavior, Audit/Outbox pairing, replay rejection, and atomic rollback checks passed.
- The script removed only its labeled disposable proof container at exit.

**Safety and scope:** this was an isolated proof database. It did not connect to or modify the local development database, persistent application data, production, or deployment configuration. The result validates the disposable PostgreSQL privilege-boundary mechanism and current migration application under its synthetic roles; it does **not** establish production integration/readiness, Django service integration with the signed verifier, signer custody, replay-retention policy, or complete Runtime grants for all workflows.

**Next gate:** inspect the local Django database target without exposing credentials, run the inventory command's `--help`, and verify its safeguards before requesting a read-only Product Category inventory against the actual local development database. Do not run that inventory until the target is positively identified as the intended development database. No Product.category migration or backfill is authorized by this proof.


### Product Category implementation path — clean-database decision (2026-11-21)

The user confirmed that the current project database and its existing Product data are not required to be preserved. Therefore the previously proposed local live-data Inventory and A/B/C backfill are **waived for this project path**.

Implementation will target a clean Catalog schema and new Product identities:
- Do not request or run `inventory_product_categories` against the local development database.
- Do not implement or execute a Product.category legacy-data backfill or quarantine workflow.
- Preserve the existing migration history; add forward migrations rather than rewriting applied migrations.
- The new schema must require `Product.category` at identity creation. ProductRevision.category_revision remains an exact immutable historical pin and must belong to the Product's current Category when the revision is created.
- Product, ProductModel, ProductVariant, VariantPackage, and their revision authorization scopes must resolve through the owning Product identity's current Category, not historical revision pointers.
- Ordinary ProductRevision creation/publication must not reclassify a Product.
- Category reassignment remains a separate two-sided governed transfer operation with immutable assignment history and atomic Audit/Outbox effects. It must not be implemented as a normal Product or ProductRevision update.
- Existing development data is explicitly outside the preservation requirement. No local database reset, migration, deletion, or write is authorized by this decision; any such operation requires a separate explicit action.
- Continue using disposable PostgreSQL databases for migration, trigger, privilege, and regression verification. Do not claim production readiness from the disposable proof alone.

**Implementation sequencing:** (1) required identity-level Product.category and governed Product creation; (2) Product-family authorization and ProductRevision pin consistency; (3) PostgreSQL constraints/guards and adversarial tests; (4) dedicated transfer request/decision/history model and workflow; (5) integrate the transfer write through the signed PostgreSQL verifier and prove least-privilege behavior; (6) full Catalog/Measurement PostgreSQL regression. The actual production signed-write boundary remains a blocker for any production-ready or cutover claim.


### Product identity-level Category authority — implementation started (2026-11-21)

The first implementation slice is now present on `architecture/reconciliation-v3.2`:

- Added `Product.category` as a protected FK to the Category identity. It is the authoritative current classification; ProductRevision's `category_revision` remains an exact historical provenance pin.
- The Product creation service now requires `category_id` and checks `catalog.edit_draft` against that Category scope. Category-less Product creation is no longer an allowed service path.
- ProductRevision creation rejects a CategoryRevision owned by any Category other than `Product.category`; its authorization is checked against the Product identity.
- Product, ProductModel, ProductVariant, VariantPackage and their revision objects now derive their category authorization scope from the owning Product identity. Draft-only Product families therefore have a category scope before first publication.
- Added a model-level Product category immutability check and PostgreSQL trigger. The database also rejects new/updated Product rows without a category and rejects ProductRevision/category identity mismatches.
- Migration `0036_product_identity_category_authority` installs a PostgreSQL `CHECK (category_id IS NOT NULL) NOT VALID` constraint, which rejects NULL on every new or updated Product while leaving untouched legacy rows alone; it also prevents ordinary Product category changes and enforces ProductRevision/Category identity consistency at the database boundary. Migration `0037_product_category_required_model_state` then makes `Product.category` non-null in Django's model state using a state-only AlterField. Thus ORM validation/forms require the Category, while the database CHECK remains the enforcement layer for all writes. This deliberate bridge neither backfills nor destroys old rows; on a newly initialized database every Product must have a Category from creation.
- Added/updated Catalog test fixtures and focused tests for draft Product category authority, draft ProductModel/ProductVariant scope inheritance, rejection of cross-category ProductRevision creation, required Product category, and category immutability.
- Product category transfer is intentionally still blocked at both model and PostgreSQL layers. No caller-settable GUC bypass has been added. The separate transfer aggregate and signed verifier operation remain future work.

Migration: `catalog.0036_product_identity_category_authority`.

Verification status at the time of this entry:
- Disposable PostgreSQL privilege proof on commit `9648a51c2bbc6a515be2f8215cbc7c4ba3e8a990`: passed (run `44941671123`). This workflow is the existing independent privilege proof, not the Catalog test suite.
- Catalog/Measurement PostgreSQL suite for the then-current head `9839557cfa688978d9ca5ed6d660b833c43dc9f4`: run `44941740992` was pending when recorded. Do not treat the implementation as regression-clean until that run completes successfully.
- No local or production database was reset, migrated, backfilled, or modified by this work.


### Product Category CI reconciliation — 2026-11-21

The first full regression after migration 0036 completed on commit `9839557cfa688978d9ca5ed6d660b833c43dc9f4`, run `44941740992`:
- `manage.py check`: passed.
- `makemigrations --check --dry-run`: passed.
- 296 tests executed in 768.594s; one failure was an outdated assertion in `catalog.test_category_inventory.ProductCategoryInventoryPostgreSQLIntegrationTests` expecting zero Categories, although the test now creates one to satisfy the new Product invariant. The failure is fixture expectation drift, not a Product service/guard failure.
- Corrected the assertion to expect one Category in commit `93e374c5a4be4cf918ed7b47b5fb4ca7df010af8`.
- Added a direct ORM/SQL-path negative test for the ProductRevision-to-Category identity guard in commit `4fdbe55b257b0e00a0aeffb8ef51a69d9c58d571`.
- Run `44942991515` is testing commit `4fdbe55b` and predates the inventory assertion correction; its expected stale fixture failure is superseded by the queued run for `93e374c`.

Do not call the Product Category slice regression-clean until the run for `93e374c` completes successfully.


### Product.category required-state refinement — 2026-11-21

The model field is now declared non-nullable in `catalog/models/identity.py`. Migration `0037_product_category_required_model_state` changes Django's migration state only; it does not rewrite the database column or existing rows. PostgreSQL migration 0036's `CHECK ... NOT VALID` remains the database-level guard that rejects NULL for every new or updated row while allowing untouched legacy rows. This is intentional until a separately authorized clean-database cutover; no database reset or backfill has been run.

The latest branch commit is `e7204e9ae0c62e978b1019567b2fe430b54c6207`. The earlier full-suite failure on `9839557` was caused by an outdated Inventory test expectation and the test was corrected in a later commit. The available run `44942991515` is still associated with the earlier Product Category test iteration; no successful full Catalog/Measurement regression has yet been confirmed for the current branch head or for migration 0037. Do not claim regression-clean until a full PostgreSQL run against the exact current SHA succeeds.


### Product Category authority and transfer foundation — implementation increment (2026-11-21)

Additional branch work after the initial identity-category slice:

- Migration `0037_product_category_required_model_state` makes `Product.category` non-null in Django's model state. Migration 0036's PostgreSQL `CHECK ... NOT VALID` remains the database guard that rejects new NULL writes without rewriting untouched legacy rows.
- Added `ProductCategoryAssignment` as append-only category assignment history. Migration `0038_product_category_assignment_history` creates an initial history row from a PostgreSQL Product INSERT trigger. The trigger checks that the initial assignment matches Product.category and created_by; direct synthetic INITIAL inserts are rejected. Assignment history rows cannot be updated or deleted.
- Added read-only transfer primitives in `catalog/services/category_transfer.py`: stable source/target Category lock ordering and a fail-closed published-leaf predicate. The predicate uses current published Category pointers, recognizes a child by parent Category identity even when it pins an older immutable parent revision, ignores draft-only children, and blocks malformed current hierarchy state.
- Added `ProductCategoryTransfer` and `ProductCategoryTransferDecision` schema in migration `0039_product_category_transfer_aggregate`, including unique per-side decisions, unique reviewer per transfer, two-side state progression, exact CATEGORY-scoped active CATALOG_ADMIN / permission_manage checks at the PostgreSQL decision trigger, submitter self-approval denial, and owner-only insert boundaries. PostgreSQL independently rejects submission requests targeting a non-leaf or malformed Category hierarchy.
- The transfer request becomes APPROVED only after both SOURCE and TARGET approvals from distinct users. A rejection is terminal. A single approval does not change Product.category.
- Product.category remains immutable through the existing model and PostgreSQL guards. **No transfer apply path is exposed yet.** The signed verifier is not integrated with the production Django Catalog schema; until that exists, the privileged transfer rows cannot be created through the Runtime role and Product.category cannot be changed. This is intentional fail-closed behavior, not a completed transfer feature.
- The signed verifier must still re-check source/target state, both active authority assignments, and target leaf eligibility at commit; atomically update Product.category, insert the matching transfer assignment history, and append paired Audit/Outbox events. Replay, expiry, rollback, and two-connection concurrency tests remain outstanding.
- The current branch head is `60491711f12ba1aa6af2d8993ce78414b9dfe754`. The latest available full Catalog/Measurement run `44942991515` tested the older pre-fix Product Category commit and failed only the now-corrected Inventory assertion (`category_count` expected 0 instead of 1). It does **not** test migrations 0037–0039 or the new transfer code. No successful CI result exists yet for the current head.
- No local or production database has been reset, migrated, backfilled, or modified. PR #2 remains Draft and unmerged.

**Next gates:** review and run the new migration chain on disposable PostgreSQL; add direct tests for assignment-history trigger, transfer insert/decision triggers, leaf predicate, and lock ordering; implement the signed verifier against the real Django Catalog tables and a trusted signer; then expose the Django transfer service only through that verifier. Do not enable or advertise category transfer as usable before those gates pass.


### Full PostgreSQL regression and latest reconciliation — 2026-11-22

This addendum supersedes earlier statements above that no successful full Catalog/Measurement regression existed for the Product Category authority and transfer foundation.

**Tested branch commit:** `c3f22abfea2925e7379b6b67deb5899808eeda2c`  
**GitHub Actions run:** `44984945007` — **SUCCESS**  
**Workflow:** Catalog and Measurement PostgreSQL Tests  
**Evidence:** https://github.com/reza-bagheri66/PM/actions/runs/44984945007

Verified in this run:
- PostgreSQL 18 service initialized and the tested commit checked out.
- Python 3.12 dependencies installed.
- `python manage.py check`: passed.
- `python manage.py makemigrations --check --dry-run`: passed; no migration-state drift detected.
- Full `python manage.py test catalog measurement --verbosity 2`: **322 tests passed** in 814.896 seconds.
- Test log artifact uploaded successfully: `catalog-measurement-test-logs` (artifact ID `14740061326`; retention expires 2026-11-29).
- Job cleanup completed successfully.

The targeted-test step was **skipped by workflow condition** for this push because the commit message selected `[full-regression]` rather than a `[targeted:...]` marker. The 322-test full regression did run and passed; do not describe the targeted step as passed.

The preceding failing run `44982761808` exposed 17 errors and one failure. The 17 errors included 15 lifecycle audit payload failures caused by assuming `request_id` and two publication-group validation errors caused by treating revision integer IDs as globally unique across revision tables. Commit `c3f22ab` corrected lifecycle request-ID alias validation and publication revision multiset comparison. The subsequent full PostgreSQL regression passed.

**Current scope qualification:** this is a successful disposable PostgreSQL regression for the Catalog and Measurement Django test suites. It does not establish actual least-privilege Runtime integration, production signed-verifier enforcement, local development database migration, legacy backfill, production deployment, or release readiness. No local or production database was changed by this CI run. PR #2 remains Draft, open, and unmerged.

**Still-open security/integration gates (must remain explicit):**
- Integrate the trusted signer and Ed25519 verifier with the real Django Catalog service paths and actual PostgreSQL Runtime role.
- Independently enforce current permission/scope/delegation authorization in PostgreSQL; a valid signature alone is not authorization.
- Prove Runtime direct-DML denial for all six protected tables and spoof-resistant publication/Scope operations under the actual Runtime login.
- Finalize canonical envelope rules, key lifecycle/revocation, nonce/replay retention, and signer/key custody.
- Complete closed event/aggregate/revision truthfulness and immutable Actor provenance checks at the database boundary.
- Define a separate least-privilege Outbox delivery worker and transition contract before enabling dispatch.
- Complete transfer apply through the signed verifier; the two-sided approval/history foundation is not yet an executable transfer path.
- Keep migrations, data changes, merge, and deployment separately gated.

The current application source has also closed some earlier **Django-layer** findings: `grant_catalog_role()` rejects self-grant and records the selected authority Assignment/Scope and Grantor role; `revoke_catalog_role()` records authority provenance; `record_catalog_event()` requires an active authenticated Actor and validates against the closed event contract. These source-level improvements do not close the independent PostgreSQL verifier boundary above.


### Signed Product Category Transfer lifecycle — disposable Ed25519 proof passed (2026-11-22)

**Workflow:** PostgreSQL 18 pgsodium Ed25519 Compatibility Proof  
**Run:** `44979444345` — **SUCCESS**  
**Tested commit:** `fac566dd6d2a211b8912a455e30ffae668c68001`  
**Evidence:** https://github.com/reza-bagheri66/PM/actions/runs/44979444345

The run log was inspected. The disposable proof now covers the complete signed Product Category Transfer lifecycle, not only APPLY:
- Signed SUBMIT (operation 7) creates the request identity and moves the transfer to SUBMITTED.
- Signed SOURCE and TARGET DECIDE (operation 8) re-evaluate current reviewer authority; one approval does not complete the transfer, two distinct side approvals reach APPROVED, and REJECT is terminal without changing Product.category.
- Signed APPLY (operation 6) revalidates the request, exact two-sided decisions, source/target authority, current Product source Category, and target published-leaf eligibility. It atomically updates Product.category, inserts immutable transfer assignment history, commits the transfer, writes the exact Audit/Outbox pair, and records the replay outcome.
- Two independent signed commands racing the same transfer produced one commit and one rejection.
- Revoked submitter/reviewer/authority and revoked permission cases were rejected by current database authorization re-evaluation.
- Runtime direct protected DML and direct access to verifier internals remained denied in the disposable proof.

The tested commit `fac566dd6d2a211b8912a455e30ffae668c68001` is an ancestor of the Catalog branch head `c3f22abfea2925e7379b6b67deb5899808eeda2c` (29 commits ahead, none behind at comparison time).

**Strict limitation:** the proof uses synthetic PostgreSQL proof tables, not the actual Django Catalog schema or its Runtime database role. It is strong disposable proof evidence, not production integration. Signed CATEGORY/ENTITY Scope creation, semantic generic Audit/Outbox append, owner-only bootstrap reconciliation, and actual Django signer/verifier integration remain open gates. No local/production database, credentials, key provisioning, migration, merge, or deployment was changed.


### Django Category Transfer integration audit — 2026-11-22

A focused source audit was completed against the current branch head `7772a45ec4cc91d6e72c302e85324e51bcb9e9ea`. This audit distinguishes the Django model/guard foundation from the disposable signed PostgreSQL proof.

**Verified application-source findings:**

- `catalog/models/category_transfer.py` defines immutable `ProductCategoryTransfer` and append-only `ProductCategoryTransferDecision` records. The models preserve source/target identities, submitter, per-side reviewer, exact authority Assignment/Scope, and immutable decisions.
- `catalog/migrations/0039_product_category_transfer_aggregate.py` and `0041_serialize_category_transfer_approval_authority.py` install PostgreSQL owner-only INSERT/decision boundaries. The decision trigger checks exact active CATEGORY-scoped `CATALOG_ADMIN` authority, distinct reviewers, active accounts, and current permission; after two approvals it advances the aggregate to APPROVED. These owner checks intentionally prevent ordinary Runtime ORM writes.
- `catalog/services/category_transfer.py` exposes only `lock_category_transfer_endpoints()` and `validate_published_leaf_category()`. Both are validation primitives; neither submits, decides, rejects, marks stale, nor applies a transfer.
- `catalog/services/__init__.py` exports no Category Transfer command/service API. No Django signer/verifier adapter or call into a fixed PostgreSQL signed-command entry point is present in the audited service surface.
- `catalog/services/event_registry.py` and `catalog/services/audit.py` define closed event contracts and semantic checks for SUBMITTED, SOURCE_APPROVED, TARGET_APPROVED, REJECTED, and COMMITTED. However, the audited transfer helper has no calls to `record_catalog_event()`; event definitions alone do not emit events.
- `catalog/test_category_transfer.py` directly creates transfer and decision ORM rows to exercise schema/trigger invariants and validation primitives. It does not test an application-level signed command service or an actual least-privilege Runtime database login.

**Result:** the earlier statement that the actual Django transfer workflow is not executable remains correct and is now source-verified. The successful Ed25519 lifecycle run is a separate synthetic PostgreSQL proof; it must not be represented as the Django application integration.

**Required integration design before implementation:**

1. Define a narrow, typed Django adapter for the fixed signed-command database entry points (SUBMIT, DECIDE/REJECT, APPLY). It must accept a trusted signer/verifier capability, not raw caller-supplied actor IDs or arbitrary SQL/function names.
2. Define how the authenticated Django Actor is bound to the signed envelope, how signer key custody is isolated from Runtime, and how command IDs/nonces/idempotency outcomes are persisted.
3. Define transaction semantics so the signed command, authoritative database mutation, immutable assignment history, Audit/Outbox pair, and replay outcome commit or roll back together.
4. Keep Category -> Product -> Transfer -> authority Assignment lock order consistent across every operation, including rejection/stale transitions and revocation/deactivation races.
5. Add PostgreSQL integration tests that run as the actual Runtime login and prove direct DML is denied while only the fixed verifier API can perform each transition. Add Django adapter tests for actor binding, malformed/replayed commands, idempotent retries, rollback, and error mapping.
6. Only after the interface and trust boundary are specified should the Django transfer service be implemented and exported. Do not add a direct ORM fallback or weaken owner-only guards to make ordinary tests pass.

No application code, migration, database, credential, signer key, merge, or deployment was changed as part of this audit.


### Signed Category Transfer Django adapter and Runtime identity boundary — 2026-11-22

A second focused audit traced the disposable verifier entry point and the current Django database configuration. This produces two additional integration requirements that must be resolved before implementing an application adapter.

**Verified current state:**

- The disposable signed-command proof exposes one Runtime entry point: `proof_envelope_v1.consume_signed_command(bytea, bytea)`. It accepts the exact envelope bytes and detached signature; it owns replay reservation/outcome persistence and dispatches operation codes 6, 7, and 8 to internal SECURITY DEFINER mutation functions in the same transaction. Runtime is denied direct access to those internal functions and ledgers.
- The disposable lifecycle SQL uses synthetic proof tables and a synthetic Runtime role. Its fixed API and authorization behavior are not installed against the actual Django Catalog tables.
- The current `FreshMarket/settings.py` config defaults `DB_USER` to `postgres` and permits an empty `DB_PASSWORD`. The Catalog CI workflow also runs the Django test suite as PostgreSQL's `postgres` account. This is acceptable for isolated test setup only; it is not evidence of, or a safe default for, a least-privilege application Runtime connection.
- No application signer/client or adapter that constructs and signs the proof envelope and invokes `consume_signed_command` was found in the audited Django service surface. The disposable codec/payload modules explicitly describe themselves as proof code, not production application integration.

**Adapter contract (design decision; not yet implemented):**

1. Introduce an internal typed command boundary, not a public generic SQL executor. Its only operations are `submit_category_transfer`, `decide_category_transfer`, and `apply_category_transfer`; the decision method accepts only the enumerated SOURCE/TARGET and APPROVE/REJECT values.
2. The caller passes the authenticated Django Actor object and domain identifiers/reason/comment. The adapter derives actor ID exclusively from the authenticated Actor; callers cannot separately supply an actor ID, operation code, scope ID, target tuple, key ID, nonce, signature, or arbitrary payload bytes.
3. The adapter loads authoritative immutable transfer/product/category/decision/authority data using read-only Django queries for envelope construction. These reads are preflight and convenience only; PostgreSQL's signed command handler remains the final authority and must re-read/revalidate all state under locks.
4. The trusted signing capability is a separate interface from the Django Runtime DB connection. The Runtime DB login must never receive a private signing key, pgsodium access, key-registry access, parser access, replay-ledger access, or internal mutation-function EXECUTE privileges. Key custody, signer deployment, key rotation/revocation, and signer-to-Actor binding require a separate threat-model and operational decision.
5. The database adapter sends only `envelope_bytes` and `signature_bytes` to the single fixed `consume_signed_command(bytea,bytea)` function using parameterized SQL. It must not invoke operation-specific mutation functions directly, set caller-controlled GUCs, or fall back to ORM writes.
6. The returned command ID, outcome reference, and replay flag are treated as untrusted until validated against the expected command/result contract. The adapter then reads the committed transfer/product/history/Audit/Outbox state through read-only ORM queries; it does not fabricate model instances or manually emit a second Audit/Outbox event.
7. Django's outer transaction boundary must be deliberately coordinated with PostgreSQL's command transaction. The adapter must not catch a database exception and continue in a transaction marked broken; failures propagate and roll back. Exact retry returns the durable prior outcome; a different command or nonce conflict maps to a deterministic domain conflict without a second write.
8. The application connection must use a dedicated non-owner, non-superuser Runtime DB role with narrowly scoped SELECT access and EXECUTE on only the fixed consume API (plus the minimum required Django infrastructure privileges). CI must include a separate integration job that connects as this role; a test executed as `postgres` cannot prove this boundary.
9. Existing `record_catalog_event()` remains for ordinary Django-authorized operations only. Signed transfer operations must have their Audit/Outbox pair appended inside the verifier transaction; calling `record_catalog_event()` afterward would split atomicity and could duplicate or spoof events.

**Required next implementation sequence:**

- First specify and review the production signer trust boundary and envelope-to-Actor binding, including what component holds the private key and how it authenticates the originating user.
- Then define the actual-database SQL migration/provisioning plan for the fixed verifier API and all underlying protected Catalog tables, including grants, ownership, SECURITY DEFINER search_path, and proof as the real Runtime login. Do not reuse synthetic proof DDL as if it were production-ready migration SQL.
- Only after those two prerequisites, implement the narrow adapter and service wrappers, followed by integration tests for all three operations, exact retries, command/nonce conflicts, actor spoofing, stale authority, rollback, and concurrent requests.
- Change the Django Runtime database configuration away from the `postgres` default only as part of a separately reviewed environment/role rollout. Do not silently change local credentials or assume the target DB role already exists.

No Python code, migration, SQL DDL, database configuration, credential, signing key, local/production database, merge, or deployment was changed by this audit. This entry is documentation of verified source state and the gated design; it does not mark the adapter or real Runtime integration complete.

### Signed-command Actor binding and signer trust-boundary audit — 2026-11-22

A source-level trust-boundary review was completed after tracing the v1 envelope codec, the signed Category Transfer contract, the Django signed-write contract, and both PostgreSQL Runtime privilege reviews.

**Verified facts:**

- The canonical v1 envelope signs actor_type and actor_id as ordinary envelope fields. The signature proves that the holder of the selected private key signed those exact bytes; it does not independently prove that the human/browser session represented by that actor ID authenticated as that user.
- The envelope contains no independently verifiable user-session assertion, issuer, audience, authentication context, or request-binding token. The v1 codec is intentionally a byte codec and does not authenticate a Django request or user session.
- The Django adapter addendum requires callers to pass an authenticated Actor object and derives the actor ID from it. That is a useful API invariant, but it is only trustworthy inside the Django application's authentication/service trust boundary. Passing an Actor object to a separate signer does not, by itself, give that signer cryptographic evidence of the originating user's identity.
- PostgreSQL's disposable transfer verifier rechecks that the signed actor exists, is active, and has current operation-specific authority. Those checks establish current domain authorization for the actor ID in the envelope; they cannot establish that the actor ID matches the browser session that initiated the request.
- The older signed-write contract says Django performs authentication/authorization before signing; the newer adapter contract requires a separate signing capability but leaves the signer-to-Actor authentication protocol open. The existing review correctly excludes full Django-process compromise from the proven threat boundary.

**Security conclusion:** envelope-to-Actor binding is still an OPEN / CRITICAL gate. No current evidence supports claiming that a signed envelope independently authenticates the end user. Do not treat the signed actor_id as session proof.

**Trust-boundary models to resolve before implementation:**

1. **Independent identity assertion (stronger isolation):** an identity/authentication component outside the Django Runtime process issues a short-lived signed assertion. The signer validates issuer, audience, subject, expiry/not-before, authentication context, nonce/request binding, and the requested operation/resource before signing the canonical Catalog envelope. PostgreSQL then independently rechecks current actor status, scope, permissions, and domain state. A Django-generated token signed with a secret available to Django is not independent protection against Django-process compromise.
2. **Trusted Django authorization service + isolated key service (database-compromise threat model):** Django authenticates the request and runs the existing typed domain authorization path; a separately deployed signer authenticates the calling Django service (for example, mutually authenticated service identity), accepts only narrow typed operations, and signs only after validating the service's authorization decision contract. This keeps the private key out of the web/DB Runtime process, but it trusts the Django application to bind the request to the correct Actor. Full Django-process compromise must remain explicitly out of scope; SQL injection limited to the Runtime database identity is the threat this model is intended to constrain.
3. **Signer in the Django process:** this is not process isolation. It may only be considered if the accepted threat model excludes arbitrary code execution in Django and separately demonstrates that arbitrary SQL under the Runtime DB identity cannot read or invoke the signing key through application-controlled inputs. It must not be described as protection from full application compromise.

**Non-negotiable controls whichever model is selected:**

- No user-controlled header, form field, raw actor ID, custom GUC, unsigned outbox row, or caller-built envelope is accepted as identity proof.
- The signer API is operation-specific and typed; no generic sign-these-bytes or arbitrary payload-signing endpoint.
- Bind the authenticated Actor, operation, target, scope, payload digest/meaning, command ID, and short validity window as one indivisible authorization decision. Reject cross-operation/resource substitution.
- The signer does not replace PostgreSQL authorization. Current active state, exact scope, permission, reviewer separation, and domain invariants are re-evaluated inside the database transaction.
- Tests must include actor spoofing, mismatched assertion subject, wrong audience/issuer, expired assertion, replayed assertion, operation/resource substitution, unauthorized/out-of-scope actor, signer API misuse, and full retry/concurrency behavior.
- Explicitly document which compromise classes are and are not covered, including Runtime SQL injection, web-process code execution, signer-process compromise, identity-provider compromise, and database-owner compromise.

**Next gate:** choose and formally reconcile one trust model across DJANGO_SIGNED_CATALOG_WRITE_CONTRACT_v1.md, POSTGRES_RUNTIME_PRIVILEGE_BOUNDARY_DESIGN_v1.md, POSTGRES_RUNTIME_PRIVILEGE_PROOF_PLAN_v1.md, and the adapter contract. The current evidence does not justify implementing a signer or Django adapter yet.

No application code, migration, SQL DDL, database configuration, credential, signing key, database, merge, or deployment was changed by this audit.

### Existing Django authentication path — Actor assertion feasibility check — 2026-11-22

A follow-up source inspection checked the actual account login path rather than assuming an external identity provider exists.

**Observed application behavior:**
- FreshMarket/settings.py installs Django SessionMiddleware and AuthenticationMiddleware; no external OIDC/JWT identity middleware or upstream assertion verifier is configured in the inspected settings.
- accounts/views.py authenticates with UserLoginForm/AuthenticationForm and establishes the session through django.contrib.auth.login(request, user). Protected profile paths use login_required and downstream services receive request.user.
- accounts.User is a custom AbstractBaseUser/P​​ermissionsMixin model with mobile as USERNAME_FIELD. The inspected login path is a Django username/password session flow; it does not issue an independently verifiable, short-lived assertion for another process.
- No signer endpoint, service-authentication channel, external identity assertion, or signer credential boundary was found in the inspected account/settings surface.

**Architecture recommendation (not yet an implementation authorization):** given the current authentication architecture and the already stated database-only Runtime SQL threat, the most practical candidate is a separately deployed Ed25519 signing service authenticated to the Django application by mutually authenticated service identity, with operation-specific typed APIs. Django remains the user-authentication and application-policy authority; PostgreSQL remains the final authority for current domain permission and state. This model must explicitly state that full Django-process compromise can impersonate any Actor that the application is permitted to submit, and therefore is outside its protection claim.

If protection against arbitrary code execution in the Django process is required, this candidate is insufficient. PinMarket would first need an independent identity assertion source (for example, an identity provider or trusted authentication gateway) that the signer can validate without trusting claims generated by the compromised Django process. A normal Django session cookie or an actor ID copied from request.user is not such an assertion.

**Implementation acceptance tests for the recommended database-compromise model:**
- A browser/client cannot call the signer directly; only the authenticated Django service identity can reach it.
- The signer exposes only fixed operations and validates each field against a strict operation schema; it cannot sign caller-supplied arbitrary bytes or caller-selected actor IDs.
- The Django domain service derives Actor only from request.user (or a separately authenticated system principal), performs the existing permission checks, and passes typed intent; raw HTTP headers/forms never select actor identity.
- The signer rejects calls without the expected service identity, unknown operations, malformed/oversized payloads, actor/target/scope substitution, and invalid command lifetimes.
- The PostgreSQL verifier independently checks the signed Actor's active state and exact current authorization under the domain locks; signer acceptance alone never authorizes the mutation.
- Security documentation and tests explicitly mark full Django-process compromise, signer compromise, identity-provider compromise (if later introduced), and database-owner compromise as separate trust assumptions.

This is a feasibility/recommendation finding, not a final trust-boundary selection. The conflicting Runtime-EXECUTE versus separate-Governance documents still require one explicit reconciled decision before application implementation.

### Runtime EXECUTE / separate Governance reconciliation — authoritative interpretation (2026-11-22)

The existing POSTGRES_PRIVILEGED_WRITE_BOUNDARY_DECISION_v2.md already resolves the F-01 contradiction in favor of Option A for the current database-only SQL-compromise threat model. The v1 Runtime boundary design and v1 proof plan have now been explicitly annotated as historical where they prohibit all Runtime EXECUTE or require a separate Governance LOGIN. The disposable proof README now states the same current interpretation.

**One consistent architecture:** ordinary Django Runtime is a non-owner, least-privilege DB login. It has no direct DML on the six protected Catalog tables and can EXECUTE only the fixed, typed signed verifier APIs. A non-login verifier owner controls SECURITY DEFINER routines and verifier-only public-key/replay state. There is no separate Governance DB login in this synchronous transaction design. The fixed verifier API participates in the caller's transaction; it is not an arbitrary SQL proxy.

**Actor trust boundary reconciled:** current Django session authentication and request.user-to-Actor binding are trusted application responsibilities. The signer signs only typed commands created after application authentication, authorization, validation, and lock acquisition. PostgreSQL independently rechecks current domain authorization/state. The signature does not independently authenticate the browser session. Full Django-process/host compromise remains outside the selected threat model; if that threat is brought into scope, a separate authenticated signer/identity service becomes mandatory. A separate signer process is therefore a future stronger-isolation option, not a requirement of the current database-only SQL threat model.

**Not yet implemented or proven:** actual Django signer capability, real Catalog-schema verifier routines for transfer and all other operation classes, actual application Runtime login/grants, real-schema atomicity/replay tests, production key custody/rotation/retention/incident response, and complete six-table grant inventory. The existing successful synthetic Ed25519 proof and Django regression remain separate evidence and must not be conflated.

No application code, migration, SQL DDL, database role/grant, credential, key, local/production database, merge, or deployment was changed by this documentation reconciliation.

### Signed verifier operation coverage matrix — source and proof reconciliation (2026-11-22)

The protected-operation contract and closed event registry were compared against the latest disposable proof README and CI evidence. Operation numbers below refer to the disposable envelope proof registry; PASS means only that the synthetic proof operation was exercised, not that Django/real-schema integration exists.

| Operation class | Proof operation | Disposable evidence | Current disposition |
|---|---:|---|---|
| Generic semantic Audit + Outbox append | 1 | Only fixed synthetic/no-op fixture; no full event-family semantic enforcement | OPEN / CRITICAL |
| Catalog role grant | 2 | End-to-end synthetic PostgreSQL mutation, authorization recheck, Audit/Outbox, replay and rollback; run 44936911536 | Disposable mechanism PASS; real Django/production schema integration OPEN |
| Catalog role revoke | 3 | Same end-to-end synthetic proof; current-permission revocation and atomic history/effects checked | Disposable mechanism PASS; real Django/production schema integration OPEN |
| CATEGORY Scope creation | 4 | Not implemented in disposable verifier | OPEN |
| ENTITY Scope creation | 5 | Not implemented in disposable verifier | OPEN |
| Category transfer APPLY | 6 | Full synthetic PostgreSQL lifecycle proof includes APPLY; run 44979444345 | Disposable mechanism PASS; real Django/production schema integration OPEN |
| Category transfer SUBMIT | 7 | Full synthetic PostgreSQL lifecycle proof; run 44979444345 | Disposable mechanism PASS; real Django/production schema integration OPEN |
| Category transfer SOURCE/TARGET DECIDE and REJECT | 8 | Full synthetic PostgreSQL lifecycle proof; run 44979444345 | Disposable mechanism PASS; real Django/production schema integration OPEN |
| GLOBAL Scope + first-admin bootstrap | Owner/migrator-only, outside Runtime op registry | No complete production bootstrap path proof | OPEN; separate privileged bootstrap contract |
| Outbox claim/deliver/retry | Dedicated worker API, not Runtime signed append | No worker implementation or lease-state schema proof | OPEN; dispatch must remain disabled until designed and tested |
| Permission / RolePermission registry mutation | Migration/owner only | Not a Runtime operation | Versioned migration/owner boundary; verify grants in real-schema acceptance |

**Critical interpretation:** successful operation 2/3 and 6/7/8 disposable proofs do not close operation 1, 4, 5, bootstrap, or Outbox delivery. Nor do they prove all event types in CATALOG_SIGNED_EVENT_REGISTRY_v1.md. The event registry contains numerous media, publication, review, identity lifecycle, and transfer event contracts; the real-schema implementation must prove each production call site against its exact action/event/aggregate/revision/payload and before/after semantics. A generic signed append endpoint must not accept arbitrary event labels or payloads.

**Recommended next engineering sequence:**
1. Keep Outbox dispatch disabled and design its dedicated worker/lease protocol separately; do not give Runtime delivery-state privileges.
2. Close CATEGORY/ENTITY Scope create (4/5) and owner/migrator bootstrap with explicit database-side authority and concurrency tests.
3. Define semantic event append (1) as a closed registry dispatcher tied to persisted real domain state; implement/test one event family at a time against the actual Django call-site inventory. Preserve same-transaction Audit/Outbox semantics.
4. Only then design the actual-schema verifier DDL and typed Django adapters, with real Runtime-login tests and the exact operation matrix above.

No application code, migration, SQL DDL, database role/grant, credential, key, local/production database, merge, or deployment was changed by this coverage audit.


### CATEGORY / ENTITY Scope-create source audit — operations 4 and 5 (2026-11-22)

This is a source-level audit of the current Django implementation and migration boundary. It does not claim a verifier implementation or runtime-role test.

**Current Django path (confirmed):**
- `catalog/services/authorization.py:get_or_create_catalog_scope()` is the application entry point for CATEGORY and ENTITY scopes; GLOBAL is explicitly rejected in this service.
- The target-type allowlist currently includes Category, Product, ProductModel, ProductVariant, ProductRelationship, AttributeDefinition, AttributeChoice, Brand, and VariantPackage.
- Authorization is resolved through `_catalog_scope_authority()`: exact ENTITY authority first, then matching CATEGORY authority when the entity has a category, then GLOBAL. CATEGORY targets accept matching CATEGORY then GLOBAL. The active role must currently carry `catalog.permission_manage`.
- The scope is immutable after creation. The model has a closed shape CheckConstraint, one-target validation, per-target uniqueness constraints, and a Python ContextVar write gate. The service records `CATALOG_SCOPE_CREATED` with event type `catalog.governance.scope_created.v1` after a new row is created.
- Existing-scope lookup is locked before authority assignment locking. For a missing scope, authority is checked before `get_or_create()`; the database uniqueness constraint arbitrates concurrent creators.

**Security boundary gap (confirmed):**
- `CatalogScope.save()` and `catalog_scope_write()` are application-level controls only. They do not stop QuerySet/bulk operations or raw SQL under a database identity that has INSERT.
- Migration `0020_catalog_scope_assignment_guards.py` installs UPDATE/DELETE immutability for Scope, but no general INSERT authorization boundary.
- Migration `0024_product_relationship.py` adds a Scope trigger that validates the special ProductRelationship ENTITY shape and preserves Scope identity on UPDATE/DELETE. Its INSERT branch does not authorize or reject otherwise valid GLOBAL/CATEGORY/ENTITY rows. It is not a general Scope-create guard.
- The ordinary Django path does not call a signer or fixed verifier API. Its Audit/Outbox write is still the existing ORM event path, not a signed operation 4/5 implementation.
- The current service uses the supplied target model instance and does not explicitly lock/re-read the target identity before authorization and creation. The eventual verifier must resolve the target through a closed type map and independently lock/re-read it and the relevant authority/permission rows in a documented cross-service lock order.
- The service currently checks whether an authorized assignment exists but does not retain the selected authority Assignment ID and authority Scope ID as immutable Scope-create provenance. The signed command and event contract must bind both, and PostgreSQL must independently recompute the same narrowest-authority selection.
- The existing disposable Ed25519 proof has no operation-4 or operation-5 mutation handler, Scope fixture mutation, Scope/Audit/Outbox atomicity proof, or Scope-create concurrency proof. The successful role and Category Transfer proofs do not close this gap.

**Category authority reconciliation:**
- The earlier draft-only Product category NULL finding is superseded by the approved identity-level category decision and migration `0036_product_identity_category_authority.py`. Current authorization resolves Product directly through `Product.category_id`, and ProductModel/ProductVariant/VariantPackage through their owning Product identity. This removes the old dependency on a published ProductRevision for category-scope resolution, subject to the migration and model state actually being present in the target database.
- ProductRelationship and non-product entities have no implicit Product category inheritance; their authority path remains exact ENTITY or GLOBAL unless a separately approved category mapping is introduced.

**Operation 4/5 contract details to freeze before SQL implementation:**
1. Operation 4 accepts only requested `CATEGORY` scope with target type `CATEGORY`; operation 5 accepts only requested `ENTITY` scope with exactly one allowlisted Catalog identity target type. GLOBAL is rejected in both.
2. The signed command must bind the authenticated USER Actor, requested scope type, target type/identity ID, exact authorizing Assignment ID and Scope ID, command ID, nonce, issued/expiry times, event ID, correlation ID, and reason. The envelope's operation-specific meaning for its generic `scope_id` field must be explicitly defined (recommended: the exact authority Scope ID); it must not be confused with the new Scope row ID, which is allocated by PostgreSQL and returned as the durable outcome.
3. PostgreSQL re-reads the active Actor, target identity, Permission/RolePermission registry, selected active authority Assignment, and authority Scope; it independently applies exact ENTITY → matching CATEGORY → GLOBAL precedence, validates the requested shape, rejects self/invalid actor cases, and inserts only one matching Scope.
4. Scope insert, exact `CATALOG_SCOPE_CREATED` Audit event, matching Outbox event, replay reservation, and durable command outcome are one transaction. Exact retry returns the original outcome; a new command racing an identical scope creation must not create duplicate Scope/Audit/Outbox rows or bypass authorization.
5. Runtime receives no direct INSERT/UPDATE/DELETE on `catalog_catalogscope`; it receives only EXECUTE on the fixed signed consume API after the real-schema implementation is reviewed. Runtime must not be able to create GLOBAL Scope or invoke bootstrap.
6. Tests must cover all nine target classes for ENTITY where applicable; CATEGORY exact/global authority; ENTITY exact/category/global authority; missing/inactive Actor; inactive/missing target; unsupported type; wrong scope/target pairing; wrong-scope and revoked authority; malformed shape; duplicate and concurrent creation; stale target/category state; forged/altered/expired/replayed signatures; direct Runtime DML and GUC/ContextVar bypass; and forced rollback after Scope, Audit, and Outbox writes. Use independent PostgreSQL connections and the actual least-privilege Runtime login.

**Disposition:** Django service path and model-level shape/uniqueness controls exist; PostgreSQL insert authorization, signed operations 4/5, authority provenance, target re-read/locking, real Runtime grants, and end-to-end tests remain OPEN. This audit changed documentation only. No application code, migration, SQL DDL, database role/grant, credential, signing key, local/production database, merge, or deployment was changed.


### GLOBAL Scope / first Catalog administrator bootstrap source audit (2026-11-22)

The existing management command is a useful application-level bootstrap path, but it is not yet the owner/migrator-only database boundary required by the approved contract.

**What exists:**
- `catalog/management/commands/bootstrap_catalog_admin.py` accepts one explicit user ID, locks that User row, and requires the user to be active and a Django superuser.
- It creates/gets the unique GLOBAL Scope, locks that row, and checks that no active GLOBAL `CATALOG_ADMIN` assignment already exists. The unique GLOBAL Scope constraint plus the row lock serializes the ordinary sequential bootstrap path.
- It creates the first Assignment through `catalog_assignment_write()`, then appends `CATALOG_ADMIN_BOOTSTRAPPED` / `catalog.governance.admin_bootstrapped.v1` through the existing Audit/Outbox service in the same outer Django transaction.
- `catalog/test_governance.py` has a one-time test: first bootstrap succeeds and a second admin attempt is rejected.

**What is not proven or enforced:**
- The command uses the application's configured database connection. It does not select or authenticate a dedicated owner/migrator credential, and no code-level check prevents an ordinary Runtime process from invoking it.
- GLOBAL Scope creation still relies on the same model ContextVar used by ordinary Scope creation. Scope INSERT has no general PostgreSQL authorization trigger; the ProductRelationship-specific trigger in migration 0024 does not close this gap.
- The Assignment INSERT trigger from migration 0034 checks a caller-settable transaction-local GUC. That marker is defense-in-depth, not proof that the caller is an owner/migrator. The real Runtime privilege matrix must deny direct Assignment DML and must not grant bootstrap EXECUTE.
- The bootstrap event uses the ordinary ORM Audit/Outbox path. The command is not integrated with a closed signed verifier or a separately specified owner-only append/audit mechanism.
- The existing test covers one-time behavior in a Django TestCase, but does not establish concurrent independent-connection bootstrap serialization, actual owner/migrator login behavior, Runtime denial, forged GUC resistance, forced rollback after each write, or durable Actor snapshot semantics.
- The command sets `created_by=user` for the initial assignment and emits an event with assignment/user IDs; this is not a separately authenticated owner/migrator provenance record. The event must preserve the distinction between the selected first-admin user and the principal executing bootstrap.

**Required owner/migrator acceptance contract:**
1. Use a dedicated, explicitly provisioned owner/migrator execution path unavailable to web requests and ordinary Runtime SQL. Never silently fall back to Runtime credentials.
2. Serialize all attempts on a durable bootstrap control point, lock/re-read the selected active superuser, prove no active GLOBAL admin exists, and allow at most one successful first-admin assignment.
3. Create/get the unique GLOBAL Scope, create exactly one active GLOBAL ADMIN Assignment, append the registered bootstrap Audit/Outbox event, and persist the durable bootstrap outcome in one transaction.
4. A retry after commit returns/recognizes the existing outcome without duplicating Assignment or events. Parallel attempts through independent connections have one winner.
5. Runtime direct DML on Scope, Assignment, Audit, and Outbox remains denied; Runtime cannot execute the bootstrap routine or acquire the owner/migrator identity. GUC/ContextVar spoofing cannot change this.
6. Tests prove active-superuser acceptance; inactive/non-superuser rejection; pre-existing GLOBAL admin rejection; concurrent attempts; Runtime denial; credential-path separation; forced rollback after Scope/Assignment/Audit/Outbox; and exact Actor/executor provenance.

**Disposition:** a one-time Django management command and a basic one-time unit test exist. A secure owner/migrator database execution boundary, complete concurrency/rollback proof, and production-schema bootstrap acceptance remain OPEN. This audit changed documentation only; no code, migration, SQL DDL, database role/grant, credential, key, database, merge, or deployment was changed.


### Correction and source audit — Django Audit/Outbox event registry versus verifier operation 1 (2026-11-22)

A fresh read of the current branch source requires a precision correction to earlier shorthand that described `record_catalog_event()` as accepting free-form event labels without a closed registry. **The current Django source does contain and enforce a closed application-level event registry.** That is useful existing protection and must be preserved; it does not, however, implement the signed PostgreSQL operation 1.

**Confirmed Django-side controls:**
- `catalog/services/event_registry.py` defines a closed `EVENT_SPECS` map keyed by exact `(action, event_type)`, with allowed aggregate types, revision types, exact payload key sets, and field type/value validators.
- `record_catalog_event()` invokes `validate_event_contract()` before writing; unknown action/event pairs, wrong aggregate/revision types, missing/extra payload keys, and invalid field values are rejected.
- It requires a persisted, active, authenticated Actor; validates exact revision ownership; and calls `_validate_event_semantics()` to cross-check persisted Scope, role Assignment/authority, Category Transfer, lifecycle/review, PublicationGroup, and media-usage facts where applicable.
- Audit and Outbox rows use the same event ID. The function uses idempotent get-or-create behavior and rejects reuse of an event ID with changed immutable content. It runs inside `transaction.atomic()`, so the caller's domain mutation and the Audit/Outbox pair can roll back together.
- Existing tests cover exact registry payloads, unknown action/event pairs, aggregate/revision mismatch, missing/extra/wrong-type payload fields, Scope event mismatch, event-ID content conflict, rollback, and Audit/Outbox immutability.

**What remains open for operation 1:**
- The Django registry and ORM helper are not a database privilege boundary. An ordinary Runtime SQL session with direct INSERT on Audit/Outbox could bypass them; production Runtime must have no direct DML on either table.
- The disposable signed verifier still has only a fixed synthetic/no-op Audit/Outbox fixture for operation 1. It does not yet implement the complete current Django event registry, event-family payload schemas, semantic cross-checks, or real Catalog Audit/Outbox rows.
- The successful signed role and Category Transfer proofs cover their own paired synthetic Audit/Outbox effects. They do not prove the generic operation-1 dispatcher or every media, publication, review, lifecycle, Scope, bootstrap, and other event family.
- The verifier must not become a generic signed append of caller-selected labels and JSON. It must implement a closed, versioned operation/event registry, bind the exact event and Actor fields, resolve aggregate/revision through fixed table/model mappings, and independently verify each event family's persisted-state preconditions and postconditions in the same transaction.
- Actor snapshot/retention semantics remain a separate schema requirement: the current Audit model retains only a nullable live User FK with SET_NULL, so historical Actor identity is not durable after user deletion. The signer/verifier contract must bind the immutable Actor snapshot once that schema is designed.
- The current Outbox model has no worker lease token/owner/expiry contract. Append authority must remain separate from delivery-state authority; dispatch stays disabled pending the dedicated worker design.

**Disposition correction:** Django's closed event registry, semantic validation, idempotency, and atomic ORM append are implemented in source and have focused unit tests. Signed PostgreSQL operation 1, real-schema Runtime DML denial, Actor snapshot retention, and complete verifier-side semantic parity remain OPEN / CRITICAL. This is a documentation correction and source audit only; no code, migration, SQL DDL, database role/grant, credential, key, database, merge, or deployment was changed.


### Outbox delivery source audit — append path versus worker state machine (2026-11-22)

A recursive source-tree inventory found no Catalog Outbox dispatcher, delivery worker, claim service, retry service, worker management command, or lease-recovery implementation. The existing implementation is an append path plus a partially guarded mutable delivery record; it is not a functioning worker protocol.

**Confirmed current schema and guards:**
- `CatalogOutboxEvent` stores event identity/type, aggregate, schema version, immutable payload, status, attempt count, next-attempt timestamp, delivered timestamp, last error, and created timestamp.
- Migration `0021_catalog_audit_outbox.py` prevents deletion and mutation of event identity/payload. It prevents attempt-count decrease and changes after terminal `DELIVERED`/`DEAD` states, and restricts status values to the known enum.
- The database trigger does not enforce a complete transition graph. Before terminal state, it does not bind a state change to a worker identity, claim token, lease expiry, or current lease owner.
- The model's `save()` rejects updates to persisted Outbox rows; the source tree contains no dedicated service that performs legitimate delivery-state transitions.
- The existing tests verify append atomicity, payload/event identity immutability, terminal behavior, and rejection of unauthorized model/raw changes. They do not prove a worker claim/lease/retry protocol because none is implemented.

**Required boundary remains the approved contract:**
- Runtime may append an Outbox row only through the signed, closed-registry verifier operation. That capability does not grant delivery-state mutation.
- A dedicated `pinmarket_outbox_worker` principal may EXECUTE only narrow SECURITY DEFINER claim/complete/retry/recover routines. It must not INSERT or DELETE Outbox rows and must not mutate event identity, payload, aggregate, or Audit.
- Claim must be atomic and concurrency-safe (for example, `FOR UPDATE SKIP LOCKED`), assign an unguessable lease token and expiry, and increment attempts monotonically.
- Completion/retry must require the current lease token and reject stale workers. Expired leases need a separately specified recovery transition. `DELIVERED` and `DEAD` are terminal absent a separately audited owner recovery path.
- Delivery is at-least-once; event ID remains the downstream idempotency key. Retry/backoff limits, bounded error storage, dead-letter handling, observability, and crash recovery must be specified before implementation.

**Disposition:** append schema and immutable-event guards exist; a production dispatcher, worker identity, lease fields, transition-enforcing routines, and independent-connection concurrency/crash-recovery tests do not. Outbox dispatch must remain disabled. This audit changed documentation only; no code, migration, SQL DDL, role/grant, credential, key, database, merge, or deployment was changed.


### Signed Scope-create operations 4/5 — typed contract freeze proposal (2026-11-22)

A dedicated contract was added at `CATALOG_SCOPE_CREATE_OPERATION_V1.md` and linked from `CATALOG_GOVERNANCE_PROTECTED_OPERATION_CONTRACT_v1.md`. This advances the design beyond a generic gap list but is still a proposal; no verifier, codec, adapter, migration, or database change was implemented.

**Wire semantics now explicit:**
- Operation 4 requires envelope operation `CATEGORY_SCOPE_CREATE`, Actor type USER, requested `scope_type=CATEGORY`, and mandatory target exactly `(CATEGORY, category_id)`.
- Operation 5 requires `ENTITY_SCOPE_CREATE`, Actor type USER, requested `scope_type=ENTITY`, and mandatory target from the nine stable identity types: Category, Product, ProductModel, ProductVariant, AttributeDefinition, AttributeChoice, Brand, VariantPackage, ProductRelationship. USER and all Revision rows are rejected as Scope targets.
- For both operations, the envelope's common `scope_id` is the selected authority Scope ID, **not** the new Scope ID. The new ID is generated by PostgreSQL and returned in the durable outcome. The payload does not duplicate Actor, operation, target, requested Scope type, command ID, nonce, or authority Scope ID.
- Proposed payload v1 is fixed binary `!Q16sH + reason_utf8`: positive authority Assignment ID, non-zero correlation UUID, 1..512-byte NFC/trimmed/non-NUL reason. To preserve existing behavior, v1 signs the current fixed service reason `Catalog authorization scope created`; it does not introduce a new user-supplied reason API.
- The proposed Audit event must be a new `catalog.governance.scope_created.v2` closed-registry entry with exact keys `scope_id`, `scope_type`, `authority_assignment_id`, `authority_scope_id`, `authority_role`. Existing v1 payload semantics are not changed in place. Authority role is derived from the locked Assignment, not accepted as a caller claim.
- `command_id` is proposed as the command idempotency key and the new event's event_id. Outcomes distinguish CREATED (one Scope + one Audit/Outbox) from EXISTING (existing Scope, no second creation event). Exact retries return the original durable outcome.

**Source compatibility and uncovered behavior:**
- Current `get_or_create_catalog_scope()` already implements a closed Django target-class map and exact/category/global authority precedence. Category resolution is identity-level for Product, inherited through Product for ProductModel/ProductVariant/VariantPackage, and intentionally absent for AttributeDefinition, AttributeChoice, Brand, and ProductRelationship.
- Current Scope model has exact shape checks, target-specific uniqueness, and immutability. Migration 0020 protects UPDATE/DELETE; migration 0024 validates ProductRelationship ENTITY shape and immutable identity but does not authorize general Scope INSERT.
- Current Scope-create service does not lock/re-read the target identity before authorization; it accepts the supplied persisted model instance. It does not retain authority Assignment/Scope provenance in the current Scope-created event. Its current event registry v1 requires exactly `scope_id` and `scope_type`; adding provenance in place would violate the closed schema. The v2 event is therefore a deliberate compatibility requirement, not a cosmetic rename.
- The existing governance test proves CATEGORY creation and denied creation by an underprivileged actor. The test inventory does not show equivalent service-path coverage for ENTITY creation across the nine target types or the signed operation contract.
- The disposable proof codec recognizes operation codes 4 and 5 but `payloads.py` has no Scope-create payload codec and the PostgreSQL verifier has no operation-4/5 mutation implementation. Merely reserving operation codes is not implementation evidence.

**Lock-order status:** the proposed target-lock prefix follows the existing Category Transfer rule Category → Product → transfer aggregate → authority Assignment. For Scope creation it proposes Category (when applicable) → Product (when applicable) → concrete target identity → matching Scope row (if existing) → selected authority Assignment. This is not yet approved for SQL: the full publication, lifecycle, Category Transfer, and role grant/revoke lock graph must be reconciled before DDL. In particular, concurrent distinct-authority commands racing one unique Scope must revalidate the losing command's own Actor/authority after the uniqueness conflict.

**Remaining implementation gates:** actual PostgreSQL payload parser and golden vectors; exact-byte signature verification; active Actor/target/authority/Permission/RolePermission re-evaluation; authority revocation race; duplicate and competing command outcomes; Scope/Audit/Outbox/outcome/replay atomicity; real Runtime login direct-DML denial; GLOBAL denial; and independent-connection tests against the actual Catalog schema.

This is documentation-only. No application source, proof SQL, migration, database role/grant, credential, signing key, database, merge, or deployment was changed.


### Scope-create contract refinement — target-chain lock order and event compatibility (2026-11-22)

A second source pass reconciled the proposed operation-4/5 lock prefix with `catalog/services/lifecycle.py`, `publication.py`, `category_transfer.py`, and `relationships.py`.

- Product-family lock order is now explicitly Category → Product → ProductModel (when present) → ProductVariant (when present) → VariantPackage (when applicable), followed by existing matching Scope (if any), then selected authority Assignment.
- Category Transfer already locks Category endpoints in sorted order before Product. Lifecycle locks Product → Model → Variant. Publication locks Category identities before its dependent identity validation. The proposed Scope-create chain preserves these shared prefixes.
- Because Product.category_id can change only through the separately governed transfer path, the verifier must discover candidate parent IDs, lock Category first, then lock/re-read Product and every child FK. If the parent/category chain changed between discovery and lock acquisition, abort and retry from the beginning; never acquire a newly discovered Category lock after already holding Product/child locks.
- ProductRelationship remains a standalone target and does not inherit Category authority. AttributeDefinition, AttributeChoice, and Brand likewise have no implicit Category inheritance.
- Existing Scope-created event v1 is an exact two-key closed-registry schema. The proposed signed operation therefore requires a separate `catalog.governance.scope_created.v2` event with authority Assignment/Scope/role provenance; v1 must not be widened in place.
- Existing service reason is a fixed literal (`Catalog authorization scope created`). The proposed v1 signed payload preserves that behavior and does not invent a new user-supplied reason API.

This is a source-backed lock-order refinement, not a claim that every global lock interaction has been proven. Before SQL DDL, remaining publication/review/media/identity and grant/revoke interleavings still require a complete wait-for/deadlock matrix and independent-connection tests.


## Scope-create lock-graph audit — concrete inversions (2026-11-22)

Audited all files under `catalog/services/` plus the authorization, lifecycle, publication, review, relationship, media, Category Transfer, revision, attribute, brand, and VariantPackage call paths. This was a source-level audit; no concurrency test was run and no application code was changed.

**Finding: operations 4/5 implementation remains blocked.** The proposed Category → Product → ProductModel → ProductVariant → VariantPackage → Scope → authority Assignment sequence is a proposed operation-specific order, not the current global service order. Five concrete inversion families were found:

1. `relationships.create_product_relationship_revision()`: locks edit-draft Assignment(s) before endpoint Revision rows and Product-family identities; publication locks revisions/identities before publish Assignment(s). Assignment ↔ Revision/identity deadlock schedule exists.
2. `variant_packages.create_variant_package()`: locks Assignment before Product-family identity chain; publication and proposed Scope create use identity → Assignment. Assignment ↔ identity schedule exists.
3. `variant_packages.create_variant_package_revision()`: locks Product-family identities/VariantPackage before ProductVariantRevision; publication locks member Revision before dependent identity. Identity ↔ Revision schedule exists.
4. `revisions.create_category_attribute()`: CategoryRevision → Assignment → AttributeDefinition; proposed AttributeDefinition Scope create is AttributeDefinition → Assignment. Assignment ↔ AttributeDefinition schedule exists.
5. Existing ProductRelationship editing takes Assignment before ProductRelationship identity; proposed ProductRelationship ENTITY Scope create takes Relationship identity before Assignment. Assignment ↔ Relationship schedule exists.

Other observed prefixes include lifecycle Product → Model → Variant; Category hierarchy writes sorted Category identities → Assignment; publication group creation ReviewRequest → Category (where applicable) → endpoint revisions → identities → Assignment; publication execution Group → Members → ReviewRequests → revisions → Category → dependent revisions/identities → Assignment; revision review decisions ReviewRequest → Assignment; identity lifecycle review identity chain → ReviewRequest → Assignment; media attach owner revision → Assignment → Asset → Derivative; Category Transfer helper contract sorted Category endpoints → Product → transfer aggregate → Assignment.

Required next work: design a shared/versioned lock protocol, resolve all five inversions without moving final authorization checks outside the protected transaction, inspect trigger/FK/implicit locks and non-service writers, then implement independent-connection PostgreSQL deadlock/race tests. Include Scope-create races against relationship editing, VariantPackage creation, CategoryAttribute creation, grant/revoke, and Category Transfer. No DDL, migration, runtime role, credential, signer, application code, database, merge, or deployment was changed in this audit.


Remediation design: [`CATALOG_LOCK_ORDER_RECONCILIATION_PLAN_V1.md`](CATALOG_LOCK_ORDER_RECONCILIATION_PLAN_V1.md). This plan defines the proposed shared lock protocol, path-by-path corrections, SQL/trigger/FK audit, and required independent-connection PostgreSQL schedules. It is not implementation authorization; operations 4/5 remain blocked until source corrections and PostgreSQL concurrency evidence are reviewed.


## Cross-domain lock-graph extension: GTIN and Measurement (2026-11-22)

The lock audit scope was expanded beyond Catalog-local services. Two additional confirmed inversions were found:

1. GTIN request paths for REVOKE/REASSIGN/CORRECT lock `GTINCurrentAssignment` before CatalogRoleAssignment authorization, while approval locks permission Assignment(s) before current-assignment rows. REASSIGN also locks current assignment before target VariantPackageRevision. Normalize to package revision(s) → Product-family identity chain(s) → final permission Assignment(s) → GTINCurrentAssignment row(s), all in stable order; approval must use the same shared-row order. See §8.1 of `CATALOG_LOCK_ORDER_RECONCILIATION_PLAN_V1.md`.
2. Catalog AttributeDefinitionRevision creation locks MeasurementUnit identity before MeasurementUnitRevision, while MeasurementUnit revision publication locks the revision before the unit identity. Normalize to MeasurementUnitRevision → MeasurementUnit identity and revalidate the current pointer. See §8.2 of the lock-order plan.

These findings supersede any interpretation that the initial five Catalog-local inversion families represented the complete lock graph. The first corrections in commit `6f0f9c53d49005a26e1e2f23df2de2ba4f167e08` are undergoing PostgreSQL regression run #111; they do not yet close the cross-domain graph. No GTIN/Measurement code has been changed in this extension.


## Lock-order correction verification update — 2026-11-22

- **Batch A** (commit `6f0f9c53d49005a26e1e2f23df2de2ba4f167e08`) passed full Catalog/Measurement PostgreSQL workflow #111, run ID `44991593868`. System check and migration dry-run passed; full regression passed. The targeted step was skipped, not passed independently.
- **Batch B** (commit `be926438faa75386bb3312a4a36027e5396a5b49`) addresses GTIN request/approval lock order and MeasurementUnit revision pinning order, adds order regression tests, and is under full PostgreSQL workflow #112, run ID `44992379624`. Result is pending.
- Overall lock graph remains OPEN: GTIN/Measurement concurrency schedules, publication member-revision global ordering, implicit DB locks, and independent-connection tests remain required. Neither batch authorizes Scope-create verifier DDL or production rollout.


## Relationship endpoint lock sort-key alignment — 2026-11-22

Publication and relationship creation both acquired endpoint revision rows before identity rows, but their sort keys differed: publication used `(level, identity_id, revision_id)`, while relationship creation used `(level, revision_id)`. Since those IDs need not correlate, the two paths could acquire shared endpoint revisions in opposite order. Commit `2e6c4784e9b61b8f59937cbbdfa600836d17551c` aligns relationship creation to the publication key and adds a regression test with deliberately reversed identity/revision PK order. Full PostgreSQL run #113 (`44992630661`) is queued; validation is pending.


## Publication owner identity lock correction — 2026-11-22

Publication previously locked permission Assignment rows before later updating owner identities for AttributeDefinition, AttributeChoice, Brand, VariantPackage, and ProductRelationship revisions. Their edit services take owner identity locks before Assignment, creating deadlock cycles. Commit `56ea764a8e800bb6d9f47fd600ed28016e5214e8` adds stable model-rank/PK owner locks before publish permission checks; VariantPackage publication also locks its Product-family parent chain first. A Brand owner-before-permission order test was added. Full PostgreSQL run #114 (`44992829519`) is pending. The relationship endpoint sort correction from commit `2e6c4784e9b61b8f59937cbbdfa600836d17551c` is included in this tested head; its standalone run #113 was cancelled after supersession.


## Attribute-value choice lock correction — 2026-11-22

`set_attribute_value_choices()` previously acquired the AttributeValue row before the owner revision's permission Assignment, opposite to `set_attribute_value()` (owner revision → Assignment → value row). Commit `f06a0cf14f16032659cd7e5b21204cdc0f0faff4` changes choice updates to discover owner FK unlocked, lock owner revision, authorize, then lock/re-read the value and verify ownership. An order regression test was added. Full PostgreSQL run #115 (`44993019706`) is queued.


## CI and media lock correction update — 2026-11-22

- Batch B GTIN/Measurement corrections passed full PostgreSQL run #112 (`44992379624`). System checks and migration dry-run passed; full Catalog/Measurement regression passed. Targeted step was skipped.
- Combined run #115 (`44993019706`) is in progress for relationship endpoint sort-key alignment, publication owner identity locks, and attribute-value choice lock ordering (commit `f06a0cf14f16032659cd7e5b21204cdc0f0faff4`). Standalone runs #113/#114 were cancelled after supersession; their changes are included in #115.
- Migration 0030's media-usage DELETE trigger locks the owner revision. `remove_catalog_media_usage()` previously held usage and permission locks before that trigger attempted the owner lock. Commit `2c886f5da8b0d0710d12f3f5a144b4f9d2f5a314` changes the order to owner revision → permission Assignment → usage row and adds an order test. Full run #116 (`44993209370`) is pending.
- The graph remains open until #115/#116 complete and independent-connection PostgreSQL schedules cover the identified owner/Assignment, media-trigger, attribute-value, GTIN, Measurement, and Scope-create races.


## Residual trigger/Runtime-DML lock boundary — 2026-11-22

Service-order corrections do not establish safe lock ordering for arbitrary direct SQL. The audit identified row-level trigger paths where a direct DML statement acquires a child/current row before the trigger locks its owner/target: CatalogMediaUsage DELETE (`0030`), AttributeValueChoice integrity guards (`0008/0009/0032`), and GTIN approval (`0017`). ProductCategoryAssignment history trigger (`0039`) locks transfer aggregate then Product, while the intended service path is Category → Product → aggregate; direct history writes are owner-only and must be proven denied to Runtime. See §15 of `CATALOG_LOCK_ORDER_RECONCILIATION_PLAN_V1.md`.

Before declaring the database lock graph closed, inspect effective privileges under the actual non-owner Runtime login for these tables. If direct DML remains possible, deny it or design a reviewed DB-side lock coordinator/operation API. The existing synthetic verifier proof for governance tables does not cover these domain tables.


## Measurement lock-order finding correction — 2026-11-22

A deeper shared-row review reclassified the previously reported MeasurementUnit revision/identity mismatch: it is not a confirmed deadlock. AttributeDefinitionRevision creation locks the unit identity and reads the immutable current PUBLISHED revision; MeasurementUnit publication locks a different DRAFT revision row before the unit identity. There is no shared revision-row wait cycle. The additional revision lock and retry logic introduced in Batch B are unnecessary and will be reverted, along with its order test. Run #112 passed the code as tested, but the architecture plan now correctly excludes this from the confirmed inversion set. See §16 of the lock-order plan.


## Concurrency proof and CI update — 2026-11-22

- Full PostgreSQL run #115 passed for commit `f06a0cf14f16032659cd7e5b21204cdc0f0faff4` (`44993019706`): Django checks, migration dry-run, and full Catalog/Measurement regression succeeded; targeted step skipped.
- Media removal service lock-order correction is under run #116 (`44993209370`).
- Commit `04b07010cbb88fe9a58d53615c7d3d5cc7b668fb` adds four independent-connection PostgreSQL concurrency tests: Brand alias vs publication, scalar vs choice attribute updates, media removal vs publication/DELETE trigger, and GTIN correction vs approval. It also reverts the unnecessary MeasurementUnit revision lock per the corrected audit. Full run #117 (`44994402452`) is pending.
- Run #117 includes the media service correction from #116's head. No migrations, database changes, Runtime role, credential, merge, or deployment.


## Lock-audit reclassification — 2026-11-22

A fresh current-source inspection corrected three earlier descriptions: `create_category_attribute()` already locks CategoryRevision → AttributeDefinition → Assignment; existing ProductRelationship editing now locks endpoint revisions → Product-family identities → ProductRelationship → Assignment; neither remains an open inversion. `create_variant_package()` had a real Assignment → Product-family inversion and is fixed. The pinned ProductVariantRevision in `create_variant_package_revision()` is an immutable PUBLISHED row, distinct from the DRAFT VariantPackageRevision that publication locks; no shared-row cycle exists. Its extra `select_for_update()` is unnecessary and will be removed, preserving Product-family identity → VariantPackage → Assignment order. See §18 of the lock-order plan.


## Publication lock normalization and CI — 2026-11-22

- Full PostgreSQL run #116 passed for media removal lock correction commit `2c886f5da8b0d0710d12f3f5a144b4f9d2f5a314` (`44993209370`): Django checks, migration dry-run, and full Catalog/Measurement regression passed; targeted step skipped.
- Commit `9f55f24a2dda607d2f8ee50ad2d4303289880c2a` changes publication locking to stable member PK → ReviewRequest PK → revision model-priority/PK order, preserving presentation order separately. A reversed-member-order regression test was added.
- The same commit removes the unnecessary row lock on immutable PUBLISHED ProductVariantRevision pins in VariantPackageRevision creation; Product-family identities and VariantPackage are locked before final permission.
- Independent-connection concurrency tests now cover Brand alias vs publication, VariantPackage creation vs publication, relationship edit vs publication, scalar vs choice attribute updates, media usage removal vs publication, and GTIN correction vs approval.
- Run #117 (`44994402452`) is in progress; run #118 (`44995400831`) is pending for the latest batch. No migrations, database changes, Runtime role, credential, merge, or deployment.


## Remaining multi-object permission lock gap — 2026-11-22

A further source audit identified a remaining possible deadlock class: repeated per-object `has_catalog_permission(..., lock=True)` calls acquire selected CatalogRoleAssignment rows one at a time in request/endpoint order. This affects publication group create/publish, ProductRelationship source/target edit, and GTIN multi-revision reassignment/approval/rejection. With separate category-scoped assignments A/B, concurrent transactions can acquire A→B and B→A even after revision/identity ordering is normalized.

Required next step is a fail-closed batch permission-lock helper: discover all candidate assignments for all checks, lock candidate rows globally by PK (including inactive candidates), then revalidate every permission against the same locked selected Assignment; abort/retry if authority selection changed. Add independent-connection PostgreSQL tests using reversed object orders and two Category-scoped assignments. This remains OPEN/BLOCKING for declaring the global lock graph closed and for Scope-create operations 4/5. See §22 of `CATALOG_LOCK_ORDER_RECONCILIATION_PLAN_V1.md`.


## Reconciliation update — batch Assignment locking and PostgreSQL regression (2026-11-22)

This section supersedes the older end-of-file statement that the multi-object permission Assignment lock gap was still open.

- The application now uses `require_catalog_permissions(actor, checks)` for multi-object permission authorization. It discovers candidate Assignments across all checks, includes inactive candidates, locks the combined set in ascending PK order with `select_for_update(of=("self",))`, and re-resolves each permission against the locked rows.
- The helper is applied to publication group create/publish, ProductRelationship source/target revision edits, and GTIN multi-revision request/review paths.
- PostgreSQL two-connection tests cover reversed object order and an inactive Assignment concurrently revoked while authorization waits. The latter verifies that authorization re-evaluates the locked row and selects an active GLOBAL fallback rather than trusting the pre-lock state.
- Migration `0044_legacy_attribute_value_trigger_table_safe_guards` corrects the legacy trigger function installed by migration `0008`; the Product, ProductModel, and ProductVariant table branches no longer reference columns absent from the triggering table. The regression suite additionally exercises a ProductModel value UPDATE.
- GitHub Actions run #136 (`45010535395`) passed the full Catalog/Measurement PostgreSQL regression, Django checks, and migration dry-run for commit `32a8f25bca6a3a74110e3ae542b0d232bfee1b5a`.
- GitHub Actions run #137 (`45010691417`) passed the same checks and full regression for HEAD `e13121e4353d8421f94d1bb30bd0d0e75d4e4773`. The separate targeted-test step was skipped by workflow condition; the full regression is the evidence.

**Current boundary:** service-level multi-object Assignment lock ordering is implemented and regression-tested. This does not close the global database lock graph. Trigger/FK/implicit-lock analysis and effective Runtime privilege evidence for every trigger-sensitive table remain open. The existing disposable signed-write proof is synthetic and asserts direct DML denial only for Assignment, Audit, and Outbox; it is not actual-schema Runtime privilege proof. Scope-create operations 4/5 remain blocked. No production/development database, Runtime role/grant, verifier DDL, migration application, credential, or deployment was changed.

## Expanded trigger/implicit-lock audit — 2026-11-22

A targeted source audit expanded the database-trigger inventory beyond media, AttributeValueChoice, GTIN, and Product Category transfer. It now explicitly includes scalar Product/Model/Variant attribute values, CategoryAttribute and CategoryAttributeChoice, CategoryRevision parent-edge serialization, ProductCategoryAssignment history, and both Category Transfer aggregate/decision triggers. The lock behaviors and required Runtime DML dispositions are recorded in §23 of `CATALOG_LOCK_ORDER_RECONCILIATION_PLAN_V1.md`.

Key conclusion: the service-level lock-order corrections and their passing PostgreSQL concurrency tests do not constrain arbitrary direct SQL. Several BEFORE triggers acquire owner/parent rows only after the triggering statement has already targeted the child/request row. Effective Runtime DML denial is therefore a separate critical gate; the synthetic signed-write proof still covers only Assignment, Audit, and Outbox.

The next proof must derive effective privileges from the migrated schema for every table/sequence and the intended Runtime/owner/migrator/verifier principals, then exercise ORM-equivalent and raw SQL denial under a fresh actual-schema Runtime login. No assumption is made that untested tables are writable or protected. The synchronous service-write compatibility problem must be solved as part of the final verifier/API integration.

No application code, migration, database, role, grant, credential, or deployment was changed by this source/documentation audit.


## Additional trigger inventory pass — 2026-11-22

A second migration pass added the Measurement pin guards (`0018`), ProductRelationship publication guard (`0024`), Catalog Product/Model/Variant identity and revision lifecycle guards (`0029`), and ReviewDecision request-row serialization guard (`0022/0029`) to the lock graph. Their exact lock behavior, service-order alignment, and Runtime disposition are recorded in §24 of `CATALOG_LOCK_ORDER_RECONCILIATION_PLAN_V1.md`.

The review confirms that immutable published MeasurementUnitRevision pins are read rather than locked, so the earlier Measurement revision/identity finding remains correctly reclassified as not a deadlock. It also distinguishes integrity triggers from authorization: ProductRelationship, lifecycle, and review triggers do not replace exact service-level permission checks.

This remains a static migration-source audit. Foreign-key/unique-index waits, every trigger interaction, and effective Runtime privileges still require database-backed proof. No application code, migration, database, role, grant, credential, or deployment was changed.


## Complete migration-file trigger scan and implicit-lock findings — 2026-11-22

A filename-level scan was completed across the current Catalog and Measurement migration directories (44 Catalog migration files and 3 Measurement migration files). Early trigger families now included in the lock reconciliation include initial Product-family parent/current-revision guards, deferred Product/Category publication constraints, AttributeDefinition and AttributeChoice immutability/configuration guards, Brand and VariantPackage revision guards, and publication-context checks.

The scan distinguishes explicit row locks from PostgreSQL implicit waits. FK checks, unique/exclusion-index conflicts, deferred constraint triggers, cascades, and sequence/index behavior cannot be certified from the absence of FOR UPDATE in trigger SQL. The required actual-schema catalog inventory and multi-connection commit-time schedules are specified in §25 of CATALOG_LOCK_ORDER_RECONCILIATION_PLAN_V1.md.

The existing disposable privilege proof remains limited to synthetic Assignment/Audit/Outbox tables. It does not prove the effective privileges of the actual PinMarket Runtime role on the migrated Catalog/Measurement schema. The final proof must include effective grants, inherited/PUBLIC/default privileges, ownership, role memberships, sequence/function privileges, direct SQL denials, and successful ordinary service workflows.

No application code, migration, database, role, grant, credential, or deployment was changed during this source scan.


## PostgreSQL privilege inventory harness — CI validation (2026-11-22)

- Added database-owner and effective database CONNECT/CREATE/TEMPORARY privilege inventory to `devtools/postgres_privilege_proof/inspect_actual_schema.sql`.
- Extended the disposable PostgreSQL 18 runner to execute the read-only inventory after real project migrations under `pinmarket_runtime`, `pinmarket_migrator`, and the effective NOLOGIN `pinmarket_owner` / `pinmarket_verifier` roles (via `SET ROLE`). The inventory includes effective identities, memberships, ownership, database/schema/table/sequence/function privileges and ACLs, constraints/FKs, unique/exclusion indexes, and triggers.
- CI run **45015448147** on commit `e82b654f96b90b25bb07980d749dc2ecbf292b47` passed. The complete disposable privilege proof also passed and cleaned up its isolated container.
- This is PostgreSQL-backed validation of the inventory against the migrated schema, **not** evidence from an existing development/production database and **not** a complete all-domain Runtime privilege/ordinary-workflow acceptance proof. The actual Runtime role/grants, all trigger-sensitive direct-DML dispositions, and complete implicit-lock/wait-for graph remain OPEN. Scope-create operations 4/5 remain blocked.


## Six-table protected-write proof update (2026-11-22)

- Extended the disposable PostgreSQL 18 privilege proof to assert Runtime SELECT-only access and direct INSERT/UPDATE/DELETE denial for all six protected tables: Scope, RoleAssignment, AuditEvent, OutboxEvent, Permission, and RolePermission. Scope, Permission, and RolePermission now have explicit independent raw SQL denial attempts.
- The read-only actual-schema inventory now includes PostgreSQL 18 `MAINTAIN` in effective table privileges.
- GitHub Actions run **45015795917** passed on commit `e22eb74b2dc28b95c1e28a4cecc0f94efa2ef770`. The complete disposable privilege proof, four-context schema inventory, ORM/raw SQL denial checks, signed command/replay checks, atomicity, and migration/runtime DDL separation passed.
- Evidence remains limited to a disposable synthetic grant model. It does not prove existing development/production role grants, ordinary application workflow compatibility under final Runtime privileges, or completed signed Scope-create/publication/Outbox APIs. Actual Runtime identity evidence and the complete implicit-lock/wait-for graph remain OPEN; Scope-create operations 4/5 remain blocked.


## Deferred-FK footprint from PostgreSQL 18 schema inventory (2026-11-22)

The actual-schema inventory harness was executed successfully in CI run **45015795917** against a disposable database with the full current migration set. The first Runtime-login context reported 209 foreign keys across `public`, including 171 attached to Catalog/Measurement tables. All 171 are validated `DEFERRABLE INITIALLY DEFERRED` constraints with `NO ACTION` update/delete behavior. Their referenced-table families are 111 Catalog, 49 Accounts, 9 Measurement, and 2 Media Assets constraints. The same inventory found 134 Catalog/Measurement unique/primary index entries (all B-tree; 45 partial; no exclusion indexes) and 123 non-internal Catalog/Measurement trigger rows.

This is concrete schema evidence, not a complete lock proof. Deferred FK checks, unique-index conflict waits, and trigger-induced waits still need a complete wait-for matrix and independent-connection commit-time schedules. The data came from a disposable migrated schema, not the existing development/production database. Scope-create operations 4/5 remain blocked.


## Partial unique-index concurrency inventory (2026-11-22)

The PostgreSQL 18 schema inventory identified 45 partial unique B-tree indexes across Catalog/Measurement, grouped as: AttributeValueChoice (3), CatalogMediaUsage (12), CatalogReviewRequest (12), CatalogRoleAssignment (1), CatalogScope (10), GTINChangeRequest (3), ProductCategoryAssignment/ProductCategoryTransfer (3), and MeasurementUnit base-unit uniqueness (1). There are 134 unique/primary B-tree index entries in total and no exclusion indexes.

These indexes create transaction wait points independent of explicit `SELECT FOR UPDATE` order. The lock reconciliation must include duplicate-key races for each family, including media attach/remove/reorder, review creation/decision, role grant/revoke, Scope creation, GTIN pending requests, Category Transfer, and base-unit designation. The 45-index inventory is from the disposable migrated PostgreSQL 18 schema; it is not by itself a deadlock proof. Independent-connection schedules and the complete wait-for graph remain OPEN; Scope-create operations 4/5 remain blocked.


## Disposable PostgreSQL 18 privilege proof — corrected inventory SQL (2026-11-22)

- Commit `281aadcef5360cbe7e64f5bffca4d42dd7498048` corrected the PostgreSQL `acldefault()` argument typing and the `pg_class.relforcerowsecurity` catalog-column reference in the read-only inventory.
- GitHub Actions run **45016781838** (workflow run #47, `Disposable PostgreSQL Privilege Proof`) completed **SUCCESS** on that exact commit. The log confirms checkout of the exact branch HEAD, PostgreSQL 18 startup in an isolated loopback-only/tmpfs container, real Django migrations through Migrator → Owner, and successful inventory execution under Runtime, Migrator, Owner, and Verifier effective identities.
- The inventory covered 78 public relations and 74 sequences. In the disposable candidate grant model, Runtime had SELECT but no table DML/DDL-like relation privileges and no sequence privileges; Migrator had no direct table DML and could SET ROLE Owner; Owner retained ownership privileges; Verifier had only the narrow governance write surface. The proof assertions confirmed Runtime ORM/raw-SQL denial for the six protected governance tables, GUC-spoofing resistance, signed-command validation, replay rejection, and Audit/Outbox atomicity.
- The runner removed only its uniquely labelled disposable PostgreSQL container after success. No existing development/production database, role, grant, credential, migration state, or deployment was touched.

**Evidence boundary remains strict:** the four identities and grants above were created inside the disposable harness. This run validates the inventory SQL and the candidate privilege boundary; it does not reveal actual environment roles/grants and does not prove ordinary application write workflows under the blanket read-only Runtime model. That model is not yet a deployable Runtime grant design.

**Next blocking work:** reconcile the synchronous Django write paths with a narrowly scoped, production-viable write API; define per-table Runtime DML dispositions for all trigger-sensitive tables; then add actual-schema denial and successful ordinary-workflow tests. In parallel, the 45 partial unique-index families, 171 deferred Catalog/Measurement FKs, and trigger-acquired lock edges still require adversarial independent-connection schedules and commit-time wait-for analysis. Scope-create operations 4/5 remain blocked.


## 26. Product INITIAL-history privilege proof and CREATE_PRODUCT architecture handoff (2026-11-22)

### Disposable PostgreSQL proof results

- **P8 / run #60:** Commit `3a63b2a886f7d66217054fa97289fc1eb6e7e9a9`; Disposable PostgreSQL Privilege Proof **SUCCESS** (`45037282305`). In the disposable database only, Runtime was temporarily granted Product INSERT and sequence access, and the Product AFTER INSERT trigger was replaced by a SECURITY DEFINER test function. Product creation produced exactly one matching INITIAL history row while direct history INSERT remained denied.
- **P8.1 / run #62:** Commit `1b435a06acefb2b43c48fc859b395b408925ab66`; Disposable PostgreSQL Privilege Proof **SUCCESS** (`45037922497`). After P8 cleanup revoked the temporary Product INSERT and sequence grants, a new Runtime connection confirmed table INSERT privilege and sequence USAGE were absent and both direct Product INSERT and direct sequence use failed with SQLSTATE 42501.
- **Ed25519 / run #147:** Commit `3a63b2a886f7d66217054fa97289fc1eb6e7e9a9`; PostgreSQL 18 pgsodium proof **SUCCESS** (`45037282302`).
- **Ed25519 / run #149:** Commit `1b435a06acefb2b43c48fc859b395b408925ab66`; PostgreSQL 18 pgsodium proof **SUCCESS** (`45037922492`). All workflow steps completed, including pinned pgsodium build, external Ed25519 verification, canonical codec/golden vectors, PostgreSQL parser, signature-bound Runtime API, and public-key-only SECURITY DEFINER boundary.

**Interpretation limits:** P8 proves a trigger mechanism only under temporary disposable Product grants and a disposable SECURITY DEFINER trigger replacement. P8.1 proves those temporary grants are removed and direct Product DML is denied afterwards. Neither run proves a signed Product-create operation exists. The pgsodium runs prove the shared envelope/signature mechanism, not Product authorization or Product-table integration.

### Architecture finding and accepted Product-create contract

- `CATALOG_PRODUCT_CREATE_SIGNED_OPERATION_V1.md` now records the signed `PRODUCT_CREATE` contract with operation code 9, Category-scoped `catalog.edit_draft` re-evaluation, Category → Actor → first qualifying Assignment lock order, verifier-owned Product INSERT, exactly one INITIAL history row, direct Runtime Product/history DML denial, exact replay, and typed durable Product/history IDs.
- D-PRC-001 and D-PRC-002 are resolved in `CATALOG_PRODUCT_CREATE_ARCHITECTURE_DECISIONS_v1.md`: any existing Category identity is eligible (including an unpublished Category); v1 preserves the existing no-Audit/no-Outbox behavior.
- DQ-10 Option B is approved in `ARCHITECTURE_DECISION_QUEUE_v1.md`: fixed SECURITY DEFINER lock coordinators and signed write routines; no broad Runtime UPDATE grants merely to support row locking.
- The disposable proof now implements the Product-create payload parser, typed replay result, Category/Actor/Assignment re-evaluation, INITIAL-history trigger, Runtime direct-DML denial, outcome-failure injection, exact replay, same-nonce rejection, and concurrent distinct Product creates. A typed `lock_product_create_authority()` coordinator has also been added so a Django service can acquire the Category/Actor/Assignment locks before signing, then call the verifier within the same outer transaction.
- CI run #168 (`45047837092`) passed the initial Product-create end-to-end proof on commit `551a30766965e00be99b37b0c856fa38e877c221`. CI run #179 (`45048397132`) passed the stronger rollback and concurrency proof on commit `cc21febe226b034ef174586996affcb1f7f5a3f5`. CI run #183 (`45048765576`) passed the typed lock coordinator, Runtime privilege boundary, rollback, replay, nonce, and distinct-command concurrency proofs on commit `90323a836eb388d65d4c9fda0ceff5d509155b74`.
- The production Django `create_product()` service still performs ORM Product INSERT, and migration `0038` still defines the INITIAL history trigger as invoker-security. The application envelope codec, Product-create payload builder, fail-closed Ed25519 signer, signed database adapter, and feature-flag route in `create_product()` are now present in the development branch. The flag defaults to disabled, so existing behavior is unchanged until the actual-schema migration and key/role provisioning are ready. Pgsodium proof run #69 passed after the shared envelope-codec refactor. The first shared-payload run (#190) exposed a proof-harness import-path issue (not a PostgreSQL/signature failure); the import path was corrected and run #191 (`45050761203`) passed. The full Django PostgreSQL suite for the application signer/adapter is still running in run #172, with the latest adapter changes queued in run #174. No actual-schema verifier migration, Runtime grant/credential, public-key provisioning, or production database change has been made.

### Regression scope

The last full Catalog/Measurement PostgreSQL regression remains run #157 (`45031505125`), PASS on commit `f8f3cd8185ea03ca4443784117d6974bafcd9a38` (355 tests). A compare from that commit to `1b435a06acefb2b43c48fc859b395b408925ab66` shows 15 commits ahead, zero behind, and changes only in architecture/proof documentation and `devtools/postgres_privilege_proof/**`; no application module or migration changed. Therefore the prior full regression remains applicable to the unchanged application code, but it is not a fresh full-suite run on the latest docs/proof commit.

### Next gates

1. Complete CI verification of the typed lock coordinator and Product-create proof, including its exact lock/authority return contract.
2. Reconcile the disposable proof against the real Catalog table/trigger schema and the approved DQ-10 lock order.
3. Implement the application-side Ed25519 signer interface and adapt `create_product()` to call the typed lock coordinator, sign the exact envelope, and consume it within one `transaction.atomic()`.
4. Add an additive actual-schema migration and PostgreSQL integration tests under a candidate least-privilege Runtime principal. Keep production grants, key installation, deployment, merge, and live-data mutation separately gated.


## 27. F1 Signed Product Create — current status after Stage 7 (2026-11-29)

**Accepted/closed earlier:** Stages 1-5. **Stage 6** readiness delivered at HEAD `b689c78f444b9b2507ad81d626110be0720a4532` (CI run `46145821611`, Full Suite run `46146739685`, both success). Feature Flag `CATALOG_SIGNED_PRODUCT_CREATE_ENABLED` is **OFF**; D4 (Runtime INSERT revocation) is **not executed**; no real Staging/Production work has been done.

**Stage 7 — Installer v5 (FUNCTIONALLY VERIFIED / ACCEPTANCE READY):** final verification evidence is recorded in `docs/runbooks/F1_STAGE7_FINAL_VERIFICATION_ADDENDUM.md` and the contract in `docs/design/F1_STAGE7_INSTALLER_V5_CONTRACT.md`. Synthetic PostgreSQL 18 suite: 349 tests, 2 skipped, zero failures; real Django-migrated PostgreSQL 18 schema: 299 tests, 16 skipped, zero failures; targeted Django tests 14/14; real-schema adapter 2/2; migrations and independent signer verification passed. One GitHub Actions Django/adapter job failed because the external PostGIS download/build environment failed; this is not recorded as a product-test failure. This status is not Staging/Production acceptance or deployment.

**Resolved 2026-11-29:** O-7.1 (owner-approved least privilege; pgsodium's own roles get no compensating grants; other pgsodium capabilities are outside the F1 support scope — DM-097) and O-7.2 (function identity is catalog-based, argument names are never part of identity — DM-098). **Open:** PG18/real-schema/CI proof, real Staging version (B2/B11), key custody sign-off (B5), stable `command_id` end-to-end (B8), retention (B6), alerting (B7), D4 gate (B12), merge (B13), clock sync (B10), real-Staging drills (B9).


## 28. F1 Stage 8 — Pre-Staging readiness closure (updated 2026-11-30)

**Stage 8 is a working title for the readiness workstream, not a claim that Staging has started.**

### Owner-approved architecture decisions

- **B5 / DM-099–DM-101:** signing is isolated in a dedicated process/component and non-human identity; Phase-1 key custody uses Secret Manager; ceremony requires two independent operators plus observer; key audit is append-only with no automatic deletion; no fixed rotation cadence is invented. See docs/runbooks/F1_STAGE6_B5_KEY_CUSTODY_SECURITY_REVIEW.md.
- **B8 / DM-102:** first real caller is the Django product-management form; UUIDv4 command identity is created before the first attempt and reused across retries; replay, payload conflict, authorization re-check and concurrency semantics are fixed. The real form integration and E2E proof do not yet exist. See docs/runbooks/F1_STAGE6_B8_COMMAND_ID_CALLER_INVENTORY.md.

### Remaining open gates

1. B8 implementation: locate and wire the actual Django product-management form; choose and prove durable browser retry state; add real-schema E2E proof under candidate Runtime identity.
2. B6: define command-ledger/key-audit retention, archival, capacity and restore policy.
3. B7: define security/operational alerts, ownership, thresholds and response runbooks.
4. B2/B10/B11: complete Staging server, PostgreSQL/pgsodium/PostGIS, secret-store, clock and package preflight evidence.
5. B9: rehearse backup restore, key revocation re-application and rollback on a disposable restored copy.
6. D4: final Runtime Product INSERT revocation only after the preceding gates, with a separate explicit owner approval.

### Current hard boundary

CATALOG_SIGNED_PRODUCT_CREATE_ENABLED remains **OFF**. D4 has **not** been executed. Stage 7 acceptance does not authorize Staging/Production deployment. No production key, credential, role/grant, database, migration or deployment change is authorized by the B5/B8 architecture approval.


## 29. B6 — Retention and capacity (updated 2026-11-30)

**Policy baseline confirmed; evidence-based capacity closure remains open.**

- Command ledger, nonce ledger and command outcomes remain online; no automatic cleanup/deletion (reaffirmation of D-F1-7).
- key_audit_log remains append-only and has no automatic deletion (B5-D4 / DM-100).
- No arbitrary TTL or calendar retention period is invented. Envelope validity is not a record-retention period.
- Archive/partitioning is not authorized in Phase 1 and requires a separate design and explicit owner approval preserving global command_id uniqueness, nonce non-reuse, replay recovery, audit integrity and restore/rollback.

Policy: docs/runbooks/F1_STAGE6_B6_RETENTION_AND_CAPACITY_POLICY.md.

Remaining B6 evidence: measured real-schema table/index baseline; representative sustained and burst load test; growth forecast; DBA/platform confirmation for database/WAL/backup capacity; separate backup/PITR policy; and B9 restore evidence. B7 thresholds and scale-up/stop actions must be derived from measured data.

No cleanup, archive, partition, SQL, migration, role/grant or deployment action was performed. Feature Flag remains OFF; D4 remains unexecuted.


## 30. F1 Stage 8 — B7 Monitoring & Alerting (proposal, 2026-11-30)

**Status: DESIGN PROPOSAL DRAFTED — owner approval and operational evidence pending.**

Stage 5 error mapping checked against the Django adapter and signed-command execution contract:
- 42501: authorization/privilege denial;
- 22000: signature/key/validity-window verification failure;
- 22023: invalid input/envelope/digest;
- 23505: command_id/digest conflict or nonce reuse (not exact replay);
- PM001: scope claim mismatch;
- 23503: missing Category;
- 25000: transaction isolation requirement violation;
- 40P01: PostgreSQL deadlock.

B7 proposes dashboards/alerts for signed-command outcomes and replay/conflict rates, database privilege/Installer drift, signer and Secret Manager audit events, key lifecycle, B6 record growth/capacity, lock contention, backup/restore and clock health. It requires bounded metric labels, secret/payload redaction, least-privilege read-only observation, measured thresholds, named owners and tested alert routing.

**Open:** owner approval; monitoring/logging/paging provider; operational/security owners; log retention/access; Secret Manager audit integration; measured thresholds/SLOs; observer/exporter privilege design; synthetic alert/noise tests and incident drills.

Detailed proposal: docs/runbooks/F1_STAGE8_B7_MONITORING_AND_ALERTING.md.

No code, SQL, migration, grant, key, Staging/Production or Feature Flag change was made. Feature Flag remains OFF; D4 remains unexecuted.


## 31. F1 Stage 8 — B2 / B10 / B11 Platform Preflight (2026-11-30)

**Status: READINESS PROTOCOL DOCUMENTED — real Staging evidence remains OPEN.**

- **B2:** the read-only `server_preflight.sql` mechanism exists and is tested. Real managed-provider support for pgsodium preload, `pgsodium.enable_event_trigger=off`, package/version and provider-side key/getkey configuration is not confirmed. PostGIS availability and post-provisioning installed versions also require evidence.
- **B10:** `clock_check.py` mechanism is tested, but no real Staging application/signer/database host evidence exists. Every application and dedicated signer host must pass median skew <1 second and independent NTP/provider synchronization review.
- **B11:** current CI baseline is PostgreSQL 18 + pgsodium 3.1.11 + PostGIS 3.6.x. Real Staging's exact version tuple is unknown. If its PostgreSQL major differs from 18, same-major real-schema validation is required. PostgreSQL >=16 alone is not proof of tested compatibility.

Protocol: `docs/runbooks/F1_STAGE8_B2_B10_B11_PLATFORM_PREFLIGHT.md`.

A related documentation drift was corrected: the Stage 6 checklist now describes Installer v5; the legacy v1 provisioning runbook is explicitly marked historical; and the secrets inventory now enforces the owner-approved B5 signer isolation (seed accessible only to the dedicated signer, not Web Workers or Runtime).

No code, SQL, migration, grant, key, server configuration, restart, Staging/Production or Feature Flag change was made. Feature Flag remains OFF; D4 remains unexecuted.


## 32. F1 Stage 8 — B9 restore and key-revocation recovery (2026-11-30)

**Status: OPEN — architecture approved under DM-108; implementation and Staging-like recovery proof remain outstanding.**

- Recovery cases are separated: a pre-install marker must restore to an uninstalled state; an installed-state backup must pass Installer v5 verification with only the documented five CHECK-expression renderings accepted.
- A restore older than a key revocation can restore the public-key row and key audit log to their earlier state. Secret deletion alone does not prove that previously signed, unconsumed commands remain rejected.
- The independent revocation authority architecture is now owner-approved (DM-108): external append-only journal, authority-signed snapshots and external fail-closed recovery gate. Its binding contract is `docs/design/F1_STAGE8_B9_INDEPENDENT_REVOCATION_AUTHORITY_CONTRACT.md`.
- Trust bootstrap and authority-key custody were approved as an architecture baseline under DM-109; implementation/provider selections remain deferred. See `docs/design/F1_STAGE8_B9_TRUST_BOOTSTRAP_AND_AUTHORITY_KEY_CUSTODY_CONTRACT.md`.
- PostgreSQL database dumps do not include cluster-global roles/tablespaces; target roles, memberships, ownership and grants require separate provider/DBA reconciliation.
- The B9 protocol defines the disposable rehearsal, stop conditions and acceptance evidence: `docs/runbooks/F1_STAGE8_B9_RESTORE_REVOCATION_REHEARSAL.md`.

B9 remains OPEN until implementation and isolated restore/concurrency proof pass. No Staging/Production restore, key operation, role/grant change, SQL, migration, D4 or Feature Flag change was performed. Feature Flag remains OFF.


## 33. F1 Stage 8 — B9 Independent Revocation Authority (2026-11-30)

**Status: ARCHITECTURE APPROVED (DM-108); implementation and operational proof OPEN.**

The owner approved Option A: independent append-only revocation journal + authority-signed snapshots + external fail-closed recovery gate.

Binding controls:
- Quiesce all signed-command ingress and drain/fence in-flight transactions before an authority revocation event becomes effective.
- Commit the immutable authority event durably before local one-way REVOKED transition.
- If local transition fails after authority commit, keep signed-command traffic disabled until idempotent reconciliation.
- On restore, independently discover latest authority head, verify signed snapshot and freshness, reconcile every post-marker revocation, and prove pre-signed/unconsumed commands from revoked keys are rejected without Product/history/ledger/nonce/outcome writes.
- Recovery gate is external to the product DB restore domain and binds readiness to exact target, restore generation/marker, release and authority head.
- Authority signing key is separate from Product command-signing keys. Runtime and Product signer cannot write/administer revocation authority.

Binding contract: `docs/design/F1_STAGE8_B9_INDEPENDENT_REVOCATION_AUTHORITY_CONTRACT.md`. The comparison of alternatives remains in `docs/design/F1_STAGE8_B9_INDEPENDENT_REVOCATION_AUTHORITY_PROPOSAL.md`.

Provider, API/transport, concrete encoding/cryptography, trust bootstrap/key ceremony, operator identities, recovery coordinator/gate implementation, replication/durability policy and SLOs remain deferred. No implementation or provider is selected.

**B9 remains OPEN** pending implementation, isolated restore/concurrency rehearsal and owner review of evidence. No code, SQL, migration, role/grant, key operation, provider provisioning, Staging/Production action, D4 or Feature Flag change was made. Feature Flag remains OFF.

## 34. F1 Stage 8 — B9 Trust Bootstrap and Authority Key Custody (2026-11-30)

**Status: TRUST HIERARCHY APPROVED (DM-109); provider choice, implementation and proof OPEN.**

The owner approved the trust-bootstrap architecture defining an offline root trust anchor, dedicated online authority snapshot-signing key and external monotonic trust epoch/head state. It addresses out-of-band bootstrap, signed trust manifests, authority/key-purpose binding, anti-rollback, rotation, online-key compromise and root-key recovery. The proposal keeps root custody, journal writing, snapshot signing and recovery-gate administration separated.

Document: `docs/design/F1_STAGE8_B9_TRUST_BOOTSTRAP_AND_AUTHORITY_KEY_CUSTODY_PROPOSAL.md`.

No provider, algorithms, quorum/recovery-anchor model, named custodians, trust-store transport or implementation is selected. No key or secret was generated/provisioned. No code, schema, SQL, migration, role/grant, deployment, restore, D4 or Feature Flag action was made. B9 remains OPEN; Feature Flag remains OFF.


## 35. F1 Stage 8 — B9 Journal Integrity and Freshness Assurance (DM-110)

**Status: ARCHITECTURE APPROVED (DM-110); mechanism selection, implementation and proof OPEN.**

The proposal adds tamper-evident predecessor-linked journal events, signed head checkpoints and an independently retained monotonic checkpoint registry. It addresses alteration, suffix truncation, forks and stale-but-valid snapshots. Revocation would not be declared effective until both the journal append and independent head commitment are durably acknowledged; failures keep signed-command ingress quiesced until reconciliation.

Design history: `docs/design/F1_STAGE8_B9_JOURNAL_INTEGRITY_AND_FRESHNESS_PROPOSAL.md`. Binding contract: `docs/design/F1_STAGE8_B9_JOURNAL_INTEGRITY_AND_FRESHNESS_CONTRACT.md`.

No algorithms, canonical encoding, provider, registry/witness topology, replication model or implementation is selected. DM-110 architecture is approved; implementation is not authorized. No code, schema, SQL, migration, key/secret, role/grant, deployment, restore, D4 or Feature Flag action was made. B9 remains OPEN; Feature Flag remains OFF.

## 36. F1 Stage 8 — B9 Registry Disaster Recovery (DM-111 approved architecture)

**Status: APPROVED BY OWNER — binding architecture baseline; implementation remains unauthorized.**

DM-111 addresses recovery of the independent monotonic checkpoint registry itself. Proposed controls require append-only continuity receipts retained outside the registry's own failure domains, independently controlled witnesses/evidence repositories, monotonic latest-head proof, quarantined restore and fail-closed behavior when witnesses disagree or latestness cannot be established.

A registry backup is not authoritative until reconciled with independent continuity evidence and the complete DM-110 journal. Total loss of continuity evidence cannot justify rollback or self-bootstrap. Any emergency re-genesis would require a new authority generation and invalidation of all prior-generation keys/commands, with separate explicit approval.

Proposal: docs/design/F1_STAGE8_B9_REGISTRY_DISASTER_RECOVERY_PROPOSAL.md.

No witness topology/quorum, provider, receipt protocol, algorithms, emergency recovery-anchor model or implementation is selected. No code, schema, SQL, migration, key/secret, role/grant, deployment, restore, D4 or Feature Flag action was performed or authorized. B9 remains OPEN; Feature Flag remains OFF.


## 37. F1 Stage 8 — B9 Registry/Witness Topology Assessment (DM-112)

**Status: NON-BINDING TECHNICAL ASSESSMENT; no topology selected.**

Compared a protected Recovery Gate registry, a standalone Witness, and a hybrid registry-plus-independent-witness design. The recommended direction for detailed design is the hybrid model, because it separates readiness enforcement from the independent continuity evidence used to recover the registry. A standalone Witness remains a viable alternative; an embedded registry requires strong independently evidenced failure-domain separation.

A candidate PREPARED → registry compare-and-set → witness COMMITTED → final acknowledgement sequence is documented. It is not treated as an atomic transaction and remains subject to crash, timeout, retry, concurrency and disaster-recovery tests.

Assessment: docs/design/F1_STAGE8_B9_REGISTRY_AND_WITNESS_TOPOLOGY_ASSESSMENT.md.

DM-111 and DM-112 are approved; DM-113 later resolves Phase 1 witness acceptance as 2-of-2. Provider, implementation and operational choices remain gated. No code, schema, SQL, migration, key/secret, role/grant, deployment, restore, D4 or Feature Flag action was performed or authorized. B9 remains OPEN; Feature Flag remains OFF.

## 38. F1 Stage 8 — DM-111 approved / DM-112 hybrid direction selected

**Status: ARCHITECTURE APPROVED BY OWNER; implementation and operational proof OPEN.**

DM-111 approves independent append-only registry-continuity receipts outside the registry's own failure domains, independently controlled witnesses/evidence repositories, monotonic latest-head verification, quarantined restore, no self-bootstrap and fail-closed behavior. Total continuity-evidence loss cannot justify rollback; any emergency re-genesis requires a new authority generation and invalidation of prior-generation keys/commands under a separately approved procedure.

DM-112 selects **Option C (hybrid)** as the detailed-design direction: Recovery Gate/registry enforcement point plus independently administered witness/evidence domains. The PREPARED → registry compare-and-set → witness COMMITTED → final acknowledgement protocol remains a candidate requiring proof; no cross-system atomicity is assumed.

Deferred: witness count/quorum, provider, cloud account, storage/geography, receipt/commit protocol, algorithms, RTO/RPO, SLOs, named operators and emergency re-genesis quorum/anchors.

Contracts/assessment:
- docs/design/F1_STAGE8_B9_REGISTRY_DISASTER_RECOVERY_PROPOSAL.md
- docs/design/F1_STAGE8_B9_REGISTRY_AND_WITNESS_TOPOLOGY_ASSESSMENT.md

No implementation, provider selection, key/secret, infrastructure, code, schema, SQL, migration, role/grant, deployment, restore, D4 or Feature Flag action is authorized. B9 remains OPEN; Feature Flag remains OFF.

## 39. F1 Stage 8 — DM-113 Registry/Witness protocol (historical proposal; superseded by approved Decision 40)

**Status: TECHNICAL DESIGN PROPOSAL ONLY; owner approval pending.**

DM-113 proposes an immutable advancement request with stable `advancement_id`, durable Witness PREPARED receipt, Registry monotonic CAS with durable commit receipt, then Witness COMMITTED receipt. Final success requires independent verification of all three. One unresolved advancement per authority generation is recommended; retries reuse the same ID and exact request. Unknown outcomes, missing receipts, conflicting heads or unavailable dependencies fail closed. No timeout-based abort or Registry-only success is allowed.

The original proposal defined crash-point handling, reconciliation, revocation integration and 17 mandatory acceptance tests. Its pending status and unresolved architecture items were superseded by approved Decision 40; provider, concrete crypto suite, operational SLO/RTO/PPO and named operators remain rollout gates.

Document: `docs/design/F1_STAGE8_B9_REGISTRY_WITNESS_COMMIT_RECONCILIATION_PROTOCOL.md`.

No implementation, provider selection, key/secret, infrastructure, code, schema, SQL, migration, role/grant, deployment, restore, D4 or Feature Flag action is authorized. B9 remains OPEN; `CATALOG_SIGNED_PRODUCT_CREATE_ENABLED=0`.

## 40. F1 Stage 8 — DM-113 approved; Registry/Witness architecture decisions closed

**DM-113 APPROVED BY OWNER VIA EXPLICIT DELEGATION (2026-11-30).** The binding Phase 1 design requires two independently administered Witness domains (2-of-2), both PREPARED before Registry CAS and both COMMITTED after independently verifying the same durable Registry receipt. No degraded fallback, majority acceptance, silent replacement, timeout abort or synthetic receipt is permitted.

Registry CAS must be linearizable per authority generation. Registry and both Witnesses require authenticated durable lookup by stable advancement_id and read-after-write verification. Requests/receipts require versioned deterministic canonical serialization and domain-separated cryptographic binding; exact vetted suite/library remains implementation security review. A dedicated restricted non-human coordinator may submit/retry/read/verify but cannot administer trust or either evidence domain. Separate administrators/credentials are mandatory.

Any unknown result, unavailable/lost Witness, missing receipt or conflict remains unresolved and fail-closed. Permanent Witness loss requires independently verified restoration of that exact history; otherwise the authority generation stays disabled and any re-genesis requires DM-109/DM-111 and separate approval.

Architecture-level DM-113 choices are CLOSED. Provider, infrastructure, concrete crypto suite, SLO/RTO/RPO, named operators and isolated acceptance evidence remain implementation/operational gates. B9 remains OPEN pending implementation and proof. No implementation or operational action is authorized; `CATALOG_SIGNED_PRODUCT_CREATE_ENABLED=0`.

## 41. F1 Stage 8 — DM-114 approved Root Trust Governance

**DM-114 APPROVED BY OWNER VIA EXPLICIT DELEGATION (2026-11-30).** Root custody is 2-of-3 independent custodians plus observer. Separate ERA is 2-of-3 independent recovery trustees plus observer, with no personnel overlap; ERA can authorize only Root re-anchoring. ERA trust is independently pinned at bootstrap and fingerprint-verified through two controlled channels. ERA loss/compromise has no self-replacement; affected authority generation remains disabled unless separate DM-111 re-genesis approval is granted.

Emergency re-anchor requires gate closure/quiescence, evidence preservation, ERA quorum, new Root ID under Root quorum, independent fingerprint verification, atomic verifier trust-store update, monotonic manifest, authority-state rebuild/verification against journal/Registry/two Witnesses, isolated acceptance and separately authorized reopening. Manifest authenticity derives from pinned trust, not transport. Partial trust-store updates and rollback fail closed.

Contract: `docs/design/F1_STAGE8_B9_ROOT_TRUST_GOVERNANCE_AND_EMERGENCY_REANCHORING_CONTRACT.md`. DM-109 refined, not weakened. Concrete crypto/threshold technology, provider, hardware, people/sites, operational targets and proof remain implementation gates. No implementation authorized. B9 OPEN; `CATALOG_SIGNED_PRODUCT_CREATE_ENABLED=0`.

## 42. F1 Stage 8 — DM-115 approved Witness independence architecture

**DM-115 APPROVED BY OWNER VIA EXPLICIT DELEGATION (2026-11-30).** Two Witnesses require distinct administrative and infrastructure control planes; separate identity/privileged access, storage, backup/restore, cryptographic identity and audit evidence; and distinct physical/region disaster domains. Registry/Recovery Gate is a third independent administration/recovery domain. Separate accounts or regions under one provider-wide super-admin are insufficient. No shared privileged identity can administer both Witnesses. A common-mode dependency register is mandatory; no common dependency may let one actor/control plane alter both histories. No 1-of-2 fallback.

Compromise or unverified loss of either Witness closes the gate; exact history must be restored from independently verified evidence or the authority generation remains disabled.

Contract: `docs/design/F1_STAGE8_B9_WITNESS_INDEPENDENCE_AND_COMMON_MODE_FAILURE_CONTRACT.md`. Provider, accounts, regions, operators, network/storage products and SLO/RTO/RPO remain infrastructure qualification gates. B9 OPEN; no implementation authorized; `CATALOG_SIGNED_PRODUCT_CREATE_ENABLED=0`.


## 43. F1 Stage 8 — DM-116 Final B9 execution readiness package

**DM-116 APPROVED — documentation/acceptance baseline only.** The binding package `docs/design/F1_STAGE8_B9_FINAL_EXECUTION_READINESS_AND_ACCEPTANCE_PACKAGE.md` consolidates DM-108…115 into a traceability matrix, readiness-state separation, dependency-ordered A–J plan, 20 mandatory acceptance test families, evidence register, severity rules and 14 B9 exit criteria.

Current truth: architecture decisions DM-108…116 are approved; independent authority implementation, provider/failure-domain qualification, command_id and signer integration, B6 measured capacity, B7 monitoring, B2/B10/B11 real-environment preflight, adversarial security tests and isolated restore/revocation rehearsal are NOT proven complete. **B9 remains OPEN.**

No implementation or operational authorization is granted. No provider, keys/secrets, infrastructure, code/schema/SQL/migrations, role/grant changes, Staging/Production, restore, D4 or deployment may be inferred. `CATALOG_SIGNED_PRODUCT_CREATE_ENABLED=0` remains mandatory until separate explicit rollout approval.


## 44. F1 repository readiness audit (2026-11-30)

**Audit disposition:** Installer v5 foundation is functionally verified/acceptance ready; broader signed Product-create operational readiness is NOT READY; B9 remains OPEN; Feature Flag remains OFF.

Read-only audit report: `docs/runbooks/F1_REPOSITORY_ARCHITECTURE_AND_IMPLEMENTATION_READINESS_AUDIT_2026-11-30.md`.

Key source-level gaps:
- B5: `catalog/security/signing.py` still loads the private seed through Django settings sourced from process environment; dedicated signer isolation/Secret Manager retrieval is not implemented/proven.
- B8: the signed service can mint a UUID when command_id is omitted; the real Django product-management form caller and durable retry lifecycle are not implemented/proven.
- B9: approved architecture/contracts exist, but independent journal, monotonic Registry, two Witnesses and external Recovery Gate implementation are not present/proven.
- B6 measured capacity, B7 operational monitoring and B2/B10/B11 real-Staging qualification remain open.

Latest successful PG18 workflow run: `46354693217`, tested code commit `3893ae56e70d3b33de79ca3e76d6269010bf9ad1`; all three jobs passed. The current branch HEAD `b821c33a71f1562acad1b53fafd652930a6bba02` is a documentation-only descendant of that tested code commit; no application code or Installer files changed after the tested commit.

This is a read-only audit record, not implementation authorization. Keep `CATALOG_SIGNED_PRODUCT_CREATE_ENABLED=0`; B9 OPEN.


## 45. F1-P1 — isolated signer and Catalog Product-create entry (2026-11-30)

Implementation record: `docs/design/F1_P1_SIGNER_AND_PRODUCT_CREATE_IMPLEMENTATION.md`.

- B5 code boundary added: standalone AF_UNIX signer, distinct OS UID and SO_PEERCRED caller check, signer-owned protected raw seed file, no seed in Django settings/environment, bounded Product-create-only signing protocol. No real key or service deployment.
- B8 code boundary added: separate Catalog Product identity form at `/catalog/products/create/`, DB-backed server-side session intents, caller-owned UUIDv4 retained through refresh/retry, Category binding and changed-payload rejection. The legacy `stores.Product` form is not reused.
- CI was expanded to test signer custody, IPC, form retry and real-schema Runtime adapter path. Verification pending at the time of this status entry.
- Runtime session-table privileges are an explicit acceptance dependency. No role/grant change was made.
- `CATALOG_SIGNED_PRODUCT_CREATE_ENABLED=0`; B5/B8 remain OPEN pending tests and Staging gates; B9 remains OPEN.


## 46. SaleUnit ownership migration audit — DM-118 implementation gate (2026-12-05)

**Architecture target remains approved; code migration is NOT implemented.** A read-only source/migration-history audit is recorded in `docs/reports/CATALOG_SALEUNIT_REFERENCE_AUDIT_2026-12-05.md`.

Confirmed issues:
- `catalog/models/identity.py`: ProductVariant points to `commerce.SaleUnit`.
- `catalog/models/revisions.py`: ProductVariantRevision still points to `measurement.SaleUnit`, although current Measurement models and migration 0004 no longer provide that model.
- `measurement/admin.py` and `catalog/test_measurement_pins.py` still import SaleUnit from Measurement.
- Catalog migration 0018's ProductVariantRevision trigger function still queries `measurement_saleunit`; Measurement migration 0004 deletes that table. Catalog migration 0045 changes only the ProductVariant FK and does not replace the trigger.
- Commerce currently defines the transitional SaleUnit model; Commerce tests still assert that ownership.

The migration must add Catalog SaleUnit, copy Commerce rows preserving PKs and MeasurementUnit links, change both Variant and VariantRevision FKs, replace trigger SQL, move admin/test imports, then remove the transitional Commerce model in a later safe migration. Exact MeasurementUnitRevision pins and their source values must remain untouched. Historical migrations must not be rewritten.

No code, migration, Stores, Cart, Orders, database, tests, Full Suite, or GitHub Actions were changed/run in this audit. GitHub code-search indexing did not provide usable results; a full branch-local reference search remains a mandatory pre-implementation gate. Inventory implementation remains blocked until this migration is complete and verified.


## SaleUnit Commerce ownership-contract verification — 2026-12-05

The focused Commerce contract test was executed locally by the owner against the existing PostgreSQL test database with `--keepdb` and a process-local `SILENCED_SYSTEM_CHECKS=['models.E034']` override:

- Command target: `commerce.tests` (one discovered test: `CommerceModelContractTests.test_models_expose_required_ownership_contracts`).
- Result: **1/1 passed** (0.003 s).
- The test confirms that `SaleUnit` is imported from Catalog and its `measurement_unit` relation targets `measurement.MeasurementUnit`; it also checks the surrounding StoreProduct, StoreOffer, CommercialPackage, Inventory and InventoryMovement model contracts and Decimal precision.
- Django reported five pre-existing `models.E034` checks silenced for this invocation only. No permanent settings or source changes were made for the suppression.
- Combined focused evidence for this ownership batch is now **36/36 passed** across Catalog measurement-pin (8), Measurement (27), and Commerce ownership-contract (1) tests. This is not a full Catalog/Measurement regression or full-project suite.
- No Full Suite or GitHub Actions run was performed.

**Remaining SaleUnit evidence gate:** prove forward migration preservation from a populated pre-transfer database. The existing local test database was freshly created and does not prove preservation of pre-existing Commerce SaleUnit rows. The coherent Catalog/Measurement regression batch remains scheduled after this migration-preservation proof. Do not reset the development database.


## Current Catalog next-stage checkpoint — Category Transfer and protected writes (2026-12-05)

**Next acceptance stage identified:** close the current-source lock-order/Runtime protected-write gate, then implement the governed Product Category Transfer workflow. This is the next Catalog capability after the verified DM-118 SaleUnit migration and the focused PostgreSQL 18 regression batch.

### Verified source state

- `Product.category` is the authoritative current Category identity; ordinary ProductRevision creation cannot reclassify it.
- `ProductCategoryAssignment`, `ProductCategoryTransfer`, and `ProductCategoryTransferDecision` models exist. Model/database constraints and focused tests cover important history, source/target approval, reviewer separation, submitter separation, revoked authority, and target-leaf rules.
- `catalog/services/category_transfer.py` currently contains only the sorted endpoint-lock helper and published-leaf validator. It does not contain complete SUBMIT, DECIDE, or APPLY service operations.
- `catalog/services/event_registry.py` already defines the transfer submitted/approved/rejected/committed event families. `catalog/services/audit.py` already checks event claims against persisted transfer, decision, and assignment-history rows. These Django-level components do not prove that PostgreSQL's signed verifier enforces the same rules.
- The approved transfer contract requires sorted Category endpoint locks → Product → transfer aggregate/decisions → exact authority Assignments; publication and Category hierarchy writers must follow their separately specified compatible sequences.
- The protected-write audit still leaves actual least-privilege Runtime denial, signed verifier integration, and complete real-schema acceptance open. Scope creation has a Django ORM service, but signed PostgreSQL verifier operations 4/5 remain blocked pending lock-graph closure and real-schema acceptance.

### Evidence and non-claims

- Existing focused Category Transfer tests are in `catalog/test_category_transfer.py`. They validate model/guard/helper behavior; they do not prove complete SUBMIT/DECIDE/APPLY orchestration, signed verifier execution, actual Runtime privilege denial, or the entire lock graph.
- The historical lock-order record includes later corrections and reclassifications. Do not reopen the old five-inversion list without checking the later correction entries and current source. The current source-level reconciliation is documented in `docs/design/CATALOG_NEXT_ACCEPTANCE_STAGE_LOCK_ORDER_AND_CATEGORY_TRANSFER_v1.md`.
- No code, SQL, migration, schema, role/grant, key/secret, database, deployment, or Feature Flag change was made in this checkpoint. No tests or GitHub Actions were run for this documentation update.

### Next action

Perform the fresh read-only whole-tree lock-order reconciliation defined in `docs/design/CATALOG_NEXT_ACCEPTANCE_STAGE_LOCK_ORDER_AND_CATEGORY_TRANSFER_v1.md`. Reuse prior successful independent-connection evidence; add only missing PostgreSQL schedules. Do not implement the transfer service or verifier DDL until the lock graph is closed and documented.


## C8.1 focused lock-order review — publication groups and ReviewRequest races (2026-12-05)

Read-only review of rows 9 and 10 in docs/reports/CATALOG_LOCK_ORDER_SCHEDULE_COVERAGE_2026-12-05.md:

- **Row 9 — PARTIAL.** Publication group code acquires group → members by PK → ReviewRequests by PK → revisions by model-rank/PK → dependent identities → permission Assignments. Member position is used only to reconstruct presentation order after locks. Existing test ProductRevisionPublicationLockOrderTests.test_publication_revision_row_locks_ignore_member_position_order verifies revision lock order under reversed member order. It is not an independent-connection race proof. Preserve it; add no duplicate test unless a concrete shared mutable row schedule is identified.
- **Row 10 — OPEN.** Decision and withdrawal lock the ReviewRequest before status checks and permission Assignment locks. Group creation locks requests by PK and only accepts APPROVED PUBLISH requests. Same-request commands therefore serialize on the ReviewRequest row, and the locked status determines the valid outcome. Existing review tests do not prove DECIDE-vs-group-create or WITHDRAW-vs-group-create with independent PostgreSQL connections and Audit/Outbox assertions. These are the next focused tests.
- Current source review found no reason to reopen closed decisions or repeat prior lock-order audits. These conclusions are static only; no tests or workflows were run.

**C8.1 remains OPEN / BLOCKING.** Actual non-owner Runtime grants, real-schema signed verifier integration, database-trigger/FK/unique-index wait graph and other uncovered schedules remain gates. C8.2 Category Transfer remains dependent on C8.1 closure.


## C8.1 lock schedule disposition — rows 9 and 10 (2026-12-05, refined)

- **Row 9 — CLOSED by structural proof.** `CatalogPublicationGroupMember.review_request` is OneToOne and each revision-target FK on ReviewRequest is conditionally unique; valid groups therefore cannot share request/revision lock rows. Group creation locks requests by PK. Publication locks members by PK, requests by PK, and revisions by model-priority/PK. Shared Category identities are locked by PK; Product-family identity chains use Product → Model → Variant and ascending PK. The existing reversed-member-order regression remains. No duplicate concurrency test is justified. This closure is specific to the opposite member-order inversion schedule, not the global FK/trigger wait graph.
- **Row 10 — OPEN; test specification finalized.** Add three PostgreSQL independent-connection schedules against one PUBLISH request initially IN_REVIEW: (1) DECIDE wins then group creation waits and succeeds; (2) group creation wins, rejects IN_REVIEW, then DECIDE succeeds; (3) WITHDRAW wins then group creation waits and rejects WITHDRAWN. Assert exact request/decision/group/member state and paired Audit/Outbox events, matching event UUID and audit_event_id, no orphan/duplicate events, confirmed lock wait, and clean worker termination.
- No service/model changes or tests were run in this documentation-only step. C8.1 remains OPEN/BLOCKING; C8.2 remains blocked. The next implementation scope is only the three missing row-10 PostgreSQL tests unless fresh evidence reveals a code defect.


## C8.1 row-10 implementation checkpoint — 2026-12-05

**Status: TESTS IMPLEMENTED; POSTGRESQL EXECUTION PENDING.**

Added CatalogReviewPublicationRaceConcurrencyTests to catalog/test_review_workflow.py. The class contains the three specified independent-connection schedules: decision-first then group-create success; group-create-first rejection followed by decision success; and withdrawal-first followed by group-create rejection. It verifies actual PostgreSQL lock waiting through pg_stat_activity, final ReviewRequest/decision/group/member state, and exact paired Audit/Outbox event identity and linkage.

No production code, service lock order, model, migration, SQL, event contract, role/grant, or workflow was changed. The source commit is 3bc0627820bf2815616d2fe8af434d7c4b63855f.

**Tests have NOT been run.** The current session has no repository checkout with a PostgreSQL test runtime, and the connected GitHub tools do not provide workflow dispatch. The required next validation is the focused PostgreSQL test class only:

python manage.py test catalog.test_review_workflow.CatalogReviewPublicationRaceConcurrencyTests

Do not claim row 10 closed until that command passes. Row 9 remains CLOSED by structural proof, limited to publication member-order inversion. C8.1 remains OPEN/BLOCKING because actual non-owner Runtime grants, signed verifier integration, global trigger/FK/unique-index wait graph, and remaining uncovered schedules are still open. C8.2 Category Transfer remains blocked.


## C8.1 row-10 PostgreSQL verification — 2026-12-05

**Status update: row 10 CLOSED for the specified same-ReviewRequest schedules; C8.1 remains OPEN / BLOCKING.**

The three `CatalogReviewPublicationRaceConcurrencyTests` introduced in `catalog/test_review_workflow.py` have passed on PostgreSQL 18.6. GitHub Actions run [47545642030](https://github.com/reza-7367/pinmarket-product/actions/runs/47545642030) checked out commit `e006f0aade3b29498dadf449bdedc0cea025471f` and ran the focused test class: **3 tests in 3.608 seconds — OK**. Passing cases:

1. Decision obtains the ReviewRequest lock first; waiting publication-group creation proceeds after approval.
2. Publication-group creation obtains the lock first while the request is IN_REVIEW; it rejects, then the waiting decision approves.
3. Withdrawal obtains the lock first; waiting publication-group creation rejects the committed WITHDRAWN request.

The tests use independent PostgreSQL connections, verify the competing SQL statement actually waits on the ReviewRequest lock through `pg_stat_activity`, assert final request/decision/group/member state, and check exact Audit/Outbox event pairing, event UUID, and `payload.audit_event_id` linkage. Worker termination is also asserted. Django system checks and `makemigrations --check --dry-run` completed. The runner reported the non-fatal `gis.W001` warning because GDAL 3.8.4 was installed; GDAL 3.9+ is recommended for spatial-reference file/network blocking.

**Scope boundary:** the Full Catalog/Measurement regression step was skipped; no Full Suite was run. Row 10 is closed only for these three specified same-ReviewRequest schedules. Row 9 remains closed by its scoped structural proof. C8.1 is not accepted: rows 1, 4, 5, 7, 8 and 11 remain partial/open; row 6 and row 12 remain blocked by Category Transfer/verifier/Runtime prerequisites; the global database-level FK/deferred/trigger/unique-index wait graph and actual non-owner Runtime effective-grant proof remain open. C8.2 Category Transfer remains blocked.

No production service, model, migration, SQL, role/grant, key/secret, database, deployment, or Feature Flag change was made for this verification. No new tests or workflows were run while updating this status document.

## C8.1 row-1 endpoint revision lock-order reconciliation — 2026-12-05

**Status update: row 1 CLOSED by application-service lock-prefix structural proof. C8.1 remains OPEN / BLOCKING.**

Read-only source comparison of `catalog/services/relationships.py`, `catalog/services/publication.py`, and `catalog/services/lifecycle.py` establishes:

- Relationship revision creation and publication acquire endpoint revision locks in the same `(typed level, identity PK, revision PK)` order. The relationship `_ENDPOINTS` names and publication `endpoint_specs` keys are aligned (`product`, `product_model`, `product_variant`).
- Both paths then acquire Product-family identities through the same `require_identity_set_effectively_active()` / `lock_identity_set()` helper, in Product → ProductModel → ProductVariant order and ascending PK, including ancestors.
- Existing-relationship edits acquire the relationship identity after the shared endpoint revision/identity prefix; publication acquires the relationship owner after the same prefix. New-relationship creation has no pre-existing relationship identity to lock and inserts it only after the shared prefix.
- Publication's additional group/member/request and target relationship-revision locks are not acquired by relationship creation and do not add a reverse shared-row edge for this schedule.

Preserve `catalog/test_relationships.py::test_endpoint_revision_locks_match_publication_identity_order` and `catalog/test_relationships.py::test_relationship_edit_and_publication_do_not_invert_revision_identity_assignment`. No additional new-relationship race test is justified on the current service lock graph absent a changed contract or reproduced defect.

**Evidence boundary:** this is a source-level application-service proof, not a fresh test result and not a database-wide proof. FK key-share/deferred checks, trigger-acquired locks, unique-index waits, direct SQL and actual Runtime privileges remain in C8.1's global database/privilege gate. No tests, SQL, migrations, or workflows were run for this review.

## C8.1 row-4 — CategoryAttribute / AttributeDefinition ENTITY Scope reconciliation (2026-12-05)

**Disposition: PASS —** the exact independent-connection test passed in Actions run #19 on PostgreSQL 18.6 / PostGIS 3.6.4 (1 test, 2.106s). Preserve the existing method; no duplicate test is needed.

The current branch contains `catalog/test_governance.py::CatalogAttributeScopeLockOrderTests::test_category_attribute_and_entity_scope_creation_serialize_on_definition_identity`. The earlier schedule-coverage statement that no matching test existed was incorrect and is superseded by this addendum.

Read-only source review:

- `create_category_attribute()` locks CategoryRevision, then AttributeDefinition, then performs the final `catalog.edit_draft` permission check before writing CategoryAttribute.
- AttributeDefinition ENTITY Scope creation locks/re-reads AttributeDefinition before locking an existing Scope (if any) and before resolving current `catalog.permission_manage` authority; for a new Scope, authority is checked before insertion.
- CategoryAttribute creation does not acquire CatalogScope. Both paths therefore share the AttributeDefinition serialization point and do not have an opposite shared Scope-row acquisition in this pairwise service schedule.
- The existing PostgreSQL test uses independent worker connections, verifies the Scope worker waits on the AttributeDefinition row in `pg_stat_activity`, then asserts both operations finish and one CategoryAttribute plus one ENTITY Scope exist.

The exact row-4 test subsequently passed in GitHub Actions run #19 on PostgreSQL 18.6 / PostGIS 3.6.4 (1 test, 2.106s, OK). The earlier workflow at `e006f0aade3b29498dadf449bdedc0cea025471f` still did not execute row 4; run #19 is the actual row-4 evidence. Preserve the existing test; do not add a duplicate.

This is limited to the Django service-level schedule. FK/deferred checks, trigger-acquired locks, unique-index waits, direct SQL, signed verifier integration, and actual non-owner Runtime effective grants remain unresolved. C8.1 remains OPEN / BLOCKING; C8.2 remains blocked. No code, migration, SQL, database, grant, or Feature Flag change was made.


## C8.1 row-5 — ProductRelationship edit / ENTITY Scope creation (2026-12-05)

**Disposition: PASS —** the exact independent-connection race `ProductRelationshipConcurrencyTests.test_relationship_edit_and_entity_scope_creation_serialize_on_relationship_identity` passed in Actions run #22 on PostgreSQL 18.6 / PostGIS 3.6.4 (1 test, 2.595s). The Scope worker waited on `catalog_productrelationship`; both operations completed and exactly one ENTITY Scope and one Scope-created Audit/Outbox event existed. Preserve this test; do not duplicate it.

The exact race was added and passed: `ProductRelationshipConcurrencyTests.test_relationship_edit_and_entity_scope_creation_serialize_on_relationship_identity` in Actions run #22 (1 test, 2.595s). It observed the Scope worker waiting on the ProductRelationship identity, then verified both operations completed and exactly one ENTITY Scope plus one Scope-created Audit/Outbox event existed. Preserve the test; do not duplicate it.

This closes only the specified application-service schedule. Database-level implicit waits and actual non-owner Runtime effective-grant proof remain open; C8.1 remains OPEN / BLOCKING and C8.2 remains blocked.


## C8.1 row-7 source reconciliation — existing Scope vs grant/revoke authority (2026-12-05)

**Disposition: PASS —** `CatalogScopeAssignmentLockOrderTests.test_revoking_scope_management_authority_blocks_waiting_existing_scope_lookup` passed in Actions run #24 on PostgreSQL 18.6 / PostGIS 3.6.4 (1 test, 1.211s). The lookup waited on `catalog_catalogscope`, then raised `PermissionDenied` after revocation; the Assignment was inactive and no Scope-created event was appended.

Read-only source comparison on the active branch:

- Existing Scope lookup in `get_or_create_catalog_scope()`: lock/re-read target identity chain → lock existing `CatalogScope` → resolve and lock the actor's narrowest active `catalog.permission_manage` Assignment. The authority check is performed after the Scope lock, so a caller waiting behind a grant/revoke does not rely on an earlier unlocked authority result.
- `grant_catalog_role()`: lock target Scope → lock/revalidate scope-management authority → lock any existing active target Assignment → insert the grant. This matches the Scope-before-Assignment prefix.
- `revoke_catalog_role()`: discover the target Assignment's `scope_id` without locking it → lock that Scope → lock authority candidates and target Assignment together in ascending Assignment PK order → reselect current authority → revoke. The unlocked `scope_id` read is discovery only; the later Scope and Assignment locks establish the mutation order.
- For grant/revoke operations on the same Scope, the Scope row is the shared serialization point. No reverse Scope/Assignment edge was found in these service paths. When a broader authority Assignment (for example, GLOBAL) is used to authorize a lookup on a narrower Scope, revocation may contend on that Assignment but the Scope lookup does not subsequently acquire the authority Scope row; no pairwise cycle was identified from this path.

Existing coverage:

- `CatalogScopeAssignmentLockOrderTests.test_existing_scope_lookup_locks_scope_before_actor_assignment` holds a grant transaction's Scope lock, verifies the existing-Scope lookup waits on a PostgreSQL lock, then confirms both operations finish and one active grant exists.
- `RevokeCatalogRoleLockOrderTests.test_self_revoke_of_lower_pk_assignment_does_not_deadlock` and `test_revoking_another_users_assignment_does_not_deadlock` cover revoke Assignment ordering, but neither combines revocation of the lookup actor's authority with a concurrent existing-Scope lookup.

**Executed test:** `CatalogScopeAssignmentLockOrderTests.test_revoking_scope_management_authority_blocks_waiting_existing_scope_lookup` passed in Actions run #24 (1 test, 1.211s). The lookup was observed waiting on `catalog_catalogscope`; after revocation committed, it raised `PermissionDenied`, the Assignment was inactive, no Scope-created event was appended, and both workers terminated.

**Execution:** the exact race passed on PostgreSQL 18.6 / PostGIS 3.6.4. No production service, model, migration, SQL, grant, or deployment change was made.

C8.1 remains OPEN / BLOCKING. This row does not close direct-SQL behavior, FK/deferred checks, trigger-acquired locks, unique-index waits, signed verifier integration, or the actual non-owner Runtime effective-grant matrix. C8.2 remains blocked.


## C8.1 row-8 source reconciliation — concurrent Scope creation and revocation of the loser (2026-12-05)

**Disposition: PASS —** `CatalogScopeAssignmentLockOrderTests.test_scope_creation_loser_is_denied_after_authority_revocation` passed in Actions run #25 on PostgreSQL 18.6 / PostGIS 3.6.4 (1 test, 2.069s). The losing actor waited on `catalog_category`; after the winner committed and the loser's authority was revoked, the loser was denied. Exactly one Scope and one creation event remained.

Read-only source/test review on the active branch:

- Service-level CATEGORY Scope creation first locks/re-reads the target Category through `_lock_scope_target_identity()`, then looks for and locks an existing Scope. If another actor has already created it, the caller must pass a fresh `catalog.permission_manage` check against that existing Scope before the service returns it.
- `test_concurrent_same_category_scope_creation_is_idempotent` already races two valid administrators through `get_or_create_catalog_scope()`; it asserts one creator, one existing-Scope result, the same Scope PK, and exactly one Scope row.
- `test_concurrent_category_scope_inserts_wait_then_unique_index_rejects_duplicate` separately proves that concurrent direct Scope inserts wait on the unique-index conflict and leave one row. It is a low-level uniqueness test, not the service-level two-actor authority race.
- Row 7's proposed revoke-vs-existing-Scope lookup covers an already-existing Scope. It does not cover the second actor losing a concurrent first-creation race and then attempting to use the winner's Scope.

**Executed test:** `CatalogScopeAssignmentLockOrderTests.test_scope_creation_loser_is_denied_after_authority_revocation` passed in Actions run #25 (1 test, 2.069s). It observed the loser waiting on `catalog_category`; after the winner committed and the loser's authority was revoked, the loser was denied. Exactly one Scope and one creation event remained.

The existing Category identity lock means the service-level loser waits on the target identity before reaching the unique Scope row; do not misdescribe this as a service worker waiting on the unique index. The direct-insert test remains the separate unique-index proof.

**Execution:** the exact combined service-level race passed on PostgreSQL 18.6 / PostGIS 3.6.4. The separate direct-insert test remains the low-level unique-index proof.

C8.1 remains OPEN / BLOCKING. This row does not close database-level FK/deferred/trigger waits, other unique-index conflicts, direct SQL, signed verifier integration, or the actual non-owner Runtime effective-grant matrix. C8.2 remains blocked.


## C8.1 row-11 source reconciliation — media attach/remove vs rights review (2026-12-05)

**Disposition: PASS —** both rights-review-vs-attach interleavings passed in Actions run #28 on PostgreSQL 18.6 / PostGIS 3.6.4 (2 tests, 7.370s). Both observed real waits on `media_assets_mediaasset`; review-first allowed attach after READY/APPROVED, while attach-first rejected Usage creation during QUARANTINED/PENDING and then allowed review.

Read-only source/test review on the active branch:

- `add_catalog_media_usage()`: locks owner revision → the actor's `catalog.media_manage` Assignment candidates → MediaAsset → MediaDerivative → inserts CatalogMediaUsage. It accepts only a READY asset with APPROVED rights and a CATALOG/BOTH usage scope; the derivative must belong to that Asset.
- `review_catalog_media_asset_rights()`: locks/rechecks `catalog.review` permission and then `catalog.media_manage` permission, then delegates to `_review_media_asset_rights()`, which locks the MediaAsset and transitions only QUARANTINED/PENDING assets to READY/APPROVED or REJECTED/REJECTED. It verifies the original and every derivative before recording the review event.
- Both attach and rights review acquire the shared `catalog.media_manage` authority before the shared MediaAsset row. Attach then locks the immutable derivative. No reverse shared Asset/Derivative lock prefix was found in these service paths.
- `remove_catalog_media_usage()`: locks owner revision → `catalog.media_manage` Assignment → CatalogMediaUsage row, then deletes the Usage. It does not explicitly lock the Asset or Derivative. The existing `CatalogMediaUsageLockOrderConcurrencyTests.test_media_removal_and_publication_do_not_invert_owner_assignment_locks` covers the distinct removal-vs-publication owner/Assignment schedule and asserts the removal is rejected after review freezes the owner while publication succeeds.
- A same-Asset rights-review-vs-removal schedule is not a valid pair of successful service operations: a removable Usage can only have been attached to a READY/APPROVED Asset, while rights review accepts only QUARANTINED/PENDING Assets. Do not add an artificial successful-operation race for those mutually exclusive states.

**Executed tests:** `CatalogMediaUsageLockOrderConcurrencyTests.test_rights_review_wins_then_waiting_media_attach_succeeds` and `test_media_attach_wins_then_waiting_rights_review_rejects_attach` passed in Actions run #28 (2 tests, 7.370s). Both observed a real wait on `media_assets_mediaasset`; review-first ended READY/APPROVED with one Usage referencing the exact Asset/Derivative, while attach-first created no Usage during QUARANTINED/PENDING and then review succeeded.

1. **Rights review wins:** hold the Asset lock in the review worker after it is acquired; start attach and confirm it waits on the Asset row. Release review; it commits READY/APPROVED, after which attach must succeed and create exactly one Usage referencing that Asset and its Derivative.
2. **Attach reaches Asset first:** hold the Asset lock in the attach worker; start rights review and confirm it waits. Release attach; because the Asset is still QUARANTINED/PENDING, attach must reject without creating Usage; review then succeeds and transitions the Asset to READY/APPROVED.

Assert final Asset status/rights status, Usage presence or absence, exact Asset/Derivative references, expected rights-review and Usage Audit/Outbox effects where applicable, real PostgreSQL lock waiting, worker termination, and no deadlock. Do not add another remove/publication test or an invalid review-vs-removal success schedule.

**Execution:** both valid same-Asset service interleavings passed on PostgreSQL 18.6 / PostGIS 3.6.4. The existing removal-vs-publication test remains preserved; no invalid review-vs-removal success race was added.

C8.1 remains OPEN / BLOCKING. This row does not close database-trigger/FK/unique-index waits, direct SQL, signed verifier integration, or the actual non-owner Runtime effective-grant matrix. C8.2 remains blocked.


## C8.1 rows 2–3 reconciliation — VariantPackage schedules (2026-12-05)

### Row 2 — VariantPackage creation vs Product-family publication

**Disposition: PASS —** the exact independent-connection PostgreSQL race passed in Actions run #18 on PostgreSQL 18.6 / PostGIS 3.6.4 (1 test, 2.435s).

The current branch contains `catalog/test_publication.py::ProductRevisionPublicationLockOrderTests.test_concurrent_variant_package_creation_and_publication_do_not_invert_identity_assignment`. The test uses separate worker connections. It pauses publication after the Product → ProductModel → ProductVariant identity chain has been acquired, starts `create_variant_package()` for the same ProductVariant, observes the package creator waiting on a PostgreSQL Lock via `pg_stat_activity`, then releases publication and asserts both publication and package creation complete without either worker remaining alive. This is the exact row-2 schedule; do not add another test.

No test was executed in this review. The current session has no checked-out PostgreSQL runtime and no GitHub Actions workflow-dispatch capability. The next available PostgreSQL validation should invoke this exact method only, not the whole publication module.

### Row 3 — VariantPackageRevision creation vs ProductVariantRevision publication

**Disposition: CLOSED — no valid service-level opposite-order shared-row schedule was found; preserve the existing structural test.**

Source comparison:

- `create_variant_package_revision()` reads the pinned `ProductVariantRevision` without a row lock because it must already be PUBLISHED and is immutable. It then locks the Product → ProductModel → ProductVariant identity chain, locks the `VariantPackage` identity, re-reads and validates the pin/owner association, locks the final edit-draft Assignment authority, and locks the PackageType before inserting a new revision.
- ProductVariant publication locks its target DRAFT revision row(s) before the Product-family identity chain. The pinned PUBLISHED revision read by package-revision creation cannot be the target DRAFT revision being published: they are different immutable lifecycle states and rows. Creation therefore does not hold a lock on the revision row that publication needs.
- VariantPackageRevision publication locks its already-existing target revision row(s), then the same Product-family identity chain, then the VariantPackage owner identity, and only later publish permission Assignments. Package-revision creation takes the shared Product-family identity chain before VariantPackage identity and final Assignment authority, so the shared mutable identity/Assignment prefix is aligned. A newly inserted package revision cannot simultaneously be an approved publication-group member because its ReviewRequest/group membership can only exist after the row has been created and submitted through the review lifecycle.
- Publication does not lock PackageType in the reviewed validation path, so the PackageType lock acquired by revision creation has no reverse edge in this pairwise schedule.

The existing `catalog/test_variant_packages.py::VariantPackageTests.test_package_revision_locks_identity_and_package_before_permission` verifies that the pinned immutable ProductVariantRevision is not row-locked and that identity/package locks precede final permission. It is a structural ordering test, not a concurrency test; a new race test is not justified because the proposed opposite-order shared revision lock does not exist under the service preconditions above.

**Boundary:** row 3 is closed only for this application-service schedule. This does not prove implicit FK key-share/deferred waits, trigger-acquired locks, unique-index waits, direct SQL, or the actual non-owner Runtime privilege matrix. C8.1 remains OPEN / BLOCKING; C8.2 remains blocked. No application code or test was changed, and no test/workflow was run for this source review.


## 2026-12-05 — continuation checkpoint: test delegation and execution boundary

The active branch was rechecked at `d0fc2aec5c809a83a9dc2cb4736a2540029d1a44`. The exact row-2 test remains present as `catalog.test_publication.ProductRevisionPublicationLockOrderTests.test_concurrent_variant_package_creation_and_publication_do_not_invert_identity_assignment`; the exact row-4 test remains present as `catalog.test_governance.CatalogAttributeScopeLockOrderTests.test_category_attribute_and_entity_scope_creation_serialize_on_definition_identity`. Preserve both; do not add duplicates.

The owner has already delegated risk-based test selection and execution to ChatGPT: run the narrowest relevant test first, expand only when technically justified, and reserve Full Suite for a genuine last resort. Do not ask for separate authorization for each focused test. This standing delegation does not override environment limitations or authorize migrations, DDL, role/grant changes, deployment, or production operations.

This accurately described the earlier documentation-only checkpoint. It was superseded when the push-triggered PostgreSQL workflow was enabled and focused runs #18, #19, #22, #24, #25 and #28 completed; their evidence is recorded in the latest execution checkpoint below. The next executable batch, when a PostgreSQL runtime is available, is the exact row-2 method, followed by the existing row-4 method and then the specifically missing row-5/7/8/11 races according to the coverage matrix. Do not run a Full Suite merely to refresh documentation.

C8.1 remains OPEN / BLOCKING; rows 2, 4, 5, 7, 8 and 11 now have focused PostgreSQL execution evidence. Rows 6 and 12 remain blocked by their documented prerequisites, and the global database-level lock graph plus actual non-owner Runtime privilege proof remain unresolved. C8.2 remains blocked.


## 2026-12-05 — GitHub Actions focused PostgreSQL execution checkpoint

The existing `.github/workflows/catalog-postgres-tests.yml` was extended with a tightly scoped `push` trigger for branches matching `catalog-test-run/**`, filtered to changes to `.github/catalog-test-trigger.txt`. The existing manual `workflow_dispatch` interface remains available. The workflow change is committed on the active branch `feature/f1-provisioning-installer` at `c6a5e037d6d176c0eef844848cd11ced6c69fce8`. Tests were run on the isolated `catalog-test-run/c8-1` branch; no application source or test code was changed for this execution.

Focused results, both on PostgreSQL 18.6 / PostGIS 3.6.4:

- **Row 2 — PASS:** `ProductRevisionPublicationLockOrderTests.test_concurrent_variant_package_creation_and_publication_do_not_invert_identity_assignment`; 1 test, 2.435s, OK. GitHub Actions run #18: https://github.com/reza-7367/pinmarket-product/actions/runs/47551834691 (tested commit `1cbe528608b42a17722cc3d75efd8949cef4792e`). The test observed the real PostgreSQL lock wait and verified both worker operations completed.
- **Row 4 — PASS:** `CatalogAttributeScopeLockOrderTests.test_category_attribute_and_entity_scope_creation_serialize_on_definition_identity`; 1 test, 2.106s, OK. GitHub Actions run #19: https://github.com/reza-7367/pinmarket-product/actions/runs/47551964479 (tested commit `8fb856fc5a004cdb2790726894a9d5f56d00a7cd`). The test observed the real wait on `catalog_attributedefinition` and verified both operations completed with exactly one CategoryAttribute and one ENTITY Scope.
- Django system checks and `makemigrations --check --dry-run` passed in both runs. The only reported warning was the existing non-fatal `gis.W001` warning because the runner has GDAL 3.8.4; the workflow's PostGIS 3.6.4 requirement was met.
- Full Catalog/Measurement regression was intentionally skipped. No broad suite was run.

**Updated C8.1 disposition:** rows 2, 4, 5, 7, 8 and 11 now have focused PostgreSQL execution evidence. Rows 1, 3 and 9 remain closed by scoped structural proofs; row 10 remains covered by its three passing PostgreSQL schedules. C8.1 nevertheless remains **OPEN / BLOCKING**: rows 6 and 12 are blocked by their documented prerequisites; the global database-level FK/key-share/deferred/trigger/unique-index wait graph, direct-DML dispositions, signed verifier integration and actual non-owner Runtime effective-grant proof remain unresolved. C8.2 remains blocked.

For future focused runs, change the test label(s) in `.github/catalog-test-trigger.txt` and push that change to a branch matching `catalog-test-run/**`. The workflow reads the label(s) from that file and executes only those tests. Do not use this trigger to run a Full Suite.



## 2026-12-05 — C8.1 focused PostgreSQL execution update (supersedes earlier source-only dispositions)

The existing GitHub Actions workflow was corrected to read one test label per line without shell escape ambiguity. The active branch now supports controlled pushes to `catalog-test-run/**` filtered to `.github/catalog-test-trigger.txt`, while retaining manual `workflow_dispatch`. All runs below used PostgreSQL 18.6 / PostGIS 3.6.4. Django system checks and `makemigrations --check --dry-run` passed; only the non-fatal `gis.W001` GDAL 3.8.4 warning remained. Full Catalog/Measurement regression was intentionally skipped.

- **Row 5 — PASS:** 1 test, 2.595s, Actions run #22: https://github.com/reza-7367/pinmarket-product/actions/runs/47552804587.
- **Row 7 — PASS:** 1 test, 1.211s, Actions run #24: https://github.com/reza-7367/pinmarket-product/actions/runs/47552891935.
- **Row 8 — PASS:** 1 test, 2.069s, Actions run #25: https://github.com/reza-7367/pinmarket-product/actions/runs/47553033469.
- **Row 11 — PASS:** 2 tests, 7.370s, Actions run #28: https://github.com/reza-7367/pinmarket-product/actions/runs/47553411070.

The exact test methods for these schedules are integrated into the active branch. These are scoped application-service concurrency proofs, not closure of the global C8.1 gate. Rows 6 and 12 remain blocked; global database wait edges, direct-DML dispositions, signed verifier integration and actual non-owner Runtime effective grants remain unresolved. C8.1 remains **OPEN / BLOCKING**; C8.2 remains blocked.


## 2026-12-05 — AttributeValueChoice trigger lock-order audit

**Finding:** the database-level AttributeValueChoice path is not aligned with the parent-first revision protocol. Migration 0032 installs a BEFORE INSERT cardinality trigger that locks the referenced Product/Model/Variant AttributeValue row before counting selections. Migration 0009 installs a subsequent BEFORE INSERT/UPDATE/DELETE integrity trigger that locks the value row with its owner revision(s) in a joined `FOR UPDATE OF` query and then locks CategoryRevision `FOR SHARE`. The trigger names sort in the order cardinality then integrity, so INSERT takes the value-row lock before the owner chain.

The supported service path in `catalog/services/attribute_values.py::set_attribute_value_choices()` acquires CategoryRevision → ProductRevision → dependent Model/Variant revision, performs its final permission check, and only then locks the AttributeValue row. A direct INSERT can therefore hold the value row while waiting for a parent revision that a service transaction holds while waiting for that same value row. The DELETE branch of the integrity trigger has the same joined value/owner lock pattern and must be corrected too.

**Scope/evidence:** source-reviewed migrations 0009 and 0032, `catalog/services/attribute_values.py`, and the existing direct-DML test `catalog/test_attribute_trigger_lock_order.py`. The prior Actions run #32 covers direct MODEL-scope INSERT into `ProductModelAttributeValue`, not `AttributeValueChoice`. This is a source-proven candidate lock cycle, not a reproduced PostgreSQL deadlock. No code, migration, test, database, or Runtime grant was changed in this audit batch; no test/workflow was run.

**Required next batch:** add a forward-only migration after 0048 redefining both `catalog_attribute_value_choice_cardinality_guard_fn()` and `catalog_attribute_value_choice_integrity_guard_fn()`. Both must acquire/revalidate CategoryRevision → ProductRevision → dependent owner revision → AttributeValue before cardinality counting or choice-integrity checks. Add one independent-connection PostgreSQL 18 schedule for MODEL-scope direct INSERT into AttributeValueChoice and source-review PRODUCT, VARIANT, and DELETE branches. Do not repeat prior passing schedules.

C8.1 remains **OPEN / BLOCKING**. The 12-row service-level schedule matrix is unchanged; this finding adds an outstanding direct-DML trigger blocker. Actual-schema FK/key-share/deferred/unique-index/sequence waits, signed verifier integration, and effective non-owner Runtime privileges remain open. C8.2 remains blocked.


## 2026-12-05 — AttributeValueChoice direct-DML trigger correction

**Correction:** forward-only Catalog migration `0049_attribute_value_choice_trigger_lock_order.py` redefines both AttributeValueChoice trigger functions from migrations 0009 and 0032. The cardinality and integrity triggers now acquire/revalidate CategoryRevision → ProductRevision → dependent Model/Variant revision → AttributeValue. The cardinality trigger no longer takes the value-row lock first. The integrity function retains the existing draft-owner, published-definition, effective-category pin, active-choice, and restricted-choice validations. The reverse SQL restores the historical function definitions; no historical migration was rewritten.

**Focused validation:** `catalog.test_attribute_trigger_lock_order.CatalogAttributeTriggerLockOrderTests.test_direct_model_choice_insert_obeys_parent_first_lock_order` passed in GitHub Actions [run #33](https://github.com/reza-7367/pinmarket-product/actions/runs/47562430745), tested commit `b8612055aaec9b1ddf7fed9a42b408d5801f6904`: PostgreSQL 18.6 / PostGIS 3.6.4, **1 test, 4.256s, OK**. The schedule observed the direct INSERT wait through `pg_stat_activity`, then confirmed the parent-first transaction could lock ModelRevision and AttributeValue and both transactions completed. Django checks and `makemigrations --check --dry-run` passed. Existing non-fatal GDAL 3.8.4 `gis.W001` warning remained. Full Catalog/Measurement regression and Full Suite were skipped.

**Active-branch integration:** migration blob `256809c6c775c0377ac81cae87f8a7100ee38cdd` and test blob `def96b12ca7d9c02c643c0ee3b9d608e30383c79` were copied unchanged to `feature/f1-provisioning-installer`; the code integration reached commit `d58e3836349a3a2d32ff7a59ecc9df68264b80d4`. The Actions test ran on the isolated branch, not on the active branch's full commit; exact code/test blobs match.

**Evidence boundary:** only MODEL-scope direct INSERT was executed. PRODUCT, VARIANT and DELETE branches were source-reviewed but not separately scheduled. This does not establish the global actual-schema lock/wait graph, implicit FK/key-share/deferred/unique-index/sequence behavior, signed verifier integration, or effective non-owner Runtime grants.

C8.1 remains **OPEN / BLOCKING**; the AttributeValueChoice trigger finding is closed at the focused tested scope, but other database and Runtime gates remain. C8.2 remains blocked.


## 2026-12-05 — C8.1 final gate disposition (authoritative)

**Decision: NO-GO. C8.1 remains OPEN / BLOCKING; C8.2 remains blocked.** The investigation checkpoint is concluded, but the acceptance gate is not met. See `docs/reports/CATALOG_C8_1_FINAL_GATE_DISPOSITION_2026-12-05.md` for the exit-criteria matrix and bounded remaining work.

The reasons are substantive, not a lack of repeated testing:

- The PostgreSQL 18 catalog inventory (171 deferred Catalog/Measurement FKs, 134 unique/primary indexes, 45 partial unique indexes, 123 non-internal triggers and 74 sequences) was run against a disposable migrated schema at an earlier checkpoint. It is not a refreshed inventory after migrations 0048/0049 and does not reveal grants on an actual target Runtime database.
- The global FK/key-share/deferred/unique-index/trigger/sequence wait graph and all commit-time interleavings remain unproven. Existing service-level PASS results and MODEL-only direct-DML trigger schedules are scoped evidence, not global proof.
- PRODUCT/VARIANT/DELETE branches of the AttributeValueChoice correction are source-reviewed, not independently scheduled.
- The final per-object Runtime DML/DDL/EXECUTE disposition and compatibility with ordinary application workflows under the final least-privilege grant model are not proven.
- The disposable Runtime/verifier harness is synthetic. Actual-schema signed verifier operations 1 and 4/5, owner/migrator bootstrap acceptance, and actual non-owner Runtime denial/positive-operation tests remain open. Consequently rows 6 and 12 remain blocked.

Preserve all cited PASS evidence; do not rerun it merely to refresh status. The only authorized next work is the bounded C8.1 closure sequence in the final disposition report: refresh the final schema inventory, resolve concrete remaining wait edges, complete verifier/Actor-binding and per-object privilege design, then prove the effective boundary under the intended Runtime login. No C8.2 Category Transfer implementation or production verifier/grant/key/deployment action is authorized until formal C8.1 acceptance.


## 2026-12-05 — C8.1 schema inventory execution checkpoint

**Repository migration-derived schema inventory: PASS (disposable PostgreSQL only). C8.1: OPEN / BLOCKING. C8.2: BLOCKED.**

- The dedicated workflow `.github/workflows/catalog-schema-inventory.yml` was added and executed successfully in Actions run [47565654137](https://github.com/reza-7367/pinmarket-product/actions/runs/47565654137), tested commit `3771cbedfc34bd687a41a3d0b48ccfbe3939498c`.
- PostgreSQL 18.6 / PostGIS 3.6.4; all Catalog migrations 0001–0049 and Measurement migrations 0001–0004 applied successfully from an empty disposable database through `pinmarket_migrator → pinmarket_owner`.
- Read-only schema inventory was captured under Runtime, Migrator, Owner and Verifier identities and uploaded as artifact `15952370356`.
- Catalog + Measurement inventory: 49 tables; 171 validated DEFERRABLE INITIALLY DEFERRED FKs; 134 unique/primary indexes, 45 partial unique; 49 sequences; 648 constraints; 123 enabled non-internal triggers; 88 attached trigger functions; 93 functions with PUBLIC EXECUTE, all SECURITY INVOKER.
- The earlier 74-sequence figure remains unreconciled against the new counts (49 Catalog/Measurement; 79 across all public schemas). See `docs/reports/CATALOG_C8_1_SCHEMA_INVENTORY_2026-12-05.md`.
- **Boundary:** this proves the exact repository migration set and inventory SQL in a disposable database. It does not prove the actual target Runtime login, existing database ACLs, final grant matrix, positive Django workflows under least privilege, or the global wait graph. No production database/role/grant/key was accessed or changed.
- The first inventory attempt exposed a workflow-only newline quoting defect at the Owner-role capture; it was fixed before the successful retry. The successful run completed all steps and uploaded the artifact.
- **Next action:** complete the concrete FK/key-share, deferred-commit, unique/partial-index, trigger and sequence wait-for reconciliation using this frozen inventory. Add only missing independent-connection schedules for specific unresolved edges; preserve all existing PASS evidence and do not run Full Suite.


## 2026-12-06 — Post-0050 C8.1 evidence reconciliation

**Repository-derived inventory through Catalog 0050: PASS in disposable PostgreSQL CI only. C8.1 remains OPEN / BLOCKING — NO-GO; C8.2 remains blocked.** See `docs/reports/CATALOG_C8_1_POST_0050_EVIDENCE_2026-12-06.md`.

The PostgreSQL 18.6 / PostGIS 3.6.4 inventory workflow [47568479854](https://github.com/reza-7367/pinmarket-product/actions/runs/47568479854), artifact `15952798672`, applied Catalog migrations 0001–0050 and Measurement 0001–0004 from an empty disposable database. Its manifest identifies migration snapshot `697fba3b74f327975cf08e0a636302e10a5e3ece`. It captured read-only inventories under Runtime, Migrator, Owner, and Verifier identities. This supersedes the prior post-0049 checkpoint only for migration-application/inventory-capture freshness; post-0049 counts are not silently restated as newly recalculated post-0050 counts.

The synthetic Runtime can CONNECT and has schema USAGE but has no effective table DML/SELECT or sequence privileges in this harness. The function ACL capture includes PUBLIC EXECUTE; this is not a Runtime-specific grant nor proof of a fixed verifier allowlist. These synthetic grants do not prove actual target Runtime identity or successful ordinary Django workflows. No production role/grant/key/database was accessed or changed.

Migration 0050 and its focused trigger lock-order test are recorded separately: [run 47568137455](https://github.com/reza-7367/pinmarket-product/actions/runs/47568137455), 1 test, OK. Five partial-unique concurrency tests passed in [run 47568363254](https://github.com/reza-7367/pinmarket-product/actions/runs/47568363254), 5 tests, OK. Both test runs used isolated disposable branches based on the active-branch code, not the active branch itself. Preserve this scope distinction.

**Next authorized action:** use the captured post-0050 artifact and migration source to complete concrete FK/key-share/deferred/unique-index/trigger/sequence wait reconciliation and per-object privilege classification. Keep C8.2 blocked; do not broaden Runtime grants to make the synthetic harness pass.


## 2026-12-06 — Post-0050 filtered object counts and first FK graph pass

The Runtime inventory artifact was parsed by object scope. Catalog + Measurement totals through migration 0050 are: **49 tables; 171 validated DEFERRABLE INITIALLY DEFERRED FKs (all NO ACTION on UPDATE/DELETE); 134 unique/primary/exclusion indexes (45 partial unique); 648 constraints; 123 enabled non-internal triggers (117 on Catalog tables, 6 on Measurement tables); 88 distinct attached Catalog/Measurement trigger functions; 49 sequences; and 93 Catalog/Measurement routines with effective EXECUTE under the synthetic Runtime identity, all SECURITY INVOKER.** Whole-public-schema totals must remain separate (216 FKs, 191 unique/primary/exclusion indexes with 47 partial, 993 constraints, 126 triggers, 79 sequences, 872 PUBLIC EXECUTE ACL entries).

A source/target FK graph over the 171 Catalog/Measurement-source edges has 11 non-trivial strongly connected components, including the identity↔revision pairs for Category, Product, Model, Variant, AttributeDefinition, AttributeChoice, Brand, ProductRelationship, VariantPackage and MeasurementUnit, plus GTINAssignment↔GTINChangeRequest. CategoryRevision parent and GTINAssignment supersedes each add a self-reference. These are referential-dependency SCCs, not proof of deadlock cycles; all 171 constraints are initially deferred, so commit-time key-share/constraint-trigger timing must be analyzed explicitly.

Two inbound cross-domain FKs from Commerce tables into Catalog identities are present and must not be omitted: commerce_commercialpackage.variant_package_id → catalog_variantpackage.id and commerce_storeproduct.product_variant_id → catalog_productvariant.id (both deferred, NO ACTION). The full graph findings and bounded next analysis are recorded in docs/reports/CATALOG_C8_1_POST_0050_LOCK_GRAPH_INVENTORY_2026-12-06.md.

The 93 Catalog/Measurement routines are effectively executable by synthetic Runtime because of PUBLIC EXECUTE ACLs; this is not an explicit Runtime grant or fixed Verifier allowlist. 88 are trigger functions; the remaining helper functions need separate classification. Runtime still has no effective table or sequence privileges in the harness, so positive ordinary Django workflow compatibility is unproven. Do not treat this as a deployable grant model.

No new concurrency test was run in this structural pass. C8.1 remains OPEN / BLOCKING — NO-GO; C8.2 remains blocked.