# PinMarket — Django/PostgreSQL Implementation Architecture v1

**Status:** Technical architecture baseline approved for design; implementation remains gated  
**Target:** Isolated PM repository and PostgreSQL `pm_dev`  
**Authority:** Reconciled Catalog/Commerce decisions and logical schema blueprint  
**Safety:** Documentation only. No Python code, migration, SQL DDL, or database changes.

## 1. Goals and constraints

Translate the approved logical model into a maintainable Django modular monolith without creating circular app dependencies or weakening database invariants.

Non-negotiable:
- Keep the original project and database untouched.
- No implementation until the migration readiness gates and owner decisions are closed.
- PostgreSQL is the authoritative development/test backend for constraints, locking, and concurrency.
- Published Catalog revisions, order snapshots, financial events, and inventory movements are immutable.
- All cross-domain writes go through explicit application services; Django signals must not implement critical business workflows.
- Do not use GenericForeignKey as a substitute for relational integrity.

## 2. Recommended Django app boundaries

### 2.1 Proposed dependency graph

```
accounts
  └── users / authentication

stores
  └── Store, Vendor, StoreMembership, StoreCategory, hours, approval

measurement
  └── MeasurementDimension, MeasurementUnit, SaleUnit, conversion rules

media
  └── MediaAsset, storage metadata, derivatives, processing state

catalog
  ├── Brand / aliases
  ├── Product / ProductModel / ProductVariant identities + revisions
  ├── Product taxonomy (Category)
  ├── Attribute definitions / choices / typed revision values
  ├── VariantPackage / GTIN assignments
  ├── governance / review / publication
  └── catalog-specific media usage

commerce
  ├── StoreProduct / StoreOffer / CommercialPackage
  ├── Inventory / InventoryMovement
  ├── Store-specific attributes and media usage
  └── LegacyProductMapping / Category / Unit crosswalks

cart
  └── Cart / CartItem → StoreOffer and optional CommercialPackage

orders
  └── Order / VendorOrder / OrderItem snapshots
      Payment / Refund / Return / Vendor ledger / Settlement

common
  └── small cross-cutting primitives only; no business-domain model ownership
```

Allowed dependency direction:
- `catalog → measurement, media, accounts (actor references only)`
- `commerce → catalog, measurement, media, stores, accounts`
- `cart → commerce, accounts`
- `orders → commerce, stores, accounts`
- `stores → accounts`
- `measurement` and `media` do not import catalog/commerce/stores/orders.
- `accounts` does not import business apps.
- No reverse import from stores to commerce or catalog.

This keeps Store/Vendor ownership independent from Catalog and prevents circular imports. Existing `stores.Category` (product taxonomy) must be migrated into Catalog Category through a controlled crosswalk; `stores.StoreCategory` remains the distinct store-business classification and must not be merged with Product Category.

### 2.2 Why a separate measurement app

ProductVariant needs a SaleUnit reference, and Inventory needs the same controlled unit vocabulary. Putting SaleUnit only in commerce would make Catalog depend on Commerce and create an undesirable domain dependency. A small `measurement` app is therefore recommended as the technical home for the shared vocabulary, while SaleUnit remains governed as part of the approved Commerce measurement policy. It should contain no offer, stock, or pricing behavior.

### 2.3 Media ownership

Use a neutral `media.MediaAsset` for binary storage and processing metadata. Do not put a generic owner GenericForeignKey on MediaAsset. Add concrete usage models in the owning app:
- `CatalogMediaUsage` references an exact Catalog revision/identity owner.
- `StoreProductMediaUsage` references StoreProduct.
This preserves FK integrity and prevents Store-owned imagery from being promoted into Catalog implicitly.

## 3. Model and module organization

Keep each Django app internally modular. Suggested modules:

### catalog
- `models/identity.py`
- `models/revisions.py`
- `models/taxonomy.py`
- `models/attributes.py`
- `models/packaging.py`
- `models/governance.py`
- `services/matching.py`
- `services/publication.py`
- `services/merge.py`
- `selectors.py`
- `permissions.py`

### commerce
- `models/listings.py`
- `models/offers.py`
- `models/inventory.py`
- `models/migration.py`
- `services/listings.py`
- `services/pricing.py`
- `services/inventory.py`
- `services/legacy_mapping.py`
- `selectors.py`
- `permissions.py`

