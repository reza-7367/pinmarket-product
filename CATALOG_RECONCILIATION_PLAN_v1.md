# PinMarket — Catalog Branch Reconciliation Plan v1

**Date:** 2026-11-20  
**Target branch:** `architecture/reconciliation-v3.2`  
**Target branch base commit observed:** `650ffd6947c2166ced87366ed7c49c159453a7ca`  
**Reference branch:** `feature/catalog-product-relationship`  
**Reference relationship:** 585 commits ahead, 0 behind; merge base equals the target branch head. This is branch-history distance, not 585 independently reviewed feature changes.

## 1. Purpose and safety

This plan reconciles the implemented Catalog foundation from the reference branch into the explicitly requested architecture branch in controlled, dependency-aware stages. The reference branch is evidence/source material, not an instruction to merge its history wholesale.

No database migration is authorized against the development or production database. Django test-runner migrations may run only against its disposable test database. No PR merge, deployment, legacy backfill, data deletion, or destructive database operation is authorized by this plan.

## 2. Baseline facts

The target branch currently contains:
- Catalog migrations `0001_initial` through `0015_gtin_integrity`.
- Measurement migration `0001_initial` only.
- No `media_assets` app or Catalog media usage models.
- No MeasurementUnitRevision, Catalog Governance/Publication, ProductRelationship, or Product/Model/Variant identity lifecycle implementation from the later reference branch.

The reference branch adds:
- Catalog migrations `0016` through `0031`.
- Measurement migrations `0002_measurement_unit_revisions` and `0003_base_unit_transition_guard`.
- `media_assets.0001_initial` and the `media_assets` app.
- Associated models, services, tests, settings registration and design/status documents.

The reported 70 focused and 232 full Catalog/Measurement tests are evidence for the implementation baseline recorded in `CATALOG_IMPLEMENTATION_STATUS.md` (commit `331007bcd9f969953e221e7565b6c7c3e8072212`). They do not verify the subsequently added Media migrations/source. The latest user-supplied 232-test output is recorded as a successful run; the branch/commit header was not included in that output, so it must not be attributed to Media or to an unconfirmed local HEAD.

## 3. Migration dependency map

The source branch migration graph is a linear Catalog sequence with two explicit cross-app dependencies:

1. Catalog `0016_gtin_workflow_hardening` → `0017_gtin_approval_state_guard`, following target baseline `0015_gtin_integrity`.
2. Measurement `0002_measurement_unit_revisions` → `0003_base_unit_transition_guard`.
3. Catalog `0018_measurement_revision_pins` depends on Catalog `0017` and Measurement `0002`.
4. Catalog `0019_catalog_permission_scopes` → `0020_catalog_scope_assignment_guards` → `0021_catalog_audit_outbox` → `0022_catalog_review_workflow` → `0023_catalog_publication_group`.
5. Catalog `0024_product_relationship` → `0025_product_brand_revision` → `0026_brand_alias_normalization_guard` → `0027_catalog_publication_context_guards` → `0028_product_relationship_publication_metadata_guard` → `0029_catalog_identity_lifecycle`.
6. Independent app foundation `media_assets.0001_initial` depends on the configured user model.
7. Catalog `0030_catalog_media_usage` depends on Catalog `0029`, `media_assets.0001`, and the configured user model; Catalog `0031_catalog_editor_media_permission` depends on `0030`.

Important ordering note: Measurement `0003` and Catalog `0018` are siblings after Measurement `0002` in the source graph; `0018` does not explicitly depend on `0003`. Before porting, review whether the approved operational sequence should make Catalog pins depend on the Measurement base-unit guard, or whether the sibling ordering is intentional. Do not silently alter historical migration dependencies without a documented reason and migration-graph test.

## 4. Reconciliation stages

