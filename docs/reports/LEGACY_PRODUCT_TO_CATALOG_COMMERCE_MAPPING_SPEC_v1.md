# PinMarket — Legacy Product Mapping Ledger and Conversion Rules v1

**Status:** Mapping specification; SaleUnit evidence reviewed for all four rows; no Catalog/Commerce row-level mapping approved or migrated  
**Source database:** isolated `pm_dev` audit snapshot (2026-11-18)  
**Source model:** legacy `stores.Product`  
**Target domains:** Catalog + Commerce  
**Safety:** Documentation only. No application code, migration, schema, or database data changed.

## 1. Purpose and non-negotiable rules

This ledger defines how each legacy Product row is assessed and mapped into the target model. It is not a bulk-copy instruction.

1. Never assume one legacy Product row equals one globally unique Catalog Product. Legacy Product is store-owned and mixes catalog identity, offer, price, inventory, media, and availability.
2. Never merge products automatically based only on name similarity or category.
3. Preserve the original legacy Product primary key permanently in a mapping record.
4. Do not overwrite or delete legacy Product rows during migration.
5. Catalog identity and Commerce offer are separate: Catalog describes what the item is; Commerce describes how a particular Store sells it.
6. OrderItem history must remain linked to its original source row and immutable order snapshots.
7. No unit conversion may be inferred from category names or integer stock alone.
8. A mapping may remain unresolved; an explicit unresolved state is safer than a guessed mapping.

## 2. Observed source dataset

Read-only audit found:

| Source fact | Observed |
|---|---:|
| Legacy Product rows | 4 |
| Stores containing Products | 1 (Store ID 4) |
| Products with Category | 4 |
| Products without Category | 0 |
| Active Products | 4 |
| Products with positive stock | 4 |
| Exact normalized-name duplicate groups across Stores | 0 |
| OrderItems | 2 |
| Order-referenced Products | 2 (legacy IDs 2 and 4) |
| CartItems | 0 |
| Categories | 3 |

Category-derived units and stock:

| Legacy Category ID | Category | Effective unit | Product count | Total stock |
|---:|---|---|---:|---:|
| 1 | میوه جات | کیلوگرم | 2 | 195 |
| 2 | سبزیجات | کیلوگرم | 1 | 197 |
| 3 | اسباب بازی ها | عدد | 1 | 50 |

All four Products belong to Store ID 4. The order references Product ID 2 with quantity 5 and Product ID 4 with quantity 3; both currently resolve to kg categories. Their historical unit is not independently snapshotted by the legacy OrderItem schema.

This is a tiny development dataset, not evidence of production-scale behavior.

## 3. Target mapping shape

For each legacy Product row:

`Legacy Product`
→ one `LegacyProductMapping` record
→ a reviewed Catalog identity path:
  `Product → optional ProductModel → ProductVariant`
→ one `StoreProduct` for the source Store + selected ProductVariant
→ one or more `StoreOffer` rows as needed
→ `Inventory` for the StoreProduct
→ optional `CommercialPackage` for the offer's sale configuration.

### 3.1 LegacyProductMapping (migration control record)

Recommended fields:
- immutable source system key (e.g. `legacy_stores_product`);
- `legacy_product_id`;
- `legacy_store_id`;
- source row fingerprint/hash (excluding secrets and unnecessary PII);
- mapping status: `UNREVIEWED`, `MATCH_CANDIDATE`, `APPROVED_EXISTING_VARIANT`, `APPROVED_NEW_CATALOG_IDENTITY`, `BLOCKED_CONFLICT`, `MIGRATED`, `VERIFIED`;
- target Product ID, optional Model ID, Variant ID;
- target StoreProduct ID;
- target StoreOffer ID(s);
- target Inventory ID;
- approved SaleUnit ID;
- match evidence and confidence classification;
- reviewer/approver identities and timestamps;
- reason and audit/correlation ID;
- source snapshot and conversion report references.

Uniqueness:
- one mapping row per source system + legacy Product ID;
- a source Product maps to exactly one target StoreProduct; multiple source Product rows may converge on one StoreProduct only after an explicit consolidation decision proving they represent separate offers/packages for the same Store + Variant and after stock aggregation/reconciliation is approved. Never merge their stock automatically;
- do not allow one legacy row to map to multiple Catalog Variants unless an explicit split operation is approved and source semantics support it. A many-source-to-one-StoreProduct mapping requires its own reviewed consolidation record and distinct StoreOffer/package treatment for each source listing where needed.

### 3.2 Catalog identity decision