### orders
- `models/order.py`
- `models/payment.py`
- `models/returns.py`
- `models/settlement.py`
- `services/checkout.py`
- `services/payment.py`
- `services/cancellation.py`
- `services/returns.py`
- `services/settlement.py`

These are organizational proposals, not a requirement to create every file at once. Start with cohesive modules and split only when justified.

## 4. Relational integrity strategy

Django model validation alone is insufficient: bulk updates, scripts, admin actions, and concurrent transactions can bypass `full_clean()`. Use three layers:
1. PostgreSQL constraints for row-local and unique invariants.
2. Composite foreign keys or database triggers for cross-row ownership invariants.
3. Domain services for workflow, authorization, and human-review rules.

### 4.1 Constraints that can be represented directly

Examples:
- Unique(Product, revision_number).
- Unique(ProductModel, revision_number).
- Unique(ProductVariant, revision_number).
- Unique(Store, ProductVariant) on StoreProduct.
- Unique(StoreProduct) on Inventory.
- Unique(source_system, legacy_product_id) on LegacyProductMapping.
- Unique(Inventory, source_event_type, source_event_id) for idempotent movements.
- Check conversion_factor > 0.
- Check quantity > 0 for sale/return lines where appropriate.
- Check inventory balance >= 0.
- Check price >= 0 and monetary scale/precision.
- Partial unique constraint for one active/current published revision pointer where the schema uses row-based publication state.
- Unique normalized identifier in the proper namespace.

### 4.2 Cross-row constraints needing special treatment

**Variant and ProductModel parent consistency**

A Variant may reference a ProductModel only when both belong to the same Product. A normal Django CheckConstraint cannot compare a foreign row. Preferred PostgreSQL strategy:
- retain `product_id` on ProductVariant;
- make ProductModel expose a unique composite key `(id, product_id)`;
- add a composite FK `(product_model_id, product_id)` → ProductModel `(id, product_id)`.
If the selected Django/PostgreSQL integration makes composite FK lifecycle too brittle, use a database trigger with a documented invariant and migration test. Service-only validation is not sufficient for this critical invariant.

**Revision parent pinning**

A child Model/Variant revision must pin exact parent revisions belonging to the same identity. Apply the same composite-key approach where practical; otherwise use deferred constraint triggers and ensure the publication transaction locks parent identities deterministically.

**Attribute value ownership and choice ownership**

- Keep separate value tables for PRODUCT, MODEL, and VARIANT scopes.
- Enforce the AttributeDefinition scope at the database boundary.
- A selected AttributeChoice must belong to the same AttributeDefinition as the value's definition.
- Use composite keys/FKs for choice ownership and unique constraints for single-choice cardinality; use a trigger or service plus database enforcement for max-choice count.
- Keep typed payload columns explicit; check exactly one compatible payload is populated.

**GTIN assignment**

Normalize to ASCII digits, validate check digit in service and test vectors, and enforce one current assignment per GTIN with a partial unique constraint. Historical assignment rows remain immutable.

## 5. Revision storage and publication

Recommended initial implementation:
- Stable identity tables have immutable internal IDs and lifecycle status/pointers.
- Separate revision tables store canonical fields and a monotonically increasing revision number.
- Published revision rows are immutable through service permissions and database-level protection.
- Draft revision edits are allowed only before submission.
- Child revisions pin exact parent revision IDs.
- Publication is a single atomic service operation; never publish Product, Model, and Variant independently if the pinned parent combination would be inconsistent.
- A PublicationGroup is used only where several revisions must become visible atomically; do not create it for every trivial edit.

Avoid storing the entire canonical record as opaque JSONB as the sole source of truth. JSONB may be used for audit payloads or carefully chosen flexible metadata, but searchable/relational fields, foreign keys, revision pins, and typed attributes must remain queryable and constrained.

## 6. Inventory and checkout transaction protocol

All purchase paths must converge on one service. No view, signal, admin action, or task may decrement inventory independently.

