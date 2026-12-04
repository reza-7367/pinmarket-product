# PinMarket — Catalog/Commerce Migration Readiness Report v1

**As of:** 2026-11-18  
**Environment:** isolated repository PM, branch architecture/reconciliation-v3.2, database pm_dev  
**Status:** NOT READY for schema migration or application cutover  
**Safety:** Assessment only. No code, migration, schema, or database data changed.

## 1. Executive decision

The architecture and owner-delegated v1 policy baseline are approved, and read-only audit sections 1–22 are complete. The project is **not yet ready to implement or execute Catalog/Commerce migrations**.

Reasons:
- Exact Product, Store/Vendor, OrderItem, status-history, delivery, and derived-total evidence is captured from read-only sections 1–22. Full Product descriptions/image storage names and Vendor/Store lifecycle provenance are now captured; Catalog identity, SaleUnit, package semantics, and media ownership remain unreviewed.
- Owner-level policy choices are closed; contract-specific commission rates and payment-provider procurement remain external operational inputs, not unresolved schema decisions.
- Confirmed high-severity payment-simulator and shipped-cancellation defects, plus order-history cascade risks, remain in application code. The Store-order authorization query is a defense-in-depth hardening item; the redirect target revalidates the canonical permission helper, so no cross-Store disclosure is currently demonstrated.
- Existing test baseline has a previously reported 14 failures and no current verified green run in this phase.
- Technical architecture is now specified; it still requires implementation-level migration review and database-backed verification.

Do not run makemigrations, migrate, data backfills, or code cutover as part of this phase.

## 2. Readiness gate status

| Gate | Status | Evidence / next action |
|---|---|---|
| Isolated PM repository and branch | PASS | Dedicated PM repo/branch; original project untouched |
| Separate pm_dev database | PASS | Database restored from prior backup; Django connection reports pm_dev |
| Django environment checks | PASS (reported earlier) | check, showmigrations --plan, makemigrations --check --dry-run were clean |
| Read-only data audit | PASS | Sections 1–22 executed against isolated pm_dev; transaction ended ROLLBACK |
| Exact legacy Product/Store/Vendor rows | PASS | Four Products, seven Stores, three Vendors and all ownership relationships recorded |
| OrderItem prices and status history | PASS | Captured line prices/quantities and one observed status transition recorded; physical units remain unknown |
| Delivery and derived financial snapshot | PASS | Section 20: fee 51,500 Toman, distance 1.13 km, deliver_at_opening true, derived order total 1,041,500 Toman |
| Store/Vendor lifecycle policy | APPROVED | Separate Vendor account, payout verification, Store publication, and operational opening; legacy rows remain unreviewed |
| Historical ownership lineage | PARTIAL | Current 7 Stores pass Vendor.user ↔ active OWNER check; pre-0008 backup comparison remains desirable |
| Order snapshot/deletion design | DESIGN COMPLETE | Normalized snapshot schema, per-field provenance, Toman denomination, and multi-Store cancellation scope approved; implementation/backfill not started |
| Legacy Product mapping specification | DESIGN COMPLETE / ROW TRIAGE COMPLETE | Four rows have descriptions/image paths; all mappings remain UNREVIEWED pending media inspection and seller evidence |
| Catalog/Commerce logical schema | DESIGN COMPLETE | Django/PostgreSQL implementation architecture approved as baseline; disposable implementation review still required |
| Commission and settlement policy | APPROVED | Percentage of eligible merchandise subtotal; contract rate required; 7-day post-delivery hold and weekly settlement |
| Delivery responsibility | APPROVED | Store-managed only in v1; delivery fee pass-through; no pickup/partial shipments/courier integration |
| SaleUnit precision/increments | APPROVED | Decimal(18,6) storage; per-Variant increment/min/max |
| Currency and conversion rules | APPROVED | Integer Toman internally; provider-specific gateway conversion; Decimal measurement conversion |
| Gateway/provider flow | APPROVED | Provider-neutral adapter; authorization/capture preferred, idempotent compensation required otherwise |
| Customer cancellation and unpaid expiry | APPROVED | Cancellation request before processing; 15-minute unpaid intent expiry; no reservation |
| Existing code high-severity risks | NOT CLOSED | See Section 3 and SECURITY_AND_LEGACY_REMEDIATION_PLAN_v1.md |
| Test baseline | NOT GREEN/NOT VERIFIED | Historical run reported 14 failures; do not claim passing baseline |
| Backup/restore drill | PARTIAL | Backup was restored into pm_dev; a documented fresh restore rehearsal and checksum verification still required before migration |
| Production readiness | NOT STARTED | Not in current migration phase |

## 3. Pre-migration code risks that must be resolved

### High severity
1. **RISK-02 — Payment simulator production guard (confirmed):** `PAYMENT_SIMULATION=1` can override `DEBUG=0`, and the view checks only the flag. Enforce `DEBUG AND explicit flag`, plus a Django system check.
2. **RISK-03 — Shipped cancellation restock (confirmed):** `shipped → cancelled` currently restores Product.stock without physical receipt/inspection. Prevent restock after dispatch; use return/inspection events.
3. **RISK-04 — Order history cascade deletion:** add immutable snapshots and retention protections before changing Product/Store references.
4. **RISK-06 — Unverified mobile identity and login throttling:** required before public production launch; can be sequenced separately from Catalog schema.

### Medium/low severity
- **RISK-01 — Store order-detail authorization query hardening:** replace chained multi-valued membership predicates with the canonical selector. Current redirect target revalidates membership before rendering, so this is defense-in-depth rather than a demonstrated data leak.
- Cart DB mirror race and duplicate carts (RISK-05).
- Missing PostgreSQL concurrency tests for payment/cancellation/inventory.
- N+1 queries and list pagination.
- Product deletion policy is not enforced in admin despite DM-043.
- Vendor/Store state migration requires row-level provenance review despite approved target semantics.

Do not bundle unrelated refactors into the Catalog migration unless they are necessary to preserve correctness.

## 4. Recommended execution order after readiness

1. Review the captured Product descriptions and Vendor/Store provenance; inspect actual media assets separately.
2. Obtain row-level evidence for actual SaleUnit, sale increments, package basis, canonical identity, and media rights; keep all four mappings UNREVIEWED until then.
3. Review each Vendor/Store lifecycle mapping and compare historical ownership with a pre-0008 backup if one exists.
4. Review the normalized Order/VendorOrder/OrderItem snapshot contract and determine the jurisdiction-specific PII retention schedule before implementation.
5. Resolve the simulator and shipped-cancellation defects, add authorization hardening, and establish a reproducible green baseline.
6. Finalize the per-row Vendor/Store lifecycle mapping and historical ownership lineage evidence.
7. Create schema migrations on a disposable clone of pm_dev; inspect generated SQL before applying.
8. Apply expand-only migrations to disposable DB; run constraint and migration tests.
9. Backfill in dry-run and idempotent batches; reconcile all rows.
10. Only then prepare an implementation PR for review; do not merge until acceptance gates pass.

## 5. Stop conditions