For each legacy row, reviewers decide:
- Is this an existing canonical Product identity?
- Does it require a ProductModel?
- Which exact ProductVariant describes the sold item?
- Is there enough evidence to reuse an existing Variant, or must a new Catalog identity be proposed?
- Is the current name merely a store-specific title rather than a canonical product name?

Evidence hierarchy:
1. valid GTIN tied to the exact canonical trade item;
2. manufacturer model/part code + brand;
3. brand + strong model/variant identity attributes;
4. structured identity attributes;
5. normalized name as weak evidence only.

No automatic merge. Ambiguous cases remain pending review. Category membership alone is not identity evidence.

## 4. Field-by-field source mapping

| Legacy Product field | Target | Rule |
|---|---|---|
| `id` | LegacyProductMapping source key | Preserve exactly; never reuse or discard |
| `store_id` | StoreProduct.store | Map through the same legacy Store identity; verify active/ownership state separately |
| `category_id` | Catalog Category candidate | Category is a taxonomy mapping candidate, not proof of Product identity; use reviewed category crosswalk |
| `name` | Catalog Product/Model/Variant candidate and StoreProduct.title | Treat as ambiguous. Preserve exact legacy title in StoreProduct snapshot; canonical Catalog name requires review |
| `description` | StoreProduct.description | Preserve as store-specific text unless reviewed as globally accurate canonical content |
| `price` | StoreOffer price | Preserve as current legacy offer price; currency explicitly Toman per current model |
| `stock` | Inventory opening balance | Decimal in target SaleUnit; map exact numeric value only when unit mapping is approved |
| `image` | StoreProduct media or reviewed Catalog media | Default to StoreProduct-owned media; do not promote to Catalog without rights/quality/identity review |
| `is_active` | StoreProduct/StoreOffer lifecycle | Preserve source flag; do not infer Catalog publication state |
| `created_at` | Legacy provenance | Preserve as source creation time, not target Catalog publication time |

Category fields:
- Legacy Category name/slug maps through an explicit Category crosswalk.
- Legacy Category.unit is only a source hint for current legacy quantity semantics.
- Do not directly use the old Category row as the new Taxonomy Category identity without reviewing hierarchy, scope, and category governance.
- StoreCategory (store business type) remains a separate domain and must not be mapped to Product Category.

## 5. SaleUnit and quantity conversion

Current observed legacy effective units, reconciled with live-site sale behavior:
- Product 1 (گوجه فرنگی): `kg` / کیلوگرم
- Product 2 (سیب زرد): `kg` / کیلوگرم
- Product 3 (فیگور رونالدو CR7): `count` / عدد
- Product 4 (سیب زمینی): `kg` / کیلوگرم

These are reviewed SaleUnit facts for the current listing behavior. They do not by themselves approve Catalog identity, package structure, historical OrderItem quantity semantics, or migration.

Target rules:
1. Each ProductVariant has exactly one SaleUnit.
2. The SaleUnit is chosen from the actual basis in which the item is sold, not inferred from the category label alone.
3. Legacy integer stock is copied as a Decimal opening balance only if the source unit is confirmed.
4. Legacy OrderItem integer quantity is copied as Decimal quantity only if the source unit is confirmed.
5. Do not multiply/divide kg, g, L, m, piece, pack, box, or bottle quantities without a reviewed conversion rule and evidence.
6. If legacy stock 197 means 197 kg, target Inventory opening balance is 197.000 kg; if it means 197 bags or packages, the mapping must instead identify the relevant package and conversion factor.
7. Storage precision is Decimal(18,6); each Variant revision defines minimum, maximum, and exact sale increment. SaleUnit controls dimensional compatibility, not a universal increment.
8. A ProductVariant with a different fundamental sale basis must be a separate Variant.

### 5.1 CommercialPackage

A default 1:1 CommercialPackage may be created only when the legacy price/stock semantics mean one unit of the selected SaleUnit per purchase unit. Do not create package factors from assumptions.

If one legacy cart/order unit meant a fixed package (e.g. a bottle or box), the conversion factor must be confirmed. If the package is a producer-defined canonical trade item with its own GTIN, represent it as VariantPackage and link the CommercialPackage appropriately.

## 6. Price and offer migration

- Legacy Product.price is Store-specific commercial price and maps to StoreOffer, not Catalog.
- Preserve integer Toman amount exactly as source; record currency code and explicit currency convention.
- Do not turn the legacy price into a Catalog attribute or ProductVariant property.
- The new offer must reference the StoreProduct for the mapped Variant.
- If there are multiple valid offers for the same StoreProduct, create only those supported by explicit source data; current legacy Product has only one price per row.
- StoreOffer status must respect both Store eligibility and Catalog publication state.
- No discount, tax, commission, or settlement data should be invented. Monetary amounts are integer Toman with explicit amount denomination TOMAN and currency identity IRR; do not multiply legacy Toman values by ten during migration.

