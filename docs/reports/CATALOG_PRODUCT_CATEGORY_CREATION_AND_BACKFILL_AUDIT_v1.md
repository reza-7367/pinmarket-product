# PinMarket Catalog — Product Category Creation & Backfill Audit v1

**Date:** 2026-11-21  
**Branch:** `architecture/reconciliation-v3.2`  
**Status:** Source-level audit completed; live-data inventory NOT RUN; implementation NOT AUTHORIZED  
**Related decision:** `CATALOG_IDENTITY_CATEGORY_AUTHORITY_DECISION_v1.md`

## 1. Executive result

The approved category-authority decision is consistent with the current Product/Revision model only after a deliberate identity-level schema change. Today, Product identity has no Category FK. Category is available only through `Product.current_published_revision -> ProductRevision.category_revision -> CategoryRevision.category`.

The source audit confirms three distinct creation/write patterns:

1. The exported `create_product()` service creates a Product identity without category context. It only requires global `catalog.edit_draft`.
2. `create_product_revision()` receives a caller-selected `category_revision_id`, authorizes against that CategoryRevision, and creates a ProductRevision without checking an authoritative Product.category identity (none exists today). Therefore a later revision can pin a different CategoryRevision and silently change the category inferred from the current published pointer.
3. Tests and internal fixtures also create Product/ProductRevision directly through ORM. These are test-only examples in the inspected callsites, not evidence of a public production route. Catalog currently has no `views.py`, `admin.py`, or public Catalog URL routes, so the inspected creation services are not presently exposed through a Catalog HTTP endpoint.

No live database was queried. The actual Product row counts, revision distributions, pointer consistency, and legacy ambiguity remain unknown and must be measured on a read-only snapshot before any backfill. A repository-wide scan of the 188 tracked Python files also found no imports or calls into the Catalog Product creation services from the existing Commerce apps (the `Product` symbols in cart/orders/stores are the legacy Commerce product model, not `catalog.Product`). The only non-test Catalog-specific management command is the privileged bootstrap command; no Product import/seed command was found.

## 2. Source-level creation-path inventory

| Path | Current behavior | Finding / required target behavior |
|---|---|---|
| `catalog.services.revisions.create_product(actor=...)` | Creates `Product(created_by=actor)`; no category argument | Must require a valid current Category identity and create Product with that category in the same transaction. No category-less new Product. |
| `catalog.services.revisions.create_product_revision(..., category_revision_id=...)` | Locks optional BrandRevision first, then Product; loads the caller-selected CategoryRevision without taking a Category identity lock; authorizes against that revision and creates ProductRevision | Must require the supplied CategoryRevision to belong to the Product's current `category_id` while holding the Product lock, and reject mismatch. It must not acquire Category locks after Product. Category change must use the dedicated transfer workflow. The Product identity row is the serialization point shared with transfer. |
| ProductModel / ProductVariant creation | Child identities reference Product; no direct category FK | Authorization must inherit Product.category, including draft-only Product identities. |
| ProductModelRevision / ProductVariantRevision creation | Pin an exact ProductRevision | Their effective current category authorization must resolve through the owning Product identity, not revision history. Exact revision pins remain for historical consistency. |
| VariantPackage / VariantPackageRevision | Package inherits parent variant context | Authorization must ultimately resolve through Product.category; existing revision chain may remain as historical provenance but must not define current scope. |
| Direct ORM creation in tests | Several tests construct Product/ProductRevision directly | Refactor fixtures to governed services where relevant. Keep any direct ORM construction narrowly scoped to tests that explicitly test DB constraints or invalid direct-write rejection. |
| Management commands / imports / fixtures | No Product-specific production import or command was found in the inspected Catalog management directory; only `bootstrap_catalog_admin` exists | Re-scan repository-wide before implementation and include any data import or external integration writer in the final allowlist. |

### Inspected callsites

