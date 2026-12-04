# PinMarket — Legacy Catalog Row Review Notes v1

**Source:** Read-only audit of isolated pm_dev, sections 1–22
**Status:** Evidence triage; SaleUnit evidence reviewed for all four rows; no Catalog identity or migration mapping approved
**Safety:** No code, migration, schema, or database data changed.

## 1. Review policy

The four current legacy Product rows are not enough evidence to assert canonical Product/Model/Variant identity, exact sale unit, package conversion, GTIN, Brand, media rights, or Catalog publication. Section 21 now exposes full current descriptions and image storage-relative names; these enrich candidate review but do not prove checkout-time values or media ownership. This note records the safest candidate direction and the specific missing evidence. All mapping ledger rows remain UNREVIEWED.

The Category unit is a legacy hint, not proof. The integer stock and OrderItem quantities may be interpreted as direct kg/pieces only after seller/business evidence confirms the sale convention. No automatic 1:1 package is approved.

## 2. Row-level triage

| Legacy Product | Observed listing | Candidate identity direction (not an approved match) | Identity blockers | Quantity/commerce blockers | Media blockers | Status |
|---:|---|---|---|---|---|---|
| 1 | گوجهفرنگی; description: «گوجه فرنگی تازه نوبرانه»; image `products/images.webp`; Category میوه جات; price 50,000 Toman; stock 100; no OrderItem refs | Generic tomato Product candidate; cultivar/grade/size may distinguish Variant only if meaningful in actual offer | Exact variety/grade/producer not known; legacy Category classification should not determine Catalog taxonomy | Category suggests kg, but unit/increment/package semantics are unverified | Image exists; bytes, rights, quality, and whether generic or Store-specific unknown | UNREVIEWED |
| 2 | سیب زرد; description: «سیب زرد تازه و یک دست»; image `products/imes.webp`; Category میوه جات; price 150,000 Toman; stock 95; OrderItem qty 5 at captured 150,000 Toman | Apple Product candidate; yellow descriptor may be cultivar/variant attribute, not automatically a separate Product | Cultivar, origin, grade, size, and identity attributes absent from audit | Order line captured quantity 5, but physical unit is unknown; current Category hint is kg only | Image exists; ownership/rights/quality/canonical suitability unknown | UNREVIEWED |
| 3 | فیگور اکشن کریستیانو رونالدو CR7; description: «فیگور اکشن کریستیانو رونادو در ابعاد جدید»; image `products/12345.jpg`; Category اسباب بازی ها; price 1,500,000 Toman; stock 50; no OrderItem refs | Licensed action-figure Product candidate; Model/Variant/package hierarchy depends on manufacturer and exact item | Brand, manufacturer, license authenticity, model/series, scale, material, dimensions, age grade, GTIN absent | SaleUnit = count / عدد is confirmed by current site behavior; exact package/count convention beyond one sellable item and sale increment are not separately established | Image exists; authenticity/rights and whether it is seller's own photo unknown | UNREVIEWED |
| 4 | سیب زمینی; description: «سیب زمینی خیرآباد»; image `products/1212.webp`; Category سبزیجات; price 80,000 Toman; stock 197; OrderItem qty 3 at captured 80,000 Toman | Generic potato Product candidate; variety/grade/origin may be attributes if actually distinguished | Variety, origin, grade, size and identity attributes absent | Order line captured quantity 3, physical unit unknown; Category hint kg not sufficient | Image exists; ownership/rights/quality/canonical suitability unknown | UNREVIEWED |

## 3. What is safe to pre-map

The following facts may be staged as source metadata without asserting Catalog identity:
- source Store ID = 4 for all four Products;
- source Product IDs 1–4;
- exact legacy title and description (description text must be extracted separately);
- current legacy price in integer Toman;
- current stock integer as source value, not converted target quantity;
- legacy Category ID/name and its unit hint;
- source image storage path, not a canonical MediaAsset classification;
- current is_active and created_at;
- OrderItem source line references and captured prices/quantities for Product 2 and Product 4.