Required transaction order:
1. Lock parent Order/payment intent.
2. Lock VendorOrders in stable Store/PK order.
3. Lock all required Inventory rows in ascending PK order.
4. Revalidate Store/Vendor eligibility under the approved lifecycle policy, Catalog publication, Offer active state, package factor, quantity increment, and current price.
5. Validate every line before changing any balance.
6. Create immutable sale InventoryMovement rows and update balances.
7. Persist payment/order state and outbox event in the same atomic transaction.
8. On any failure, roll back the entire inventory operation.

Use `transaction.atomic()` and `select_for_update()`. Idempotency must be enforced by a database unique key, not only by a pre-insert existence check. Lock ordering must be consistent across checkout, cancellation, and returns to reduce deadlocks.

The existing `finalize_payment` all-or-nothing stock invariant is a compatibility requirement during transition; preserve it until a deliberately reviewed replacement passes concurrency tests.

## 7. Deletion, admin, and authorization

- Hide/delete-deny controls in Django Admin are UX only; enforce deletion policy in services and FK actions.
- No physical delete for published Catalog identities, historical order/financial rows, AuditEvent, or InventoryMovement.
- Use PROTECT/RESTRICT for StoreProduct/Offer/Inventory/Order historical references; use retirement/deactivation states.
- Order.user may become nullable only under an approved retention/anonymization policy; never CASCADE-delete the Order.
- Authorization checks belong in reusable permission services and must be repeated at the service boundary for sensitive writes.
- Store-scoped querysets must filter by authorized active membership and exact Store, not by loosely joined role rows that can admit a fake OWNER membership.
- Sensitive Catalog approvals and merges require distinct actors and explicit scope.

## 8. Migration design for current apps

Do not rename or repurpose the legacy `stores.Product` in place. It currently mixes identity, Store, title, price, stock, image, and active status.

Proposed staged move:
1. Add new apps/tables while retaining `stores.Product`.
2. Add explicit Category and Unit crosswalks.
3. Create LegacyProductMapping rows with source IDs and fingerprints.
4. Create/approve Catalog identities and Variants.
5. Create StoreProduct, StoreOffer, CommercialPackage (only where evidence supports it), Inventory, and opening InventoryMovement.
6. Migrate Cart references and quantities.
7. Add immutable OrderItem snapshots and legacy source references before changing FKs.
8. Dual-read/compare under feature flags; do not dual-write stock unless one service is authoritative.
9. Switch checkout and seller management to Commerce services.
10. Keep legacy rows read-only for a verification window.
11. Remove legacy paths only in a later separately reviewed contract migration.

No old Product row is deleted or reused as a Catalog identity. Mapping rows remain permanent provenance.

## 9. Observability and operations

Record for every critical domain command:
- correlation/request ID;
- actor and permission scope;
- source/target IDs;
- before/after values where allowed;
- idempotency key;
- result and structured failure reason;
- duration and retry count.

Do not log OTPs, passwords, gateway secrets, full payment credentials, or unnecessary customer PII.

Outbox workers must be retry-safe, have bounded retries, dead-letter visibility, and replay tooling. A failed notification/search refresh must not roll back a committed order or inventory event.

## 10. Approved technical implementation choices

- Use the app boundaries and dependency direction in Section 2: accounts, stores, measurement, media, catalog, commerce, cart, orders, common. Keep each app modular internally; do not split every subdomain into a separate Django app prematurely.
- Use Django BigAutoField (PostgreSQL bigint) internal primary keys for v1. Public-facing references use opaque random identifiers/tokens; do not expose sequential IDs in unauthenticated tracking URLs.
- Use separate revision tables for Product, ProductModel, ProductVariant, Category, AttributeDefinition, AttributeChoice, and VariantPackage. Stable identity rows remain small and revisions are immutable after publication.
- Prefer composite foreign keys for same-parent and ownership invariants where Django/PostgreSQL migration support is robust; use deferred constraint triggers where composite FK support is awkward. Service-only checks are insufficient for critical cross-row integrity.
- Store Toman as integer bigint monetary amounts in the database; explicit currency code remains on Payment/ledger records. Gateway adapters convert only according to provider documented amount unit; no floats.
- Store inventory/order quantities as Decimal(18,6) in canonical SaleUnit. Per-Variant sale increment/minimum/maximum are validated as exact Decimal multiples. Package conversion uses Decimal and revision-pinned factors.
- Start with a PostgreSQL-backed transactional Outbox table and a retry-safe Django management-command worker/scheduled process. Keep dispatch interface independent so a queue can be introduced when operational load requires it; Redis/Celery is not a v1 prerequisite.
- Use private media storage by default for pending/unreviewed uploads; validated published assets may use configurable object storage/CDN later. Storage backend is replaceable; media URL is never the identity.
- Start search with PostgreSQL indexes/full-text and structured filters; introduce PostGIS for production radius filtering and spatial indexes in the dedicated location/search phase. Do not build an external search cluster until measured scale justifies it.
- Payment core remains provider-neutral; selected gateway is configured through an adapter after provider capability/security review. Authorization/capture is preferred when supported; immediate capture requires durable idempotent refund compensation.

