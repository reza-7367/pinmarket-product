# PinMarket — Pre-Migration Code Audit Findings

**Repository:** `reza-bagheri66/PM`  
**Inspected ref:** `main` at the time of review (2026-11-18)  
**Scope:** Read-only source inspection of current Django models, migrations, admin, cart, and order services.  
**Status:** Findings are code-level observations. Database row counts and actual data consistency remain unverified until the read-only audit is run against the isolated `pm_dev` database.

> No code, migration, database, or production data was changed during this audit.

---

## 1. Critical findings

### AUD-001 — Store ownership migration has no in-migration data transfer

**Evidence:**
- `stores/migrations/0008_remove_store_owner_vendor_store_vendor.py`
- `stores/migrations/0009_alter_store_vendor.py`

Migration 0008 removes `Store.owner`, creates `Vendor`, and adds nullable `Store.vendor`. It contains no `RunPython` operation transferring the old owner to Vendor and/or OWNER membership. Migration 0009 makes `Store.vendor` non-nullable.

**Risk:** The migration history itself does not prove how historical Store ownership was preserved. This may be harmless if the migration ran on an empty database or if a separately documented transfer occurred, but it is a data-lineage gap until verified.

**Required verification:** Run the read-only ownership consistency queries in `LEGACY_DATA_AUDIT_READ_ONLY.sql`. Compare Store.vendor.user with exactly one active OWNER membership. If a pre-0008 backup exists, compare the original Store.owner mapping with the current Vendor and membership mapping. Do not reconstruct historical ownership by guesswork.

### AUD-002 — Order history is vulnerable to cascading deletion

**Evidence:**
- `orders/models.py`: `Order.user` uses CASCADE.
- `orders/models.py`: `VendorOrder.store` uses CASCADE.
- `orders/models.py`: `OrderItem.product` uses CASCADE.
- `orders/models.py`: `VendorOrderStatusLog.vendor_order` uses CASCADE.

**Risk:** Deleting a user, store, product, or parent order can remove records needed to preserve transaction history. Current Order has customer/contact/address fields, but OrderItem stores only a live Product FK, price, and integer quantity; VendorOrder has a live Store FK and delivery data but no complete immutable Store snapshot.

**Required target:** Immutable Order, VendorOrder, and OrderItem snapshots must be sufficient to render and financially reconstruct historical transactions without reading mutable Catalog/Commerce rows. Live FKs may remain nullable for navigation but must not be the historical source of truth. Deletion/retention policies must be designed before any Catalog migration or deletion feature.

### AUD-003 — Shipped VendorOrder can be cancelled and stock is restored automatically

**Evidence:** `orders/models.py`, `VendorOrder.ALLOWED_TRANSITIONS` and `VendorOrder.change_status()`.

The current code allows `shipped -> cancelled`. For any paid cancellation, `change_status()` restores the entire OrderItem quantity to legacy Product.stock without distinguishing pre-dispatch cancellation from post-dispatch return/inspection.

**Risk:** Stock can be made sellable while the goods are still with a courier/customer or have not been inspected.

**Approved target:** Paid cancellation may restore stock only before dispatch. After dispatch, a cancellation request alone must not restock. A return must be received and inspected; only the saleable returned quantity is restored. The correction belongs in the Orders/Inventory workstream and needs regression + concurrency tests.

---

## 2. Legacy Catalog/Commerce coupling

### AUD-004 — Legacy Product combines catalog identity and store offer

**Evidence:** `stores/models.py`, `Product`.

The current Product contains:
- `store` FK with CASCADE;
- nullable `category` FK with SET_NULL;
- `name`, `description`;
- `price` as whole-Toman Decimal;
- `stock` as PositiveIntegerField;
- one optional `image`;
- `is_active`;
- `created_at`.

This confirms that the current model is a store-owned listing, not the target canonical Catalog Product. The target migration must separate canonical Product/Model/Variant from StoreProduct/StoreOffer/Inventory.

### AUD-005 — Sale unit is inherited from Category and missing Category silently means "عدد"

