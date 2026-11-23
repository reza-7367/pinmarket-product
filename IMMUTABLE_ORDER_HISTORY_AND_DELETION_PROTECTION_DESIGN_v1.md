# PinMarket — Immutable Order History and Deletion Protection Design v1

**Status:** Proposed target design; not implemented  
**Scope:** Order, VendorOrder, OrderItem snapshots; deletion/retention; legacy-to-target migration  
**Evidence source:** Current `orders/models.py`, checkout creation path in `orders/views.py`, and read-only `pm_dev` audit  
**Safety:** Documentation only. No code, migration, schema, or database data changed.

## 1. Current source-of-truth and risk

### 1.1 What checkout currently snapshots

At checkout, current code creates:
- `Order`: user FK, first/last name, phone, address, address title, delivery latitude/longitude, paid Boolean, creation timestamp.
- `VendorOrder`: Store FK, pending status, deliver-at-opening flag, delivery fee, delivery distance.
- `OrderItem`: Product FK, unit price at checkout, integer quantity.

This correctly preserves customer delivery/contact fields, per-store delivery fee/distance, and line price/quantity at checkout.

### 1.2 What remains mutable or deletion-dependent

- `OrderItem.product` points to the live Product with `on_delete=CASCADE`; deleting Product deletes historical line items.
- `VendorOrder.store` points to the live Store with `on_delete=CASCADE`; deleting Store deletes the shipment and its history.
- `Order.user` uses `on_delete=CASCADE`; deleting a customer account deletes their orders.
- `VendorOrderStatusLog.vendor_order` uses CASCADE; deleting a shipment deletes its status history.
- Product name, description, category, image, unit (through Category), and Store name/address/contact are not copied into order snapshots.
- The checkout's OrderItem price and quantity are captured, but historical product identity/display and unit meaning can change through mutable Product/Category data.
- `Order.get_total_cost()` currently aggregates current VendorOrder items and delivery fees; it is not a separately persisted financial total/ledger.
- `Order.paid` is a Boolean, not a payment transaction/refund history.

### 1.3 Current isolated data

The isolated audit found one paid Order, one VendorOrder, and two OrderItems. Both lines reference existing Products in kg categories; quantities are 5 and 3. These current live Product records are not proof of immutable historical names, descriptions, media, or unit definitions.

## 2. Target invariants

1. A placed Order is a durable business record, not a disposable child of a user, Store, or Product.
2. Historical order display and financial calculations must not depend on mutable Catalog or Store fields.
3. Product/Store deactivation, merge, retirement, or account closure must not rewrite past orders.
4. Ordinary admin and seller workflows must not physically delete orders, shipments, lines, status logs, payment records, or return records.
5. Personal data must be retained only according to a separately approved retention/privacy policy; retention protection does not mean indefinite retention of every PII field.
6. Financial totals must be reproducible from immutable line and fee snapshots, with currency/unit precision explicitly defined.
7. New orders use stable target references (StoreProduct/StoreOffer/Variant as appropriate) while preserving snapshots independently.

## 3. Snapshot schema proposal

Exact Django field names and normalization are deferred to the technical schema. The following information is required.

### 3.1 Order snapshot

Keep current customer delivery/contact snapshot fields and add/normalize:
- customer full name at order time;
- contact phone at order time;
- province/city (if present in checkout form);
- complete delivery address at order time;
- address label/title;
- delivery coordinates and coordinate provenance/precision if needed;
- currency identity IRR plus explicit amount denomination TOMAN; gateway conversion is adapter-specific;
- immutable subtotal, delivery total, discount total, tax total (if introduced), and grand total;
- created/placed timestamp and relevant timezone policy.

Do not use a live UserAddress relation as the historical address source. The current copied Order fields are the correct direction.

### 3.2 VendorOrder / Store snapshot

At order placement, capture:
- Store display name;
- Store public identifier/slug if useful for historical display;
- store phone/contact as displayed/used for fulfillment;
- pickup/dispatch address and relevant location coordinates;
- Vendor/business display name if it is shown to the customer or needed for settlement;
- delivery method and all fee calculation inputs/outputs needed to explain the charged fee;
- delivery fee and distance already captured today;
- dispatch promise/first-opening acknowledgement already represented by `deliver_at_opening`.

A Store FK may remain for authorization and navigation while the Store exists, but it must not be used to render historical identity or calculate historical charges.

### 3.3 OrderItem snapshot