Stop before schema or data mutation if:
- row-level review reveals ambiguous Product identity, missing source evidence, or unit/package conflicts;
- any Store/Vendor ownership mismatch appears;
- source/target stock cannot reconcile;
- any historical OrderItem cannot be preserved;
- a policy decision is being inferred from a Boolean default;
- test failures remain unexplained;
- rollback/restore has not been rehearsed;
- a migration would require deletion or irreversible rewriting.

## 6. Current work requiring user-side evidence

The Product and Store/Vendor audit is complete. The exact OrderItem, status-history, delivery snapshot, and derived order-total audits are complete. SQL sections 1–20 executed successfully against isolated pm_dev and ended with ROLLBACK. Section 21 is pending for full Product descriptions and image storage names.

No production database, original project, application code, migrations, or schema has been modified.


## 7. Updated evidence status after follow-up audit

On 2026-11-18, the user executed the updated read-only SQL script against isolated `pm_dev`; all sections completed and the session returned `ROLLBACK`.

Exact rows now recorded:
- Product 1: گوجه فرنگی, Category 1, legacy unit hint کیلوگرم, price 50,000 Toman, stock 100, no OrderItem.
- Product 2: سیب زرد, Category 1, legacy unit hint کیلوگرم, price 150,000 Toman, stock 95, one OrderItem quantity 5.
- Product 3: فیگور اکشن کریستیانو رونالدو CR7, Category 3, legacy unit hint عدد, price 1,500,000 Toman, stock 50, no OrderItem.
- Product 4: سیب زمینی, Category 2, legacy unit hint کیلوگرم, price 80,000 Toman, stock 197, one OrderItem quantity 3.

All four Products are active and have image fields populated. Image ownership/rights and actual unit/package semantics remain unverified.

The Store/Vendor query confirms all 7 Stores are active and open, each with exactly one active OWNER matching its Vendor-linked user; all 3 Vendors remain inactive. This is evidence of a lifecycle-state mismatch, not evidence that Vendor rows should be activated.

All four mapping rows remain UNREVIEWED. No migration is authorized.


## 8. Verified historical OrderItem evidence

The user executed audit sections 18–19 successfully against isolated `pm_dev`; session ended with `ROLLBACK`.

- OrderItem 1: Product 2, captured unit price 150,000 Toman, integer quantity 5, line total 750,000 Toman.
- OrderItem 2: Product 4, captured unit price 80,000 Toman, integer quantity 3, line total 240,000 Toman.
- Captured merchandise subtotal: 990,000 Toman.
- VendorOrder 1: `pending → processing` at `2026-11-17 17:20:27.924987+03:30`; actor reference exists, actor identity not selected.
- Parent Order 1 is paid and created at `2026-11-15 01:40:46.18011+03:30`.

Historical line prices are now evidence-backed. Actual physical unit semantics remain unverified, and delivery fields still need extraction.


## 9. Verified delivery and financial reconciliation

SQL section 20 was executed successfully against isolated `pm_dev`; session ended with `ROLLBACK`.

- VendorOrder 1: `deliver_at_opening=true`, delivery fee 51,500 Toman, distance 1.13 km.
- Captured merchandise subtotal: 990,000 Toman.
- Derived VendorOrder total: 1,041,500 Toman.
- Parent Order 1 is paid, contains one VendorOrder, and has the same derived total: 1,041,500 Toman.

The legacy parent Order has no separately persisted immutable grand-total field; this is a deterministic reconstruction from captured OrderItem price/quantity and VendorOrder delivery fee. Preserve each source component and the derivation provenance. The delivery-at-opening Boolean is not a delivery timestamp.

All read-only audit sections 1–20 have now completed. This closes the current SQL evidence-gathering phase, not the human mapping/policy review or migration readiness. The overall status remains **NOT READY** for schema migration/cutover.


## 10. Reconciled legacy order snapshot facts

The read-only section 20 output establishes the following source components for Order 1 / VendorOrder 1:

- OrderItem captured lines: 750,000 + 240,000 = 990,000 Toman.
- VendorOrder captured delivery fee: 51,500 Toman.
- VendorOrder captured delivery distance: 1.13 km.
- VendorOrder `deliver_at_opening`: true.
- Derived VendorOrder and parent Order total: 1,041,500 Toman.
- Parent Order paid flag: true.

The total is reconstructed from immutable-at-checkout line and delivery components because the legacy schema has no separately persisted grand-total snapshot. The target design must preserve source components and explicitly record the total's derivation/provenance. Do not claim this derived total was separately stored by the legacy application.

All read-only sections 1–20 have been executed successfully against isolated `pm_dev`, ending with `ROLLBACK`. This closes the present data-evidence extraction phase only. It does not approve any mapping, policy, migration, or cutover.


## 11. Owner-delegated policy closure

All owner-level DQ-01 through DQ-09 choices are approved and recorded in Architecture Decision Queue Section 6. This does not imply that legacy records have been mapped or that a commission contract exists for any current Vendor. No commission rate is fabricated; each Vendor requires an accepted contract rate. Vendor and Store status backfills remain UNREVIEWED.


## 12. Owner-delegated architecture and commercial policy closure

DQ-01 through DQ-09 are approved under explicit owner delegation. Vendor/Store state machines, per-Variant quantity precision, Toman denomination, Store-managed delivery, commission basis, 7-day post-delivery hold, provider-neutral payment adapter, 15-minute unpaid intent expiry, and per-VendorOrder cancellation are now documented. No commission rate is fabricated; a signed Vendor contract is required. These decisions do not resolve the four legacy Product mappings or the legacy Vendor status rows.

## 13. Next data-evidence gate

Read-only SQL section 21 retrieves full current Product descriptions and image storage names. Once executed, text evidence can be reviewed. Media bytes/rights and actual sale-unit/package conventions still require evidence; no target rows should be created before that review.


## 14. Current next action

Execute SQL audit section 21 against isolated pm_dev to expose the four current Product descriptions and image storage-relative names. This does not authorize any mapping or data change. After the result is reviewed, remaining blockers are seller-confirmed SaleUnit/package semantics, canonical Catalog identity evidence, image inspection/rights, Vendor status lineage, test baseline recovery, and backup/restore rehearsal.


## 15. Vendor/Store lifecycle provenance query (pending)

SQL section 22 retrieves Vendor creation timestamps, linked User active flags, Store counts/open states, and Django Admin change-log field names for Vendor/Store records. It deliberately excludes actor identity and customer PII. Admin log field names do not prove the old/new values, but may establish whether a lifecycle field was explicitly edited. No legacy Vendor state is mapped until this evidence is reviewed; a missing Admin log is not proof that no change occurred outside Django Admin.


## 16. Current read-only extraction gate

The next run should execute the complete updated script sections 1–22 once against isolated pm_dev. Sections 21 and 22 add no schema/data writes; section 22's Admin log query intentionally returns only entity IDs, timestamps, changed field names, and actor-reference presence. Both sections are before the final ROLLBACK.


## 17. Completed sections 21–22 findings

