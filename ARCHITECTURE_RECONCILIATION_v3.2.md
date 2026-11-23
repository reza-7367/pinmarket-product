# PinMarket — Architecture Reconciliation Addendum v3.2

**Repository:** `reza-bagheri66/PM`  
**Target baseline:** `Technical-Baseline-English.md` v3.0  
**Target decision log:** `DECISION_LOG_EN_final.md` v3.1  
**Status:** Reconciliation addendum prepared on a dedicated branch; not yet merged into `main`.  
**Purpose:** Preserve decision history while resolving conflicts between the older written baseline and the more recent owner-confirmed Catalog design decisions recorded during the subsequent architecture sessions.

> This document does not claim that any target architecture has been implemented. It changes no application code, database schema, migration, or production data. Existing decisions remain effective except where this addendum explicitly supersedes a conflicting detail.

---

## 1. Precedence and change-control

1. The existing Decision Log's change policy remains in force: do not silently edit an old decision; mark it superseded and record a new decision with its reason and impact.
2. This addendum records the newer decisions under the next available decision IDs, beginning with DM-065 as stated by the current Decision Log.
3. The older TD/CR architecture remains valid wherever it does not conflict with this addendum.
4. A decision being documented or approved does not mean its code, constraints, migrations, services, or tests exist.
5. Implementation remains staged and must begin with read-only inspection, data protection, and migration planning.

## 2. Superseding decisions

### DM-065 — Catalog authorization roles

**Decision:** The Catalog base role set is exactly:

- `CATALOG_ADMIN`
- `CATALOG_EDITOR`
- `CATALOG_REVIEWER`
- `CATALOG_VIEWER`

This supersedes the seven-role base list in Technical Baseline §3.11 to the extent it treats `CATALOG_SUBMITTER`, `CATALOG_APPROVER`, and `CATALOG_PUBLISHER` as additional base roles.

**Rationale:** The four-role model was explicitly selected in the later Catalog governance design. Separation of duties must be enforced through fine-grained permissions and workflow constraints, not by continuously multiplying role names.

**Required permission/workflow behavior:**

- Editing, submitting, reviewing, approving, publishing, merging, recovering, retiring, and audit-reading are separate permissions.
- The four roles are permission bundles, not hard-coded authorization shortcuts.
- The creator cannot approve their own sensitive change.
- A second approver must be a different user identity.
- Publication rechecks permissions, validation, dependencies, and approvals transactionally.
- Scope remains explicit (GLOBAL, CATEGORY, or ENTITY where applicable); absent or invalid scope grants no access.

The old role labels may be retained as permission concepts or workflow responsibilities only if useful; they must not silently reappear as extra base roles.

### DM-066 — Attribute data types

**Decision:** The supported AttributeDefinition data types are exactly:

- `TEXT`
- `INTEGER`
- `DECIMAL`
- `BOOLEAN`
- `DATE`
- `SINGLE_CHOICE`
- `MULTIPLE_CHOICE`

This supersedes the older `OPTION` / `REFERENCE` data-type list in Technical Baseline §3.5.

**Rationale:** Single-select and multi-select are distinct approved data types. Choice values are separate entities, not data types. A generic Attribute REFERENCE data type is not part of the approved v1 Attribute type system.

**Consequences:**

- `SINGLE_CHOICE` stores exactly one valid choice.
- `MULTIPLE_CHOICE` stores zero or more valid choices, subject to configured limits.
- If a future feature needs a typed reference to another catalog entity, it must be designed as a separate typed relationship or a separately approved extension; it must not be smuggled into this seven-type contract.
- `ProductRelationship` remains a separate domain concept.

### DM-067 — Attribute ownership Scope

**Decision:** AttributeDefinition Scope is exactly one of:

- `PRODUCT`
- `MODEL`
- `VARIANT`

This supersedes the older spelling `PRODUCT_MODEL` in Technical Baseline §3.5. `MODEL` values belong to ProductModel identities/revisions.

Scope is immutable after AttributeDefinition creation except through a separately reviewed, data-converting migration.

### DM-068 — Choice entity

**Decision:** Use the domain name `AttributeChoice` for the controlled values of choice-type attributes.