The future LegacyProductMapping row may be created with UNREVIEWED state and immutable source fingerprint before human identity decisions. It must not create Catalog/Variant/StoreProduct/Offer/Inventory rows as a side effect.

## 4. Evidence needed to approve each row

For each Product:
1. Full description and original image file/path.
2. Exact sale basis: loose kg, piece, fixed bag/box/package, or another commercial basis.
3. Minimum sale quantity and increment (e.g. 0.1 kg or 1 piece), confirmed by business behavior.
4. Whether current price is per SaleUnit or per package; price/stock basis must agree.
5. For branded/licensed merchandise: brand, manufacturer, model/series, GTIN if available, authenticity/rights evidence.
6. Any seller-specific title, grade, origin, freshness/quality, or packaging details.
7. Whether image is a seller-owned listing photo or licensed canonical media.

For OrderItem Product 2 and 4, confirm whether historical quantity 5 and 3 represented kg, pieces, or package units. Preserve exact historical integers and amounts regardless of the answer; do not convert until the historical unit is established.

## 5. Matching policy

- Do not create separate Catalog Product identities for each Store listing merely because titles differ.
- Do not merge across Stores from title similarity alone.
- A common generic commodity may share a Product identity only when actual identity dimensions align; store-specific quality/grade/price remain StoreProduct/StoreOffer data unless they define a distinct sellable Variant.
- A licensed action figure requires exact manufacturer/model/license identity before publication; a seller title containing CR7 is not enough.
- GTIN, when present, must pass check-digit validation and be assigned to the exact VariantPackage revision.
- If evidence remains incomplete, preserve the legacy StoreProduct candidate as UNREVIEWED/BLOCKED and keep it out of public Catalog search until reviewed.

## 6. Completed content extraction and remaining evidence

SQL section 21 returned the exact descriptions and image storage names listed above. It did not return image bytes. The descriptions are current legacy listing content, not proven historical checkout snapshots. Image files still require read-only inspection of the actual media directory and rights/ownership confirmation.

Notable data-quality observations:
- Product 1 stored title is `گوجهفرنگی` (without the space), while its description uses `گوجه فرنگی`; treat normalized text only as a search/matching hint, not a Catalog identity decision.
- Product 3 title spells `رونالدو`, while its description spells `رونادو`; this inconsistency must be corrected through seller-reviewed StoreProduct text, not silently promoted into canonical Catalog identity.
- Product 4 description says `خیرآباد`, a potentially meaningful origin claim, but it is not verified and should remain seller-specific/unverified until evidence is supplied.
- Product 2 description says `تازه و یک دست`; these are quality/marketing claims, not verified identity attributes.

## 7. Vendor/Store lifecycle provenance — section 22

The user executed SQL section 22 successfully against isolated `pm_dev`; the transaction ended with `ROLLBACK`.

Vendor rows:

| Vendor ID | Created at (+03:30) | Vendor.is_active | Linked User.is_active | Store count | Active Stores | Open Stores |
|---:|---|---:|---:|---:|---:|---:|
| 2 | 2026-11-13 13:04:51.369447 | false | true | 1 | 1 | 1 |
| 3 | 2026-11-13 14:30:44.804862 | false | true | 3 | 3 | 3 |
| 4 | 2026-11-13 14:50:19.952902 | false | true | 3 | 3 | 3 |

The inspected source confirms `Vendor.is_active` defaults to false and the store-registration `get_or_create` path does not explicitly set it true. The Django Admin log query returned no Vendor rows. These facts strongly support the interpretation that false is an uninitialized/default legacy state rather than an evidenced suspension, but do not prove no out-of-admin change occurred. Do not bulk-activate without an explicit verified transition and current policy checks.

