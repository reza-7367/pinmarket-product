# PinMarket — Catalog/Commerce Acceptance Test Matrix v1

**Status:** Test design; no tests were added or executed  
**Scope:** Catalog, taxonomy, attributes, packaging, Commerce, inventory, migration, orders, payments, permissions  
**Safety:** Documentation only.

## 1. Test strategy

Use layered verification:
- unit tests for pure validation/conversion/state transitions;
- model/constraint tests against PostgreSQL for unique/check/FK behavior;
- service integration tests for atomic operations and audit/outbox;
- authorization tests for role/scope/tenant isolation;
- concurrency tests using independent DB connections and transaction-aware test cases;
- migration tests on a disposable copy of isolated `pm_dev`;
- end-to-end tests for customer and seller flows.

SQLite is not a substitute for PostgreSQL constraint, locking, partial unique index, or PostGIS tests. Test results must include exact commands, DB backend, commit SHA, and pass/fail counts.

## 2. Catalog identity and revisions

| ID | Scenario | Expected result |
|---|---|---|
| CAT-001 | Create Product identity without Variant and attempt publication | Rejected |
| CAT-002 | Product has one valid Variant | Publication can proceed if all other gates pass |
| CAT-003 | Variant references Model belonging to another Product | DB/service rejects |
| CAT-004 | ProductModelRevision pins wrong ProductRevision | Rejected |
| CAT-005 | Variant revision pins wrong Product/Model revision | Rejected |
| CAT-006 | Published revision is edited in place | Rejected; new revision required |
| CAT-007 | Revision number duplicated for one identity | Unique constraint rejects |
| CAT-008 | New revision publication races with another publication | One consistent published pointer; no mixed parent revisions |
| CAT-009 | Parent revision is draft/unpublished | Child publication rejected |
| CAT-010 | Catalog identity is deactivated/retired | Historical references remain readable; no physical deletion |

## 3. Matching, duplicate prevention, and merge

| ID | Scenario | Expected result |
|---|---|---|
| MAT-001 | Exact valid GTIN match | Strong candidate for same trade item |
| MAT-002 | Invalid GTIN check digit | Rejected as identifier evidence |
| MAT-003 | Same name but different brand/model/attributes | No automatic merge |
| MAT-004 | Same manufacturer model code and brand | High-confidence candidate; approval still required |
| MAT-005 | Ambiguous candidate | Remains review-required |
| MAT-006 | Merge same entity type with self-reference | Rejected |
| MAT-007 | Merge would create redirect cycle | Rejected |
| MAT-008 | Merge Product with Variant | Rejected (type mismatch) |
| MAT-009 | Merge requires conflicting GTIN assignments | Blocked until collision resolved |
| MAT-010 | Two-person merge approval by same actor | Rejected |
| MAT-011 | Two distinct authorized approvers | Accepted only after all validation passes |
| MAT-012 | Merge after orders exist | Historical snapshots and order line identity unchanged |

## 4. Taxonomy and Attributes

| ID | Scenario | Expected result |
|---|---|---|
| ATT-001 | AttributeDefinition created with unsupported type | Rejected |
| ATT-002 | Scope changed after creation | Rejected absent controlled conversion migration |
| ATT-003 | Value attached to wrong owner scope | Rejected |
| ATT-004 | TEXT value exceeds configured length/pattern | Rejected |
| ATT-005 | INTEGER/DECIMAL outside min/max | Rejected |
| ATT-006 | BOOLEAN receives non-boolean payload | Rejected |
| ATT-007 | DATE receives invalid date | Rejected |
| ATT-008 | SINGLE_CHOICE receives zero or multiple choices | Rejected |
| ATT-009 | MULTIPLE_CHOICE exceeds max choices | Rejected |
| ATT-010 | Choice belongs to another AttributeDefinition | Rejected at DB/service boundary |
| ATT-011 | Inactive choice selected in new revision | Rejected |
| ATT-012 | Existing published value references a choice later deactivated | Historical value remains valid/readable |
| ATT-013 | Child Category inherits parent Attribute | Effective config includes inherited rule |
| ATT-014 | Child Category adds permitted Attribute | Effective config includes child addition |
| ATT-015 | Child disables required inherited Attribute with active dependency | Rejected |
| ATT-016 | Attribute data type differs across categories | Impossible; definition type is central |
| ATT-017 | Attribute unit dimension incompatible with selected unit | Rejected |
| ATT-018 | Product page renders Product, Model, selected Variant attributes | Each value shown only at its own scope; no accidental override |

## 5. Packaging, SaleUnit, and GTIN

