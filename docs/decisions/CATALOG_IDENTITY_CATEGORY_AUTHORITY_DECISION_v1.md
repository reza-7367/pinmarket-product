# Catalog Identity Category Authority Decision v1

**Status:** Approved architectural decision for the reconciliation branch  
**Scope:** Product identity classification, category-scoped authorization, category reassignment, and compatibility with immutable product revisions  
**Implementation status:** NOT IMPLEMENTED. This document authorizes design direction only; it does not authorize a production database change, deployment, or merge.

## 1. Decision

The authoritative current category of a product MUST belong to the Product identity, not be inferred exclusively from `Product.current_published_revision`.

The Product identity will have a required, protected reference to its current Category identity (conceptually `Product.category`). This reference is the single source of truth for current category-scoped authorization, including products that have no published revision yet.

ProductRevision.category_revision remains an immutable, exact revision pin. It records the category revision associated with that product-content revision and preserves historical reproducibility. It is not the authority source for the product's current authorization scope.

Category reassignment is a distinct governed operation. It MUST NOT occur as an incidental side effect of creating or publishing an ordinary ProductRevision.

## 2. Evidence in the current implementation

The current source model has:
- Product identity with `current_published_revision`, but no category FK.
- ProductRevision with a required FK to CategoryRevision.
- Category identity and immutable CategoryRevision records.
- ProductModelRevision and ProductVariantRevision pinning exact ProductRevision rows.

The authorization resolver currently derives Product, ProductModel, and ProductVariant category scope through their current published revision chain. Consequently:
- A draft-only Product has no category scope.
- Category scope can be inferred from a mutable current-publication pointer rather than a direct identity classification.
- A new ProductRevision can reference a different CategoryRevision; the normal revision workflow therefore permits a category change without a dedicated source/destination category-transfer workflow.
- The normal revision submission/review path evaluates the target revision's scope. It does not, by itself, establish the required approval authority of both the source and destination category administrators for a transfer.

These are source-level findings, not runtime verification claims.

## 3. Authority and scope rules

1. `Product.category_id` is the authoritative current category for a Product identity.
2. ProductModel, ProductVariant, and VariantPackage category authorization MUST resolve through their owning Product identity's current category. It MUST NOT depend on whether their current revision points to an older ProductRevision.
3. CategoryRevision remains the versioned representation of category metadata and hierarchy. A Category identity is the scope anchor; its revisions do not create new category identities.
4. ProductRevision.category_revision remains required and immutable after publication. It is a historical/content pin, not a second current-category source of truth.
5. Draft-only products are assigned a category at identity creation. They are therefore immediately governed by the category scope.
6. Category assignment is protected against direct ORM writes and direct database DML. It changes only through the approved category-assignment operation and the corresponding privileged verifier boundary.
7. No category change may silently move or clone CatalogRoleAssignment, CatalogScope, or authority. Category scopes remain attached to their original Category identities.

## 4. Category creation and product creation

- Product identity creation MUST require an existing, active Category identity.
- The actor MUST have `catalog.edit_draft` authority in the target category (or a broader explicitly permitted scope).
- Category identity and its first revision remain separate: creating a category identity does not imply that it is already publishable or that its metadata is approved.
- The product's category is fixed as soon as the Product identity is created. An unclassified draft-only Product is not an allowed steady state.
- Existing fixtures, imports, bootstrap paths, management commands, and direct model creation must be inventoried and migrated to the governed creation API; they must not become bypasses.

## 5. Category reassignment workflow

Category reassignment MUST be modeled as an explicit, auditable, reviewable operation with immutable request evidence. The request binds at least:
- Product identity;
- source Category identity;
- target Category identity;
- submitter and reason;
- exact source and target authority evidence;
- reviewer decisions and timestamps;
- resulting assignment transition and event identifiers.

Rules:
1. The source category remains authoritative while the request is pending, rejected, or withdrawn.
2. The destination category must be active and eligible to receive the product.
3. The requester must be authorized to initiate the transfer under the source and/or explicitly defined transfer policy. The exact policy must not be inferred from ordinary edit permission.
4. Approval requires independent authority over both source and destination categories. The implementation must record and validate each side separately; a global permission must not silently substitute for missing category-side approval unless a separately approved policy explicitly allows it.
5. The submitter cannot approve their own request. The two category-side approvals must be attributable to eligible, independent reviewers; one approval cannot be replayed or reused for another request.
6. The final transition is atomic: current Product.category, immutable assignment history, audit event, and outbox event commit together.
7. Until that atomic commit, all authorization continues to use the source category. After commit, all current authorization uses the target category.
8. Rejected/withdrawn requests do not change current category.
9. The transfer MUST NOT cascade, revoke, clone, or rewrite role assignments. Existing source-category grants remain source-category grants.
10. A transfer must be idempotent and concurrency-safe. Concurrent transfers for one Product identity must serialize on the Product row and revalidate source category after acquiring the lock.

