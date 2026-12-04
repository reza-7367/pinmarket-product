# PinMarket — Legacy Data Audit Results

**Database:** isolated `pm_dev`  
**Execution:** 2026-11-18 (local environment)  
**Script:** `LEGACY_DATA_AUDIT_READ_ONLY.sql`  
**Transaction:** `BEGIN TRANSACTION READ ONLY` ... `ROLLBACK`  
**Status:** Executed successfully; no data was modified.

> This report records observed data only. It does not authorize automatic matching, unit conversion, deletion, or migration.

## 1. Record counts

| Table | Rows |
|---|---:|
| stores_store | 7 |
| stores_vendor | 3 |
| stores_storemembership | 9 |
| stores_category | 3 |
| stores_product | 4 |
| cart_cart | 7 |
| cart_cartitem | 0 |
| orders_order | 1 |
| orders_vendororder | 1 |
| orders_orderitem | 2 |

## 2. Legacy Product and unit profile

All 4 Products have a Category and are active with positive stock.

| Category | Effective legacy unit | Products | Total integer stock |
|---|---|---:|---:|
| میوه جات | کیلوگرم | 2 | 195 |
| سبزیجات | کیلوگرم | 1 | 197 |
| اسباب بازی ها | عدد | 1 | 50 |
| **Total** | | **4** | **442** |

All 4 Products belong to Store ID 4. The other 6 Stores currently have no Product rows. No exact normalized-name duplicate groups across Stores were found.

The no-category query returned zero for all four measures: Products without Category, such Products with positive stock, order-referenced Products without Category, and cart-referenced Products without Category. This means the missing-category fallback does not affect the current four Product rows; it remains a risk for future/other datasets and must not be treated as a valid unit inference.

## 3. Store, Vendor, and ownership consistency

The ownership consistency query returned **zero inconsistent Stores**. Its HAVING clause selects only Stores that do not have exactly one active OWNER membership matching the user linked to the Store's Vendor. Therefore, all 7 Stores passed this specific consistency check.

Vendor status profile:

| Vendor ID | Vendor active | Total Stores | Active Stores |
|---:|---|---:|---:|
| 2 | No | 1 | 1 |
| 3 | No | 3 | 3 |
| 4 | No | 3 | 3 |

All 3 Vendor records are inactive while all 7 associated Stores are active. This is a state-alignment question, not proof by itself of invalid ownership or invalid data. Before cutover, inspect the business meaning and enforcement of `Vendor.is_active` versus `Store.is_active`, including checkout, store discovery, and management permissions. Do not bulk-activate or deactivate either entity based only on this report.

The query found no Vendor without a Store.

## 4. Orders and historical quantities

There is one Order, paid, created at `2026-11-15 01:40:46.18011+03:30`. It has one VendorOrder with status `processing`.

The two OrderItems both resolve to the legacy unit `کیلوگرم`:
- total historical integer quantity: 8
- individual quantities: 5 and 3
- unit prices observed: 80,000 to 150,000 Toman

Both referenced Products are active and belong to Store 4:
- Product ID 2, Category 1 (میوه جات): quantity 5, current stock 95
- Product ID 4, Category 2 (سبزیجات): quantity 3, current stock 197

These rows show that current referenced Products have category-derived unit metadata. They do not independently prove that historical Product names, units, prices, or other mutable fields are an exact snapshot of what the customer saw at purchase time. Order snapshot and provenance requirements remain mandatory.

## 5. Cart

There are 7 Cart rows and zero CartItem rows. No active cart-line quantity needs to be migrated from this snapshot. Cart's model-level dependency on legacy Product and integer quantity still needs to be replaced in the target design.

## 6. Integrity checks

All four reported orphan checks returned zero:
- Products without Store
- OrderItems without Product
- VendorOrders without Store
- VendorOrders without parent Order

No active Products were found in inactive Stores.

## 7. Migration implications and gates

1. **Ownership:** current Vendor.user ↔ active OWNER membership consistency passed for all 7 Stores. Historical lineage still requires comparison with a pre-`0008` backup if one is available.
2. **Vendor/Store status:** resolve the intended semantics of inactive Vendor + active Store before defining eligibility rules or migrating status values.
3. **Catalog mapping:** only 4 legacy Products exist in this snapshot; retain a one-to-one source-row ledger. Do not infer Catalog identity solely from names or Category.
4. **Units:** current four Products have Category-derived units, but the migration must explicitly map each to a SaleUnit. Do not treat integer stock/order quantity as proof that fractional sales are impossible.
5. **Orders:** preserve both OrderItems and their historical price/quantity; create immutable snapshots with explicit provenance. Do not reconstruct historical fields from mutable current Product/Store rows without marking them as reconstructed.
6. **Cart:** current CartItems are empty, but preserve Cart account/session semantics as part of the Cart redesign.
7. **Scope:** this dataset is very small and may be a development fixture. It is not evidence of production-scale cardinality, edge-case coverage, or the absence of risks in other environments.