- `catalog/services/revisions.py`: `create_product`, `create_product_revision`, child identity and revision services.
- `catalog/services/authorization.py`: Product, ProductModel, ProductVariant, VariantPackage scope resolution currently walks published revision pointers.
- `catalog/models/identity.py`: Product currently has no category field; current publication pointer is nullable.
- `catalog/models/revisions.py`: ProductRevision has a required CategoryRevision FK; revision identity is separate.
- `catalog/test_publication.py`, `catalog/test_identity_lifecycle.py`, `catalog/test_review_workflow.py`, `catalog/test_service_authorization.py`, `catalog/test_relationships.py`, `catalog/test_variant_packages.py`: direct test fixture writes were identified.
- `catalog/migrations/0001_initial.py` and `0002_taxonomy.py`: Product was created without Category; CategoryRevision was added later and ProductRevision.category_revision was made mandatory after an explicit refusal to guess when ProductRevision rows already existed.

## 3. Required identity and revision invariants

1. `Product.category_id` is the authoritative current Category identity.
2. New Product identities must be created with a Category identity; category-less creation is rejected.
3. `ProductRevision.category_revision_id` remains required and immutable as a historical exact pin.
4. A new ProductRevision must pin a CategoryRevision whose `category_id == Product.category_id`. A mismatch is a validation error, never an implicit transfer.
5. ProductModel, ProductVariant, and VariantPackage current authorization derives from the owning Product.category. Historical revisions retain their exact pins but cannot move current authorization scope.
6. Category transfer is a separate governed operation. It must not rewrite old ProductRevision rows or silently change their historical category.
7. Database constraints/triggers must independently enforce Product/category ownership and revision/category consistency; service checks alone are insufficient.
8. All category assignment history, audit event, and outbox event changes commit atomically with the Product.category update.

## 4. Read-only live-data inventory required before migration

Run against a consistent, read-only PostgreSQL snapshot (or a disposable restored copy), never against production with write privileges. Produce counts and deterministic row-level exception reports for:

- Total Product identities.
- Products with and without `current_published_revision_id`.
- Product current pointers whose revision is not owned by that Product or is not PUBLISHED.
- Products with no ProductRevision rows.
- Products with revisions but no published revision.
- Products whose current published revision points to a missing, non-published, or invalid CategoryRevision.
- Products whose revisions span one versus multiple Category identities.
- Products whose draft revisions disagree with the current published Category.
- Products whose current published CategoryRevision is not the Category identity's current published revision, is not a leaf, or is not otherwise eligible under the approved taxonomy rules.
- ProductModelRevision and ProductVariantRevision rows whose pinned ProductRevision does not belong to the parent Product identity.
- VariantPackageRevision rows whose exact parent VariantRevision chain is inconsistent.
- Existing Category/CategoryRevision pointer and lifecycle inconsistencies.

The report must include stable Product IDs and relevant revision/category IDs, not only aggregate counts. Record a snapshot identifier/time and source database identity without exposing credentials.

### Deterministic backfill classification

**Class A — current published pointer is valid:** derive the candidate Category from the Product's exact `current_published_revision` only after validating pointer ownership, PUBLISHED status, and CategoryRevision integrity. Draft revisions in another category are reported as conflicts; they do not override the current published category.

**Class B — no current published pointer, but all existing ProductRevisions reference exactly one valid Category identity:** candidate may be that sole Category only if all revision/category references and parent identity links are valid. Preserve the evidence in the row-level report.

**Class C — no ProductRevision evidence, multiple Category identities among revisions, invalid/stale current pointer, or any broken ownership/reference chain:** quarantine for explicit administrator resolution. Never choose the latest draft, lowest ID, most recently modified revision, or an arbitrary category.

The initial schema phase must allow unresolved legacy rows to remain explicitly quarantined while new Product creation is already required to provide a Category. Do not add a NOT NULL constraint until all legacy Product identities have been resolved and the preflight proves zero unresolved rows.

## 5. Category transfer workflow contract — design baseline

A dedicated transfer aggregate is preferred over overloading `CatalogReviewRequest`, whose existing state machine is designed for revision publication/merge and Product/Model/Variant retirement/recovery.