| ID | Scenario | Expected result |
|---|---|---|
| PKG-001 | Variant has no SaleUnit | Rejected |
| PKG-002 | Variant SaleUnit changed after published sales | New Variant identity or controlled migration; no silent mutation |
| PKG-003 | VariantPackage references another Variant | Rejected |
| PKG-004 | CommercialPackage conversion factor is zero/negative | Rejected |
| PKG-005 | Package and SaleUnit dimensions differ | Rejected |
| PKG-006 | CommercialPackage optionally references VariantPackage of another Variant | Rejected |
| PKG-007 | GTIN with invalid length/check digit | Rejected |
| PKG-008 | Same current valid GTIN assigned to two trade items | Unique constraint rejects |
| PKG-009 | GTIN reassigned while historical assignment exists | Requires controlled correction and second-person approval |
| PKG-010 | Package revision changes | Historical GTIN assignment remains pinned to old exact revision |

## 6. Commerce and offer rules

| ID | Scenario | Expected result |
|---|---|---|
| COM-001 | Create duplicate Store + Variant StoreProduct | Unique constraint rejects |
| COM-002 | Same Variant offered by two different Stores | Allowed as two StoreProducts |
| COM-003 | Multiple StoreOffers for one StoreProduct | Allowed; all share same Inventory |
| COM-004 | StoreOffer points to unrelated StoreProduct | Rejected |
| COM-005 | Store-specific title/description edited | Does not alter Catalog Product/Variant |
| COM-006 | Catalog revision changes | Does not silently overwrite StoreProduct/Offer fields |
| COM-007 | StoreOffer price changes after order | Existing OrderItem snapshot unchanged |
| COM-008 | Catalog Variant not published/active | Offer cannot be purchased |
| COM-009 | Store is inactive/suspended | Offer cannot be purchased under approved eligibility rules |
| COM-010 | Offer deactivated | Historical Orders and Inventory ledger remain |

## 7. Inventory and concurrency

| ID | Scenario | Expected result |
|---|---|---|
| INV-001 | Inventory opening balance created from legacy stock | Exact Decimal balance and opening movement |
| INV-002 | Opening movement batch retried | No duplicate movement or doubled balance |
| INV-003 | Sale decrements shared StoreProduct inventory | All offers reflect same balance |
| INV-004 | Two concurrent checkouts compete for final quantity | No oversell; one atomic success or all fail |
| INV-005 | One item in multi-store order unavailable | No inventory decrement for any line |
| INV-006 | Payment finalization callback replayed | No duplicate stock decrement |
| INV-007 | Pre-dispatch paid cancellation | Exact quantity restored once |
| INV-008 | Shipped VendorOrder transitions to cancelled | No immediate restock; recovery/return case required |
| INV-009 | Return request created | No restock |
| INV-010 | Goods received but not inspected | No restock |
| INV-011 | Partial return inspected; only part sellable | Only accepted sellable quantity restored |
| INV-012 | Duplicate inspection/receipt event | No double restock |
| INV-013 | Damaged returned goods | No sellable balance increase |
| INV-014 | Manual inventory adjustment | Reason, actor, approval, movement and balance atomic |
| INV-015 | Balance differs from movement sum | Reconciliation fails loudly; no silent adjustment |

## 8. Orders, payments, and history protection

| ID | Scenario | Expected result |
|---|---|---|
| ORD-001 | Checkout creates multi-store parent Order | One VendorOrder per included Store |
| ORD-002 | OrderItem created | Exact identity, package, unit, quantity, price, and line snapshot persisted |
| ORD-003 | Store renamed after purchase | Historical VendorOrder still displays snapshot name |
| ORD-004 | Product/Variant renamed or retired | Historical OrderItem still displays snapshot |
| ORD-005 | Store/Product physical deletion attempted while referenced | PROTECT/reject; history preserved |
| ORD-006 | Customer account deleted | Order retained with approved pseudonymization/null relation |
| ORD-007 | Delivery fee settings change | Historical VendorOrder fee snapshot unchanged |
| ORD-008 | Order total recalculated | Equals persisted snapshot totals exactly |
| PAY-001 | Browser returns success without provider verification | Payment remains unconfirmed |
| PAY-002 | Verified callback received twice | One capture, one allocation, one stock deduction |
| PAY-003 | Provider captured but inventory validation fails | Durable refund obligation; no stock decrement |
| PAY-004 | Provider callback arrives after timeout | Query provider by merchant reference; no duplicate operation |
| PAY-005 | Refund exceeds captured refundable amount | Rejected |
| PAY-006 | Partial refund allocated to one VendorOrder | Other allocations unchanged |
| PAY-007 | Payment allocation sum differs from capture amount | Transaction rejected |
| PAY-008 | Vendor payout callback replayed | No duplicate payout/ledger debit |
| PAY-009 | Commission rule changes after order | Existing assessment unchanged |
| PAY-010 | Vendor settlement retry | Same ledger entries not settled twice |