## 7. Inventory migration

- Legacy Product.stock maps to Inventory opening balance in SaleUnit only after SaleUnit approval.
- Record an `OPENING_BALANCE` InventoryMovement with source legacy Product ID and migration batch ID.
- Never fabricate historical stock movement events from current stock and past orders; current stock alone does not reveal all prior receipts, sales, corrections, losses, or returns.
- Reconcile opening balance against current legacy stock exactly at cutover.
- Do not deduct historical OrderItems again: current legacy Product.stock already reflects the present balance and orders already deducted stock at payment.
- If historical stock arithmetic does not reconcile, stop and investigate; do not silently adjust the opening balance.

## 8. Order and Cart mapping

### Orders
- Keep each legacy Order, VendorOrder, and OrderItem as a historical record.
- Preserve original OrderItem Product ID through a source mapping reference.
- Backfill the Product display identity and Store details with explicit provenance:
  - `CAPTURED_AT_CHECKOUT` for fields actually stored by checkout (OrderItem price/quantity, VendorOrder delivery fee/distance);
  - `RECONSTRUCTED_FROM_CURRENT_SOURCE` for current Product/Store names, category-derived unit, or other mutable values;
  - `UNKNOWN` where the source no longer proves the value.
- Do not rewrite historical quantity or price during the Catalog migration.
- Do not attach a historical order line to a newly merged Variant in a way that changes historical display or financial interpretation.

### Cart
- Current snapshot has 7 Cart rows and zero CartItems.
- Preserve Cart account/session semantics, but do not create target CartItem rows from empty legacy carts.
- Target CartItem should reference StoreOffer/StoreProduct and a Decimal quantity with an explicit selected CommercialPackage where required.
- Cart price is revalidated from the current Offer at checkout; it is not an immutable financial record.
- Stale/inactive/unpublished offers must block checkout and require user resolution, not silently switch to another offer.

## 9. Row-level ledger template

The migration team must populate one row per legacy Product, with no guessed values:

| Field | Required |
|---|---|
| legacy_product_id | Yes |
| legacy_store_id | Yes |
| legacy_category_id | Yes |
| legacy_name_fingerprint | Yes |
| source_unit_hint | Yes |
| approved_sale_unit | Before migration |
| catalog_match_status | Yes |
| catalog_product_id | After match |
| catalog_model_id | If applicable |
| catalog_variant_id | Before migration |
| store_product_id | After creation |
| store_offer_id | After creation |
| inventory_id | After creation |
| commercial_package_factor | If package-based |
| source_stock | Yes |
| target_opening_balance | Before migration |
| order_reference_count | Yes |
| media_migration_status | Yes |
| reviewer | Before approval |
| approver | For sensitive identity/merge decisions |
| reason/evidence | Yes |
| migration_batch_id | At execution |
| verification_status | After reconciliation |

## 10. Stop conditions

Do not migrate a row if:
- category/unit is missing or conflicts with observed order usage;
- product identity match is ambiguous;
- two legacy rows appear to describe the same Store + Variant but conflict in price, title, or stock;
- package conversion is unknown;
- a target StoreProduct uniqueness conflict exists;
- an order reference cannot be preserved;
- stock opening balance cannot be reconciled;
- source media cannot be safely copied/referenced;
- the target Catalog Variant is not approved/published for commerce use.

Blocked rows remain in legacy state until resolved; no destructive cleanup.

## 11. Exact row-level source snapshot — mapping status remains unapproved

The follow-up SELECT sections 16–17 were executed successfully against isolated `pm_dev` on 2026-11-18. The script completed with `ROLLBACK`. The following are directly observed source values, not migration approvals.

| Legacy Product ID | Store ID | Category ID / name | Legacy title | Unit hint | Price (Toman) | Current stock | OrderItem refs / quantity | CartItem refs | Image |
|---:|---:|---|---|---|---:|---:|---:|---:|---|
| 1 | 4 | 1 / میوه جات | گوجه فرنگی | کیلوگرم | 50,000 | 100 | 0 / 0 | 0 | present |
| 2 | 4 | 1 / میوه جات | سیب زرد | کیلوگرم | 150,000 | 95 | 1 / 5 | 0 | present |
| 3 | 4 | 3 / اسباب بازی ها | فیگور اکشن کریستیانو رونالدو CR7 | عدد | 1,500,000 | 50 | 0 / 0 | 0 | present |
| 4 | 4 | 2 / سبزیجات | سیب زمینی | کیلوگرم | 80,000 | 197 | 1 / 3 | 0 | present |