## 8. Follow-up audit completion

The exact row-level Product and Store/Vendor queries were subsequently executed successfully. Their observed outputs and migration implications are recorded in Sections 9–11 below. The initial audit's original Sections 1–7 remain unchanged as the aggregate findings.

## 9. Exact Product row output (follow-up sections 16)

| Product ID | Store | Category | Title | Unit hint | Price Toman | Stock | Order refs / qty | Cart refs | Image |
|---:|---:|---|---|---|---:|---:|---:|---:|---|
| 1 | 4 | 1 / میوه جات | گوجه فرنگی | کیلوگرم | 50,000 | 100 | 0 / 0 | 0 | Yes |
| 2 | 4 | 1 / میوه جات | سیب زرد | کیلوگرم | 150,000 | 95 | 1 / 5 | 0 | Yes |
| 3 | 4 | 3 / اسباب بازی ها | فیگور اکشن کریستیانو رونالدو CR7 | عدد | 1,500,000 | 50 | 0 / 0 | 0 | Yes |
| 4 | 4 | 2 / سبزیجات | سیب زمینی | کیلوگرم | 80,000 | 197 | 1 / 3 | 0 | Yes |

All four are active. Description lengths are 23, 21, 41, and 17 characters respectively. Creation timestamps were returned by the query and are recorded in the mapping specification. Description contents and image paths were intentionally not exposed by this audit.

**Important:** Category unit remains a legacy hint, not independent proof of physical sale semantics. No Catalog identity match, unit conversion, package factor, or media promotion has been approved.

## 10. Exact Store/Vendor lifecycle matrix (follow-up section 17)

| Store ID | Vendor ID | Store | Store active | Store open | Vendor active | Active OWNER count | Vendor user matches active OWNER |
|---:|---:|---|---|---|---|---:|---|
| 3 | 2 | سوپر مارکت سانیار | Yes | Yes | No | 1 | Yes |
| 4 | 3 | رضا مارکت | Yes | Yes | No | 1 | Yes |
| 5 | 4 | سوپر مارکت پندار | Yes | Yes | No | 1 | Yes |
| 6 | 3 | سوپر مارکت رضا | Yes | Yes | No | 1 | Yes |
| 7 | 3 | رضا مارکت شعبه 2 | Yes | Yes | No | 1 | Yes |
| 8 | 4 | پندار مارکت شعبه دوم | Yes | Yes | No | 1 | Yes |
| 9 | 4 | پندار فوتبالی | Yes | Yes | No | 1 | Yes |

All 7 Store rows have exactly one active OWNER matching the Vendor-linked user. All Stores are active and open; all 3 Vendor rows are inactive. This confirms the state mismatch but does not reveal whether Vendor inactive means unverified, suspended, legacy default, or unused. No automatic status correction is safe.

## 11. Execution completion and safety

- Follow-up sections 16 and 17 were executed against isolated `pm_dev`.
- The SQL session returned `ROLLBACK`.
- The entire audit was read-only; no rows, schema, or sequences were changed.
- The original project and `pinmarket_local_dev` were not accessed or modified.
- Exact row-level mapping is now evidence-backed, but every row remains `UNREVIEWED`.


## 12. Exact OrderItem and status-history results (follow-up sections 18–19)

Two additional non-PII SELECT sections were added after reviewing the source OrderItem schema:

- Section 18 prints each exact legacy OrderItem ID, VendorOrder/Order IDs, Store, current VendorOrder status, parent payment flag/time, Product ID, current Product title and Category unit hint, captured OrderItem unit price, captured integer quantity, and line total.
- Section 19 prints the VendorOrder status transition log with timestamps and only a Boolean indicating whether an actor reference exists; no actor/user identifiers or customer data are selected.

Both queries were executed successfully against isolated `pm_dev`; the session ended with `ROLLBACK`.

### Exact captured order lines

| OrderItem ID | VendorOrder ID | Order ID | Store ID | Product ID | Captured unit price (Toman) | Captured integer quantity | Captured line total (Toman) |
|---:|---:|---:|---:|---:|---:|---:|---:|
| 1 | 1 | 1 | 4 | 2 | 150,000 | 5 | 750,000 |
| 2 | 1 | 1 | 4 | 4 | 80,000 | 3 | 240,000 |

The captured merchandise subtotal is **990,000 Toman** (750,000 + 240,000). These line prices match the current Product prices in this one observed snapshot, but the migration must still use `OrderItem.price` as historical authority, never infer that equality in general.

### Exact status history