At order placement, capture:
- product display name;
- brand/manufacturer and model/variant descriptors where available;
- selected Variant and package/offer description as shown to customer;
- SKU/GTIN as informational historical identifiers, where applicable;
- canonical SaleUnit code and display label;
- ordered quantity with decimal precision appropriate to SaleUnit;
- package quantity and conversion factor when a CommercialPackage is sold;
- unit price, line subtotal, discount allocation, tax allocation (if applicable), line total;
- relevant product image reference/snapshot policy;
- source Product/Variant/StoreProduct/StoreOffer identifiers for traceability.

The financial values and textual identity snapshot are authoritative for the historical order. A live Catalog reference is traceability only.

### 3.4 Immutable financial arithmetic

- Use a single canonical monetary currency and explicitly document Toman/Rial conversion boundaries.
- Store quantity as Decimal in canonical SaleUnit; never use integer quantity for kg/L if fractional sales are supported.
- Store unit price and line total with a defined precision and rounding rule.
- Persist line totals and order-level totals at placement. Recalculation for display must reproduce persisted totals exactly.
- Later price, package, offer, tax, or delivery-fee changes must not alter a placed Order.
- Payment attempts, captures, refunds, chargebacks, and settlement should be separate append-only financial records; do not overload `Order.paid`.

## 4. Referential integrity and deletion policy

Recommended target behavior:
- `Order.user`: `SET_NULL` (or a pseudonymized customer reference) after account deletion, while retaining legally required order snapshots.
- `VendorOrder.order`: parent Order must be retained; physical deletion blocked.
- `VendorOrder.store`: `PROTECT` while referenced by history; alternatively nullable only if Store deletion is a supported operation and snapshots fully preserve history. Prefer PROTECT.
- `OrderItem.vendor_order`: physical deletion of a historical line blocked.
- `OrderItem` Catalog/commerce references: `PROTECT` or nullable reference with immutable snapshots; never CASCADE historical line deletion from Product/Variant/Offer deletion.
- `VendorOrderStatusLog.vendor_order`: PROTECT through retention lifecycle; status logs are not removed when a Store or Product is deactivated.
- Payment/refund/return/inventory movement source records: PROTECT or immutable reference strategy; no cascading destruction of financial history.

Application-level protections:
- Disable ordinary delete in Django Admin for Order, VendorOrder, OrderItem, status logs, payment/refund, return, and inventory movement.
- Do not expose seller/customer delete endpoints for historical records.
- Use lifecycle statuses (cancelled, closed, archived, anonymized) instead of physical deletion.
- Record privileged retention/anonymization actions in an audit trail.
- Define controlled retention and PII anonymization separately; preserve non-PII financial evidence where legally required.
- Database constraints and service-layer checks must agree. Admin-only UI restrictions are insufficient.

## 5. Legacy migration strategy

### Phase A — Freeze and inventory
1. Take and verify a backup of the isolated target DB.
2. Record counts and FK integrity for Orders, VendorOrders, OrderItems, logs, Users, Stores, Products.
3. Identify any legacy rows with missing references before changing FK behavior.
4. Preserve the original primary keys in explicit legacy source ID columns or mapping tables.

### Phase B — Add snapshots without breaking checkout
1. Add nullable snapshot fields / snapshot JSON with a versioned schema, plus normalized columns for frequently queried values.
2. Keep old FKs and checkout behavior temporarily.
3. Backfill only what can be supported from current records.
4. For each backfilled field, record provenance: `captured_at_checkout`, `reconstructed_from_current_record`, or `unknown`.
5. Never label a reconstructed current Product/Store value as an exact historical snapshot.
6. Validate that every existing OrderItem has a snapshot record or an explicit unknown state.

### Phase C — New order writes
1. Change checkout service to create the complete snapshots atomically with Order/VendorOrder/OrderItem.
2. Revalidate prices, active eligibility, inventory, and Store/Vendor state at the transaction boundary.
3. Persist exact totals and currency/unit rules.
4. Add tests proving that later edits/deactivation do not change historical display or totals.

### Phase D — Protect and cut over
1. Add PROTECT/SET_NULL semantics in staged migrations after orphan checks.
2. Disable admin deletion and remove cascade deletion paths.
3. Reconcile all old and new orders.
4. Remove runtime dependence on mutable Product/Store fields for historical display.
5. Only then migrate OrderItem references from legacy Product to StoreProduct/StoreOffer/Catalog identifiers.
6. Keep a reversible mapping ledger until all references and reports are validated.

## 6. Backfill rules for current pm_dev sample