| Stage | Source changes | Target acceptance gate |
|---|---|---|
| A — GTIN hardening | Catalog `0016–0017`, related service/tests | Preserve existing `0014–0015`; inspect trigger lock scope, state transitions, direct SQL and race tests. |
| B — Measurement revisioning | Measurement `0002–0003`, Catalog `0018`, models/services/admin/tests | Existing units receive safe initial revisions; exact pins and base-unit transition constraints; forward/reverse disposable-DB test. |
| C — Governance foundation | Catalog `0019–0023`, auth scopes, audit/outbox, review, publication group | Role/scope assignment guards, actor authorization, two-person review, atomic audit/outbox, publication invariants and concurrency coverage. |
| D — Relationships and Brand | Catalog `0024–0028`, models/services/tests | TD-13 endpoint identity/revision pins, directionality, symmetric canonicalization, duplicate/cycle guards, BrandRevision pinning, publication context integrity. |
| E — Identity lifecycle | Catalog `0029`, lifecycle services/tests | Two-person retire/recover workflow, exact revisions, audit/outbox; no implicit StoreProduct sellability or Order mutation. |
| F — Media foundation | `media_assets` app and `0001`; Catalog `0030–0031`; settings/services/tests | Private ingestion, independent rights review, exact-revision usage, DB guards, cleanup/rollback behavior and hostile-image tests. |
| G — Cross-domain acceptance | full relevant tests and acceptance matrix | Complete onboarding/publication/relationship/media regression; direct-SQL and concurrency checks; migration round-trip and model-state checks. |

Each stage is to be ported as a coherent unit and reviewed against the target branch's current source before any files are changed. Migration numbering is not sufficient evidence of compatibility.

## 5. Source issues found before Media transfer

The initial Media source is not ready to copy unchanged:

1. **Broken direct-SQL test table name:** `media_assets/tests.py::test_database_rejects_direct_ready_insert` inserts into `media_mediaasset`. With the app label `media_assets` and no custom `db_table`, Django's table is `media_assets_mediaasset`. The test will fail with an undefined-table error before it can assert the guard. Correct the SQL and verify the actual table name from Django's migration/model state.
2. **Image pixel guard occurs after EXIF transpose:** `_image_payload()` calls `ImageOps.exif_transpose(image)` before checking `width * height`. EXIF transpose may force image decoding before the application's 40-megapixel limit is checked. Check dimensions immediately after header parsing and before any operation that loads/transposes pixels; add a decompression-bomb/oversized-image regression test.
3. **Repeated migration class definitions:** `media_assets/migrations/0001_initial.py` contains four module-level `class Migration` definitions and repeated reverse-SQL/class blocks. Python leaves only the final class binding active. Although the final class currently contains the model operations, this is confusing and brittle; reduce it to one canonical Migration class and one forward/reverse SQL pair before porting.
4. **Filesystem/database atomicity:** ingestion writes files while inside a database atomic service. Database rollback/commit failure can leave orphaned private files because file storage is not transactional. Add explicit compensation/cleanup semantics for transaction rollback and test them.
5. **Unverified media coverage:** neither `media_assets` nor `catalog.test_media` is covered by the recorded 232-test result. The complete Media test run must be observed after the fixes and port.

These are source-audit findings, not claims that the user's local environment has run or reproduced the failures.

## 6. Additional completeness gates

- Attribute `text_pattern` is checked in Python but is not enforced by the current PostgreSQL value-integrity trigger in Catalog migration `0009`. Define a restricted, portable regex contract and enforce it consistently, or explicitly retain a trusted-service-only write boundary; do not assume arbitrary Python and PostgreSQL regex dialects are equivalent.
- Expand adversarial direct-SQL and concurrency tests for Attribute choices/cardinality, category inheritance, GTIN transitions, PublicationGroup, relationship cycles/canonicalization, lifecycle transitions, Media review/usage and outbox atomicity.
- Public media serving, malware scanning, async processing, CDN/object storage, rights revocation/expiry, physical deletion worker, video/documents, StoreProduct media, legacy transfer and Catalog–Commerce sellability policy remain out of this foundation scope unless separately approved.

## 7. Execution protocol

Before each stage:
1. Confirm target branch HEAD and clean working tree from the user's local output when local state matters.
2. Compare exact source and target files, not only commit history.
3. Review migration dependencies, model state, raw SQL table names, triggers and reverse SQL.
4. Port only that stage; update this plan and `CATALOG_IMPLEMENTATION_STATUS.md` with the commit and evidence.
5. Provide one consolidated local verification command set. Never claim local checks passed until output is supplied.

Final acceptance requires `manage.py check`, `makemigrations --check --dry-run`, migration graph inspection, explicit forward/reverse migration round-trip on an isolated disposable PostgreSQL database, focused tests, full Catalog/Measurement/Media tests, and the relevant direct-SQL/concurrency scenarios. None of these authorizes migration on the development or production database.