- Each choice belongs to exactly one AttributeDefinition identity.
- A choice has a stable identity and may be revisioned where published labels/metadata require historical accuracy.
- Its canonical machine value is stable; its display label may be localized/versioned.
- The pair (AttributeDefinition, canonical choice value) is unique.
- A choice already referenced by published data is never physically deleted; it is deactivated or superseded while historical references remain valid.
- A choice from another AttributeDefinition cannot be attached to a value.
- Inactive choices cannot be selected in new revisions.

This supersedes `AttributeOption` as the canonical domain name, but does not prohibit implementing an internal revision table for choice history.

### DM-069 — Category attribute inheritance

**Decision:** CategoryAttribute is the category-specific configuration of a central AttributeDefinition. A child category inherits effective settings from its ancestors, may add permitted attributes, and may locally disable an inherited attribute only when no required rule, published data dependency, or other active dependency prevents disabling it.

- A child cannot change the AttributeDefinition's data type or Scope.
- A child cannot broaden a parent's permitted choice set or weaken inherited constraints.
- Required, filterable, searchable, display-order, and applicable validation settings are resolved deterministically through the category tree.
- Effective configuration is derived from versioned Category and AttributeDefinition revisions.
- Publication fails closed if inheritance or a conditional rule cannot be resolved.
- Disabling an attribute for new revisions does not erase historical values.

### DM-070 — Attribute values and revision binding

**Decision:** Attribute values belong to exact owner Revisions, not to mutable live Identity rows.

- Product-scope values attach to ProductRevision.
- Model-scope values attach to ProductModelRevision.
- Variant-scope values attach to ProductVariantRevision.
- Each value references the exact AttributeDefinition revision used to validate it.
- Exactly one typed payload is populated and it must match the declared data type.
- Choice values reference valid revisions/identities of choices belonging to the same AttributeDefinition.
- A value cannot be attached to an owner whose Scope does not match.
- Database constraints must enforce what can be expressed relationally; transactional services and, where necessary, database triggers/composite foreign keys enforce cross-table invariants.
- Published revision values are immutable.

Implementation may use separate typed owner tables or a carefully constrained common value table. A GenericForeignKey alone is not acceptable as the integrity mechanism.

### DM-071 — Product hierarchy and Variant sale unit

The existing Product → optional ProductModel → ProductVariant hierarchy remains approved:

- ProductModel is optional.
- Every Product must have at least one ProductVariant before it can be published.
- ProductVariant is the only sellable Catalog identity.
- A ProductVariant has exactly one SaleUnit.
- If the fundamental basis of sale differs, create a separate ProductVariant rather than changing the SaleUnit of an existing Variant.
- A ProductVariant may belong to at most one ProductModel, and that Model must belong to the same Product.

This addendum does not authorize changing existing code or data.

### DM-072 — VariantPackage and CommercialPackage

**Decision:** These are distinct models with distinct ownership.

**VariantPackage (Catalog-owned):**

- Represents a canonical trade-item/package configuration belonging to exactly one ProductVariant.
- Has its own stable identity and revision history.
- Exists only when a genuine canonical package configuration exists; it is not mandatory for every Variant.
- Its base quantity is expressed in a unit compatible with the Variant's SaleUnit.
- A package used by published identifiers or orders is not physically deleted.

**CommercialPackage (Commerce-owned):**

- Represents how a StoreOffer is commercially sold (for example, one unit, a multipack, or a store-specific sale configuration).
- Has a positive, explicit conversion factor to the ProductVariant's SaleUnit.
- May optionally reference a canonical VariantPackage when the commercial offer corresponds to that canonical trade item.
- Does not create or change canonical identity or GTIN.
- If a producer-defined bundle is itself a distinct trade item requiring its own GTIN, it must first be represented as a canonical Catalog package identity.

Inventory remains shared at StoreProduct and is stored as Decimal quantity in SaleUnit. CommercialPackage does not own Inventory.

### DM-073 — Brand and GTIN

**Brand:**

- Brand is a central Catalog identity.
- Product references at most one canonical Brand; Model and Variant inherit it through Product.
- Brand aliases support search and matching but do not create new Brand identities.
- A used Brand is deactivated/retired rather than physically deleted.

**GTIN:**

- GTIN is a complementary global trade-item identifier, not a replacement for PinMarket's internal Identity.
- A GTIN assignment belongs to a specific VariantPackage revision, not directly to Product or ProductVariant.
- Validate supported GTIN length and check digit after normalizing Persian/Arabic digits and separators to canonical ASCII digits.
- A current valid GTIN cannot identify two independent current trade items.
- Preserve historical assignments and validity intervals; do not silently erase or casually reassign an old value.
- A published GTIN correction is a sensitive operation requiring a reason, independent second-person approval, collision checks, and an immutable audit record.
- A GTIN is not fabricated for an unpackaged Variant.