Observed:
- 1 paid Order; 1 VendorOrder; 2 OrderItems.
- Order currently contains copied customer/contact/address fields and delivery coordinates where provided.
- VendorOrder currently contains Store FK, status, delivery fee, delivery distance, and deliver-at-opening flag.
- OrderItems currently contain Product FK, price, and integer quantity.
- Both current Product references resolve; effective legacy unit is kg; quantities are 5 and 3.

Safe backfill:
- Copy current Order fields as existing order-time fields (their checkout path writes them at order creation).
- Treat OrderItem price and quantity as captured-at-checkout because checkout explicitly writes the cart's database price and quantity.
- Treat VendorOrder delivery fee/distance and deliver-at-opening as captured-at-checkout because checkout computes and writes them during order creation.
- Treat Product name/category-derived unit and Store name/address as reconstructed from current live records unless a historical snapshot or audit event proves otherwise.
- Record the provenance distinction. Do not silently claim exact historical product/store snapshots.

## 6.1 Exact observed source snapshot from sections 18–20

The complete read-only audit of isolated `pm_dev` established these exact values for the one observed Order:

| Source component | Captured value | Provenance |
|---|---:|---|
| OrderItem 1 unit price | 150,000 Toman | Captured on OrderItem |
| OrderItem 1 quantity | 5 legacy integer units | Captured on OrderItem; physical unit meaning unverified |
| OrderItem 1 line total | 750,000 Toman | Derived from captured price × quantity |
| OrderItem 2 unit price | 80,000 Toman | Captured on OrderItem |
| OrderItem 2 quantity | 3 legacy integer units | Captured on OrderItem; physical unit meaning unverified |
| OrderItem 2 line total | 240,000 Toman | Derived from captured price × quantity |
| Merchandise subtotal | 990,000 Toman | Derived from captured OrderItem lines |
| VendorOrder delivery fee | 51,500 Toman | Captured on VendorOrder |
| VendorOrder delivery distance | 1.13 km | Captured on VendorOrder |
| Deliver at opening | true | Captured on VendorOrder |
| VendorOrder / parent Order total | 1,041,500 Toman | Derived from captured line values + captured delivery fee |
| Parent Order paid | true | Captured legacy state |

The legacy schema does not persist a separate immutable parent grand-total field. Therefore the derived 1,041,500 Toman total must be represented as a calculated/reconciled snapshot with explicit derivation provenance, not mislabeled as a raw stored field. Preserve source line prices, quantities, delivery fee, distance, and operational flag independently.

The observed status history contains one transition for VendorOrder 1: `pending → processing` at `2026-11-17 17:20:27.924987+03:30`. A changed-by FK reference exists, but actor identity was not selected in the audit. This one-row sample does not establish complete history in other environments.

## 7. Acceptance tests

- Deleting a User does not cascade-delete Order history.
- Deleting a Store referenced by VendorOrder is blocked.
- Deleting/deactivating a Product or Catalog entity does not remove OrderItems or alter order display.
- Historical order page renders from snapshots even when live Product/Store records are renamed or unavailable.
- Historical totals remain identical after live prices, package definitions, delivery settings, or Catalog attributes change.
- Order and VendorOrder deletion is blocked in admin and service layer.
- Backfill provenance is explicit for each reconstructed field.
- Currency, quantity, unit conversion, and rounding tests cover fractional units.
- Payment/refund/return records remain linked and immutable through account and catalog lifecycle operations.

## 8. Policy and legal items requiring jurisdiction-specific verification

- Exact legal retention period and anonymization rules for customer PII.
- Whether customer account deletion triggers pseudonymization or selective erasure.
- Whether Store deletion is ever allowed or only permanent closure.
- Whether historical images are copied, version-pinned, or retained through immutable media assets.
- Final payment/refund/settlement schema.
- Final order status and return/refusal domain model.

No implementation or migration is authorized by this design.


## 9. Approved normalized snapshot implementation contract

Use dedicated immutable one-to-one snapshot records rather than relying on mutable display columns or one opaque JSON blob:

### OrderSnapshot (one-to-one with Order)
- schema_version, captured_at, provenance;
- customer name/phone snapshot, address title/text, city/province/postal code when supplied, latitude/longitude;
- currency identity IRR plus explicit amount denomination TOMAN, item subtotal, delivery total, discount total, tax total, grand total;
- total derivation version and reconciliation state;
- PII retention/anonymization classification.

### VendorOrderSnapshot (one-to-one with VendorOrder)
- schema_version, captured_at, provenance;
- Store display name, public slug/reference, contact and dispatch address/location;
- delivery method (STORE_DELIVERY in v1), responsibility owner, fee payer/recipient;
- delivery fee, distance, fee-calculation inputs/version, deliver_at_opening, promised dispatch window if one exists;
- delivery completion evidence reference and timestamps are appended as Shipment/DeliveryEvent records, not retroactively inserted into checkout facts.