Additional observed fields:
- All four rows are active.
- Description lengths are respectively 23, 21, 41, and 17 characters.
- Creation timestamps:
  - ID 1: `2026-11-13 15:39:59.19884+03:30`
  - ID 2: `2026-11-13 15:40:53.255754+03:30`
  - ID 3: `2026-11-13 15:41:57.245724+03:30`
  - ID 4: `2026-11-13 15:59:08.512701+03:30`
- IDs 2 and 4 are the only products referenced by the two existing OrderItems; the captured historical integer quantities are 5 and 3 respectively. Exact captured line prices are now verified by OrderItem: ID 1 is 150,000 Toman × 5 (750,000); ID 2 is 80,000 Toman × 3 (240,000). Always use OrderItem.price for historical financial facts, never current Product.price.
- The exact category-derived unit is a source hint only. No owner confirmation has yet established whether the integer quantities represent kg/pieces directly or whether a package convention existed.
- All four image fields are populated, but image ownership, license, quality, and canonical suitability have not been reviewed.
- Product descriptions were not selected, only their lengths; preserve the source descriptions at migration time through a controlled source snapshot, not from this audit output.

### Mapping ledger — all rows explicitly UNREVIEWED

| Legacy Product ID | Candidate Catalog identity | StoreProduct target | Offer price source | Stock source | Order history | Mapping state |
|---:|---|---|---:|---:|---|---|
| 1 | Not assessed | Store 4 + reviewed Variant | 50,000 Toman | 100 legacy integer units | No current OrderItem refs | UNREVIEWED |
| 2 | Not assessed | Store 4 + reviewed Variant | 150,000 Toman | 95 legacy integer units | OrderItem quantity 5 | UNREVIEWED |
| 3 | Not assessed | Store 4 + reviewed Variant | 1,500,000 Toman | 50 legacy integer units | No current OrderItem refs | UNREVIEWED |
| 4 | Not assessed | Store 4 + reviewed Variant | 80,000 Toman | 197 legacy integer units | OrderItem quantity 3 | UNREVIEWED |

No canonical Product/Model/Variant match, Category crosswalk, SaleUnit conversion, package factor, media promotion, or migration approval is established by this report. The four rows must be reviewed individually.

## 12. Execution and verification gates

Before any data migration:
1. Export exact Product/Category/Store/OrderItem source rows from isolated `pm_dev` to a controlled migration staging report.
2. Review the row-level ledger and category/unit crosswalk.
3. Approve Catalog identity matches separately from Commerce mapping.
4. Run a dry-run mapping that creates no target rows and reports every conflict.
5. Back up and test restore.
6. Execute idempotent, batch-tracked backfill in the isolated environment only.
7. Verify counts, source-target uniqueness, FK integrity, SaleUnit conversion, inventory opening balances, Order snapshots, and media.
8. Run targeted Catalog/Commerce/Order/Cart tests and full regression only after fixing known baseline failures.
9. Compare source and target financial/order totals exactly.
10. Keep legacy Product and mapping ledger until cutover acceptance is signed off.

No code, migration, or database change is authorized by this specification.


## 13. Historical OrderItem price evidence — verified

The source model stores `OrderItem.price` and `OrderItem.quantity` directly on the order line. These are the authoritative captured values for the legacy order line. The current `Product.price` is mutable and must not be used to reconstruct historical line price.

SQL audit section 18 was executed. OrderItem ID 1 references Product 2 and stores 150,000 Toman × quantity 5 = 750,000 Toman. OrderItem ID 2 references Product 4 and stores 80,000 Toman × quantity 3 = 240,000 Toman. The captured merchandise subtotal is 990,000 Toman. These values are historical line facts and remain authoritative even if current Product prices later change.


## 14. Status history evidence — verified

SQL audit section 19 returned one row: VendorOrder 1 transitioned from `pending` to `processing` at `2026-11-17 17:20:27.924987+03:30`; a changed_by reference exists, but the actor identity was deliberately not selected. Parent Order 1 is paid and was created at `2026-11-15 01:40:46.18011+03:30`; VendorOrder 1 currently remains processing.

This is the observed status history in this isolated snapshot only. Do not infer a complete event history for other environments.


## 15. Verified legacy shipment and parent-order financial snapshot

