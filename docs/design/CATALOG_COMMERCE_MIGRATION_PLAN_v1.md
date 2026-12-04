# PinMarket — Catalog/Commerce Migration Plan v1

**Repository:** `reza-bagheri66/PM`  
**Target environment:** isolated PM development environment and database `pm_dev`  
**Status:** Proposed execution plan; no code or database changes performed.  
**Prerequisites:** Architecture reconciliation addendum v3.2, read-only data audit results, verified backup/restore.

---

## 1. Non-negotiable migration principles

1. The original project and `pinmarket_local_dev` remain untouched.
2. No destructive migration is run before a verified backup and restore drill on the isolated PM database.
3. New schema is expanded alongside the legacy schema. Legacy fields remain until the new paths are proven.
4. No ambiguous legacy value is silently guessed.
5. No duplicate Catalog identities are automatically merged.
6. Historical Orders are made independently renderable before their live foreign-key dependencies are weakened or removed.
7. Stock, payments, order status, and history must remain transactionally consistent.
8. Every backfill is idempotent or protected by a unique mapping key and explicit batch state.
9. Every phase has count, relationship, monetary, quantity, and regression checks.
10. A migration is not considered complete merely because Django's `migrate` command exits successfully.

---

## 2. Phase 0 — Freeze, inventory, and baseline evidence

**Purpose:** Establish the exact starting state.

Tasks:

- Record current Git commit and branch.
- Record `showmigrations --plan`, `makemigrations --check --dry-run`, and `manage.py check`.
- Run the read-only SQL audit against `pm_dev` only.
- Capture Product, Category, Store, Vendor, StoreMembership, Cart, Order, VendorOrder, and OrderItem counts.
- Capture products by Category/unit, including missing Category.
- Capture products with positive stock, active products, and products referenced by Cart or Orders.
- Capture Store → Vendor → Vendor.user versus active OWNER membership consistency.
- Compare current ownership with a pre-0008 database backup, if available.
- Capture test results with exact command/output. Resolve disagreement between historical test reports.
- Create a versioned, non-PII baseline report.

**Exit criteria:**

- No unexplained ownership mismatch.
- All Products with missing/ambiguous Category or unit are enumerated.
- All historical OrderItems are counted.
- Backup and restore are verified.
- No unknown schema drift.

No schema changes in this phase.

---

## 3. Phase 1 — Protect Order history first

**Purpose:** Make historical transactions independent of mutable Product and Store rows before Catalog migration.

### 3.1 Add snapshot fields (expand only)

Add snapshot fields to Order/VendorOrder/OrderItem without removing current FKs.

Order-level snapshot:
- recipient/customer name and phone as captured at checkout;
- address text/title;
- latitude/longitude;
- postal code when it was actually captured;
- snapshot schema version and completeness/provenance.

VendorOrder-level snapshot:
- Store name, address, phone, location;
- delivery method/fee/distance and charged terms;
- snapshot schema version and completeness/provenance.

OrderItem-level snapshot:
- legacy Product ID as source reference;
- product title/description as available;
- Category name and legacy unit as available;
- Store SKU if it existed (currently not present in the legacy Product model);
- unit price and integer quantity already stored;
- line total calculated from stored price and quantity;
- snapshot schema version and completeness/provenance.

### 3.2 Backfill legacy orders honestly

The legacy schema does not record a full product/store snapshot at order time. Product and Store names may have changed after an order was placed.

Therefore:
- Backfilled current Product/Store fields must be marked as reconstructed from current records, not as guaranteed historical truth.
- Fields that cannot be established must remain explicitly unknown/null.
- Do not fabricate historical Brand, GTIN, package, SKU, product attributes, or store details.
- Existing OrderItem.price and quantity are the authoritative stored commercial values for that line.
- Preserve the original OrderItem and its FK during this phase.

### 3.3 Add retention protections

- Remove ordinary admin delete paths for Orders, VendorOrders, OrderItems, and historical Products/Stores.
- Replace destructive workflows with controlled archive/deactivation.
- Design future FK changes only after snapshots are complete and validated.
- Do not change a FK to SET_NULL until every relevant historical row has a sufficient snapshot and the relationship is no longer required for business logic.

**Exit criteria:**

- Every historical Order can render without relying on mutable Product/Store display fields.
- Snapshot completeness/provenance is visible.
- Counts and totals reconcile exactly with legacy stored prices and quantities.
- Regression tests prove Product/Store/User deletion cannot silently erase Order history.