Section 21 returned full current descriptions and image paths for all four Products. Product 1's stored title is `گوجهفرنگی` while its description uses `گوجه فرنگی`; Product 3's description misspells `رونالدو` as `رونادو`; Product 4's description contains an unverified `خیرآباد` origin claim. These are current listing-quality observations, not verified Catalog facts or checkout snapshots. Image bytes and rights remain unreviewed.

Section 22 confirms Vendor IDs 2, 3, 4 were created on 2026-11-13; all have `Vendor.is_active=false` while linked Users are active and their seven Stores are active/open. Source code sets `Vendor.is_active` default false and registration does not explicitly activate it; no Vendor Admin log entries exist. This is consistent with default/uninitialized state, not evidence of suspension, but does not prove no out-of-admin change. Store Admin logs for Store IDs 3–9 contain the field label `تایید شده توسط ادمین`; current active values are separately confirmed. Store ID 2 has a deletion log. Do not bulk-activate Vendors or map false to target SUSPENDED.


## 18. Audit closure and remaining evidence

Read-only SQL sections 1–22 are complete. Remaining work is not another broad SQL audit: inspect the four actual media files and rights; confirm seller-specific SaleUnit/increments/package/price basis and Catalog identity; resolve legacy Vendor status through a controlled onboarding/review plan (the false Boolean is likely default/uninitialized, not proven suspension); compare ownership against the pre-0008 backup if available; resolve code security risks, establish a reproducible green PostgreSQL test baseline, and complete a fresh restore rehearsal. Migration remains NOT READY.


## 19. Reconciled migration Gate / Blocker matrix

The following matrix is the current execution gate. It distinguishes **hard blockers for first schema/data migration** from items that may be sequenced later without weakening migration correctness.

| Gate | Current status | Classification | Required closure |
|---|---|---|---|
| Isolated repository / branch / database | PASS | Closed | Maintain isolation throughout implementation rehearsal |
| Read-only source audit sections 1–22 | PASS | Closed | No further broad SQL audit required unless a specific gap appears |
| Catalog/Commerce logical architecture | DESIGN COMPLETE | Closed for design | Implementation review still required on disposable DB |
| Legacy Product row identity | CANDIDATE / BLOCKED | **HARD BLOCKER** | Approve each Product/Variant identity or explicitly retain row as blocked |
| Target Category crosswalk | CANDIDATE ONLY | **HARD BLOCKER** for Catalog publication/backfill | Define target taxonomy mapping and approval rule |
| SaleUnit | Current listing basis evidenced | **HARD BLOCKER** | Confirm exact Variant min/increment/max and package basis for each row |
| Historical OrderItem SaleUnit provenance | UNKNOWN for captured lines | **HARD BLOCKER** for historical snapshot backfill | Decide whether source unit can remain UNKNOWN; never infer from current Product |
| P3 manufacturer/model/license/GTIN identity | Missing | **HARD BLOCKER for P3** | Seller/source evidence or explicit governance decision for generic identity |
| Legacy media rights/source | Unknown | **HARD BLOCKER** for media promotion | Confirm seller ownership/license and target media storage contract |
| Store/Vendor lifecycle mapping | Partially evidenced | **HARD BLOCKER** for Vendor/Store backfill | Review row-level lifecycle state and ownership lineage; do not infer Vendor activation |
| Historical Order snapshot contract | Design largely complete; remaining policy choices | **HARD BLOCKER** for Order-history migration | Close SaleUnit-UNKNOWN policy, delivery-distance retention, grand-total snapshot, currency representation, PII retention, display-name preservation |
| Payment/shipped-cancellation security remediation | NOT CLOSED | **HARD BLOCKER** before application cutover | Fix confirmed high-severity risks and add regression coverage |
| Test baseline | NOT GREEN / NOT VERIFIED | **HARD BLOCKER** | Establish reproducible green baseline, explain every historical failure |
| Backup/restore rehearsal | PARTIAL | **HARD BLOCKER** | Perform fresh restore rehearsal and checksum/integrity verification |
| Cutover stock snapshot | Not yet captured as final cutover evidence | **HARD BLOCKER** for inventory backfill | Freeze/read exact source balances at cutover and reconcile to target SaleUnit |
| Legacy-to-target mapping uniqueness | Design defined | **HARD BLOCKER** | Enforce one reviewed source mapping per legacy row and prevent duplicate StoreProduct identity |
| Migration rollback/reconciliation procedure | Design principles present | **HARD BLOCKER** | Test rollback/restore and row-count, relation, monetary, quantity reconciliation on disposable DB |
| Production deployment readiness | Not started | DEFERRED | Handle after migration correctness gates are closed |

### 19.1 First-migration blockers versus deferred work

The first Catalog/Commerce migration must not start until every row marked **HARD BLOCKER** above is either closed with evidence or explicitly dispositioned by an approved exception that does not alter historical truth.

The following are **not** reasons to delay the current evidence/design phase:
- production deployment artifacts;
- unrelated performance refactors;
- pagination/N+1 cleanup unless required by migration correctness;
- final production payment-provider procurement;
- production commission contract values, provided target schema preserves a required contract-rate boundary and no fabricated rate is backfilled.

### 19.2 Current decision

**Migration status remains: NOT READY.**

The immediate work is no longer another broad source audit. The next evidence sequence is:

1. close exact SaleUnit/increment/package evidence;
2. close historical OrderItem unit/snapshot policy;
3. close P3 identity evidence;
4. close media rights/storage disposition;
5. close Vendor/Store lifecycle lineage;
6. close security/test/backup gates;
7. capture final cutover stock snapshot;
8. perform disposable implementation rehearsal and reconciliation.

No schema migration, backfill, or application cutover is authorized by this matrix.

## 20. Source-code verified SaleUnit and quantity-control behavior (2026-11-19)

The user supplied a complete read-only grep of the main project's `stores`, `cart`, `orders`, and templates source. This is direct evidence of the currently implemented checkout behavior, not a claim about any seller's intended future commercial policy.

### 20.1 Persisted quantity types

- `stores.Product.stock`: `PositiveIntegerField(default=0)`.
- `cart.CartItem.quantity`: `PositiveIntegerField(default=1)`.
- `orders.OrderItem.quantity`: `PositiveIntegerField(default=1)`.
- Cart session values are parsed with `int()`; order line totals are `price * quantity`.
- Inventory decrement/restoration operates on integer quantities.

Therefore the legacy application cannot represent fractional stock or fractional order quantities. A displayed unit such as kg or litre does not change this storage/checkout constraint.

### 20.2 Checkout controls and bounds

- Product card and detail controls render `type=number`, `min=1`, `value=1`, and `readonly`.
- The shared increment JavaScript adds exactly 1 per click; the cart increment control follows the same integer behavior.
- `cart.views` parses submitted quantity as an integer and the add endpoint clamps the requested increment to 1..999.
- Cart validation checks requested quantity against current integer Product.stock; the update path also caps the selected quantity at current stock.
- Seller Product form allows integer stock 0..100,000. This is a stock-entry validation bound, not a promise that one customer can order 100,000 in one request.
- No Product-level minimum, fractional step, maximum-order quantity, or CommercialPackage field/logic appears in the supplied search results. The effective purchasable maximum is stock-constrained; the add endpoint also has a 999-per-request cap.