| Log ID | VendorOrder ID | From | To | Timestamp | Actor reference exists |
|---:|---:|---|---|---|---|
| 1 | 1 | pending | processing | 2026-11-17 17:20:27.924987+03:30 | Yes |

The parent Order is paid and was created at `2026-11-15 01:40:46.18011+03:30`; the VendorOrder currently remains `processing`. The observed transition occurred about 2 days and 15 hours after Order creation. The query did not expose actor identity. One status log is not proof of a complete audit history across all environments.

### Remaining historical evidence

- Exact per-line historical prices and quantities are now captured.
- Delivery fee, delivery distance, and `deliver_at_opening` values were not included in sections 18–19 and still need an exact non-PII query.
- Actual unit/package meaning of integer quantities remains unverified.
- Current Product/Category names are contextual references, not immutable checkout snapshots.


## 13. Delivery snapshot and total reconciliation query (pending)

SQL section 20 has been added to retrieve:
- exact `VendorOrder.delivery_fee` captured for each shipment;
- `delivery_distance_km`;
- `deliver_at_opening`;
- captured merchandise subtotal from `OrderItem.price × quantity`;
- derived VendorOrder and parent Order totals.

The current legacy Order model computes totals dynamically from VendorOrder and OrderItem rows; it does not persist a separate immutable grand-total field. Section 20 therefore derives the historic total from captured line prices/quantities and captured delivery fee. The parent-order query uses a pre-aggregated VendorOrder CTE, avoiding join multiplication and preserving equal delivery fees from different Stores. The query deliberately excludes customer names, phone, address, and coordinates.

**Important SQL review note:** when a parent Order has multiple VendorOrders, a plain join can multiply each VendorOrder delivery fee by the number of OrderItems. The parent-level query therefore needs a pre-aggregated per-VendorOrder CTE/subquery before summing delivery fees. Do not use a raw joined SUM(DISTINCT delivery_fee), because equal fees on different VendorOrders would be collapsed. The parent-total query is being corrected before execution.


## 14. Full current Product content and media storage names (section 21)

The user executed SQL section 21 against isolated `pm_dev`; it completed before the final ROLLBACK.

| Product ID | Exact current title | Current description | Image storage-relative name |
|---:|---|---|---|
| 1 | گوجهفرنگی | گوجه فرنگی تازه نوبرانه | `products/images.webp` |
| 2 | سیب زرد | سیب زرد تازه و یک دست | `products/imes.webp` |
| 3 | فیگور اکشن کریستیانو رونالدو CR7 | فیگور اکشن کریستیانو رونادو در ابعاد جدید | `products/12345.jpg` |
| 4 | سیب زمینی | سیب زمینی خیرآباد | `products/1212.webp` |

These are current listing values, not proven checkout-time snapshots. The SQL query did not read media bytes. Product 1 title has no space while its description does; Product 3 description misspells رونالدو as رونادو; Product 4 contains an unverified origin claim (خیرآباد). Treat these as listing-quality/evidence issues, not canonical Catalog facts.

## 15. Vendor/Store lifecycle provenance (section 22)

The user executed SQL section 22 against isolated `pm_dev`; it completed and the transaction ended with ROLLBACK.

| Vendor ID | Created at (+03:30) | Vendor active | Linked User active | Stores | Active Stores | Open Stores |
|---:|---|---:|---:|---:|---:|---:|
| 2 | 2026-11-13 13:04:51.369447 | No | Yes | 1 | 1 | 1 |
| 3 | 2026-11-13 14:30:44.804862 | No | Yes | 3 | 3 | 3 |
| 4 | 2026-11-13 14:50:19.952902 | No | Yes | 3 | 3 | 3 |

Source inspection confirms `Vendor.is_active` has `default=False`; the registration path uses `get_or_create` without explicitly setting it true. The Admin log query returned no Vendor records. This is consistent with all three Vendor flags remaining at their model default, rather than evidence of an explicit suspension. It does not rule out changes outside Django Admin; do not automatically activate them.

The Store Admin log contains change entries for Store IDs 3–9 with the field label `تایید شده توسط ادمین`, dated 2026-11-13 14:22 through 2026-11-14 12:56 (+03:30). Current `Store.is_active=true` is separately confirmed for all seven current Stores. The log's changed-field label does not disclose the old/new values, but corroborates that the approval field was edited in Admin. Store ID 2 has a deletion entry (`action_flag=3`), not a current Store row. Other log entries concern Store name/categories and do not establish lifecycle state.

**Interpretation:** the three legacy Vendor false flags are best treated as `LEGACY_STATE_UNRESOLVED` (likely default/uninitialized), not as target `SUSPENDED`. Store approval and operational opening are separately evidenced. No bulk status backfill is approved.