---

## 4. Phase 2 — Legacy Product mapping ledger

Create a migration ledger before building target commerce rows. The detailed source-to-target field rules, unit safeguards, order/cart mapping, and stop conditions are defined in `LEGACY_PRODUCT_TO_CATALOG_COMMERCE_MAPPING_SPEC_v1.md` and are normative for this plan.

Recommended entity: `LegacyProductMapping`.

Fields:
- source Product ID;
- source Store ID;
- source Category ID and raw unit;
- source snapshot/checksum;
- target Product ID;
- target ProductVariant ID;
- target StoreProduct ID;
- target StoreOffer ID;
- target Inventory ID;
- status, batch ID, reviewer, review reason, timestamps.

Canonical statuses (use the more explicit mapping-ledger contract in `LEGACY_PRODUCT_TO_CATALOG_COMMERCE_MAPPING_SPEC_v1.md`):
- `UNREVIEWED`
- `MATCH_CANDIDATE`
- `APPROVED_EXISTING_VARIANT`
- `APPROVED_NEW_CATALOG_IDENTITY`
- `BLOCKED_CONFLICT`
- `MIGRATED`
- `VERIFIED`

Do not maintain a second, divergent status vocabulary. A technical execution failure is recorded in the batch/error log; it does not overwrite the identity-review status.

Constraints:
- one source Product maps at most once to a target StoreProduct;
- source IDs and batch are traceable;
- retrying a batch does not create duplicate target records;
- target identities must exist and be valid before marking MIGRATED.

### 4.1 Mapping rules

- One old Product always belongs to one old Store; its StoreProduct must belong to that same Store.
- Multiple legacy Products from different Stores may map to one shared ProductVariant only after strong matching evidence or human review.
- Every distinct Store + ProductVariant gets its own StoreProduct.
- Product name/description are not automatically assumed to be canonical Catalog text; store-specific provenance must be preserved.
- Old Product.image defaults to Store-owned media unless a reviewer establishes that it is genuinely canonical/shared.
- Old Product.is_active maps to Commerce eligibility, not to Catalog PUBLISHED state.
- Old Product.price maps to StoreOffer price in Toman.
- Old Product.stock maps to StoreProduct Inventory only after unit validation.
- Old Category maps to Catalog Category; the initial tree may be flat if no hierarchy existed.
- Missing Category, invalid Category, ambiguous unit, or uncertain identity is NEEDS_REVIEW/BLOCKED, not auto-corrected.

---

## 5. Phase 3 — Catalog foundation

Create the new Catalog schema alongside legacy Product:

1. Brand and BrandAlias.
2. Category Identity and CategoryRevision.
3. AttributeDefinition Identity and Revision.
4. AttributeChoice Identity/Revision.
5. CategoryAttribute revision-bound configuration and inheritance resolution.
6. Product Identity and ProductRevision.
7. ProductModel Identity and ProductModelRevision.
8. ProductVariant Identity and ProductVariantRevision.
9. ProductAttributeValue bound to exact owner and definition revisions.
10. ProductRelationship as a separate typed relationship domain.
11. Canonical media assets/usages bound to exact revisions.
12. VariantPackage and revision-bound GTIN assignments.

Important integrity:
- ProductModel belongs to one Product.
- ProductVariant belongs to one Product and optionally one ProductModel of that same Product.
- Every published Product has at least one valid Variant.
- Variant has exactly one SaleUnit.
- Parent Revision references are exact and validated atomically.
- No public Search projection includes Draft/Pending revisions.

**Exit criteria:** constraints, publication validation, revision immutability, audit, and matching tests pass on isolated PM database.

---

## 6. Phase 4 — Commerce foundation

Create:
- StoreProduct;
- StoreOffer and offer price history;
- SaleUnit;
- CommercialPackage;
- Inventory;
- InventoryMovement.

Rules:
- unique (Store, ProductVariant) StoreProduct;
- one shared Inventory per StoreProduct;
- multiple StoreOffers may share that Inventory;
- StoreOffer owns price and commercial conditions;
- CommercialPackage has positive conversion to Variant.SaleUnit and may optionally reference a canonical VariantPackage;
- Inventory quantity is Decimal in SaleUnit;
- every inventory change writes an immutable movement in the same transaction;
- no reservation in v1;
- all-or-nothing stock deduction at payment finalization remains in force.

### 6.1 Opening balance migration