### DM-074 — Attribute value units

**Decision:** Units are structured references, not free text.

- Measurement dimensions and units are centrally defined.
- An AttributeDefinition that requires a unit identifies a canonical unit and an allowed compatible unit set.
- Values are normalized to a canonical unit for comparison and filtering; original input/display information may be retained where needed.
- Conversion is allowed only within compatible dimensions and with controlled precision/rounding.
- Attribute measurement units are distinct from ProductVariant.SaleUnit, even when they happen to use the same physical unit.

### DM-075 — Catalog and StoreProduct separation

The existing approved boundary is restated:

- Product, ProductModel, ProductVariant, canonical Brand, Attributes, VariantPackage, GTIN, canonical media, Revision, and Catalog governance are Catalog-owned.
- StoreProduct, StoreOffer, CommercialPackage, Inventory, InventoryMovement, store-specific titles/descriptions/SKU/media, price, and availability are Commerce-owned.
- A StoreProduct references one ProductVariant; uniqueness applies to (Store, ProductVariant).
- Catalog revisions never silently overwrite Store-specific commercial data.
- Catalog deactivation blocks new purchasing eligibility according to the approved lifecycle policy but preserves Commerce history and configuration.

### DM-076 — Publication and media consistency

The existing Identity/Revision and Publication decisions remain in force, with these clarifications:

- Product, ProductModel, ProductVariant, Category, AttributeDefinition, AttributeChoice, Brand data where version-sensitive, VariantPackage, GTIN assignment, and canonical media usage must resolve to exact published revisions where applicable.
- A child Revision references exact parent Revisions.
- Publication revalidates the complete dependency set atomically.
- PublicationGroup is used only when related revisions must become visible atomically; it is not mandatory for every change.
- Published revisions and their media usage are immutable.
- StoreProduct media remains Commerce-owned and never becomes Catalog media by inheritance or copying.


### DM-077 — Post-dispatch cancellation does not itself restock inventory

**Decision:** Preserve the already-confirmed DM-055 VendorOrder status transition policy (cancellation remains available from any non-final state, including `shipped`, unless a later explicit decision supersedes it). However, a post-dispatch transition to `cancelled` is not evidence that goods have physically returned to the Store and must not itself restore sellable inventory.

- For paid cancellation before dispatch (pending/processing), restore the exact committed quantity once, subject to the approved cancellation workflow.
- For a shipped VendorOrder that becomes cancelled, do not immediately increase Inventory.
- Track parcel refusal/recovery/return separately.
- Restock only the quantity physically received and inspected as sellable.
- Damaged, missing, or otherwise unsellable returned goods do not increase sellable Inventory.
- Refund and inventory disposition are separate financial/operational events.
- The return receipt/inspection event must be idempotent and produce an immutable InventoryMovement.

**Clarification:** This supersedes only the unconditional stock-restoration effect implied by the final clause of DM-055. It does not silently remove the shipped-to-cancelled status transition or change OWNER/MANAGER cancellation permissions in DM-056.

**Implementation status:** NOT IMPLEMENTED. Requires service, schema, migration, admin workflow, and regression/concurrency tests.

---

## 3. Decisions retained from the existing baseline

Unless contradicted above, retain the existing approved decisions, including:

- stable Identity separate from immutable Revision;
- exact parent Revision references and composite integrity;
- no Last-Write-Wins;
- atomic publication and Outbox event;
- immutable Audit separate from Revision history;
- typed real foreign keys rather than generic references;
- ProductRelationship separate from attributes and taxonomy;
- canonical media inheritance as display behavior only;
- GTIN uniqueness among current valid assignments and retained history;
- StoreProduct/StoreOffer/Inventory boundaries;
- Decimal inventory, immutable InventoryMovement, all-or-nothing stock deduction at payment finalization, and no reservation in v1;
- immutable Order snapshots;
- post-dispatch returns/restock only after receipt and inspection;
- PostGIS target, Haversine interim;
- rebuildable Search Projections;
- Catalog drafts never publicly searchable;
- deny-by-default, object-level authorization, separation of duties, and auditability.

