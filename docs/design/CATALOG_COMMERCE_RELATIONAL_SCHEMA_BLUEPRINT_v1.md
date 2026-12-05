# PinMarket — Catalog, Commerce, and Inventory Relational Schema Blueprint v1

**Status:** Approved logical schema baseline; implementation details in Django/PostgreSQL architecture  
**Authority:** Confirmed Catalog decisions DM-065–DM-076, amended for Inventory ownership by owner-approved DM-117, plus prior approved product, package, attribute, governance, and commerce decisions  
**Active branch:** `feature/f1-provisioning-installer`  
**Safety:** Documentation only. No Django models, migrations, SQL DDL, or database changes were created.

## 1. Design principles

1. Modular monolith with distinct Django app boundaries for Catalog, Commerce, and Inventory; no separate microservice deployment is implied.
2. Stable Identity rows are separate from immutable Revision rows.
3. Published data is immutable. Edits create new revisions.
4. Every child revision pins exact parent revision IDs.
5. Catalog is centrally governed. Commerce data belongs to a Store.
6. ProductVariant is the sellable Catalog identity and has exactly one Catalog-owned SaleUnit (DM-118).
7. StoreProduct is the unique presence of a Variant in a Store.
8. StoreOffer carries price and commercial selling configuration. Inventory is an independent domain and is not owned by StoreProduct, StoreOffer, or CommercialPackage.
9. Orders use immutable snapshots and never rely on current mutable Catalog/Store fields for historical display or totals.
10. Use real relational foreign keys and database constraints. GenericForeignKey is not an integrity boundary.
11. All critical writes, publication, inventory movements, and audit records are atomic.
12. No physical deletion of published Catalog identities, order history, financial records, or inventory movements.

## 2. Logical domains

### A. Catalog identity and revision

| Entity | Identity key / important relations | Main purpose |
|---|---|---|
| Brand | Stable Brand ID | Canonical brand identity and aliases |
| BrandAlias | FK Brand; normalized alias unique in its defined namespace | Matching/search |
| Product | Stable Product ID | Generic product identity |
| ProductRevision | FK Product; revision number unique per Product | Immutable canonical Product data |
| ProductModel | FK Product | Optional model identity |
| ProductModelRevision | FK ProductModel + exact ProductRevision | Immutable model data |
| ProductVariant | FK Product; optional ProductModel; exactly one Catalog SaleUnit | Sellable variant identity |
| SaleUnit | One-to-one FK MeasurementUnit | Catalog-controlled eligibility identity for a ProductVariant's canonical sale basis |
| ProductVariantRevision | FK ProductVariant + exact ProductModelRevision when applicable | Immutable variant data and exactly one SaleUnit |
| ProductRelationship | Typed source/target identity relations | Related, substitute, accessory, compatible, etc. |

Identity rows hold stable internal IDs and lifecycle pointers. User-visible canonical names, descriptions, and other revision-controlled fields live in Revision rows. Current published revision is a pointer, not a mutable rewrite of historical revisions.

### B. Taxonomy and Attributes

| Entity | Key relationships | Purpose |
|---|---|---|
| Category | Optional parent Category | Product taxonomy tree |
| CategoryRevision | FK Category; exact parent CategoryRevision | Versioned taxonomy metadata |
| AttributeDefinition | Stable identity; immutable Scope and data type | Central definition |
| AttributeDefinitionRevision | FK AttributeDefinition | Labels, validation, units, display/search settings |
| CategoryAttribute | FK Category identity/revision + AttributeDefinition | Category-specific enable/required/filter/search/display configuration |
| AttributeChoice | FK AttributeDefinition | Stable controlled choice identity |
| AttributeChoiceRevision | FK AttributeChoice | Versioned label/metadata |
| ProductAttributeValue | FK ProductRevision + AttributeDefinitionRevision | PRODUCT-scope typed value |
| ProductModelAttributeValue | FK ProductModelRevision + AttributeDefinitionRevision | MODEL-scope typed value |
| ProductVariantAttributeValue | FK ProductVariantRevision + AttributeDefinitionRevision | VARIANT-scope typed value |
| AttributeValueChoice | FK typed value + exact AttributeChoiceRevision | Selected choices for SINGLE/MULTIPLE_CHOICE |
| MeasurementDimension | Stable dimension identity | Length, mass, volume, count, etc. |
| MeasurementUnit | FK dimension; conversion definition | Canonical structured units |
| SaleUnit | One-to-one FK MeasurementUnit | Catalog-controlled eligibility identity for a ProductVariant's canonical sale basis |