### OrderItemSnapshot (one-to-one with OrderItem)
- schema_version, captured_at, provenance;
- product display title and description snapshot;
- brand/model/variant descriptors only when known;
- canonical SaleUnit code/label and quantity Decimal(18,6);
- package display and conversion factor/revision if a package was selected;
- unit price in integer Toman, gross line total, discount allocation, tax allocation, net line total; explicit amount denomination TOMAN;
- Store SKU/GTIN only if actually captured at checkout;
- media asset/version reference under a retention-safe policy;
- source Catalog/Commerce/legacy IDs for traceability.

### Provenance contract
Each field (not only the whole snapshot) carries one of:
- CAPTURED_AT_CHECKOUT
- RECONSTRUCTED_FROM_CURRENT_SOURCE
- RECONSTRUCTED_FROM_AUDIT_EVENT
- DERIVED_FROM_CAPTURED_COMPONENTS
- UNKNOWN

A single snapshot may contain fields with different provenance. Do not use one coarse provenance value to overstate certainty.

### Legacy sample handling
- Existing OrderItem.price and quantity are CAPTURED_AT_CHECKOUT. The quantity's physical unit remains UNKNOWN until reviewed.
- VendorOrder.delivery_fee, delivery_distance_km, and deliver_at_opening are CAPTURED_AT_CHECKOUT.
- The 1,041,500 Toman parent total is DERIVED_FROM_CAPTURED_COMPONENTS, not a raw stored historical total.
- Product title/description/category/unit and Store display/address are RECONSTRUCTED_FROM_CURRENT_SOURCE unless independent historical evidence exists.
- The single status-log row is RECONSTRUCTED_FROM_AUDIT_EVENT and is not proof of a complete lifecycle.
- Existing customer fields stored on Order were written at checkout and can be copied as checkout-time values; apply retention and access controls.

### PII policy
Keep financial and non-PII order evidence for the legally required business-record period. Retain customer PII only as long as necessary/legally required; controlled anonymization must preserve non-PII order totals, line values, and accounting traceability. Exact retention duration is a compliance parameter, not a hard-coded architectural constant. No deletion may cascade into financial/order history.


## 10. Multi-Store cancellation snapshot rule

Cancellation state and refund allocation are scoped to VendorOrder. A customer may request cancellation of one VendorOrder while it is PENDING. The parent Order may be cancelled only while all child VendorOrders are PENDING. A sibling Store entering PROCESSING does not silently change the other VendorOrder's status. After PROCESSING, requests require support/Vendor review; after dispatch, the return/receipt/inspection workflow governs stock. The parent Payment remains a single payment record with per-VendorOrder allocations and explicit partial refund records.


## 11. Legacy snapshot field-level mapping and backfill protocol

### 11.1 Source field mapping and certainty

| Target snapshot field / fact | Legacy source | Classification | Backfill rule |
|---|---|---|---|
| OrderItem unit price | `OrderItem.price` | CAPTURED_AT_CHECKOUT | Copy exact integer Toman; never replace with current Product.price |
| OrderItem quantity | `OrderItem.quantity` | CAPTURED_AT_CHECKOUT (numeric value only) | Preserve exact integer; physical SaleUnit is UNKNOWN until independently evidenced |
| OrderItem line total | price × quantity | DERIVED_FROM_CAPTURED_COMPONENTS | Recompute using integer arithmetic and record derivation version |
| Order merchandise subtotal | sum of captured lines | DERIVED_FROM_CAPTURED_COMPONENTS | Store computed value and source OrderItem IDs |
| VendorOrder delivery fee | `VendorOrder.delivery_fee` | CAPTURED_AT_CHECKOUT | Copy exact integer Toman |
| VendorOrder distance | `VendorOrder.delivery_distance` | CAPTURED_AT_CHECKOUT | Copy exact numeric value/unit; preserve source precision |
| `deliver_at_opening` | `VendorOrder.deliver_at_opening` | CAPTURED_AT_CHECKOUT | Preserve as operational choice; never infer a delivery timestamp |
| VendorOrder total | line subtotal + delivery fee (and any other explicitly captured components) | DERIVED_FROM_CAPTURED_COMPONENTS | Record formula/version and source component IDs |
| Parent Order total | aggregate child VendorOrder totals | DERIVED_FROM_CAPTURED_COMPONENTS | Not a persisted legacy grand-total; do not label as captured |
| Order paid flag | `Order.paid` | CAPTURED_AT_CHECKOUT / current persisted payment state | Copy raw flag; payment-provider verification evidence is absent |
| VendorOrder current status | `VendorOrder.status` | CURRENT_SOURCE_STATE | Copy with provenance; not necessarily a complete lifecycle |
| Status transition | `VendorOrderStatusLog` | RECONSTRUCTED_FROM_AUDIT_EVENT | Preserve observed event; do not claim full event history |
| Product title/description/category/unit | current `Product` and `Category` | RECONSTRUCTED_FROM_CURRENT_SOURCE | Store separately as current listing reconstruction; never call it checkout snapshot |
| Store name/address/phone | current `Store` | RECONSTRUCTED_FROM_CURRENT_SOURCE | Only use as current reconstruction if no historical snapshot exists |
| Customer/address fields on Order | legacy Order columns | CAPTURED_AT_CHECKOUT | Copy under PII retention/access controls |
| Product image | current ImageField storage name/file | RECONSTRUCTED_FROM_CURRENT_SOURCE | Preserve path as source reference; bytes/rights/checkout-time use remain unverified |

