# SaleUnit Reference Audit and Migration Design Gate

**Date:** 2026-12-05  
**Repository:** `reza-7367/pinmarket-product`  
**Branch:** `feature/f1-provisioning-installer`  
**Architecture authority:** DM-118 — Catalog-owned canonical Variant SaleUnit  
**Audit type:** Read-only source and migration-history inspection  
**Implementation status:** No code or migration changes made by this audit

## 1. Executive finding

The current branch contains more than a single stale ForeignKey. The SaleUnit ownership transfer was only partially implemented historically: ProductVariant now points to Commerce, ProductVariantRevision still points to the deleted Measurement model in current model code and migration state, and the Measurement admin/test modules still import a SaleUnit class that no longer exists in `measurement/models.py`.

There is also a database trigger installed by Catalog migration 0018 whose function body queries the old `measurement_saleunit` table. Measurement migration 0004 deletes that table, but Catalog migration 0045 only changes the ProductVariant ForeignKey and does not replace the trigger function. The trigger therefore retains a stale table dependency.

**Conclusion:** Do not begin the Inventory schema/API implementation yet. First perform a coordinated, additive SaleUnit migration that updates both model relations, admin/test imports, and database trigger SQL while preserving all existing IDs and MeasurementUnit links.

## 2. Confirmed source references

| Location | Current state | Required target |
|---|---|---|
| `catalog/models/identity.py` | `ProductVariant.sale_unit` points to `commerce.SaleUnit` | `catalog.SaleUnit` |
| `catalog/models/revisions.py` | `ProductVariantRevision.sale_unit` points to `measurement.SaleUnit` | `catalog.SaleUnit` |
| `commerce/models.py` | Defines the current transitional SaleUnit model | Keep only until the compatibility/data migration is proven, then remove |
| `measurement/models.py` | No SaleUnit model is defined | No SaleUnit model belongs here |
| `measurement/admin.py` | Imports and registers `SaleUnit` from `measurement.models` | Remove this import/registration; register Catalog's SaleUnit in Catalog admin if admin exposure is required |
| `catalog/test_measurement_pins.py` | Imports SaleUnit from `measurement.models` | Import Catalog's SaleUnit |
| `commerce/tests.py` | Imports Commerce SaleUnit and asserts its ownership | Assert Catalog ownership and preserve the commercial model contract tests |
| `catalog/services/revisions.py` | Uses `variant.sale_unit`, its active state, and its MeasurementUnit | Retain the behavior against the Catalog-owned relation; avoid duplicate unit registries |

The source files inspected include the current Catalog identity/revision models, Catalog revision service and measurement-pin tests, Commerce models/admin/tests, and Measurement models/admin.

## 3. Confirmed migration history

1. `measurement/migrations/0001_initial.py` created the original `measurement.SaleUnit` table and seeded SaleUnit rows.
2. `catalog/migrations/0018_measurement_revision_pins.py` backfilled ProductVariantRevision measurement pins using historical `measurement.SaleUnit` rows. It also installs a PostgreSQL trigger function that queries `measurement_saleunit`.
3. `commerce/migrations/0002_saleunit.py` creates `commerce.SaleUnit` and copies the old Measurement rows while preserving primary keys and MeasurementUnit IDs.
4. `catalog/migrations/0045_productvariant_commerce_saleunit.py` changes only `ProductVariant.sale_unit` to `commerce.SaleUnit`; it does not change ProductVariantRevision's SaleUnit relation or replace the trigger function.
5. `measurement/migrations/0004_remove_saleunit.py` depends on Catalog 0045 and deletes the old Measurement SaleUnit model/table.

### Resulting inconsistencies

- Current `ProductVariantRevision.sale_unit` model code still names `measurement.SaleUnit`, despite that model having been removed from current Measurement models and migration state.
- The Catalog 0018 database trigger function still queries `measurement_saleunit` after Measurement 0004 deletes that table.
- Measurement admin imports a non-existent model, and the Catalog measurement-pin test imports it from the same obsolete location. Since `FreshMarket/urls.py` exposes `admin.site.urls`, the Measurement admin import is on the normal admin autodiscovery path.
- The current ProductVariant and ProductVariantRevision relations do not point to the same SaleUnit model.

These are concrete source/history mismatches. This audit did not run Django checks, load the migration graph, connect to PostgreSQL, or execute tests; runtime failure modes must be confirmed by the focused verification stage after the migration design is implemented.