A dedicated append-only Product category assignment history is required. The current pointer on Product and the history record must be updated in the same transaction. History records must preserve from/to category, actor, request, effective timestamp, and event correlation identifiers; deletion or rewriting of historical transitions must be prevented at the database boundary.

## 6. Interaction with ProductRevision and dependent identities

- Ordinary ProductRevision creation MUST require its pinned CategoryRevision to belong to the Product's current Category identity.
- A mismatch is rejected; it is not interpreted as an implicit category move.
- A category transfer is a classification/governance transition, not a content revision. It does not require rewriting previously published ProductModelRevision or ProductVariantRevision pins.
- ProductModel, ProductVariant, and VariantPackage authorization follows the current Product identity category, while their immutable revisions continue to pin the exact ProductRevision and CategoryRevision used when that revision was authored.
- New product content revisions created after a transfer must pin a CategoryRevision belonging to the new current category.
- Any user-facing display or search index that needs the current category must use Product.category; historical revision views may display the pinned CategoryRevision. The distinction must be explicit in APIs and serializers.

## 7. Database and cryptographic enforcement

The final implementation must enforce the same invariants in Django services and PostgreSQL:
- Product category required and protected;
- no direct runtime UPDATE of Product.category;
- only the fixed signed category-transfer operation may perform the transition;
- request, source/target authority evidence, actor, operation, and event identity are cryptographically bound;
- exact source category is rechecked under lock;
- assignment history, audit, and outbox are atomic with the category update;
- unauthorized, stale, replayed, expired, malformed, or mismatched operations fail closed.

The existing HMAC proof harness is not evidence of asymmetric private-key separation. The previously recorded Ed25519/pgsodium candidate evaluation remains a separate prerequisite for any claim that signing private keys stay outside PostgreSQL. No cryptographic production design is approved by this document.

## 8. Migration and rollout requirements

Before implementation:
1. Inventory all Product creation paths, including tests, fixtures, imports, admin, bootstrap, and scripts.
2. Backfill existing Product.category deterministically from the current published ProductRevision's CategoryRevision.category.
3. For Products without a current published revision, derive category only from an unambiguous, validated draft history. If no unique defensible category exists, quarantine the identity for explicit administrative resolution; do not choose an arbitrary latest draft.
4. Detect and report products whose draft revisions disagree with the selected current category. Resolve these through an explicit governed transfer or draft correction before enforcing the invariant.
5. Add database constraints/guards only after backfill validation; preserve all published revision pins and historical data.
6. Update authorization resolution for Product, ProductModel, ProductVariant, VariantPackage, and their revisions.
7. Add adversarial tests for draft-only identity authorization, source/destination approvals, requester/reviewer separation, stale source category, concurrent transfer, replay, rollback, direct ORM/DML bypass, audit/outbox atomicity, and historical revision stability.
8. Run the full Catalog + Measurement test suites and PostgreSQL least-privilege verifier proof. No stage is Verified from static inspection alone.

## 9. Explicit non-goals

This decision does not:
- change Category identity or CategoryRevision lifecycle;
- allow category hierarchy changes to transfer products automatically;
- move Catalog scopes or role assignments;
- rewrite historical Product/Model/Variant revisions;
- authorize changes to Cart, Order, Payment, Store, Vendor, Auth, or Location;
- authorize migrations on the user's development database, deployment, or PR merge.

## 10. Acceptance criteria

The decision is implemented only when:
- every Product has exactly one authoritative current Category;
- no draft-only Product is missing category scope;
- current category authorization for all product-family identities resolves through Product.category;
- ordinary ProductRevision operations cannot change Product.category;
- category transfers require validated source and destination authority and independent approval;
- history, audit, and outbox are immutable/atomic and PostgreSQL-enforced;
- direct runtime writes fail under the actual least-privilege role;
- Django and PostgreSQL enforce equivalent semantics;
- all required tests and disposable PostgreSQL proof pass.

**Decision:** Adopt identity-level current category authority plus explicit two-sided governed reassignment and append-only assignment history. Do not derive current category solely from the latest published ProductRevision, and do not treat an ordinary ProductRevision category change as a transfer.


## Implementation status — 2026-11-21

Implementation is authorized on `architecture/reconciliation-v3.2`. The first slice now makes `Product.category` the current identity-level authority, requires it for all new/updated Product rows, preserves ProductRevision's exact CategoryRevision provenance pin, rejects cross-category revision creation, and resolves Product-family authorization through the owning Product identity. Category transfer remains a separate governed operation and cannot be performed until its two-sided approvals, immutable assignment history, atomic Audit/Outbox effects, and signed PostgreSQL verifier are implemented. No legacy data inventory/backfill or database reset is required for this chosen path.