## 9. Authorization and governance

| ID | Scenario | Expected result |
|---|---|---|
| SEC-001 | Catalog Viewer attempts edit | Denied |
| SEC-002 | Editor attempts self-approval | Denied for sensitive changes |
| SEC-003 | Reviewer approves own submitted change | Denied |
| SEC-004 | User outside category scope edits entity | Denied |
| SEC-005 | Store STAFF attempts cancel | Denied |
| SEC-006 | Store MANAGER attempts ownership transfer | Denied |
| SEC-007 | Store member accesses another Store's VendorOrder | 404/denied without existence leakage |
| SEC-008 | Fake OWNER membership inconsistent with Vendor.user | Denied |
| SEC-009 | Audit event modified/deleted through normal app/admin | Denied |
| SEC-010 | User attempts delete Order through admin | Denied |
| SEC-011 | Suspended Vendor/Store state changes during checkout | Payment finalization rechecks under transaction |
| SEC-012 | Permission revoked concurrently with sensitive operation | Operation rechecks authorization at service boundary |

## 10. Legacy migration tests

| ID | Scenario | Expected result |
|---|---|---|
| MIG-001 | Same source row processed twice | Idempotent; no duplicate target rows |
| MIG-002 | Same batch resumed after partial failure | Already verified rows not duplicated |
| MIG-003 | Missing Category or unknown unit | Row blocked; no guessed SaleUnit |
| MIG-004 | Ambiguous Catalog match | Review required; no auto-merge |
| MIG-005 | Legacy Product price mapped | StoreOffer price preserved exactly in Toman |
| MIG-006 | Legacy stock mapped | Inventory opening balance exact in approved SaleUnit |
| MIG-007 | Historical OrderItem mapping | Original FK/source ID and snapshot preserved |
| MIG-008 | Current mutable Product name used for backfill | Provenance marked reconstructed, not historical |
| MIG-009 | Legacy Cart has no items | No CartItem fabricated |
| MIG-010 | Target StoreProduct uniqueness conflict | Row blocked; no overwriting existing offer/stock |
| MIG-011 | Source/target stock mismatch | Batch fails reconciliation |
| MIG-012 | FK orphan discovered | Migration stops before cutover |
| MIG-013 | Rollback after backfill | Legacy remains authoritative; target batch marked rolled back, not deleted |
| MIG-014 | Cutover with blocked/unverified rows | Rejected |

## 11. Current known test gaps to close before migration

- No direct `cart/tests.py` suite (current cart behavior is mostly tested indirectly).
- No PostgreSQL concurrency tests for payment finalization, cancellation, and return receipt.
- The Stage D catalog service-authorization increment has focused regression coverage in code, but the current focused PostgreSQL verification has not yet been executed after the latest authorization changes.
- The historical note about 14 failures belongs to an older baseline snapshot and must not be treated as current evidence; reproduce any failure set before making a green/failed-baseline claim.
- Current test count is not equivalent to coverage of the target architecture.

This matrix remains a design/acceptance artifact. Execution evidence is recorded separately in `CATALOG_IMPLEMENTATION_STATUS.md` and must distinguish locally verified tests from unexecuted scenarios.


## 12. Snapshot provenance and migration retry tests

| ID | Scenario | Expected result |
|---|---|---|
| MIG-007 | Current Product title/description copied to snapshot | Provenance RECONSTRUCTED_FROM_CURRENT_SOURCE; never CAPTURED_AT_CHECKOUT |
| MIG-008 | Historical OrderItem quantity has no confirmed physical unit | Exact integer preserved; SaleUnit remains UNKNOWN; migration blocks conversion |
| MIG-009 | Derived parent Order total backfilled | Formula/version and source components retained; provenance DERIVED_FROM_CAPTURED_COMPONENTS |
| MIG-010 | Source row changes after human review | STALE_SOURCE; approval invalidated; no silent target write |
| MIG-011 | Batch crashes during one Order aggregate | Transaction rolls back all aggregate snapshots and ledger completion |
| MIG-012 | Same Order aggregate retried after successful commit | Existing target refs/checksums verified; no duplicate snapshots |
| MIG-013 | Legacy opening movement batch replayed | Unique source-event key prevents duplicate movement/balance |
| MIG-014 | Vendor legacy false flag with default-false provenance | Never auto-map to SUSPENDED or ACTIVE; route through review |
| MIG-015 | Media path exists but bytes/rights are unverified | Keep media reference provisional; do not publish as canonical Catalog media |