Proposed aggregate fields:
- Product identity.
- Immutable source Category identity snapshot.
- Immutable target Category identity.
- Submitter, reason, timestamps, status, and idempotency/public operation identifier.
- Append-only decisions with reviewer, decision side (SOURCE or TARGET), exact Category authority scope/assignment evidence, timestamp, and comment. The source and target approvals must use distinct users and distinct exact CATEGORY-scoped CATALOG_ADMIN assignments; GLOBAL assignments are ineligible.
- Append-only Product category assignment history recording old/new Category, transfer request, actor, and committed event ID.

Rules:
1. Source and target must differ; both must be valid, published, eligible leaf Category identities.
2. Submission locks Product and snapshots its current source Category. It must not accept a caller-supplied source as truth.
3. Source-side approval must be made by an authorized administrator for the exact source Category; target-side approval by an authorized administrator for the exact target Category.
4. Submitter cannot approve. The two sides require independent approval evidence and distinct reviewers; a rejection terminates the request.
5. Before each decision and again at commit, revalidate that Product.category still equals the request's source Category and that both target/source authorities remain valid under the chosen policy.
6. Product remains in source Category until both approvals are present and the final commit succeeds.
7. Transfer commit first locks source and target Category identities in ascending stable primary-key order, then locks Product, then the transfer aggregate/request/decision rows, and finally the exact authority Assignment rows. It re-reads Product.category and target leaf eligibility under those locks. It must not lock CategoryRevision rows after taking Category identity locks. It atomically changes Product.category, appends assignment history, and writes Audit/Outbox events. ProductRevision creation keeps BrandRevision → Product identity ordering and never takes a Category identity lock after Product.
8. A stale request whose source no longer matches is rejected/expired; it must not overwrite a newer transfer.
9. Retry is idempotent. Duplicate approvals, repeated apply, replayed signed envelopes, and concurrent transfers cannot create duplicate history or events.
10. Transfer does not clone, revoke, cascade, or reassign Catalog scopes or role assignments. Existing entity grants remain attached to their exact entity identity; category grants follow the Product's new current category only because Product.category changed.
11. The requester must not be able to submit a transfer without authority to edit the Product in its current source scope and the operation must be audited.
12. The PostgreSQL verifier must enforce the same invariant independently of Django and must fail closed.

**Authority policy resolved for the v1 transfer contract:** each side must be approved by a distinct active CATALOG_ADMIN assignment on the exact CATEGORY scope for that side, with `catalog.permission_manage`. GLOBAL scope does not count as source- or target-category approval and cannot silently satisfy both sides. A separate, explicitly governed emergency override (if ever required) must be designed as a different operation with its own audit trail; it is not a fallback in the ordinary transfer workflow. The two reviewers must be different users, and neither may be the submitter.

## 6. Security, transaction, and test requirements

- The canonical transfer lock order is **source/target Category identities (ascending PK) → Product identity → transfer aggregate/request/decision rows → exact authority Assignment rows**. Audit and Outbox append occur in the same transaction after domain validation; they must not introduce reverse locks on domain identities or assignments.
- Product identity row lock is the serialization point shared by category transfer and ProductRevision creation. ProductRevision creation retains **BrandRevision → Product identity**, validates the supplied CategoryRevision against `Product.category_id` while holding Product, and must not acquire Category identity locks after Product.
- Publication retains **PublicationGroup/member/request/revision rows → affected Category identities (ascending PK) → relationship endpoint revision rows → Product/Model/Variant identities → permission assignments**. Transfer must not lock CategoryRevision rows; Category identity locks serialize current-pointer and parent-edge changes without reversing publication's revision-before-identity order.
- Parent-edge creation locks child and parent Category identities in ascending PK order. Recheck Product.category after acquiring the Product lock.
- Do not trust caller-settable PostgreSQL GUCs as authorization evidence. Use the approved signed-operation verifier design; HMAC is not private-key separation.
- Signed payload must bind operation, actor, Product, immutable source and target Category IDs, request ID, side-specific authority evidence, event ID, issue/expiry, nonce, key ID, and exact canonical bytes.
- Verify exact received bytes; do not parse JSON and reserialize `jsonb::text` before signature verification.
- Django and PostgreSQL each enforce source/target validity, requester/reviewer separation, distinct approvals, idempotency, stale-source rejection, and immutable history.
- Tests must cover positive and negative category scope isolation, draft-only Product authorization, category mismatch on ProductRevision creation, stale source, invalid/inactive/non-leaf target, same-category transfer, requester self-approval, same reviewer approving both sides, revoked authority, concurrent transfers, concurrent ProductRevision creation, replay/expiry, rollback atomicity, direct SQL bypass, and exactly-one audit/outbox/history row on success.