## 4. Data-preservation requirements

The migration must preserve:

- Every existing SaleUnit primary key.
- Every SaleUnit-to-MeasurementUnit one-to-one association.
- Every `is_active` value.
- Every ProductVariant.sale_unit_id.
- Every ProductVariantRevision.sale_unit_id.
- Every ProductVariantRevision.sale_unit_revision_id and `sale_unit_revision_source`.
- The current MeasurementUnit and exact published MeasurementUnitRevision pointers.
- Existing FK protection semantics and database-level immutability/validity checks.

No new SaleUnit identity may be generated for an existing MeasurementUnit. No measurement revision may be re-pinned to the current revision during this ownership transfer. In particular, the historical `BACKFILLED_CURRENT_STATE` pins must remain unchanged.

## 5. Recommended additive migration sequence

The following is the migration design target, subject to final repository-wide reference inventory and PostgreSQL trigger review:

### Phase A — pre-migration reference closure

1. Search the complete branch source for `SaleUnit`, `sale_unit`, `measurement.SaleUnit`, `commerce.SaleUnit`, raw table names, admin registrations, migration state, and SQL functions/triggers.
2. Inspect all model imports and app autodiscovery paths.
3. Record the exact trigger/function definitions and every trigger that reads or protects ProductVariantRevision.
4. Verify the current migration graph and historical model states without editing historical migrations.

### Phase B — Catalog model and data copy

1. Add a single Catalog-owned `SaleUnit` model with the same stable identity, one-to-one MeasurementUnit relation, active flag, ordering, and immutability semantics.
2. Add a new Catalog migration after Catalog 0045 and Measurement 0004.
3. Create the Catalog table and copy rows from `commerce.SaleUnit` with explicit primary keys.
4. Make the copy fail closed if row counts, IDs, MeasurementUnit IDs, one-to-one uniqueness, or active flags do not match.
5. Alter both `ProductVariant.sale_unit` and `ProductVariantRevision.sale_unit` to `catalog.SaleUnit` in the same coherent migration.
6. Replace the Catalog ProductVariantRevision trigger function so it queries `catalog_saleunit`, not `measurement_saleunit`, while preserving all existing locking, revision-pin, active-state, and immutability checks.
7. Keep the old Commerce table/model temporarily as a compatibility source until post-migration assertions pass.

### Phase C — application references

1. Export Catalog SaleUnit from the Catalog model package.
2. Update `catalog/services/revisions.py` only if required by the new model path; preserve service behavior and lock ordering.
3. Move SaleUnit admin registration from Measurement to Catalog.
4. Update Catalog measurement-pin tests to import Catalog SaleUnit.
5. Update Commerce tests so they assert that Commerce consumes Catalog SaleUnit rather than owns it.
6. Search again for every stale import, FK string, SQL table name, trigger, and test expectation.

### Phase D — remove transitional Commerce model

Only after all runtime references point to Catalog and all data assertions pass:
1. Remove `commerce.SaleUnit` from current Commerce models and admin.
2. Add a later Commerce migration to remove the transitional model/table.
3. Ensure no Commerce migration or app code expects a live SaleUnit registry.
4. Verify migration reversibility is safe or explicitly fail closed when a reverse would lose data. Do not silently delete Catalog-owned rows.

## 6. Required focused verification

Before considering this boundary complete:

- Django app loading and admin autodiscovery.
- Migration graph loading and `makemigrations --check`.
- Migration plan from an empty database and from a database at the pre-transfer migration state.
- PostgreSQL assertions for row counts, PK preservation, MeasurementUnit relation preservation, one-to-one uniqueness, ProductVariant and ProductVariantRevision FK preservation, and exact revision-pin preservation.
- Trigger/function definition inspection and positive/negative trigger tests after the move.
- Focused Catalog measurement-pin/revision tests.
- Focused Commerce model contract tests.
- No Full Suite or GitHub Actions run unless a later failure makes a narrowly scoped run necessary and the owner authorizes it.

## 7. Scope guard

This audit and migration plan authorize no changes to `stores/`, `cart/`, or `orders/`. They do not authorize Inventory implementation, schema cutover, or a move of any existing Commerce Inventory data. No historical migration is to be rewritten.

## 8. Search completeness caveat