Store Admin log evidence:
- Store IDs 3, 4, 5, 6, 7, 8, and 9 have Admin change entries naming the field `تایید شده توسط ادمین` (approved by admin), at timestamps from 2026-11-13 14:22 through 2026-11-14 12:56 (+03:30). This demonstrates that these Stores had their approval field edited through Django Admin; it does not reveal old/new values, though current `is_active=true` is separately observed.
- Store 2 has an Admin deletion entry (`action_flag=3`), not a current Vendor/Store lifecycle record.
- Other Store Admin entries concern name/categories and do not prove lifecycle changes.
- No Vendor Admin change records were returned.

Approved target lifecycle semantics remain separate from legacy mapping: Vendor account eligibility, payout verification, Store publication approval, and operational opening are distinct. Current legacy Vendor rows remain `UNREVIEWED` for migration provenance; target policy must not be backfilled by guessing.

## 8. Next evidence

The remaining Catalog evidence is actual media-file inspection (read-only), seller-confirmed SaleUnit/increment/package basis, identity details, and rights. Vendor migration evidence is substantially improved but still lacks the pre-0008 ownership lineage comparison and any non-Admin change history. No migration is authorized.


## 9. Actual legacy image inspection — visual subject match verified

The four original image files were inspected visually from the temporary private review branch. The contact sheet was generated from the original files in the legacy media directory; it is a review aid, not a replacement asset.

| Legacy Product ID | File | Visual observation | Subject match | Remaining media/identity status |
|---:|---|---|---|---|
| 1 — گوجهفرنگی | `products/images.webp` | A group of red tomatoes with green stems on a light background. | MATCH — tomato | Rights, source, quality suitability, and seller-vs-canonical ownership remain unverified. |
| 2 — سیب زرد | `products/imes.webp` | One yellow apple on a light neutral background. | MATCH — yellow apple | Rights, source, quality suitability, and seller-vs-canonical ownership remain unverified. |
| 3 — فیگور اکشن کریستیانو رونالدو CR7 | `products/12345.jpg` | A display/photo containing a prominent footballer action figure in a white number-7 kit, plus several other small figures, trophies, and Ronaldo/CR7-themed items. | PARTIAL MATCH — Ronaldo/CR7-themed figure display; the image is not a clean isolated product shot of one uniquely identified figure. | Exact manufacturer/model, license/authenticity, which figure is the actual offer, rights, source, and seller-vs-canonical ownership remain unverified. Do not treat visible branding or the number 7 as proof of licensing/authenticity. |
| 4 — سیب زمینی | `products/1212.webp` | A group of unbranded potatoes. | MATCH — potato | Rights, source, quality suitability, and seller-vs-canonical ownership remain unverified. |

### Review conclusion

- The image subjects for Products 1, 2, and 4 visually agree with their listing titles.
- Product 3 is thematically consistent with the Ronaldo/CR7 listing, but its composition shows multiple collectibles and does not uniquely establish the exact item being sold.
- Visual agreement is not proof of media ownership, copyright/license permission, product authenticity, origin, quality grade, or canonical Catalog suitability.
- Keep all four images classified as legacy Store listing media candidates pending rights/source confirmation. Do not promote them to shared Catalog media or use them as proof for Brand, manufacturer, GTIN, origin, or licensing attributes.
- This visual review does not resolve package, stock basis, or historical OrderItem quantity ambiguity. SaleUnit evidence is separately reviewed for all four rows; all four LegacyProductMapping rows remain UNREVIEWED.
- The temporary contact sheet and ZIP are review artifacts only; do not migrate either as a production media asset.


## 10. Seller/site behavior review — SaleUnit evidence updated

The running site was reviewed against the legacy listings. The following sale-basis facts were confirmed by the user from the live listing behavior:

- Product 1 (گوجه فرنگی): sold by kilogram; fractional purchase such as 0.5 kg is not allowed in the current site behavior.
- Product 2 (سیب زرد): sold by kilogram.
- Product 4 (سیب زمینی): sold by kilogram.
- Product 3 (فیگور رونالدو CR7): sold per item (`count / عدد`); price is Toman per item.

This is stronger evidence than the legacy Category unit hint and now establishes the current listing SaleUnit for all four Products. It still does not by itself establish the target Variant's complete sale increment, maximum, package structure, or historical OrderItem semantics. For Product 1, the current site behavior establishes that 0.5 kg is not purchasable; treat the currently observed minimum/increment behavior as site evidence and preserve it separately from historical stock semantics until migration review.

### Media path issue

The site currently does not display the legacy product images. The legacy image files were found in the original project at PinMaeket/media/products/, while the independent PM project uses its own MEDIA_ROOT. A direct GitHub lookup of media/products/images.webp on architecture/reconciliation-v3.2 returned 404, so the image file is not present at that path in the PM documentation branch. This is consistent with the legacy media files not having been copied into the PM project's media storage; it is not evidence that the files were intentionally moved to another target path.

The missing site images are therefore a media migration/integration issue, separate from Catalog identity review. The legacy files remain preserved in the temporary private review branch as review artifacts. Do not change application code or media storage until the intended media migration path is explicitly approved.


## 11. Canonical Catalog identity triage — evidence-based

This section separates the identity decision from the later Commerce mapping. It does not create or approve target Catalog rows. The current branch contains the Catalog/Commerce logical design, but no populated canonical Product/Model/Variant dataset against which these four legacy rows can be matched. Therefore an existing Catalog match cannot currently be established from repository evidence.

### 11.1 Identity decision matrix

| Legacy Product | Canonical Product decision | ProductModel | ProductVariant | Category mapping candidate | Identity attributes / evidence | Existing match | Decision state |
|---:|---|---|---|---|---|---|---|
| 1 — گوجهفرنگی | **New Product identity candidate: generic tomato** | Not required by current evidence | **New Variant candidate** for the confirmed kg sale basis | Fresh Produce → Fruits → Tomato, subject to target taxonomy crosswalk | Commodity identity = tomato; current listing says fresh; variety/grade/size/producer are unknown. The title/description do not establish a more specific identity. | No existing match can be established | **NEW_CANDIDATE / BLOCKED_FOR_APPROVAL** |
| 2 — سیب زرد | **New Product identity candidate: apple** | Not required by current evidence | **New Variant candidate** for the confirmed kg sale basis | Fresh Produce → Fruits → Apple, subject to target taxonomy crosswalk | Commodity identity = apple; "yellow" is a current listing descriptor and may become a variant attribute only if the target identity model/business rules make it identity-defining. Cultivar, origin, grade, size are unknown. | No existing match can be established | **NEW_CANDIDATE / BLOCKED_FOR_APPROVAL** |
| 3 — فیگور اکشن کریستیانو رونالدو CR7 | **New Product identity candidate: Ronaldo/CR7 action figure** | **Not approved; likely unnecessary until exact manufacturer/model evidence is supplied** | **New Variant candidate** only after exact sellable item is identified | Toys → Action Figures, subject to target taxonomy crosswalk | Required identity evidence: manufacturer/brand, exact model/series, license/authenticity, scale/dimensions and GTIN if available. The current image is only a partial subject match and cannot uniquely identify the item. | No existing match can be established | **NEW_CANDIDATE / BLOCKED_FOR_APPROVAL** |
| 4 — سیب زمینی | **New Product identity candidate: potato** | Not required by current evidence | **New Variant candidate** for the confirmed kg sale basis | Fresh Produce → Vegetables → Potato, subject to target taxonomy crosswalk | Commodity identity = potato. "خیرآباد" is an unverified origin claim and must not become canonical identity. Variety/grade/size remain unknown. | No existing match can be established | **NEW_CANDIDATE / BLOCKED_FOR_APPROVAL** |