For each migrated StoreProduct:
- initialize Inventory from the validated legacy Product.stock;
- write an explicit `LEGACY_OPENING_BALANCE` movement;
- store the source Product ID and migration batch reference;
- do not pretend the old system's prior stock movement history exists;
- compare source stock to target opening balance exactly.

Do not create Inventory until the SaleUnit has been reviewed and resolved.

---

## 7. Phase 5 — Migrate legacy Product rows

Process by deterministic batches.

For each Product:
1. Load its LegacyProductMapping.
2. Verify source Store still exists and has consistent Vendor/OWNER state.
3. Verify target Catalog Product/Variant is published and correct.
4. Verify Category and SaleUnit mapping.
5. Verify title/description/image ownership classification.
6. Create or reuse StoreProduct.
7. Create StoreOffer using old price and explicit Toman currency.
8. Create Inventory with validated Decimal quantity.
9. Create opening-balance InventoryMovement.
10. Mark mapping MIGRATED only after all target records commit.
11. Emit audit and reconciliation output.

Use a single transaction per source Product or small controlled batch, with deterministic lock order and idempotency.

---

## 8. Phase 6 — Cart and Checkout cutover

Expand CartItem to support the new StoreProduct/StoreOffer context while retaining legacy Product references during transition.

Before cutover:
- reconcile session cart and database mirror behavior;
- resolve duplicate Cart rows for a user;
- define how unavailable/retired Offers remain visible but non-purchasable;
- use Decimal quantities and enforce offer minimum/maximum/order-step rules;
- price changes require explicit customer confirmation.

Checkout must revalidate:
- ProductVariant lifecycle;
- StoreProduct;
- StoreOffer validity and price;
- CommercialPackage conversion;
- Inventory availability;
- Store activity and delivery eligibility;
- customer delivery location.

Cut over reads/writes only after old and new cart totals and availability decisions have been compared.

---

## 9. Phase 7 — Order, Payment, Return, and Finance cutover

- New OrderItems snapshot exact Catalog and Commerce revision/offer/package details.
- Order history reads snapshots only.
- Keep one parent Order and per-store VendorOrders.
- Preserve one customer payment for the parent Order unless a separately approved finance decision changes it.
- Payment success requires server-side gateway verification.
- PaymentTransaction attempts are idempotent.
- Inventory deduction and InventoryMovement creation are atomic.
- Preserve current all-or-nothing behavior.
- If payment succeeds but stock finalization fails, record the successful payment and create an explicit refund/review obligation; never silently discard the payment result.
- Pre-dispatch cancellation may restock once.
- Post-dispatch cancellation alone never restocks.
- Return/restock follows receive → inspect → saleable quantity only.
- Refunds and vendor settlements are distinct from stock returns.

The existing payment simulator remains isolated from production.

---

## 10. Phase 8 — Search, Media, Import, and PostGIS

Implement only after Catalog/Commerce identities and publication behavior are stable.

- Build rebuildable StoreOffer search projection from published Catalog revisions and current Commerce state.
- Apply all filters before pagination.
- Multi-valued attribute filter semantics: OR within the same attribute, AND across different attributes.
- Variant constraints must match the same Variant.
- Use PostGIS for spatial filtering and indexes; Haversine remains interim until cutover.
- Media uses typed ownership and exact revisions; StoreProduct media remains Commerce-owned.
- Import uses preview, validation, matching, row-level errors, idempotency, and approval; no direct publication bypass.

---

## 11. Phase 9 — Cutover and contract

Cutover requires all of the following:

- every legacy Product has a mapping status;
- no unexplained PENDING/FAILED/BLOCKED records;
- every migrated StoreProduct has valid Variant, Offer, and Inventory;
- source and target stock reconcile by SaleUnit;
- all historical Order totals reconcile;
- historical pages work with Catalog/Commerce records unavailable;
- cart/checkout regression suite passes;
- concurrency and idempotency tests pass;
- permissions and tenant isolation tests pass;
- Search and location results match expected fixtures;
- rollback/recovery runbook has been tested.

Only after the cutover is stable:
- stop legacy Product writes;
- monitor and reconcile;
- remove old code paths in a later release;
- remove legacy fields/tables only after no dependency remains and a separate backup/approval gate is satisfied.

---

## 12. Rollback and recovery

Before cutover:
- rollback means disabling new reads/writes and keeping legacy paths authoritative;
- do not delete backfilled target data; mark the batch failed/rolled back and reconcile.