The source references listed above are confirmed from direct file inspection. GitHub's code-search index returned no usable matches for this branch/repository, so this report does not claim that every reference across every Python, SQL, or operational file has been enumerated. The full local branch search in Phase A remains a mandatory gate before writing the migration.

## 9. Post-audit implementation update — 2026-12-05

This report is a historical read-only audit. The implementation gaps identified above have since been addressed on feature/f1-provisioning-installer:

- Catalog migration 0046 moves SaleUnit ownership and both Variant foreign keys to Catalog, copies the former Commerce rows with value/identity checks, and replaces the stale Measurement-table trigger.
- Commerce migration 0003 and Measurement migration 0004 remove their former SaleUnit models and include reverse restoration from Catalog.
- Catalog migration 0047 adds the PostgreSQL identity guard for immutable SaleUnit-to-MeasurementUnit association.
- measurement/admin.py and measurement/tests.py no longer reference SaleUnit. Catalog admin/tests own the corresponding behavior; Commerce tests assert Catalog ownership.

The user verified locally that migrations through Catalog 0046, Commerce 0003, and Measurement 0004 are applied; the new table exists, old tables are absent, both Variant foreign keys point to Catalog and are validated, and the revision trigger references catalog_saleunit rather than the deleted Measurement table.

This does not yet establish full acceptance: Catalog 0047 still needs local application and trigger verification; focused PostgreSQL tests remain pending; and preservation of rows from a populated pre-transfer database has not been demonstrated. The local database was fresh/empty. No Full Suite or GitHub Actions run is claimed.

The current status ledger is ../status/CATALOG_IMPLEMENTATION_STATUS.md. This addendum supersedes the audit's earlier required/pending implementation statements without rewriting the historical findings.


## 10. Focused local PostgreSQL verification — 2026-12-05

Actual local test executions supplied by the owner on the updated branch:

- `catalog.test_measurement_pins`: **8/8 passed** (42.797 s), including SaleUnit uniqueness, model-layer MeasurementUnit identity immutability, and direct database rejection of identity mutation.
- `measurement.tests`: **27/27 passed** (1.124 s), covering Measurement registry, revision lifecycle, conversion, immutability, PostgreSQL guards, and base-unit concurrency.
- Both runs reused `test_pm_f1_stage7_local` with `--keepdb` and a process-local `SILENCED_SYSTEM_CHECKS=['models.E034']` override. Django reported five silenced `models.E034` checks caused by pre-existing Commerce index names exceeding the backend's 30-character limit. This suppression was limited to these invocations; no permanent settings or Commerce model changes were made.
- Combined focused result: **35/35 passed**. These are focused module results, not full-project or full-Catalog regression results. No Full Suite or GitHub Actions run was performed.
- The local test database was newly created for this verification and is not evidence of migrating populated legacy SaleUnit rows. A populated pre-transfer forward-migration preservation proof remains open.
- The test fixture correction (`mg-model-guard` to `mg-model`, respecting the 12-character MeasurementUnit code limit) is on this branch in commit `811b2749649769da4e92f6ca99f759075fd17263`.


## 11. Commerce ownership-contract verification — 2026-12-05

The owner ran the focused Commerce test locally against PostgreSQL using the existing test database with `--keepdb` and a process-local `SILENCED_SYSTEM_CHECKS=['models.E034']` override.

- Test target: `commerce.tests`; one test discovered, `CommerceModelContractTests.test_models_expose_required_ownership_contracts`.
- Result: **1/1 passed** in 0.003 seconds.
- The test confirms Catalog ownership of SaleUnit and its MeasurementUnit relation, while checking adjacent Commerce model ownership links and Decimal precision contracts.
- Five pre-existing Commerce `models.E034` index-name checks were silenced only for this test invocation. No persistent setting or model change was made.
- Together with the already recorded Catalog (8/8) and Measurement (27/27) focused runs, the current focused ownership evidence is **36/36 passed**. This does not constitute a full regression run.
- No Full Suite or GitHub Actions run was performed.

The remaining critical evidence gap is a forward migration from a populated pre-transfer database proving preservation of SaleUnit primary keys, MeasurementUnit links, active flags, both Variant foreign keys, and exact revision pins. The fresh local database used for the current tests cannot establish that property. The subsequent coherent Catalog/Measurement regression batch remains pending until the populated migration proof is complete.