## 4. Explicitly deferred implementation choices

The following must not be mistaken for settled schema details:

- exact Django app split and model module layout;
- UUID versus integer primary keys;
- exact typed-value table strategy;
- exact SQL implementation of cross-table constraints and cycle checks;
- Revision storage strategy (relational columns versus immutable payload plus typed relations);
- publication lock/isolation strategy;
- Outbox dispatcher and retry policy;
- media storage provider, CDN, image derivative pipeline, and malware scanning provider;
- search engine and projection refresh technology;
- Redis/Celery adoption;
- exact StoreProduct/StoreOffer lifecycle labels;
- detailed payment gateway, commission, settlement, and refund policy;
- final legacy data mapping where source data is ambiguous.

These choices require technical design against the actual repository and data before implementation.

## 5. Implementation gates

No destructive or broad migration begins until all gates pass:

1. Read-only source-code and schema audit on the isolated PM environment.
2. Read-only data profile for legacy Product, Category, Store, Cart, Order, VendorOrder, OrderItem, and Vendor ownership.
3. Complete Order snapshot and history-protection design.
4. Explicit mapping ledger and treatment of ambiguous units, missing categories, duplicates, and incomplete historical data.
5. Backup and tested restore procedure for the isolated development database.
6. Staged expand/backfill/validate/cutover/contract migration plan.
7. Regression tests for permissions, payments, inventory concurrency, cancellation/returns, Catalog integrity, publication, and idempotency.
8. No change to the original project or original database.

## 6. Status

This addendum is a documentation reconciliation artifact on a dedicated branch. It does not change the default branch until reviewed/merged. It does not authorize or perform code, migration, or database changes.


## 7. PostgreSQL privileged-write boundary follow-up

The disposable PostgreSQL privilege proof is recorded separately from production acceptance. The current evidence and design status are:

- `POSTGRES_RUNTIME_PRIVILEGE_PROOF_PLAN_v1.md` — disposable CI proof execution and remaining acceptance gates.
- `POSTGRES_RUNTIME_PRIVILEGE_PROOF_REVIEW_v1.md` — proof scope, observed mechanism behavior, and architecture gaps.
- `POSTGRES_SIGNED_WRITE_HARNESS_SECURITY_REVIEW_v1.md` — signer isolation, event authorization, payload integrity, key lifecycle, scope coverage, and proof-only grant findings.
- `POSTGRES_PRIVILEGED_WRITE_BOUNDARY_DECISION_v2.md` — selected narrow signed-write boundary, with the owner-approved delegation and protected-table addendum.
- `DJANGO_SIGNED_CATALOG_WRITE_CONTRACT_v1.md` — Django service call-site inventory, event/payload baseline, authorization matrix, adapter contract, and integration test plan; B-01 delegation policy is resolved by the owner decision.
- `CATALOG_PROTECTED_WRITE_PATH_AUDIT_v2.md` — repository-wide static source inventory, six-table privilege matrix, resolved delegation policy, and remaining security/verification gates.
- `CATALOG_SIGNED_EVENT_REGISTRY_v1.md` — source-derived signed action/event/aggregate/payload registry, including bootstrap and explicit aggregate semantics.
- `CATALOG_GOVERNANCE_PROTECTED_OPERATION_CONTRACT_v1.md` — Scope creation, owner-only bootstrap, immutable Actor provenance, Outbox worker, and transaction/locking contracts.
- `CATALOG_SIGNED_WRITE_CRYPTOGRAPHIC_DESIGN_REVIEW_v1.md` — identifies the HMAC shared-secret limitation and recommends an Ed25519/pgsodium disposable-proof candidate.

**Status:** disposable database mechanism proof passed for its limited assertions; Django service integration is NOT IMPLEMENTED; production acceptance remains OPEN. Delegation policy is no longer an open product decision: delegation is independent, self-grant is prohibited, no authority expansion or hidden cascade is allowed, and exact authorizing Assignment/Scope provenance is mandatory. Remaining gates include PostgreSQL-side independent authorization, closed event/payload schemas, Actor snapshot/retention, Scope-create and bootstrap boundaries, Outbox delivery ownership, signer/key lifecycle, canonicalization, and real Runtime concurrency/transaction integration. This follow-up does not authorize application implementation, migrations, role/grant provisioning, secret creation, deployment, or production execution.