SQL audit section 20 was executed against isolated `pm_dev`; the transaction ended with `ROLLBACK`.

For VendorOrder 1 / Order 1 / Store 4:
- `deliver_at_opening = true`;
- captured delivery fee = 51,500 Toman;
- captured delivery distance = 1.13 km;
- captured OrderItem merchandise subtotal = 990,000 Toman;
- derived VendorOrder total = 1,041,500 Toman;
- parent Order is paid, has one VendorOrder, and its derived total is 1,041,500 Toman.

The legacy parent Order does not persist a separate immutable grand-total field; this total is derived from captured OrderItem line values and VendorOrder delivery fee. Preserve source components and derivation provenance separately in the target history model. `deliver_at_opening` is an operational flag, not a delivery timestamp or proof of fulfillment.


## 16. Row-level identity triage and evidence extraction

See LEGACY_CATALOG_ROW_REVIEW_NOTES_v1.md for the four Product-specific candidate directions and exact missing evidence. None of the four Catalog identities, package factors, or media classifications is approved. SaleUnit evidence is reviewed for all four rows and is recorded separately from Catalog identity approval. The source listing title remains StoreProduct text until canonical identity review.

SQL section 21 retrieved full current descriptions and image storage-relative names. The four referenced image files were subsequently inspected visually from the legacy media directory: Products 1, 2, and 4 visually match tomato, yellow apple, and potato respectively; Product 3 shows a Ronaldo/CR7-themed collectible display but does not isolate one uniquely identified figure. This verifies only a visual subject match, not ownership, license, authenticity, origin, quality, or canonical Catalog suitability. See section 9 of LEGACY_CATALOG_ROW_REVIEW_NOTES_v1.md. All four mappings remain UNREVIEWED.


## 17. Source-to-target cardinality clarification

Default migration is one legacy Product → one LegacyProductMapping → one StoreProduct → one StoreOffer and one Inventory. A verified consolidation may map multiple legacy Product rows from the same Store to the same StoreProduct only when they are confirmed to represent one Variant sold through distinct commercial packages/offers. That operation must explicitly decide whether stock pools can be combined, preserve each source price/title as an offer/package snapshot, and reconcile the summed opening balance. The unique Store + Variant StoreProduct invariant always wins; do not create duplicate StoreProduct rows to bypass it. The four current rows appear to be distinct item candidates, but their Catalog identity remains UNREVIEWED.


## 18. Completed legacy Product text evidence

Section 21 has been executed. Exact descriptions and image paths are in `LEGACY_CATALOG_ROW_REVIEW_NOTES_v1.md` and `LEGACY_DATA_AUDIT_RESULTS_2026-11-18.md`. Product 1 title/description spacing differs; Product 3 has a title/description spelling mismatch; Product 4 has an unverified origin phrase. These fields remain StoreProduct listing content until seller review. Do not normalize them into Catalog identity or overwrite them during migration.


## 19. Legacy image visual review — completed, rights unresolved

The original files referenced by all four legacy Product rows were visually inspected. The subject appears consistent with the listing for Products 1 (tomato), 2 (yellow apple), and 4 (potato). Product 3's image is a Ronaldo/CR7-themed collectible display with multiple figures and trophies; it is only a partial visual match and does not identify one exact sellable figure. No image is approved as canonical Catalog media. Ownership, copyright/license permission, seller source, authenticity, origin, and quality remain unverified. Preserve the files as legacy Store-media candidates only, pending seller/source and rights confirmation. This review does not approve Product identity, SaleUnit, package factor, stock conversion, or any migration mapping; all four rows remain UNREVIEWED.


## 20. Live site sale-basis evidence

The running site behavior provides additional evidence for the legacy mapping:

| Legacy Product ID | Observed current sale basis | Current purchase behavior | Mapping impact |
|---:|---|---|---|
| 1 | kilogram | 0.5 kg cannot be purchased | SaleUnit candidate = kg; fractional 0.5 kg is not supported by current behavior. Exact minimum/increment should be captured from the actual quantity control before migration. |
| 2 | kilogram | Sold by kg | SaleUnit candidate = kg; exact minimum/increment still requires direct quantity-control confirmation. |
| 3 | count / عدد | Sold per item; price is Toman per item | SaleUnit = count / عدد is confirmed by current site behavior. Exact package/count semantics beyond one sellable item are not separately established. |
| 4 | kilogram | Sold by kg | SaleUnit candidate = kg; exact minimum/increment still requires direct quantity-control confirmation. |