These technical details can be finalized after owner-level business choices that affect schema are resolved.

## 11. Stop line

This document is not authorization to implement. Do not create models, migrations, SQL constraints, triggers, or backfills until:
- DQ-01/DQ-02 and measurement/currency decisions are closed;
- order retention/snapshot policy is approved;
- current high-severity security risks have remediation plans;
- the test baseline and restore procedure are reproducible;
- a disposable-database implementation PR is explicitly authorized.

No code or database change was made for this design.


## 11. Measurement and monetary representation — approved baseline

- Inventory and all sellable quantities are Decimal(18,6) in the Variant SaleUnit. This is storage precision, not a promise that all six decimal places are sellable.
- Each ProductVariant revision defines minimum quantity, maximum quantity where applicable, and exact sale increment. A quantity is valid only when it is an exact multiple of the increment under Decimal arithmetic.
- Unit conversion is permitted only between units of the same MeasurementDimension. Conversion factors are Decimal, versioned, and pinned to the relevant CommercialPackage/VariantPackage revision. No binary floating point.
- Monetary values are integer Toman in application/database; Payment and ledger rows carry explicit ISO currency code. Rial conversion is a gateway-adapter concern and must be exact under provider contract.
- Tax is represented separately from item price and delivery fee; legal tax rules are configured/versioned independently and are never silently folded into commission base.
- Rounding is deterministic: line amounts in integer Toman; percentage commission uses half-up rounding to nearest Toman; multi-Vendor allocation residual follows the stable rule in the finance design.

## 12. Store and Vendor lifecycle implementation contract

Vendor account lifecycle, payout verification, Store publication lifecycle, and operational opening are independent state machines. Effective checkout eligibility requires Vendor ACTIVE, Store ACTIVE, Store open/within schedule when checkout policy requires it, and a published/sellable Variant with an active StoreOffer. Payout additionally requires payout verification VERIFIED and no hold. Existing Boolean states remain during expand migration and are not backfilled into target states without per-row provenance review.


## 13. Exact quantity, package, and currency contracts

Measurement registry initial dimensions: MASS (base kg), VOLUME (base L), LENGTH (base m), COUNT (base ea). Compatible units are converted with exact Decimal factors (g→kg 0.001; mL→L 0.001; cm→m 0.01; mm→m 0.001). Do not treat package labels (bottle/box/bag/pack) as units; CommercialPackage defines the positive conversion to the Variant SaleUnit. Count units default to whole increment 1. Each Variant revision controls the sale increment and min/max.

Money fields use integer Toman amounts and explicit amount denomination TOMAN plus currency identity IRR. The denomination is mandatory because Toman is not the ISO currency code. The application must not multiply stored Toman values by ten except inside a gateway adapter when that provider expects Rial. Legacy Product.price, OrderItem.price, and VendorOrder.delivery_fee are already Toman and preserve exact integer values during migration.

Store lifecycle: DRAFT→PENDING_REVIEW→ACTIVE; SUSPENDED blocks new sales; CLOSED is owner-requested closure with reactivation only after review; RETIRED is platform archival and permanently non-sellable. Operational open/closed and weekly schedule are independent.

For multi-Store Orders, cancellation is scoped to VendorOrder after payment: a customer may request cancellation of one PENDING VendorOrder; the parent Order may be cancelled only if every child VendorOrder remains PENDING. Once a VendorOrder is PROCESSING, the request routes to support/Vendor review. Refund allocation is per VendorOrder and must not rewrite sibling fulfillment states.


## 13.1 Decimal quantity validation and lifecycle contract