After cutover:
- prefer forward-fix or compensating migration;
- never overwrite published Catalog revisions;
- never reverse financial/inventory events by editing history; use compensating events;
- retain all migration mappings and batch logs.

---

## 13. Test gates per phase

Required suites:
- schema and constraint tests;
- exact revision-parent integrity;
- attribute type/scope/cardinality/inheritance;
- GTIN check digit and current uniqueness;
- duplicate matching and two-person merge;
- StoreProduct uniqueness;
- Offer price and quantity rules;
- Decimal conversion and SaleUnit compatibility;
- InventoryMovement reconciliation;
- payment idempotency and all-or-nothing concurrency;
- order snapshot immutability and deletion protection;
- pre/post-dispatch cancellation and partial returns;
- authorization and store isolation;
- migration idempotency and source-target reconciliation;
- PostGIS filtering and search filter semantics.

No phase advances with unexplained failures.


## 14. Owner-delegated policies now approved

The decisions previously listed as OPEN-011/012 and OPEN-005–007 have been resolved under the owner's explicit delegation. Normative details are in Architecture Decision Queue Section 6 and the Vendor lifecycle, Delivery, and Finance design documents.

Migration-plan implications:
- Vendor account status and payout verification are separate; never infer status from legacy default-false.
- Store lifecycle and operational opening remain independent.
- Store-managed delivery only for v1; delivery fee is Store pass-through and excluded from commission.
- Commission is percentage-based on eligible merchandise subtotal, with contract-pinned rate and no fabricated universal rate.
- Vendor payout is weekly after confirmed delivery plus 7 days, subject to verification and holds.
- SaleUnit quantities use Decimal(18,6) storage and per-Variant increments; legacy integer quantities remain blocked pending per-row evidence.
- Money is integer Toman internally; gateway unit conversion is adapter-specific.
- Payment remains one parent-order payment, provider-neutral; unpaid intent expiry is 15 minutes.
- Customer cancellation request is limited to pre-processing; post-dispatch stock returns only after receipt and inspection.

These approvals close policy selection, not data mapping or implementation readiness. Existing Vendor/Product/order records remain unmodified and require explicit reviewed mapping.


## 15. Multi-Store cancellation and currency migration contract

- Customer cancellation is per VendorOrder while that VendorOrder is PENDING; parent cancellation only while all child VendorOrders remain PENDING. A sibling VendorOrder already PROCESSING does not block a separately eligible PENDING VendorOrder cancellation.
- After PROCESSING, customer requests route to support/Vendor review; after dispatch, return/refusal and physical inspection govern stock restoration.
- One parent Payment remains; cancellation/refund allocation is attributed to affected VendorOrder(s) and does not cancel sibling shipments.
- Legacy monetary fields are Toman integers. Target monetary fields explicitly declare amount denomination TOMAN and currency identity IRR; do not apply Rial ×10 conversion during legacy database migration. Gateway adapter alone converts as required by provider contract.
- For SaleUnit mapping, initial controlled dimensions are MASS/kg, VOLUME/L, LENGTH/m, COUNT/ea; package labels are CommercialPackage conversions, not MeasurementUnits. Every conversion is dimension-compatible and Decimal-exact.


## 16. Mandatory security remediation dependency

Before any checkout/payment/cancellation cutover, execute the ordered remediation and regression gates in SECURITY_AND_LEGACY_REMEDIATION_PLAN_v1.md. At minimum, close the Store-scoped authorization regression, fail-closed simulator guard, shipped-cancellation restock defect, and immutable order-history cascade risk. Recover a reproducible PostgreSQL test baseline and complete the fresh restore rehearsal before schema migration. These are hard gates, not optional post-cutover cleanup.


## 17. Mandatory idempotent batch protocol

All data backfills must use the LegacyMigrationBatch/LegacyRowMigration ledger contract in `IMMUTABLE_ORDER_HISTORY_AND_DELETION_PROTECTION_DESIGN_v1.md` Section 11. Each source row is keyed by source table + source PK + migration operation/version, with immutable source checksum. Source changes after approval force STALE_SOURCE review. Order snapshot backfill is one transaction per parent Order with deterministic lock order (Order → VendorOrders sorted by PK → OrderItems sorted by PK); target rows and ledger completion commit atomically. Retries verify target references/checksums and never duplicate rows or inventory opening movements. Dry-run must write no target business rows. All source rows remain intact until a separate contract phase.