These observations supersede the weaker category-only unit hint for all four Products and establish the current listing SaleUnit as kg, kg, count, and kg respectively. They do not authorize migration. Historical OrderItem quantities 5 and 3 remain exact source integers; their physical interpretation should be reconciled with the observed current sale basis rather than silently rewritten.


### 20.2 Current row-level commerce disposition after live-site review

The following is the current evidence-based disposition. It is intentionally not a migration approval:

| Legacy Product | Reviewed SaleUnit | Current source stock | Provisional target opening balance | Historical OrderItem quantity | Current interpretation |
|---:|---|---:|---:|---:|---|
| 1 — گوجه فرنگی | kg | 100 | 100 kg | none | Current listing behavior supports kg. Exact minimum/increment is not fully established; opening balance remains pending cutover reconciliation. |
| 2 — سیب زرد | kg | 95 | 95 kg | 5 | Current listing behavior supports kg; historical quantity 5 is consistent with 5 kg but historical checkout semantics are not independently snapshotted. Preserve source integer 5 and do not rewrite it. |
| 3 — فیگور رونالدو CR7 | count / عدد | 50 | 50 عدد | none | Current listing behavior supports one item per sale. Exact package structure beyond one sellable item is not established. |
| 4 — سیب زمینی | kg | 197 | 197 kg | 3 | Current listing behavior supports kg; historical quantity 3 is consistent with 3 kg but historical checkout semantics are not independently snapshotted. Preserve source integer 3 and do not rewrite it. |

Interpretation rules:
- The provisional opening balances above are arithmetic representations of the current legacy stock after SaleUnit review; they are not fabricated historical stock movements and are not yet executable migration values.
- Products 2 and 4 have historical OrderItem quantities that are consistent with their currently observed kg sale basis. This is useful reconciliation evidence, but it does not prove that the historical checkout UI used exactly the same unit semantics.
- No historical quantity is converted, rounded, or rewritten. The source integers remain authoritative historical facts.
- Before execution, opening balances must be reconciled against the exact source snapshot taken at cutover and recorded as an OPENING_BALANCE movement with provenance.
- No Catalog Product/Model/Variant identity is approved by this disposition.

### 20.1 Legacy media location and current PM site

The legacy files were physically present in the original project under PinMaeket/media/products/. The independent PM project did not contain these image files at the corresponding media path during the review, and a direct repository lookup for media/products/images.webp on architecture/reconciliation-v3.2 returned 404. The running PM site currently does not render these legacy product images.

Conclusion: treat this as a media migration/integration gap for now. Do not infer a new media path or alter image references until the target media storage/serving design is confirmed. The original files remain available in the temporary private review branch for evidence.


## 21. Evidence-based Commerce mapping disposition — pre-migration

This section converts the reviewed SaleUnit evidence into a provisional row-level Commerce mapping. It remains a documentation artifact and does not authorize creation of target rows.

### 21.1 Four-row Commerce ledger

| Legacy Product | StoreProduct | StoreOffer | Inventory | CommercialPackage | Opening balance disposition | State |
|---:|---|---|---|---|---|---|
| 1 — گوجه فرنگی | Store 4 + approved/new Tomato Variant | One offer; price source = 50,000 Toman | One inventory; SaleUnit kg | **None unless package evidence appears** | 100 kg provisional | BLOCKED |
| 2 — سیب زرد | Store 4 + approved/new Apple Variant | One offer; price source = 150,000 Toman | One inventory; SaleUnit kg | **None unless package evidence appears** | 95 kg provisional | BLOCKED |
| 3 — فیگور رونالدو CR7 | Store 4 + approved/new exact CR7 Variant | One offer; price source = 1,500,000 Toman | One inventory; SaleUnit count | **None unless package evidence appears** | 50 count provisional | HIGH-RISK BLOCKED |
| 4 — سیب زمینی | Store 4 + approved/new Potato Variant | One offer; price source = 80,000 Toman | One inventory; SaleUnit kg | **None unless package evidence appears** | 197 kg provisional | BLOCKED |

### 21.2 Rules applied

1. Legacy Product.price maps to the StoreOffer price, never to Catalog Product/Variant.
2. Legacy Product.stock maps to Inventory only after the target Variant SaleUnit is approved and the exact cutover snapshot is captured.
3. No CommercialPackage is created merely because the target model supports packages. A package requires source evidence that the legacy sale unit represented a fixed package or a conversion basis.
4. All four source rows belong to Store 4, so each candidate target StoreProduct is scoped to Store 4.
5. The StoreProduct uniqueness rule is (Store, ProductVariant). If later evidence proves that two legacy rows are actually the same Variant, they cannot be duplicated as separate StoreProducts; a reviewed consolidation/package/offer decision is required.
6. Current legacy is_active=true must not be interpreted as Catalog publication. Offer availability remains subject to Store eligibility and Catalog publication.
7. Provisional opening balances are not historical stock reconstruction. They represent the current source balance expressed in the reviewed current SaleUnit and must be reconciled at cutover.