This section makes the approved DQ-06 and Sections 10/11/13 executable as a domain contract. It does not authorize implementation.

### Quantity representation

- Persist all inventory balances, cart quantities, order-line quantities, return quantities, and inventory-movement quantities in the relevant Variant SaleUnit using PostgreSQL `numeric(18,6)` / Django `DecimalField(max_digits=18, decimal_places=6)`.
- Use Python `Decimal` constructed from validated decimal strings. Binary floating-point values (`float`) are forbidden at every boundary, including JSON parsing, JavaScript payload construction, conversions, arithmetic, and tests.
- Reject NaN, Infinity, negative values where not explicitly meaningful, values with more than six fractional decimal places, and values exceeding the database precision. Do not silently round or truncate input quantities to fit storage.
- Quantity precision is a storage ceiling. A Variant may permit fewer decimal places through its configured increment.

### Per-Variant sale constraints

Each immutable ProductVariant revision must pin:
- one SaleUnit and its MeasurementDimension;
- a positive minimum sale quantity;
- a positive sale increment;
- an optional maximum sale quantity (null means no Variant-level maximum; stock and offer limits still apply).

For a requested sale quantity `q`, accept only when all conditions hold:
1. `q` is finite and strictly positive;
2. `q >= minimum_quantity`;
3. if a maximum exists, `q <= maximum_quantity`;
4. `q` is an exact multiple of `sale_increment` using Decimal arithmetic;
5. the resulting inventory consumption is available and the offer is eligible.

The configured minimum must itself be a valid multiple of the increment. Maximum is inclusive and must be a valid multiple of the increment when present. Do not use epsilon comparisons or floating-point modulo. The default count-unit increment is 1; fractional count is permitted only by an explicit Variant-level decision and evidence.

### End-to-end invariants

- Cart quantities retain the exact SaleUnit quantity and the Variant revision/offer context required to revalidate the line at checkout. Client-side validation is convenience only; server and database-backed domain services are authoritative.
- Checkout revalidates the pinned/current sellable revision, offer state, minimum, increment, maximum, stock, and price inside the same transaction that commits the sale.
- Inventory is deducted and restored in the exact same SaleUnit with Decimal arithmetic. A cancellation/return must reference the original movement/line and must be idempotent; post-dispatch stock is not restored until physical receipt and inspection establish that goods are sellable.
- Inventory balances may never become negative. All competing checkout paths lock Inventory rows in deterministic order and validate before any balance is changed.
- Order lines snapshot the exact requested quantity, SaleUnit identity/revision, unit price, denomination, line amount, and any package/conversion facts needed to reproduce the transaction. Later Catalog, unit, offer, or package revisions must not change historical meaning.
- For a direct SaleUnit offer, unit price means integer Toman per one SaleUnit. Calculate the unrounded line amount with Decimal, then apply the documented half-up rounding once at the line-amount boundary to an integer Toman. Never round the quantity before multiplication.
- Measurement conversion is allowed only within the same MeasurementDimension and uses a pinned, versioned Decimal factor. Cross-dimension conversion is rejected.
- Package-based offers must snapshot the exact CommercialPackage revision and conversion factor. They must not overload a package count as a SaleUnit quantity; the implementation must preserve both customer-selected package quantity and derived inventory consumption quantity. Package count precision/increment must be explicit before package offers are enabled.

### Required regression and property tests

At minimum, PostgreSQL-backed tests must cover:
- kg Variant with increment 0.1: accept 0.1, 0.5, 1.0; reject 0, 0.05, negative values, and values below minimum;
- kg Variant with increment 0.25: accept 0.25, 0.5, 1.25; reject 0.1 and 0.3;
- count Variant with increment 1: accept whole counts and reject fractional counts;
- optional maximum: accept the exact maximum and reject any value above it;
- precision boundary: accept at most six decimal places when allowed by increment; reject excess precision without rounding;
- fractional checkout: exact cart quantity, order snapshot, line total, and inventory decrement agree;
- insufficient fractional stock and concurrent purchases: no oversell, negative balance, or partial multi-Store commit;
- cancellation and inspected return: exact Decimal restoration, correct movement linkage, and idempotent retries;
- package conversion: pinned factor, correct derived consumption, and no reinterpretation after package revision;
- monetary boundary: half-up Toman rounding is deterministic, and no float enters the calculation.