### 11.2 Row-level conclusions

**Product 1 — گوجهفرنگی**

The evidence supports a generic tomato identity, not a specific cultivar, grade, producer, or package. The legacy title spelling (گوجهفرنگی) and description (گوجه فرنگی تازه نوبرانه) are listing evidence only. The current site behavior establishes kg as the SaleUnit and rejects 0.5 kg, but the exact minimum/increment still requires extraction before Variant revision approval.

**Decision:** treat this as a candidate for a **new canonical Product + new ProductVariant**, with no ProductModel. Do not reuse an existing Product merely because a future catalog contains another tomato listing with a similar name.

**Product 2 — سیب زرد**

The evidence supports an apple Product candidate. "Yellow" is not enough to create a separate ProductModel or Variant by itself. It may become a controlled attribute if later evidence establishes that the business treats yellow apple as a distinct identity dimension; otherwise it belongs in listing/attribute content rather than creating a false split. The historical OrderItem quantity 5 must remain unchanged until its physical basis is proven.

**Decision:** candidate for a **new canonical Product + new ProductVariant**, no ProductModel at present.

**Product 3 — فیگور اکشن کریستیانو رونالدو CR7**

This row has the highest identity risk. The title identifies a Ronaldo/CR7-themed action figure, but the description contains a spelling inconsistency and the image contains multiple collectibles/trophies rather than one uniquely identified item. There is no manufacturer, model/series, license evidence, GTIN, or exact scale. A ProductModel should therefore **not** be invented from CR7. If later evidence identifies a manufacturer/model family, ProductModel may become appropriate.

**Decision:** candidate for a **new canonical Product + new ProductVariant**, with ProductModel deferred pending exact manufacturer/model evidence. Publication and commerce mapping remain blocked.

**Product 4 — سیب زمینی**

The evidence supports a generic potato Product candidate. The خیرآباد text is an unverified origin claim and must not be promoted into canonical identity. No ProductModel is indicated. Current site behavior establishes kg as SaleUnit; historical OrderItem quantity 3 remains historically authoritative but its physical unit is not independently snapshotted.

**Decision:** candidate for a **new canonical Product + new ProductVariant**, no ProductModel.

### 11.3 Existing-match rule

No legacy row is currently approved as APPROVED_EXISTING_VARIANT.

An existing Catalog match may be approved only when the target identity can be tied to the exact same sellable identity using evidence stronger than normalized name/category similarity. Preferred evidence remains:

1. exact GTIN tied to the same VariantPackage revision;
2. manufacturer + model/part code + brand;
3. strong brand/model/variant identity attributes;
4. structured identity evidence;
5. normalized title only as a weak discovery hint.

Because the current branch does not provide a populated target Catalog identity set or row-level identity evidence for these four products, **none of the four rows can safely be merged into an existing Catalog identity at this stage**.

### 11.4 Category mapping disposition

The category paths above are **taxonomy candidates**, not approved Category identities. The legacy categories (میوه جات, سبزیجات, اسباب بازی ها) are source taxonomy only. Final mapping requires the target Category crosswalk and governance rules to be present. Store business categories must remain separate from Product taxonomy.

### 11.5 Identity gate outcome

The four rows can now be classified for migration planning as follows:

- **P1:** new Product + Variant candidate; blocked only on final identity/taxonomy and sale-increment/package evidence.
- **P2:** new Product + Variant candidate; blocked on final identity/taxonomy and historical/unit/package evidence.
- **P3:** new Product + Variant candidate; **high-risk identity block** pending manufacturer/model/license/GTIN evidence.
- **P4:** new Product + Variant candidate; blocked on final identity/taxonomy and historical/unit/package evidence.

This does **not** authorize creation of any Catalog, StoreProduct, StoreOffer, Inventory, or CommercialPackage row. Commerce mapping remains the next stage after identity approval.