AttributeDefinition Scope is exactly PRODUCT, MODEL, VARIANT and immutable. Supported data types are exactly TEXT, INTEGER, DECIMAL, BOOLEAN, DATE, SINGLE_CHOICE, MULTIPLE_CHOICE.

**Typed-value integrity proposal:**
- Separate owner-specific value tables ensure a value cannot accidentally attach to multiple owner scopes.
- Each value row has exactly one typed payload compatible with its AttributeDefinition type.
- A database constraint/trigger or rigorously transactional validation enforces type-to-payload compatibility and Scope compatibility.
- Choice rows must reference choices belonging to the same AttributeDefinition; the database must enforce this through a composite key strategy or trigger, not only a form validation.
- For a single-choice value, exactly one choice row is allowed; for multi-choice, zero or more within max-choice rules.
- Published revision values and referenced choice revisions are immutable.
- A GenericForeignKey-only design is prohibited.

### C. Packaging and GTIN

| Entity | Key relationships | Purpose |
|---|---|---|
| VariantPackage | FK ProductVariant; revisioned | Canonical trade-item/package identity |
| VariantPackageRevision | FK VariantPackage + exact ProductVariantRevision | Package quantity, unit, trade-item configuration |
| GTINAssignment | FK exact VariantPackageRevision | Validated global identifier with validity history |

Rules:
- ProductVariant has exactly one FK to Catalog-owned SaleUnit; ProductVariantRevision pins the selected SaleUnit and exact MeasurementUnitRevision.
- DM-118 supersedes the earlier Commerce-owned SaleUnit vocabulary. MeasurementUnit and MeasurementUnitRevision remain shared Measurement infrastructure.
- VariantPackage is optional and zero-to-many per Variant.
- A GTIN is attached to an exact VariantPackageRevision, never inferred or attached casually to Product.
- Current valid GTIN assignment is globally unique.
- Historical assignments remain immutable; correction/reassignment requires independent approval and collision checks.

### D. Media

| Entity | Key relationships | Purpose |
|---|---|---|
| MediaAsset | Stable asset ID + storage metadata | Binary asset and processing state |
| CatalogMediaUsage | Asset FK + exact Catalog owner Revision | Product/Model/Variant/Package media |
| StoreProductMediaUsage | Asset FK + StoreProduct | Store-specific product media |
| MediaDerivative | FK MediaAsset + processing profile | Thumbnail/resized/optimized outputs |

Each usage records owner, ordering, primary flag, alt text/caption if needed, and lifecycle. A media asset's storage identity is separate from its usage. Catalog media and StoreProduct media never cross ownership implicitly. Removing a usage must not destroy an asset still referenced by historical snapshots or other usages.

### E. Governance, publication, and audit

| Entity | Key relationships | Purpose |
|---|---|---|
| CatalogRoleAssignment | User + role + explicit scope | Four base roles and permission scope |
| CatalogPermission | Stable permission code | Fine-grained action |
| CatalogRolePermission | Role + permission | Permission bundle |
| ReviewRequest | Entity/revision + workflow state | Review lifecycle |
| Approval | ReviewRequest + actor + decision | Independent approvals |
| PublicationGroup | Atomic set of revision publications | Only when several revisions must publish together |
| AuditEvent | Actor, action, entity, before/after, reason, timestamp, correlation ID | Immutable audit trail |
| OutboxEvent | Event identity + payload + dispatch state | Reliable post-commit events |

Roles exactly: CATALOG_ADMIN, CATALOG_EDITOR, CATALOG_REVIEWER, CATALOG_VIEWER. Roles bundle permissions; all checks are permission- and scope-based. Creator cannot approve their own sensitive change. Two-person control requires two distinct users. AuditEvent and OutboxEvent are written in the same transaction as the protected domain change.