### 20.3 Row-level disposition

| Legacy Product | Displayed/source unit hint | Implemented minimum | Implemented increment | Quantity precision | Package evidence | Migration interpretation |
|---|---|---:|---:|---|---|---|
| P1 Tomato | kg | 1 | 1 | integer only | none found | Current application sells whole kg units only |
| P2 Yellow Apple | kg | 1 | 1 | integer only | none found | Current application sells whole kg units only |
| P3 CR7 figure | count | 1 | 1 | integer only | none found | Current application sells whole item units |
| P4 Potato | kg | 1 | 1 | integer only | none found | Current application sells whole kg units only |

The user's prior live-site observation that 0.5 kg cannot be purchased is consistent with this source-code evidence.

### 20.4 Migration gate decision

**CLOSED for source-behavior evidence:** the legacy checkout contract is integer quantity, minimum 1, increment 1, with stock as the effective availability ceiling and a 999 add-request cap. No fractional kg/litre purchase or package semantics may be inferred for legacy rows.

**Still required for target design:** Catalog/Commerce may support Decimal(18,6) SaleUnit precision as already approved, but each new Variant's min/increment/max must be explicit and validated. The target must not retroactively reinterpret legacy integer quantities as fractional measurements. For historical OrderItems, retain exact integer quantity and record the legacy displayed unit as a source unit label only if the snapshot provenance rules allow it; do not convert or fabricate a physical quantity.

This closes the previously open question about what the current legacy code actually permits. It does not prove what a seller might have intended outside the implemented application, and it does not approve Catalog identity, package creation, stock backfill, or cutover.

## 21. Historical Order snapshot contract — evidence reconciliation (2026-11-19)

This section converts the previously approved historical-order design principles into explicit migration rules using the source-code and database evidence already captured. It does not authorize schema migration or backfill.

### 21.1 Immutable historical line facts

For every migrated legacy OrderItem, preserve without recalculation:
- source system and legacy Order / OrderItem identifiers;
- source Product ID and Store ID through explicit mapping references;
- captured integer quantity exactly as stored;
- captured unit price exactly as stored;
- line total as a derived value with formula and provenance (legacy source has no independent line-total field);
- currency denomination explicitly as Toman, not Rial;
- per-field provenance and confidence.

Do not use the current Product price to reconstruct historical line value. For the two observed lines, the verified calculations remain 150,000 × 5 = 750,000 Toman and 80,000 × 3 = 240,000 Toman.

### 21.2 Historical SaleUnit — UNKNOWN is a valid state

The source stores OrderItem.quantity as an integer and the OrderItem does not contain an immutable SaleUnit snapshot. The current UI obtains the displayed unit through the related Product/category at render time. Therefore the present category unit cannot prove what unit label was in force when an old order was placed.

Migration rule:
- retain exact historical integer quantity;
- set historical SaleUnit provenance to UNKNOWN unless an independent contemporaneous checkout artifact proves it;
- optionally retain the current source Product/category unit as a separate `observed_current_legacy_unit` field, explicitly labelled as current-at-audit and never as the historical unit;
- never infer a historical kg/litre unit solely from today's Product or Category relation.

This is an approved migration-safe disposition: UNKNOWN preserves truth better than a fabricated snapshot.

### 21.3 Delivery facts and total

- Preserve captured VendorOrder delivery fee as an immutable Toman amount.
- Preserve captured delivery distance (1.13 km in the observed order) as an optional immutable source fact with provenance; it is operational/financial evidence and must not be recalculated from current addresses.
- Preserve `deliver_at_opening` as the original Boolean fact only; it is not a fulfillment timestamp.
- For legacy parent Order total, persist the reconciled amount in the target snapshot but mark it `DERIVED_FROM_SOURCE_COMPONENTS`, including the component references and formula. Do not claim the legacy parent row independently stored that total.
- For all new orders, persist immutable parent and VendorOrder totals at checkout alongside their component lines and delivery amounts.

Observed reconciliation remains: 990,000 Toman merchandise + 51,500 Toman delivery = 1,041,500 Toman.

### 21.4 Currency denomination

Use integer Toman amounts internally and carry an explicit denomination marker (for example, a domain enum/value `TOMAN`). Do not label a Toman integer as ISO currency `IRR`: Rial is a different denomination. Provider adapters must perform any required Toman-to-Rial conversion explicitly at the payment boundary, with conversion factor and request/response provenance. Never silently multiply/divide stored historical amounts.

### 21.5 Historical display names

Legacy OrderItem and VendorOrder rows reference mutable Product and Store rows; templates render current Product/Store names. Exact checkout-time product/store display names were not independently snapshotted by the legacy schema.

Migration rule:
- preserve current source names only as `observed_at_migration` reference values with timestamp/provenance;
- do not mislabel them as checkout-time historical names;
- for all new orders, persist Product display title and Store display name snapshots on the relevant historical line/order scope, independent of future Catalog or Store renames.

### 21.6 PII minimization and retention

Historical customer, recipient, phone, and address data must not be copied indiscriminately into general-purpose snapshots. The target contract should:
- preserve only fields required for legitimate order-history, fulfillment, accounting, and dispute purposes;
- isolate sensitive recipient/address snapshots behind least-privilege access and appropriate encryption;
- support audited redaction/anonymization without rewriting monetary/order facts;
- apply a configurable retention schedule and record the legal basis/policy version.

The exact statutory retention duration and any mandatory deletion exceptions require jurisdiction-specific legal confirmation. This is an operational/legal gate, not a reason to invent a duration in the schema. Until confirmed, no destructive PII purge or production cutover is authorized.

### 21.7 Snapshot-contract disposition

**Resolved for migration design:** integer historical quantity; SaleUnit may be UNKNOWN; current unit is not historical proof; delivery fee and distance retained with provenance; `deliver_at_opening` remains a Boolean; legacy grand total is stored as a derived/reconciled target snapshot; Toman is explicit denomination; migration-time names are not represented as checkout-time names; new orders must snapshot display names and totals.

**Still open:** jurisdiction-specific PII retention duration/legal basis; any external evidence that can upgrade historical unit or checkout-name provenance; implementation-level schema review and verification on a disposable database.

This contract closes the ambiguity without fabricating historical facts. Historical Order migration remains blocked until PII policy is approved, the target schema passes disposable implementation review, and the other independent migration gates are closed.

## 22. Gate matrix delta after source-code and snapshot-contract review

This addendum supersedes earlier matrix wording where the status below is more specific.