### Configuration and migration boundary

DQ-06 is approved as a domain rule; individual Variant values are data governed by Catalog review, not global constants. Do not infer target increments, minimums, maximums, or package factors from legacy Category labels or the legacy integer-only checkout. Legacy OrderItem quantities remain exactly as captured and are not retroactively converted to fractional quantities.

This contract requires implementation review and PostgreSQL verification on a disposable database before any production migration or cutover.


## 14. Media asset, rights, storage, and publication contract

### 14.1 Semantic separation and usage ownership

A binary asset is not itself a Catalog or Store-owned image. Keep these concepts separate:

- **MediaAsset** is the neutral record for one immutable uploaded/ingested binary version, its provenance, validation, storage, processing, rights evidence, and moderation history.
- **CatalogMediaUsage** is a concrete, relational usage record connecting an approved asset to an exact Product, ProductModel, or ProductVariant identity/revision. It is canonical Catalog presentation and must not be inferred from a Store listing.
- **StoreProductMediaUsage** is a concrete usage record connecting an asset to one StoreProduct listing. It is seller/listing-scoped and does not grant Catalog-wide use or use by another Store.
- **LegacyMediaAsset** is the intake/provenance classification for a file discovered in the legacy application. It remains untrusted until ingested into the target's private quarantine and independently reviewed. It is not automatically either CatalogMediaUsage or StoreProductMediaUsage.

Do not use GenericForeignKey for these usage relationships. Use explicit FK-backed usage tables and enforce that a Catalog usage pins the exact approved Catalog identity/revision. Store usage must reference the exact StoreProduct and enforce Store scope in the service and database where practical.

The same bytes may be referenced by more than one usage only after each scope independently passes its own rights and review gates. Content-hash deduplication may optimize binary storage, but must never merge rights records, submitter/provenance, scope permissions, review decisions, retention, or audit history. Byte identity does not imply permission equivalence.

### 14.2 Provenance and rights evidence

For every asset version, persist (where available, with explicit UNKNOWN/NOT_PROVIDED rather than fabricated values):
- source system; legacy entity type and ID; source field/path; ingestion timestamp;
- SHA-256 of the exact original bytes; byte size; server-sniffed MIME type; decoded pixel dimensions and format;
- uploader/submitter actor; source URL or source reference; original filename only as untrusted metadata;
- rights holder/claimant; rights basis and evidence reference; attribution requirements; expiry; permitted territory; permitted purposes/scopes (Store listing, Catalog, or both);
- rights-review status, reviewer and timestamp, review notes/evidence; moderation status, reviewer and timestamp;
- intended usage scope; derivative parent/version lineage; processing and withdrawal events.

Rights and moderation are independent controls. A file's presence in the database, a Store/Product foreign key, possession by a seller, uploader identity, or a seller's relationship to the listing does not by itself prove copyright ownership or permission to publish. Permission for a Store listing does not imply Catalog permission. Record scope-specific grants explicitly.

Seller attestation may be recorded as evidence but is not sufficient by itself for high-risk branded, licensed, celebrity, counterfeit-sensitive, or third-party promotional imagery. Require corroborating evidence or omit the unsupported claim/image. Do not ingest or publish scraped internet images without documented authorization. Do not infer that an image depicts the exact deliverable merely from title similarity.

### 14.3 Independent state dimensions and publication gate

Do not collapse rights, technical processing, moderation, and publication into one overloaded status. Maintain independently auditable dimensions, for example:

- **Intake/processing:** RECEIVED → QUARANTINED → VALIDATING → READY or REJECTED.
- **Rights:** UNKNOWN → PENDING_EVIDENCE → UNDER_REVIEW → GRANTED (scope-specific) / DENIED / EXPIRED / WITHDRAWN.
- **Moderation:** PENDING → APPROVED / REJECTED / WITHDRAWN.
- **Usage publication:** UNPUBLISHED → PUBLISHED → UNPUBLISHED (with reason and audit event).

An asset is eligible for a particular public usage only if its processing is READY, the rights grant explicitly covers that exact scope and territory/time, moderation is APPROVED, the target Catalog identity/revision or StoreProduct is eligible, and the usage publication action is authorized. A rights grant for one scope must not satisfy another. A withdrawn or expired grant, rejected moderation result, or identity retirement blocks new publication and triggers takedown for affected usages.