**Evidence:** `stores/models.py`, `Category.unit` and `Product.unit`.

Category stores one free-form choice-based unit for all products in that category. Product.unit returns `"عدد"` when Category is missing.

**Risk:** The fallback is a presentation/code default, not reliable evidence of the actual historical sale basis. A Product with no Category or an unsuitable category unit must be reviewed; its stock and order quantities must not be automatically interpreted as pieces.

**Required target:** ProductVariant has exactly one SaleUnit. Inventory and order quantities use Decimal precision. Unit conversion must be explicit and dimensionally valid.

### AUD-006 — Product admin does not explicitly disable physical deletion

**Evidence:** `stores/admin.py`, `ProductAdmin`.

ProductAdmin defines list display, filters, and search, but does not override deletion permission or the bulk delete action. This does not match the intended policy that catalog/product history is deactivated or retired rather than physically deleted.

**Required target:** Remove destructive admin actions for historical entities and enforce soft deactivation/retirement through authorized services. Do not rely on UI-only hiding; protect at service/database level as appropriate.

---

## 3. Cart and payment migration dependencies

### AUD-007 — Cart is tied to the legacy Product and integer quantity

**Evidence:** `cart/models.py`.

- Cart.user is a ForeignKey, not OneToOne.
- CartItem.product points directly to legacy Product with CASCADE.
- CartItem.quantity is PositiveIntegerField.
- Total price is calculated from the live Product.price.

**Target:** Cart lines must reference the StoreProduct/StoreOffer context and use Decimal quantity. Checkout must revalidate offer, price, Catalog lifecycle, Store eligibility, quantity rules, and shared Inventory. A changed price must be shown and explicitly confirmed, not silently accepted.

### AUD-008 — Existing payment finalization has useful invariants that must be preserved

**Evidence:** `orders/services.py`, `finalize_payment()`.

The current service uses a transaction, locks the parent Order and VendorOrders, checks all lines/stores/products before deduction, locks Stores and Products in sorted order, performs all-or-nothing stock deductions, and is idempotent once the Order is marked paid.

**Preservation requirement:** Retain the all-or-nothing, deterministic-lock-order, and idempotency guarantees when moving from Product.stock to Inventory/InventoryMovement. The new service must additionally create one immutable movement per stock effect in the same transaction.

---

## 4. Evidence matrix and migration gates

| Area | Source-level status | Required next evidence |
|---|---|---|
| Legacy Product shape | Verified in code | Data counts, units, duplicates, image ownership |
| Category/unit behavior | Verified in code | Products by Category/unit; missing Category report |
| Store ownership | Migration gap verified | Current Vendor/OWNER consistency; compare pre-0008 backup |
| Order snapshots | Incomplete in code | Counts of paid/unpaid orders and historical lines; snapshot coverage |
| Cascade risk | Verified in model declarations | Data retention policy and safe FK migration plan |
| Shipped cancellation/restock | Unsafe legacy behavior verified | Regression tests and controlled Orders fix |
| Cart | Legacy Product/integer quantity verified | Cart contents and migration/expiry policy |
| Payment finalization | Existing transactional behavior verified | Regression/concurrency tests before service replacement |
| Test status | Conflicting historical reports | Run output from the isolated PM environment; do not assume either report is current |

## 5. Required sequence

1. Run `LEGACY_DATA_AUDIT_READ_ONLY.sql` only against isolated `pm_dev`.
2. Compare current ownership with the pre-0008 backup where available.
3. Produce a row-level Product mapping ledger and mark ambiguous unit/category/name cases for review.
4. Design and test Order snapshots and retention before destructive FK or Product changes.
5. Correct the shipped-cancellation/restock defect in a separately scoped Orders task.
6. Build Catalog/Commerce in expand/backfill/validate/cutover stages.
7. Preserve the existing all-or-nothing payment finalization behavior and add InventoryMovement atomically.
8. Retire legacy Product only after every dependent path and historical record has passed reconciliation.

No implementation or destructive migration is authorized by this report.