### F. Commerce — shared Retail and Wholesale markets

Commerce is one bounded context serving both retail (B2C) and wholesale (B2B) transactions. These are market modes and policy sets, not separate copies of Catalog, Commerce, or Inventory.

| Entity | Key relationships | Purpose |
|---|---|---|
| StoreProduct | FK Store + ProductVariant | Current store-centric commercial presence of a Variant; not presumed to be the final generic wholesale seller model |
| StoreOffer | FK StoreProduct | Current retail/store offer price and commercial terms |
| CommercialPackage | FK StoreOffer; optional FK VariantPackage | Store's sellable package/conversion |
| OfferAvailability / lifecycle | StoreOffer | Whether an offer may be purchased |
| LegacyProductMapping | Unique legacy source key; target references | Traceable legacy migration |
| WholesaleOffer / B2B commercial aggregate | Seller/buyer party contract + ProductVariant + package/price terms | Required capability; exact aggregate and party identity source remain a detailed-design gate, not a final table decision |

### G. Inventory (independent bounded context — DM-117; canonical unit boundary — DM-118)

| Entity | Key relationships | Purpose |
|---|---|---|
| StockLocation | Inventory-owned location within a Store/warehouse boundary | Physical/logical stock-holding location |
| InventoryItem / StockBalance | StockLocation + canonical ProductVariant reference + Catalog SaleUnit contract | Quantity held at a location in the canonical Variant unit |
| InventoryMovement | InventoryItem + source event | Immutable stock ledger and audit trail |
| Reservation | Inventory item + consuming reference/contract | Held quantity for a bounded business operation |

This is a logical domain outline, not an approved final table schema. Exact entities, keys, tenancy/location cardinality, and transaction contracts require a dedicated Inventory design. SaleUnit ownership is resolved by DM-118. Inventory must not depend on StoreOffer or StoreProduct for stock identity. Existing `commerce.Inventory` models are transitional and require a separately approved data-preserving migration.

Constraints:
- Unique(Store, ProductVariant) on StoreProduct.
- StoreOffer does not own stock.
- CommercialPackage conversion factor must be positive and dimensionally compatible with Variant SaleUnit.
- Inventory quantity is Decimal in the Catalog-owned ProductVariant SaleUnit.
- Offers associated with the same StoreProduct may consume shared stock through the Inventory contract; this does not create Commerce ownership or a StoreProduct-to-Inventory ownership relationship.
- StoreProduct title, description, SKU, and media remain Store-specific.
- StoreOffer price, discount, and commercial conditions are never stored on Catalog Product/Variant.
- Catalog lifecycle and StoreOffer lifecycle are separate; an unapproved/inactive Catalog Variant cannot be sold even if a StoreOffer remains configured.

### H. Orders, payments, returns, settlement

| Entity | Key relationships | Purpose |
|---|---|---|
| Order | Customer nullable reference + immutable customer/address snapshot | One customer checkout |
| OrderSnapshot | Versioned immutable snapshot or normalized immutable fields | Historical order facts |
| VendorOrder | FK Order + Store reference + Store snapshot | One shipment per Store |
| OrderItem | FK VendorOrder + optional source references + immutable line snapshot | Purchased line |
| Payment | FK Order | One parent checkout payment intent/record |
| PaymentAttempt | FK Payment | Gateway/simulator attempts |
| PaymentEvent | FK Payment/Attempt | Append-only provider events |
| Refund | FK Payment + source lines where allocated | Refund lifecycle |
| VendorSettlement | Vendor + period/settlement batch | Platform-to-vendor accounting |
| SettlementLine | FK VendorSettlement + source VendorOrder/OrderItem | Traceable payable/commission |
| ReturnCase | FK VendorOrder | Post-dispatch refusal/return lifecycle |
| ReturnItem | FK ReturnCase + source OrderItem | Requested/received/accepted quantity |
| ReturnInspection | FK ReturnItem + actor + disposition | Physical inspection evidence |

Orders preserve the one-parent-order/one-payment model (subject to final real-gateway design) and one VendorOrder per Store. Vendor settlement is separate from customer payment. Refunds and returns do not rewrite the original Order/OrderItem. A shipped parcel is not cancelled by a simple status reversal; returns/refusals are separate cases.