| Gate | Updated status | Remaining closure |
|---|---|---|
| Legacy SaleUnit behavior | **CLOSED — source behavior evidenced** | Current legacy behavior is integer-only, min 1, increment 1; no fractional quantity or package behavior. Do not infer fractional legacy sales. |
| Target Variant min/increment/max | **OPEN — target configuration** | Define and validate these values per approved Variant when target catalog records are designed; do not backfill them from assumptions. |
| Historical OrderItem SaleUnit | **CLOSED — safe disposition** | Store UNKNOWN unless contemporaneous evidence proves it. Current related Product/category unit is not a historical snapshot. |
| Historical Order snapshot contract | **DESIGN COMPLETE WITH LEGAL RETENTION EXCEPTION** | Schema review and disposable DB verification remain; PII retention duration/legal basis needs jurisdiction-specific approval. |
| Historical Order migration | **HARD BLOCKED** | PII retention policy, target schema verification, identity mapping, and remaining independent gates must close first. |

The evidence sequence now moves past source SaleUnit extraction. Next blockers are: (1) P3 exact sellable identity evidence; (2) media ownership/rights and target storage decision; (3) Vendor/Store lifecycle lineage and historical ownership comparison; (4) security remediation and reproducible green tests; (5) fresh backup/restore rehearsal; (6) final cutover stock snapshot; and (7) disposable implementation/backfill rehearsal. No schema migration, backfill, or cutover is authorized.


## 23. Target Decimal quantity contract — design closure (2026-11-19)

The legacy source behavior is closed as integer-only in Sections 20–22. The target behavior is governed separately by the already-approved DQ-06. This section records the distinction and updates the readiness interpretation; it does not authorize schema migration or backfill.

### 23.1 Approved target rule

- Inventory, cart, order-line, return, and movement quantities use Decimal(18,6) in the Variant SaleUnit.
- Each immutable ProductVariant revision defines its SaleUnit, positive minimum, positive exact increment, and optional maximum.
- A requested quantity must be finite and positive, meet the inclusive minimum/maximum, and be an exact Decimal multiple of the increment. No float arithmetic, epsilon comparison, silent truncation, or implicit rounding of quantity is allowed.
- Count-unit increments default to 1. Fractional count requires explicit Variant-level approval.
- The minimum and optional maximum must align with the increment.
- Direct SaleUnit price is integer Toman per SaleUnit. Multiply the exact Decimal quantity by the unit price, then apply the documented half-up rounding at the integer-Toman line-amount boundary.
- Unit conversions require same-dimension compatibility and pinned Decimal conversion factors. Package offers must preserve package quantity separately from derived SaleUnit inventory consumption and snapshot the exact package revision/factor.
- Checkout, cancellation, and inspected returns must use one transactional inventory service with exact Decimal movements, deterministic locking, non-negative balances, and idempotent reversal.

### 23.2 Configuration examples — illustrations, not global defaults

| Variant example | SaleUnit | Minimum | Increment | Illustrative accepted quantities | Illustrative rejected quantities |
|---|---|---:|---:|---|---|
| Loose produce A | kg | 0.1 | 0.1 | 0.1, 0.5, 1.0 | 0.05, 0.15 |
| Loose produce B | kg | 0.25 | 0.25 | 0.25, 0.5, 1.25 | 0.1, 0.3 |
| Piece item | ea | 1 | 1 | 1, 2, 3 | 0.5, 1.25 |

These examples demonstrate configurability only. They do not set the future Tomato, Apple, Potato, or CR7 Variant values. Each value requires Catalog governance and, where commercial behavior is seller-specific, seller evidence.

### 23.3 Legacy/target separation

- Legacy Products 1, 2, and 4 currently display kg, but their actual implemented minimum and increment are both 1, with integer-only stock/cart/order quantities. Product 3 is count-based with integer-only quantity.
- Do not backfill 0.1, 0.25, 0.5, or any other fractional behavior into legacy mappings.
- Historical OrderItem quantities remain the exact captured integers. Their historical SaleUnit remains UNKNOWN unless contemporaneous evidence proves it.
- Opening stock at cutover must be captured and reconciled in the approved target SaleUnit; no fractional conversion is inferred from the current Category label.

### 23.4 Readiness gate delta

| Gate | Updated status | Remaining closure |
|---|---|---|
| Legacy SaleUnit behavior | CLOSED — integer-only behavior evidenced | No further source extraction unless new contrary evidence appears |
| Target Decimal storage and validation policy | APPROVED — DQ-06 and implementation contract specified | Implement and verify constraints/services/tests on disposable PostgreSQL DB |
| Per-Variant min/increment/max values | GOVERNED PER VARIANT — not global defaults | Configure only when each Variant identity/revision is approved |
| Package quantity/conversion | DESIGN RULE SPECIFIED | Approve exact package identity, package quantity increment, and conversion evidence before enabling any package offer |
| Fractional inventory/checkout/cancellation | IMPLEMENTATION NOT VERIFIED | PostgreSQL-backed precision, transaction, concurrency, and idempotency tests |

**Decision:** Decimal quantity support is a target architecture requirement, not a legacy capability and not a request to patch the old application. The design rule is closed; implementation verification remains a hard migration gate. No schema migration, backfill, original-project edit, or cutover is authorized.


## 24. P3 — CR7 action-figure identity gate (2026-11-19)

### 24.1 Evidence currently available

Legacy Product 3 is recorded as:
- Source Product ID: 3.
- Current listing title: `فیگور اکشن کریستیانو رونالدو CR7`.
- Current category: toys/action-figure candidate; the legacy category is not canonical Catalog identity.
- Current listing unit hint: count (`عدد`); source implementation supports integer quantities only.
- Current listed price: 1,500,000 Toman per legacy integer quantity; this is a current listing fact, not a verified manufacturer price or proof of a particular trade item.
- Current stock: 50 legacy count units; provisional only, not a cutover balance.
- Description contains a misspelling of Ronaldo's name and does not establish manufacturer, series, model, scale, licensing, or exact included contents.
- Previously inspected image depicts a display/group of Ronaldo-themed figures and trophies; it does not unambiguously identify one exact sellable figure or prove that all pictured objects are included in one sale.
- No verified GTIN, manufacturer part/model number, brand, license/authenticity evidence, packaging evidence, or seller confirmation is currently recorded.

### 24.2 Identity decision

**Disposition: BLOCKED — no Catalog ProductVariant identity approved.**

The title is a discovery hint only. It must not be used as the canonical Product name without review, and it is not sufficient to create a ProductModel or ProductVariant. Do not assign a guessed brand, manufacturer, model, series, scale, GTIN, license status, or package contents.

A generic Catalog identity is not an automatic fallback. It may be considered only through an explicit Catalog governance decision after the seller establishes exactly what one purchasable unit is. The generic route must not conceal unresolved authenticity/licensing claims or ambiguity about whether the listing is for one figure, a set, or the entire display.

### 24.3 Minimum evidence required to unblock