### 21.3 Exact source-to-target field disposition

**P1**
- StoreProduct.store = Store 4
- StoreProduct.title = exact legacy title snapshot
- StoreProduct.description = exact legacy description snapshot
- StoreOffer.price = 50,000 Toman
- Inventory.opening_balance = 100 kg, pending cutover reconciliation
- Catalog media: no
- StoreProduct media: candidate, rights unresolved
- CommercialPackage: none currently

**P2**
- StoreProduct.store = Store 4
- StoreProduct.title = exact legacy title snapshot
- StoreProduct.description = exact legacy description snapshot
- StoreOffer.price = 150,000 Toman
- Inventory.opening_balance = 95 kg, pending cutover reconciliation
- Historical OrderItem: preserve quantity=5, price=150,000 Toman; do not rewrite from current Product
- Catalog media: no
- StoreProduct media: candidate, rights unresolved
- CommercialPackage: none currently

**P3**
- StoreProduct.store = Store 4
- StoreProduct.title = exact legacy title snapshot
- StoreProduct.description = exact legacy description snapshot
- StoreOffer.price = 1,500,000 Toman
- Inventory.opening_balance = 50 count, pending cutover reconciliation
- Catalog identity remains high-risk pending manufacturer/model/license/GTIN evidence
- Catalog media: no
- StoreProduct media: candidate, rights unresolved
- CommercialPackage: none currently

**P4**
- StoreProduct.store = Store 4
- StoreProduct.title = exact legacy title snapshot
- StoreProduct.description = exact legacy description snapshot
- StoreOffer.price = 80,000 Toman
- Inventory.opening_balance = 197 kg, pending cutover reconciliation
- Historical OrderItem: preserve quantity=3, price=80,000 Toman; do not rewrite from current Product
- Catalog media: no
- StoreProduct media: candidate, rights unresolved
- CommercialPackage: none currently

### 21.4 Commerce blockers that remain

The Commerce structure is now sufficiently determined for design purposes, but execution is blocked by:

- final approval of each Catalog Product/Variant identity;
- target Category crosswalk approval;
- exact minimum/sale increment for P1, P2, and P4;
- exact package semantics if any;
- source media rights and target media-storage decision;
- exact cutover stock snapshot and reconciliation procedure;
- historical OrderItem snapshot contract before order backfill.

P3 additionally requires manufacturer/model/brand/license/GTIN evidence or an explicit decision to accept a generic CR7 action-figure identity under the Catalog governance rules.

### 21.5 Required user evidence before execution

No code change is required from the user at this point. The following evidence can be collected read-only from the existing application and seller/source records:

1. Quantity controls: capture the actual minimum and increment for Products 1, 2, and 4 from the live product detail/cart quantity control. Product 3 should also be captured for completeness.
2. Package basis: confirm whether each displayed price is per kg/per piece directly or represents a fixed package. Current site behavior strongly supports kg/kg/count/kg, but package semantics are not independently proven.
3. P3 identity: obtain manufacturer/brand, model/series, scale/dimensions, license/authenticity, and GTIN if available. A clear photo of the exact single figure or packaging is useful.
4. Media rights: confirm whether Store 4 has permission to reuse each legacy image. Until confirmed, keep all four as StoreProduct media candidates only.
5. Historical order unit: for OrderItems 1 and 2, confirm whether the legacy checkout quantity was explicitly kg in the UI or whether it was an unlabeled numeric quantity. This does not change the stored quantity/price; it determines the provenance label for the target snapshot.

No target Catalog/Commerce rows should be created until these gates are closed.


## 22. Historical Order mapping — evidence-based design

The two legacy OrderItems must be migrated as historical facts, not regenerated from the current Catalog or Commerce rows.

### 22.1 Source facts to preserve