## 3. Core relational constraints

The following are required logical invariants. Exact SQL syntax is deferred until the Django/PostgreSQL model design.

### 3.1 Product hierarchy
- ProductModel.Product is mandatory.
- ProductVariant.Product is mandatory.
- ProductVariant.ProductModel is optional.
- If ProductModel is present, its Product must equal ProductVariant.Product.
- Every Product must have at least one Variant before publication.
- A ProductVariant has exactly one SaleUnit.
- ProductModel revisions pin the exact ProductRevision of their parent Product.
- Variant revisions pin exact ProductRevision and, if modeled, exact ProductModelRevision.

### 3.2 Revision integrity
- Unique (Identity, revision_number).
- Published revisions are immutable.
- New revision number is monotonically increasing per identity.
- A revision's parent revision belongs to the same parent identity as the child relation.
- Publication revalidates all pinned parents, required attributes, choice validity, GTIN uniqueness, media, and category rules in one transaction.
- No revision may reference a draft/unpublished parent revision for public publication.

### 3.3 Attribute integrity
- Unique AttributeDefinition code in its namespace.
- Scope and data type immutable after creation except controlled conversion migration.
- CategoryAttribute unique per CategoryRevision + AttributeDefinition.
- Inheritance resolution deterministic; child cannot weaken required constraints or broaden allowed choices.
- Value owner table must match AttributeDefinition Scope.
- Exactly one typed payload is populated.
- Choice belongs to same AttributeDefinition.
- Inactive choices cannot be selected in new revisions; historical references remain.
- Numeric min/max, text length/pattern, required, max choices, and unit compatibility validated both in services and where possible in DB.

### 3.4 Package and GTIN
- VariantPackage belongs to exactly one Variant.
- CommercialPackage belongs to one StoreOffer and may optionally reference one canonical VariantPackage of the same Variant.
- Conversion factor > 0.
- Unit dimensions compatible.
- GTIN normalized to ASCII digits and check digit validated.
- Unique current valid GTIN assignment.
- GTIN assignment pinned to exact VariantPackageRevision.
- No silent GTIN transfer or reassignment.

### 3.5 Commerce and Inventory boundary
- Unique(Store, Variant) for StoreProduct.
- StoreOffer belongs to StoreProduct.
- Every CommercialPackage belongs to an Offer whose StoreProduct points to the same Variant as the optional VariantPackage.
- StoreOffer does not own or directly mutate stock.
- Multiple offers may consume a shared Inventory balance only through an explicit Inventory contract.

### 3.6 Inventory invariants (logical; detailed schema pending)
- Stock identity is scoped by stock-holding context/location and canonical ProductVariant, not StoreOffer or StoreProduct.
- Quantity is positive for movements; resulting balance must satisfy the approved non-negative/reservation rules.
- InventoryMovement source-event idempotency is enforced.
- Opening balance movement records migration batch/source ID.
- Inventory and movement changes are atomic and concurrency-safe.

### 3.7 Order and financial history
- Order has immutable checkout snapshot and persisted totals.
- VendorOrder Store snapshot is immutable.
- OrderItem identity, SaleUnit, package conversion, quantity, price, discounts, and line total are immutable.
- Physical deletion of Order, VendorOrder, OrderItem, Payment, Refund, Return, Settlement, and InventoryMovement is blocked by policy and FK strategy.
- User deletion must not cascade-delete Order history; use nullable/pseudonymized customer relation plus approved PII retention policy.
- Store/Product/Catalog deletion must not cascade-delete historical orders.
- Refund and return events are additive; they do not rewrite original sale values.
- Currency and rounding policy is explicit (Toman/Rial conversion boundary must never be ambiguous).

## 4. Transaction boundaries

### 4.1 Catalog publication
One atomic transaction:
1. lock target identity and required parent identities in deterministic order;
2. validate draft revision and all parent revision pins;
3. validate category inheritance and all required attributes;
4. validate choice ownership/active state;
5. validate GTIN collision and revision binding;
6. validate media ownership/processing;
7. validate independent approval and two-person requirements;
8. write publication state, AuditEvent, and OutboxEvent;
9. commit; asynchronous consumers act only from committed Outbox rows.