Obtain seller/source evidence for the exact sellable unit:
1. **What is sold:** one figure, a multi-figure set, or the complete pictured display; enumerate included accessories/trophies and quantities.
2. **Exact item identification:** manufacturer/brand and model/series/part number where present; capture the exact text from the item or original packaging. If genuinely unbranded, seller must explicitly attest that no brand/model identifier exists.
3. **Physical distinguishing attributes:** scale or dimensions, material where known, pose/edition where identity-relevant, and any other attribute needed to distinguish materially different items.
4. **Identifier:** GTIN/barcode if present, photographed clearly with the packaging/item context. Absence of a GTIN is acceptable evidence; never fabricate one.
5. **Authenticity and rights:** seller's basis for describing the item as licensed/authentic or use a neutral descriptive identity if that claim cannot be substantiated. Do not publish a licensing/authenticity claim from the Cristiano Ronaldo name or image alone.
6. **Media provenance:** original photographs of the exact item actually delivered, including packaging/label when available; seller confirms ownership or permission to use each submitted image. Existing group/display image remains a Store listing-media candidate only and is not promoted to Catalog media.
7. **Commercial unit:** confirm that one order quantity of 1 means exactly one figure or one defined set, and state what is included. Confirm integer count increment and any minimum/maximum order limits.

### 24.4 Review and mapping procedure

- Keep LegacyProductMapping for Product 3 in UNREVIEWED/BLOCKED state until evidence is attached and reviewed.
- Catalog reviewer compares the evidence against existing Catalog identities using exact GTIN, manufacturer model/part number, brand plus strong model attributes, and structured identity evidence. Title similarity alone never authorizes a match or merge.
- If an exact existing Variant is proven, map to that Variant; otherwise propose a new Product/Variant identity for governance review.
- Create a ProductModel only when evidence supports a meaningful model family with distinct model-level identity. Do not create one merely because the title contains CR7.
- Define one Variant SaleUnit as ea/count only after the sellable unit is unambiguous. If the sale is a set, model the set/package and its exact contents/conversion explicitly; do not silently treat a set as one loose figure.
- Preserve the legacy price, stock, title, description, and image path as source observations with provenance. Do not overwrite source facts with corrected Catalog claims.
- Do not migrate or publish the legacy image as Catalog media until ownership/license and exact-item correspondence are reviewed.

### 24.5 Acceptance criteria

P3 can move from BLOCKED only when:
- the exact sellable unit and included contents are unambiguous;
- manufacturer/model/brand evidence is recorded, or absence is explicitly attested and a governance-approved generic identity is selected;
- authenticity/licensing claims are either supported or removed from canonical claims;
- exact-match search against the approved Catalog has been reviewed;
- a reviewer approves the Product/Variant identity and taxonomy;
- count SaleUnit and package semantics are explicit;
- media has a documented rights/provenance disposition (or is excluded from Catalog);
- source-to-target mapping is unique and reviewable.

**Current result:** none of these approvals is inferred from the current listing. P3 remains a hard blocker for its own Catalog/Commerce mapping; it does not block evidence/design work for unrelated Products. No seller claim, Catalog identity, mapping, media promotion, schema change, or backfill has been created by this assessment.


## 25. Legacy media rights, quarantine, and migration gate (2026-11-19)

### 25.1 Four legacy image observations

The legacy application has four populated Product image fields. The source files were previously located under the local project path `PinMaeket/media/products/`; the binary files are not present in the PM documentation repository and have not been copied or transferred during this audit.

| Legacy Product | Visual observation only | Current disposition |
|---|---|---|
| P1 — Tomato | Image appears visually consistent with a tomato listing | LEGACY_MEDIA_ASSET / QUARANTINED / RIGHTS_UNKNOWN / NOT_PUBLISHED |
| P2 — Yellow apple | Image appears visually consistent with a yellow-apple listing | LEGACY_MEDIA_ASSET / QUARANTINED / RIGHTS_UNKNOWN / NOT_PUBLISHED |
| P3 — CR7 figure | Image depicts a group/display with multiple figures and trophies; it does not prove the exact sellable unit or included contents | LEGACY_MEDIA_ASSET / QUARANTINED / RIGHTS_UNKNOWN / NOT_PUBLISHED; additionally blocked by P3 identity gate in Section 24 |
| P4 — Potato | Image appears visually consistent with a potato listing | LEGACY_MEDIA_ASSET / QUARANTINED / RIGHTS_UNKNOWN / NOT_PUBLISHED |

These are visual-content observations only. For none of the four assets is source authorship, copyright ownership, seller permission, license scope, attribution, territory, expiry, or authorization for Catalog-wide use currently evidenced. A visual match to a listing is not evidence of ownership, permission, or exact correspondence to the delivered goods.

### 25.2 Binding media decisions

The target design uses a neutral MediaAsset binary record and separate explicit usage relationships:
- CatalogMediaUsage: exact approved Catalog identity/revision scope.
- StoreProductMediaUsage: one StoreProduct listing scope.
- LegacyMediaAsset: source/provenance classification pending controlled intake; it is neither Catalog media nor Store media by default.

Store listing permission does not grant Catalog permission. A Store-specific photograph must not become a canonical Catalog image by visual similarity, seller association, or content-hash match. If identical bytes are legitimately used in multiple scopes, each usage needs its own scope-specific rights grant, moderation decision, and publication authorization. Storage-level deduplication must not merge those records.

For every transferred asset, the target must preserve source system, legacy row/field/path, transfer actor/time, SHA-256, byte size, server-detected MIME and decoded dimensions, submitter/uploader where known, source URL/reference where known, rights holder/basis/evidence, attribution, expiry, territory, permitted scopes, review/moderation actors and timestamps, and derivative lineage. Missing evidence remains explicitly UNKNOWN/NOT_PROVIDED.

Rights review and moderation are independent. File presence, uploader identity, a Product foreign key, or seller possession is not proof of permission. Seller attestation alone is insufficient for high-risk branded/licensed/celebrity/counterfeit-sensitive claims. Unauthorized scraped internet images must not be accepted. Unsupported authenticity/licensing claims must be removed or supported with corroborating evidence.

### 25.3 Exact status and publication rules

Keep processing, rights, moderation, and publication as independent state dimensions; do not overload a single status field. The architecture contract defines the lifecycle. For the current four assets, the effective disposition is:
- intake: QUARANTINED (logical disposition; no target binary intake has yet occurred);
- rights: UNKNOWN;
- moderation: PENDING;
- usage: UNPUBLISHED / NOT_PUBLISHED.

No public serving, Catalog use, Store listing use, or promotion is allowed until the asset has passed secure processing, explicit rights review for the exact scope, moderation approval, and the relevant identity/listing authorization. Catalog publication additionally requires approved Catalog identity/revision and governance approval. P3 cannot pass that identity gate until Section 24 is closed.

A later controlled transfer into private quarantine may be allowed after target storage, chain-of-custody, security, and retention controls are approved, even while rights remain unknown. Such a transfer is not rights approval and does not authorize publication. If an asset is missing or its source integrity cannot be established, preserve a blocked provenance record; do not replace it with a visually similar image.

### 25.4 Storage/security/legal gates

Before any binary transfer, the target must have:
- replaceable storage abstraction, private immutable/versioned originals, private quarantine, and a distinct public-approved derivative area;
- server-generated storage keys (legacy filesystem paths remain provenance only);
- byte/pixel/dimension/decompression limits; byte-sniffed MIME and signature/extension consistency checks; malware scanning; safe decode/re-encode; SVG rejected by default unless a separately reviewed sanitize/rasterize pipeline is approved;
- EXIF/GPS metadata removal from public derivatives, bounded derivative generation, SHA-256 integrity verification, authorized private previews, and no public origin bypass;
- audited access/review/publication/withdrawal; CDN/cache invalidation and derivative disablement on expiry/withdrawal;
- backup/restore coverage for bytes, metadata, hashes, rights evidence references, and derivative lineage.