## 7. Implementation sequence and stop line

1. Finish repository-wide writer-path inventory, including fixtures, management commands, import scripts, and any integration entrypoints.
2. Design and review the exact read-only PostgreSQL inventory SQL/report schema.
3. Add a read-only management command or standalone audit script only after the query contract is reviewed; it must never mutate rows.
4. Run the report on a consistent local/disposable snapshot and classify every Product identity.
5. Finalize transfer request/decision model and side-specific authority semantics.
6. Finalize Ed25519/pgsodium proof and verifier/DB privilege contract.
7. Prepare staged expand/backfill/quarantine/validate/contract migrations and rollback/recovery plan.
8. Only then implement in a separate gated increment with disposable PostgreSQL tests.

**No application code, migration, database row, scope, role assignment, or live environment was changed by this audit. No live-data backfill classification is claimed.**


## Inventory report v4 implementation and verification note (2026-11-21)

The approved read-only inventory contract is implemented by `catalog/management/commands/inventory_product_categories.py` with JSON/CSV schema version 4.

In addition to the original A/B/C and Category hierarchy evidence, the report now exposes:
- exact ProductRevision → CategoryRevision pin IDs and whether each pin is still the Category identity's current published revision;
- per-product CategoryRevision version-drift counts and Category identity disagreement flags, without treating historical pin drift as an implicit category transfer;
- ProductModelRevision parent-Product mismatches;
- ProductVariantRevision parent-Product and exact ProductModelRevision mismatches;
- VariantPackageRevision parent-Variant/Product revision-chain mismatches;
- affected Product IDs and explicit `backfill_block_reasons`, which make affected rows ineligible while preserving their classification/evidence.

These relation checks execute inside the same PostgreSQL `REPEATABLE READ, READ ONLY` snapshot as the Product and Category hierarchy inventory. They are diagnostics only; the command performs no data or schema writes.

**Remote disposable PostgreSQL verification:** GitHub Actions run `44911353051`, commit `5519293a26c9b003c377afe62e9887895f709db7`, completed successfully:
- Django system checks passed;
- migration drift check passed;
- targeted Inventory unit and PostgreSQL integration tests passed;
- full Catalog + Measurement regression: **286 tests passed**.

**Not yet done:** the command has not been executed against the user's local development database. No real A/B/C counts or legacy row-level anomalies are known. Do not design or apply the Product.category backfill/contract migration until the read-only local report is reviewed. Product.category identity field, category-aware creation/authorization, Category Transfer implementation, and signed PostgreSQL write-verifier boundary remain separate pending work.


## Superseding implementation decision — 2026-11-21

The user has explicitly waived preservation and classification of the current development database's Product data and authorized implementation of the identity-level Category architecture. Therefore §§4 and 7's local live-data Inventory/backfill gates are no longer prerequisites for this project path. Do not request or run the Inventory command against the user's development database, and do not build a legacy Product.category backfill/quarantine path.

Migration history remains intact and forward-only. The first implementation slice is in migration `catalog.0036_product_identity_category_authority`: Product receives a Category identity FK; new/updated rows are DB-constrained to require it; Product category changes are blocked outside the future dedicated transfer path; ProductRevision CategoryRevision pins must match the owning Product category; and authorization resolves through Product identity. Existing untouched rows are not rewritten. The field is temporarily nullable in model state solely to permit a non-destructive expand migration; the database check enforces the invariant on every new or updated row. Fresh database rows must always have a category.

No local database reset, deletion, migration, or production operation was authorized or performed. The original Inventory implementation remains as a read-only diagnostic and regression artifact, not a required execution step.