### 4.2 Checkout/payment
Preserve one customer payment across all included Stores:
1. create Order + immutable snapshots atomically at checkout;
2. revalidate Offer, Store eligibility, Catalog publication, price, package factor, and customer quantity at payment;
3. lock parent Order, VendorOrders, and Inventory rows in deterministic order;
4. validate all line quantities and total funds before decrementing any inventory;
5. create sale InventoryMovements and update balances atomically;
6. record Payment state and audit/outbox event;
7. if any item fails, roll back all inventory movements and leave order unpaid.

No stock reservation in v1 unless separately approved. Preserve current all-or-nothing stock deduction at payment.

### 4.3 Cancellation/return
- Before dispatch: authorized cancellation may reverse sale movements once.
- After dispatch: use ReturnCase; no stock movement until received and inspected.
- Only accepted sellable quantity creates return-restock InventoryMovement.
- Duplicate event is rejected/idempotent by database uniqueness.
- Refund state is independent of inventory disposition.

## 5. Referential actions and deletion

Recommended default:
- Identity → Revision: PROTECT/RESTRICT; no cascade deletion of published history.
- Product/Variant → Product relationships and packages: PROTECT or controlled retirement.
- Store → StoreProduct/Orders: PROTECT while historical references exist.
- StoreProduct → StoreOffer: PROTECT; deactivate/close instead of delete.
- Inventory stock/location identity is independently governed; commercial retirement must not cascade-delete stock or stock history.
- Inventory → InventoryMovement: PROTECT.
- Order → VendorOrder/OrderItem/Payment: PROTECT.
- User → Order: SET_NULL/pseudonymize according to retention policy, not CASCADE.
- AuditEvent/OutboxEvent: append-only with strict service/database permissions.

Django Admin delete buttons being hidden is insufficient. Enforce through service permissions and database FK constraints.

## 6. Decisions deliberately not fixed by this blueprint

These remain implementation/design choices and must not be guessed:
- Exact internal module layout within the approved Catalog, Commerce, and Inventory Django app boundaries.
- UUID vs bigint PKs and whether public identifiers are separate.
- Exact Revision payload strategy and normalized query projections.
- Exact MeasurementUnit conversion storage and precision policy; SaleUnit ownership itself is fixed by DM-118.
- Exact table layout for polymorphic typed Attribute values.
- Exact SQL triggers/composite constraints for cross-table ownership invariants.
- Publication isolation level and locking protocol.
- Outbox dispatcher implementation/retry/dead-letter policy.
- Media storage and image-processing provider.
- Search engine/projection refresh implementation.
- StoreOffer lifecycle state names and approval workflow.
- Payment gateway, refund allocation, commission, settlement timing, tax.
- Legal order retention and customer PII anonymization.
- Partial shipment and partial delivery semantics.

## 7. Required implementation sequence

1. Freeze and verify isolated baseline/backup.
2. Finish row-level source audit and legacy mapping ledger.
3. Finalize Order snapshot fields and retention rules.
4. Implement the DM-118 Catalog-owned SaleUnit migration and finalize Measurement precision/conversion policy.
5. Build Catalog identity/revision/taxonomy foundation.
6. Build Attribute definitions, category inheritance, typed values, choices.
7. Build VariantPackage, GTIN, Brand, Media, governance/publication.
8. Build StoreProduct, StoreOffer, and CommercialPackage.
9. Design and build the independent Inventory bounded context after the DM-118 SaleUnit migration and the remaining location, stock identity, and integration gates are closed.
10. Backfill LegacyProductMapping in dry-run, then idempotent staged batches.
11. Migrate Cart/Checkout to StoreOffer and Decimal quantities.
12. Migrate Orders/Payment/Returns/Settlement with immutable snapshots.
13. Build search projection/PostGIS integration and import.
14. Reconcile all data, permissions, inventory, order totals, and audit evidence.
15. Cut over only after all acceptance gates pass; retire legacy Product only after validation.

No code or database migration is authorized by this blueprint.