| Legacy fact | Source | Target history treatment | Provenance |
|---|---|---|---|
| OrderItem 1 references Product 2 | OrderItem | Preserve source Product ID and map display identity through migration provenance | SOURCE_ROW |
| OrderItem 1 quantity = 5 | OrderItem | Immutable historical quantity = 5; Decimal representation may be used only in target snapshot without changing value | CAPTURED_AT_CHECKOUT |
| OrderItem 1 price = 150,000 Toman | OrderItem | Immutable historical unit price | CAPTURED_AT_CHECKOUT |
| OrderItem 1 line total = 750,000 Toman | derived from source line | Preserve as derived historical component or recompute from preserved quantity × price with provenance | DERIVED_FROM_CAPTURED_FIELDS |
| OrderItem 2 references Product 4 | OrderItem | Preserve source Product ID and map display identity through migration provenance | SOURCE_ROW |
| OrderItem 2 quantity = 3 | OrderItem | Immutable historical quantity = 3 | CAPTURED_AT_CHECKOUT |
| OrderItem 2 price = 80,000 Toman | OrderItem | Immutable historical unit price | CAPTURED_AT_CHECKOUT |
| OrderItem 2 line total = 240,000 Toman | derived from source line | Preserve as derived historical component or recompute from preserved quantity × price with provenance | DERIVED_FROM_CAPTURED_FIELDS |
| Merchandise subtotal = 990,000 Toman | derived | Preserve derivation, never source it from current Product/Offer | DERIVED_FROM_CAPTURED_FIELDS |
| Delivery fee = 51,500 Toman | VendorOrder | Immutable historical delivery fee | CAPTURED_AT_CHECKOUT |
| Delivery distance = 1.13 km | VendorOrder | Preserve as historical delivery snapshot if target policy retains it | CAPTURED_AT_CHECKOUT |
| deliver_at_opening = true | VendorOrder | Preserve as historical operational flag; do not convert to delivery timestamp | CAPTURED_AT_CHECKOUT |
| Parent Order paid = true | Order | Preserve payment state through target Payment/history mapping | CAPTURED_SOURCE_STATE |
| Derived total = 1,041,500 Toman | derived | Preserve derivation from merchandise subtotal + delivery fee | DERIVED_FROM_CAPTURED_FIELDS |

### 22.2 Historical identity rule

The historical OrderItem must not depend on the current mutable Catalog identity for correctness.

The target historical line should preserve at minimum:

- source system and legacy Product ID;
- source Store ID;
- immutable display title snapshot;
- immutable SaleUnit snapshot if and only if the source proves it;
- immutable quantity;
- immutable unit price;
- immutable currency/denomination;
- immutable discount/tax fields when present, otherwise explicit zero/unknown according to target policy;
- immutable line total or an auditable derivation;
- source mapping reference to LegacyProductMapping;
- provenance for every field that was captured versus reconstructed.

If the source does not prove the historical SaleUnit, the target must not label the historical quantity as kg merely because the current Product is sold by kg. It may retain a separate current-sale-unit reconciliation note, but the historical snapshot must remain UNKNOWN for the unit until evidence closes that gap.

### 22.3 Product identity on historical lines

A current Catalog Variant may be referenced as a migration linkage only if its identity mapping is independently approved. That reference must never replace the immutable historical line snapshot.

For Product 2 and Product 4, the current observed kg sale basis makes the quantities 5 and 3 numerically consistent with 5 kg and 3 kg, respectively. This is reconciliation evidence, not proof of the historical checkout unit.

For Product 1 and Product 3 there is no historical OrderItem in the current source snapshot.

### 22.4 Historical total reconciliation

The target migration must reproduce:

- line 1: 150,000 × 5 = 750,000 Toman;
- line 2: 80,000 × 3 = 240,000 Toman;
- merchandise subtotal: 990,000 Toman;
- delivery fee: 51,500 Toman;
- derived order total: 1,041,500 Toman.

The migration must not use current StoreOffer prices, current Catalog values, or current inventory to calculate these historical values.

### 22.5 Required snapshot contract decision

Before implementation, the target Order/OrderItem snapshot design must explicitly decide:

1. whether historical SaleUnit is a required immutable field or may be UNKNOWN;
2. whether delivery distance is retained permanently or only as an operational audit field;
3. whether the parent Order stores a persisted immutable grand total in addition to component values;
4. exact Toman/Rial representation and currency code at the snapshot boundary;
5. PII retention/anonymization policy for customer and address snapshots;
6. how source Product/Store names are preserved when current Catalog/Store names later change.

Items 1–6 are schema/history-contract decisions, not migration coding tasks.

### 22.6 Current status

Historical financial facts are sufficiently evidenced for design. The remaining blockers are the snapshot-contract decisions above and the final source provenance classification for the historical SaleUnit.

No historical OrderItem should be rewritten or attached to a different Catalog Variant merely to make the new schema convenient.