For the audited sample, OrderItem line values are 750,000 and 240,000 Toman; captured merchandise subtotal 990,000; captured delivery fee 51,500; derived VendorOrder/parent total 1,041,500 Toman. Historical quantities 5 and 3 remain physical-unit UNKNOWN. The current Product descriptions and images are not part of the verified checkout snapshot.

### 11.2 Idempotent migration ledger

Create a dedicated `LegacyMigrationBatch` and `LegacyRowMigration` control ledger before any data backfill.

Minimum batch fields:
- batch UUID, source database identifier, source schema/revision fingerprint, started/completed timestamps, operator, dry-run flag, code version, status;
- deterministic source snapshot checksum and expected source row counts/totals;
- target schema version, reconciliation summary, error summary.

Minimum row ledger fields:
- source app/model/table, source primary key, immutable source fingerprint/checksum, source modified/created timestamp where available;
- migration operation and mapping version;
- status: DISCOVERED, REVIEW_REQUIRED, BLOCKED, READY, PROCESSING, MIGRATED, VERIFIED, FAILED;
- target entity type/PK references, per-row provenance, error code/detail, attempt count, processed timestamp;
- unique constraint on (batch-independent source system, source table, source PK, migration operation/version) to prevent duplicate creation across retries.

Never use a mutable display name or title as the idempotency key. Recompute source fingerprints on retry; if the source row changed after review, mark STALE_SOURCE and require review rather than silently reusing the old approval.

### 11.3 Transaction, ordering, and retry rules

- First run a read-only dry-run that writes no target business rows; emit proposed mapping, provenance, all conflicts, and source/target arithmetic.
- Execute one aggregate Order transaction for OrderSnapshot, VendorOrderSnapshot, OrderItemSnapshot, and source links. Lock parent Order first, then VendorOrders sorted by PK, then OrderItems sorted by PK; keep this lock order consistent in checkout/refund paths.
- For Product/StoreProduct/Offer/Inventory, lock the source Product row, then target identity/mapping rows in deterministic PK order; unique constraints remain the final race guard.
- Commit target rows and row-ledger status in the same database transaction. A crash must leave either the complete aggregate or a retryable non-MIGRATED ledger state, never a half-snapshotted Order.
- On retry, verify the existing target references and checksums; if they match, mark VERIFIED without creating duplicate rows. If they differ, stop with CONFLICT; never overwrite silently.
- Inventory opening balance must be represented by one immutable opening movement with a unique source event key. Replaying the batch must not duplicate the movement or balance.
- Keep legacy source rows untouched throughout expand/backfill/verification. Contract/drop is a separate later migration after dependency search, acceptance tests, restore drill, and explicit release gate.

### 11.4 Reconciliation gates

Before and after each batch compare:
- source row count by table and target count by entity type;
- source PK coverage: each eligible source row has exactly one terminal ledger outcome;
- duplicate/missing source mappings and target FK integrity;
- captured OrderItem prices/quantities and computed line totals;
- per-Order merchandise subtotal, per-VendorOrder delivery fee, and derived totals;
- exact source stock vs approved Decimal-converted target opening balance;
- InventoryMovement count and unique source-event keys;
- snapshot provenance counts by provenance class;
- unresolved/blocked/error rows, all of which must be explicitly accounted for.

Any unexplained difference, stale source fingerprint, unknown unit conversion, orphan, or duplicate idempotency key stops the batch. No automatic unit conversion is allowed for the four audited Products until their actual sale basis is confirmed.