## 8. Approved numeric and lifecycle constraints

- Inventory and OrderItem quantities require explicit Decimal precision; Inventory storage precision and canonical unit binding must be finalized in the dedicated Inventory design. Do not treat the former Commerce schema statement as authorization to create or migrate Inventory tables.
- ProductVariant revision owns min quantity, max quantity (nullable), and exact sale increment. Database checks enforce positive values; domain service enforces exact multiple and dimension compatibility.
- Money is integer Toman (BIGINT) with explicit currency code on Payment/ledger entities. No float. Commission percentage result rounds half-up to the nearest Toman and pins the exact rule revision.
- Vendor account lifecycle is PENDING_REVIEW / ACTIVE / SUSPENDED / CLOSED; payout verification is separate. Store lifecycle is DRAFT / PENDING_REVIEW / ACTIVE / SUSPENDED / CLOSED / RETIRED; operational open/closed and hours remain independent.
- Store-managed delivery only in v1; one VendorOrder maps to one Shipment; no partial shipment, customer pickup, or courier integration in the initial workflow.
- Parent Order has one Payment and per-VendorOrder PaymentAllocation. Vendor settlement is a separate append-only ledger and weekly batch after confirmed delivery plus a 7-day hold.
- Unpaid payment intent expiry is 15 minutes; no stock reservation in v1. Customer cancellation request is available only until processing begins; after that, support/return policy governs.


## 9. Controlled measurement vocabulary

Use a controlled MeasurementDimension and MeasurementUnit registry. Initial dimensions and canonical base units: MASS→kg, VOLUME→L, LENGTH→m, COUNT→ea. Common compatible units include g (0.001 kg), mL (0.001 L), cm (0.01 m), and mm (0.001 m). Conversion factors are Decimal and dimension-checked. Packaging words such as bottle, box, bag, and pack are not interchangeable MeasurementUnits; they are CommercialPackage definitions with an explicit positive conversion into the Variant SaleUnit. A count SaleUnit uses whole-unit increment 1 by default. Other sale increments are defined per Variant revision.

Currency representation: monetary amount columns are integer Toman with explicit denomination metadata (amount_unit=TOMAN) and currency identity IRR. The numeric amount must never be interpreted as Rial merely because the ISO currency identity is IRR. Gateway adapters convert denomination only according to the provider's documented contract. Legacy Toman amounts migrate without multiplying by ten inside the canonical application amount fields.

Store lifecycle semantics: DRAFT→PENDING_REVIEW→ACTIVE; SUSPENDED blocks all new sales; CLOSED is owner-requested business closure and requires review for reactivation; RETIRED is platform archival and permanently non-sellable. Store.is_open and weekly hours remain operational availability, not lifecycle status.


## 10. Shared retail and wholesale Commerce requirements (owner-confirmed)

Both retail stores and wholesalers use the same Catalog, Commerce, and Inventory bounded contexts. Commerce must support B2C sales to end customers and B2B sales from wholesalers to stores/businesses without duplicating ProductVariant identity or stock.

The eventual B2B model must express seller and buyer roles, buyer eligibility/relationship, wholesale price lists and quantity tiers, minimum order quantities, package multiples, quote/contract terms, and applicable payment/credit terms. A commercial party may be a seller in one transaction and a buyer in another; a store can buy wholesale and resell retail.

The current StoreProduct/StoreOffer rows are store-centric. Do not treat them as a proven generic wholesale model. The authoritative wholesaler identity/onboarding source, typed party references, and exact wholesale offer aggregate remain open design items. Do not create a duplicate Store identity or use a polymorphic GenericForeignKey as the integrity boundary. This logical blueprint does not authorize edits to Stores, Cart, or Orders.

## 11. SaleUnit ownership amendment — DM-118

SaleUnit is Catalog-owned. The target is a single `catalog.SaleUnit` identity referenced by ProductVariant and ProductVariantRevision. Measurement owns generic unit definitions and conversion; Commerce and Inventory consume the Catalog-owned contract. Existing `commerce.SaleUnit` is transitional and requires a data-preserving migration. See DM-118 and the SaleUnit reconciliation for exact evidence and migration gates.