Catalog media additionally requires approved Catalog identity/revision and Catalog governance approval. Store listing media may be published only within its StoreProduct scope after the Store/listing is eligible and rights plus moderation are approved. A Store image must never be promoted to canonical Catalog media merely because it looks representative.

### 14.4 Secure storage and image-processing pipeline

Use a replaceable storage abstraction. Do not hard-code legacy filesystem paths or assume `media/products/` is a target storage key. Keep originals private and immutable/versioned; use separate private quarantine and public-approved derivative namespaces/buckets. The initial implementation may use private filesystem storage or private object storage behind the same interface; public serving must not expose quarantine or original-object paths.

Required intake pipeline:
1. Generate an opaque storage key server-side; never trust a user-supplied path or filename.
2. Enforce configured upload byte, decoded pixel, dimension, and decompression limits.
3. Sniff MIME from bytes and validate file signature, decoded format, and extension consistency. Reject malformed/polyglot files and active content. Reject SVG by default; if later supported, sanitize and rasterize in a separately reviewed pipeline.
4. Malware-scan the original and safely decode/re-encode supported raster formats. Fail closed on decoder/scanner errors.
5. Strip EXIF and other unnecessary metadata, including GPS/location, from public derivatives. Generate bounded thumbnails/derivatives from the validated decode; preserve a protected immutable original for evidence/forensic needs according to retention policy.
6. Compute SHA-256 on ingestion and verify it on storage/read-back as operationally appropriate. A hash is an integrity/dedup key, not a rights or identity decision.
7. Keep private originals and pending previews behind authorization; use short-lived signed URLs for private previews where needed. Only approved derivatives receive public/CDN URLs.
8. Prevent public origin/bucket bypass around application publication checks. Withdrawal/expiry must unpublish usages, invalidate CDN/cache entries, and purge or disable derivatives and signed access according to the security policy.

All media access, replacement, approval, publication, withdrawal, and deletion actions require scope-aware authorization and audit events. Backups/restores must account for asset bytes, metadata, hashes, rights evidence references, and derivative lineage. A backup is not a publication license. Retention and deletion schedules, including legal holds and statutory obligations, require jurisdiction-specific legal approval; do not invent a duration or silently retain raw files forever.

### 14.5 Migration and legacy intake rules

Do not copy or promote legacy files until the target storage/quarantine contract, chain-of-custody controls, and retention policy are approved. A later controlled transfer into private quarantine may be permitted before rights are granted, provided the source path/hash, transfer actor/time, integrity check, and quarantined status are preserved. Such transfer does not authorize public serving or use in a listing.

For each legacy file:
- preserve the old path only as source provenance text; never reuse it as the destination storage key;
- capture source row/field, source-system ID, file hash and technical metadata during a controlled intake;
- create a quarantined asset with rights UNKNOWN and moderation PENDING;
- do not create a CatalogMediaUsage or StoreProductMediaUsage until the relevant scope-specific identity/listing, rights, and moderation gates pass;
- if the original file is missing, corrupt, or its provenance cannot be established, retain a blocked metadata record only; do not substitute a visually similar internet image.

The four currently observed legacy Product images are subject to the separate evidence dispositions in the Migration Readiness Report. No binary transfer, public URL, Catalog promotion, or Store publication is implied by this architecture contract.

### 14.6 Verification requirements

Before enabling uploads or migrating legacy media, disposable-environment tests must cover:
- scope isolation: Store permission never grants Catalog use or cross-Store use;
- quarantine/private-origin access denial and authorization of private previews;
- MIME/signature mismatch, malformed files, active content/SVG rejection, malware-scan failure, decompression bombs, size/pixel limits;
- metadata stripping and safe derivative generation;
- SHA-256 integrity, immutable original/version handling, and dedup without rights-record merging;
- expired/withdrawn rights, rejected moderation, Catalog identity withdrawal, and Store deactivation causing correct unpublication/cache invalidation;
- audit completeness, backup/restore of bytes plus metadata/evidence references, and no public origin bypass.

No media model, storage bucket, migration, file copy, or public publication is authorized by this design document alone.