The legal retention/deletion schedule, territory-specific rights handling, and any statutory retention or deletion obligations require jurisdiction-specific legal approval. No Iran/Türkiye or other jurisdictional rule or retention duration is assumed here. Until that policy is approved, do not perform destructive deletion or production cutover of media. A backup does not grant publication rights.

### 25.5 Gate matrix delta

| Gate | Status | Closure condition |
|---|---|---|
| Semantic separation of Catalog vs Store media | DESIGN CLOSED | Implement explicit FK-backed usage models; no implicit promotion |
| Target media storage/security pipeline | OPEN — HARD BLOCKER for binary transfer | Approve and verify private quarantine, immutable originals, validation/scanning, derivatives, access controls, cache invalidation, and restore |
| Legacy image provenance and rights | OPEN — HARD BLOCKER for promotion/publication | Establish per-asset source/rights evidence and scope-specific grant; unknown remains blocked |
| Moderation | OPEN per asset | Complete review and record independent moderation decision |
| P1/P2/P4 Store listing use | BLOCKED pending rights/review | Seller/source confirms exact image and provides adequate rights evidence; Store-scoped moderation approval |
| P1/P2/P4 Catalog use | BLOCKED pending identity and Catalog rights/review | Catalog identity/revision approval plus separate Catalog-scope rights and moderation |
| P3 image use | BLOCKED | In addition to all media gates, close exact sellable identity and authenticity/license evidence in Section 24 |
| Binary transfer to private quarantine | NOT AUTHORIZED YET; potentially permitted later | Target storage, security, chain-of-custody, and retention controls approved; transfer logged and hash-verified |

**Current disposition:** all four legacy images remain QUARANTINED / RIGHTS_UNKNOWN / NOT_PUBLISHED. No media binary has been copied, migrated, served, or promoted. The local source files remain untouched. This section authorizes documentation only; it does not authorize code, schema, storage, file, or database changes.


## 26. Vendor/Store ownership lineage — source-code and migration review (2026-11-19)

### 26.1 Source-code facts verified from the current repository branch

The following facts were checked directly against the current branch source, not inferred from the earlier audit summary:

- `Vendor.user` is OneToOne to the user; `Vendor.is_active` defaults to `False`.
- `Store.vendor` is a required ForeignKey with `PROTECT`; `Store.is_active` is a separate admin-approval Boolean and `Store.is_open` is operational opening state.
- `StoreMembership` has OWNER/MANAGER/STAFF roles, active flag, unique (Store, User), and a conditional unique constraint allowing at most one active OWNER per Store.
- The database constraint does **not** itself enforce that the active OWNER's user equals `Store.vendor.user`. Current service-level owner checks compare those values; the target architecture must retain a database-backed cross-row invariant (composite FK/trigger) in addition to service authorization.
- `create_store` creates the Store and its OWNER membership atomically. It does not activate the Vendor; it relies on the Vendor row supplied by its caller.
- `transfer_store_ownership` locks the Store and validates the existing active OWNER against `Store.vendor.user`; it locks/revalidates the target active User, creates or obtains the target Vendor, deactivates the old OWNER membership, activates/promotes the target OWNER membership, and changes `Store.vendor` inside one atomic transaction. A failed step rolls back the whole transfer.
- If transfer creates a new Vendor, it does not explicitly set `is_active`; the new Vendor therefore receives the default `False`. This is a lifecycle coupling that must be resolved before Vendor ACTIVE is enforced as a checkout prerequisite. Do not silently change this legacy behavior during migration.
- The inspected StoreMembership model and ownership-transfer service do not create a dedicated immutable ownership-transfer event/history row. The ordinary current membership rows cannot by themselves reconstruct all past owners or transfer timestamps after old memberships are changed/deactivated.

### 26.2 Migration-history gap — hard blocker

The repository migration chain has a material lineage gap:

- Migration `stores.0008_remove_store_owner_vendor_store_vendor` removes `Store.owner`, creates the Vendor table, and adds nullable `Store.vendor`. It contains no `RunPython`, data migration, or explicit owner-to-Vendor mapping operation.
- Migration `stores.0009_alter_store_vendor` makes `Store.vendor` non-null, again without a data migration or explicit deterministic owner backfill.
- Migration `stores.0010_storemembership` creates the StoreMembership table and its constraints but does not seed OWNER memberships from the removed `Store.owner` relation.
- The current database audit shows all seven extant Stores have exactly one active OWNER matching the current Vendor-linked user. This proves present-state consistency for those seven rows only. It does not establish how the owner values survived the 0008 field removal, who performed any intervening manual/scripted repair, whether any historical owner changes occurred, or whether deleted Store ID 2 had a different owner history.
- Store Admin logs show Store approval-field edits but do not supply the missing owner-to-Vendor migration lineage. The inspected transfer service also does not persist a dedicated transfer-history record.

**Disposition: BLOCKED for historical ownership lineage and safe owner-history migration.** Do not infer that current Vendor.user is the original Store.owner, and do not invent transfer timestamps or previous owners. Do not replay, rewrite, fake-apply, or reverse historical migrations against the main database.

### 26.3 Evidence needed to close the lineage gate

Preferred evidence, in order:
1. A verified database backup/snapshot from immediately before `stores.0008` was applied, with its creation time, database identity, and integrity/hash recorded. Restore it only into a disposable isolated database; never restore over the current/main database.
2. The exact migration execution timeline and any one-off data repair/import scripts used between `0008` and `0010` (or before current OWNER memberships were populated), including operator, timestamp, input/output, and transaction evidence.
3. Any contemporaneous ownership-transfer records, support tickets, signed agreements, or application audit exports that can establish a specific Store's former owner and effective transfer time.
4. If no historical evidence exists, explicitly classify the missing historical owner lineage as UNKNOWN/UNRECOVERABLE. Preserve the current verified owner mapping as a current-state observation with audit timestamp; do not fabricate the past.

For a pre-0008 backup, compare Store primary keys and original owner user IDs with current Store→Vendor→User and active OWNER membership rows. Report added/deleted Stores, changed owner IDs, missing users, duplicate or conflicting owner mappings, and any differences in names/status. Record the backup's provenance and restore verification. A backup is evidence, not authority to overwrite current rows.

### 26.4 Target migration and ownership-event requirements

- Treat current `Store.vendor.user` plus exactly one matching active OWNER membership as the verified **current owner snapshot** for the seven audited Stores only. Keep source Vendor `is_active=false` as LEGACY_STATE_UNRESOLVED; do not map it to SUSPENDED and do not bulk-activate.
- Keep Store approval, Vendor platform lifecycle, Store operational opening, membership role/activity, and payout verification as separate state dimensions.
- Before enforcing Vendor ACTIVE on legacy Stores, define and test a staged transition that preserves the seven currently active Stores unless a reviewed Vendor eligibility decision explicitly changes their access. Resolve the new-Vendor-default-false behavior in ownership transfer.
- New ownership transfers must append an immutable OwnershipTransfer event containing Store, old/new Vendor and User, actor, timestamp, reason/evidence reference, and correlation/idempotency identifiers. Current Store.vendor and OWNER membership remain the effective pointers; history events are append-only and must be written in the same transaction.
- Enforce at most one active OWNER and ensure that OWNER user equals Store.vendor.user at the database boundary, not only in Python. All transfer paths must lock Store, relevant Vendor/User/membership rows in deterministic order and update pointer, memberships, and history event atomically.
- Retain old owner identities as historical actors/references under the approved privacy-retention policy. Never delete/reassign historical Orders or financial records when Store ownership changes.

### 26.5 Acceptance tests and closure

Before this gate closes, disposable PostgreSQL tests must cover:
- owner-to-Vendor migration from a verified pre-0008 snapshot, including duplicate, missing, deleted, and conflicting owner/user rows;
- current-owner reconciliation across Store.vendor and active OWNER membership, with database-level rejection of mismatches;
- transfer success, rollback on each intermediate failure, concurrent transfers, target user already having an inactive membership, and a target Vendor already existing;
- explicit Vendor lifecycle behavior when a new Vendor is created during transfer (no accidental ACTIVE/SUSPENDED inference);
- append-only transfer history with exact actor/time and no rewrite of historical orders/ledger;
- Store ID 2 deletion/history handling without fabricating an extant Store or owner.

**Current result:** present-state owner consistency is VERIFIED for seven current Stores; historical owner lineage across migration 0008 and prior transfers is NOT VERIFIED. The pre-0008 backup or equivalent contemporaneous evidence is the next external evidence dependency. No code, migration, data, or database was changed by this review.


### 26.6 Bounded evidence review closure (2026-11-19)

The promised bounded review of the available mobile-repository Git history and database artifacts is complete. No further broad search is justified unless new contemporaneous evidence is supplied.

**Git evidence (read-only):**
- Initial commit `28960d9` (2026-11-06) defines `Store.owner` as a `OneToOneField(User, on_delete=CASCADE)`. This establishes the pre-Vendor schema's intended one-owner-per-Store structure; it does not identify the actual owner IDs for any Store.
- That initial commit contains only `stores` migrations `0001` through `0007`; no Vendor or StoreMembership migration is present there.
- The available Git history for `stores/migrations/` contains only the initial commit `28960d9` and backup commit `51e1eef`. The latter's Store model includes StoreMembership/OWNER constraints, but contains no row-level ownership data, transfer event history, or evidence of the actual owner-to-Vendor repair.
- The mobile working tree was dirty during inspection. No checkout, reset, stash, clean, or other working-tree mutation was performed.

**Database artifact evidence (read-only):**
- `pinmarket_backup.dump` is a PostgreSQL custom archive created on 2026-11-14 at 16:37 (+03:30). Its migration data records `stores.0008_remove_store_owner_vendor_store_vendor` as applied at 13:00 that day. It is therefore post-0008 and cannot establish the pre-0008 `Store.owner` values.
- `db.sqlite3` contains the pre-0008 `stores_store.owner_id` schema and migration records through `0007`, but contains zero rows in `stores_store` and has no `accounts_user` table. It is structural evidence only, not a populated ownership snapshot.
- The accessible shared-storage scan found no additional database/archive backup containing populated pre-0008 Store/User ownership rows. This is limited to the inspected accessible storage; it is not a claim about every possible external or offline backup.

**Final disposition:**
- Historical owner lineage before migration 0008, and the exact provenance of current owner assignments, remain **UNKNOWN / NOT VERIFIED** from the available evidence. The available Git history proves the old field's schema, not its data values or the correctness of the migration/backfill.
- The separately audited present-state fact remains unchanged: all seven extant Stores have exactly one active OWNER membership matching `Store.vendor.user`. This is a current-state consistency check only.
- Do not infer original owners, transfer dates, or a successful historical data migration. Preserve the current mapping as an observed snapshot with its audit timestamp. If authoritative historical evidence later appears, review it in isolation and reconcile without overwriting current data.
- Close this historical search for this phase. Do not delay unrelated architecture, security-remediation, or implementation-design work while waiting for unavailable lineage evidence. Historical ownership reconstruction/backfill remains blocked; any future migration touching ownership must use an explicitly approved current-state baseline or newly evidenced mapping, with unresolved history kept UNKNOWN.
- No project code, migrations, database, backup, or mobile working tree was modified during this evidence review. This update changes documentation on the isolated PM branch only.


## 27. Current implementation reconciliation — 2026-11-21

This report contains historical evidence sections dated 2026-11-18/19 and must not be read as a current code-status snapshot. The underlying migration-readiness decision remains **NOT READY** for schema migration or application cutover, but several previously listed application-code blockers have since been remediated on the architecture branch.

### 27.1 Resolved code risks
- **RISK-02 — payment simulator production guard:** remediated on PR #5 / branch `fix/commerce-payment-and-shipped-cancellation`; simulator access now requires both `DEBUG=True` and `PAYMENT_SIMULATION=True`, with an explicit view-level guard. Targeted regression passed locally.
- **RISK-03 — shipped cancellation restock:** remediated on PR #5; a paid cancellation after shipment no longer restores inventory. Targeted regression passed locally. Physical return/inspection remains the future mechanism for post-dispatch stock recovery.
- **Catalog service authorization boundary:** Stage D authorization hardening is implemented remotely on `architecture/reconciliation-v3.2`, including draft-write permission checks, scoped endpoint authorization, GTIN review/approval authorization, and audit primitive exposure hardening. A source-level ordering defect in two revision services was also corrected. Local PostgreSQL verification remains pending for this increment.

### 27.2 Readiness blockers that remain open
The following are still not closed and continue to block migration/cutover:
- legacy Product/Variant row-level mapping and exact SaleUnit/package semantics;
- historical OrderItem SaleUnit provenance and final snapshot contract decisions;
- legacy media rights/provenance and target media security pipeline;
- Vendor/Store historical ownership lineage and lifecycle mapping;
- order-history retention/snapshot implementation and related deletion protections;
- payment/return/settlement implementation work beyond the simulator guard and shipped-cancellation safety fix;
- reproducible focused PostgreSQL verification for the current Stage D authorization implementation;
- fresh documented backup/restore rehearsal with integrity/checksum verification;
- remaining production-readiness/security items and cutover evidence.

### 27.3 Verification classification
The previously recorded 51-test Review Workflow/Governance/Publication PostgreSQL gate is **LOCALLY VERIFIED** as of 2026-11-21. It must not be generalized to the full Catalog/Media/Measurement suite or to the newly implemented Stage D authorization surface, because that broader/current focused gate has not yet been rerun after the latest authorization changes.

No development or production migration is authorized by this reconciliation. PRs #2–#5 remain Draft/unmerged unless separately approved.
