# PinMarket — Vendor Status and Order Lifecycle Remediation Design v1

**Status:** v1 lifecycle policy approved under owner delegation (2026-11-18); implementation pending  
**Scope:** Legacy Vendor/Store activation semantics and paid VendorOrder cancellation/inventory restoration  
**Safety:** Documentation only. No application code, migration, schema, or database rows changed.

## 1. Evidence from current code and isolated data

### 1.1 Vendor activation

Verified in current `main` source:
- `Vendor.is_active` is a BooleanField with `default=False`.
- The Vendor creation path in store registration uses `Vendor.objects.get_or_create(... defaults={"name": ...})`; it does not explicitly activate the Vendor.
- Public store discovery/detail and product detail currently filter on `Store.is_active` (and Product.is_active), not `Vendor.is_active`.
- `finalize_payment()` validates Product and Store existence/active/open state; it does not validate `Vendor.is_active`.
- The isolated `pm_dev` audit found 3 inactive Vendors, each associated with active Stores (7 active Stores total).
- The read-only ownership consistency query returned zero inconsistent Stores: all 7 passed the exactly-one-active-OWNER matching `Vendor.user` test.

Interpretation:
- `Vendor.is_active` is currently not an enforced marketplace eligibility gate in the inspected discovery, product-detail, and payment paths.
- Its false values are consistent with the model default and do not establish that those businesses were explicitly suspended.
- Do not activate/deactivate Vendors in bulk or add new enforcement until the field's intended semantics and legacy provenance are decided.

### 1.2 Order cancellation and stock

Verified in current `orders/models.py`:
- `shipped -> cancelled` is currently an allowed transition.
- On any paid cancellation, `VendorOrder.change_status()` adds each OrderItem quantity back to `Product.stock`, regardless of whether the package was merely being prepared or already shipped.
- The stock restoration and status change are inside one transaction and the Order/VendorOrder/Product rows are locked in a consistent order.
- Duplicate cancellation is idempotent because the current status is checked before restoration.
- Existing tests explicitly assert that paid cancellation restores stock, but do not distinguish pre-dispatch cancellation from post-dispatch return.
- The order UI allows OWNER/MANAGER cancellation; STAFF can advance normal states but cannot cancel. This authorization policy must be preserved unless separately revised.

Business risk:
- Once shipped, goods may be with a courier or customer. Restoring them to available stock immediately can create phantom inventory and overselling.
- A post-dispatch cancellation is not equivalent to an unshipped cancellation. It is a return/refusal/recovery workflow and requires confirmation of physical receipt and condition before restock.

## 2. Approved Vendor/Store activation semantics

Keep the concepts separate:

- `Vendor.is_active`: account/business-level eligibility or suspension flag applying across all Stores owned by that Vendor.
- `Store.is_active`: store-specific publication/approval state.
- `Store.is_open`: operational state for accepting orders now; not an approval or account-suspension flag.
- `Product.is_active`: store-specific product listing availability in the legacy model.

If adopted, the effective public/checkout eligibility invariant should be:

`Vendor active AND Store active AND Store open (where operationally required) AND Product active`.

The Vendor gate should apply consistently to:
- public store discovery and store detail;
- product detail and offer discovery;
- cart validation and checkout;
- payment finalization (revalidation inside the transaction);
- seller-side operations where a suspended Vendor must not transact.

Administrative review and account recovery paths must remain available to authorized staff.

### 2.1 Legacy backfill must not infer suspension from the current Boolean alone

Because the field defaults to false and the registration code does not explicitly set it:
1. Inspect Vendor creation dates, associated Store approval history, admin logs, and any available pre-change backup.
2. Determine whether false means never activated, explicitly suspended, or merely unused legacy default.
3. Produce a per-Vendor reviewed mapping with provenance and reason.
4. Only then backfill a canonical status (prefer an explicit lifecycle/status and suspension metadata over a bare Boolean).
5. Add consistent eligibility enforcement only after data is reconciled and regression tests cover all entry points.

Do not silently set all three current Vendors to active or suspended. Do not equate active Stores with approved Vendor accounts without a documented rule.

### 2.2 Approved target lifecycle and migration guard

For the target marketplace, represent Vendor account state explicitly, for example:
- `PENDING_REVIEW`
- `ACTIVE`
- `SUSPENDED`
- `CLOSED`

Keep Store approval/publication and Store operational state independent. Store approval does not automatically override a Vendor suspension. Vendor suspension should make all its Stores non-purchasable without deleting their data or changing historical orders.

Replace the legacy Boolean with explicit account lifecycle and separate payout verification fields in the target schema. Preserve the source Boolean and source checksum in the migration ledger; map existing rows to `LEGACY_STATE_UNRESOLVED` until reviewed. The new Vendor eligibility gate must be rolled out only after a controlled onboarding/verification transition so the seven currently active Stores are not silently removed from discovery.

## 3. Approved order lifecycle and inventory rules

### 3.1 Separate fulfillment cancellation from returns

Approved v1 fulfillment transitions remain `pending → processing → shipped → completed`, with cancellation available only through the permitted role/workflow and only as a fulfillment-state outcome. Customer cancellation requests are eligible while the affected VendorOrder is PENDING; after PROCESSING they require support/Vendor review. Parent Order cancellation is permitted only while all child VendorOrders are PENDING. A shipped-to-cancelled transition, if used to record refusal/failure, is not a customer cancellation entitlement and never proves physical return. A separate return/refusal/recovery case is mandatory after dispatch.

### 3.2 Inventory effects

| Event | Inventory effect |
|---|---|
| Unpaid order cancelled | No restock; payment finalization has not decremented stock |
| Paid order cancelled while pending/processing, before dispatch | Restore the exact committed quantity once |
| Paid order transitions from shipped to cancelled | No immediate stock restoration; open/associate return or recovery case |
| Paid order shipped | No stock restoration |
| Return/refusal requested after shipment | No immediate stock restoration |
| Returned goods physically received and inspected as sellable | Restock only the accepted quantity, once |
| Returned goods damaged/unsellable | Do not add to sellable stock; record disposition separately |

For partial returns, only the accepted returned quantity is restored. The return flow must not assume all OrderItems are returned together.

### 3.3 Idempotency and inventory ledger

The current status guard prevents duplicate restoration through the same cancellation transition, but the target inventory architecture should not rely solely on mutable stock arithmetic.

Introduce an immutable `InventoryMovement` ledger linked to a business source:
- payment allocation / sale decrement;
- pre-dispatch cancellation reversal;
- accepted return receipt;
- inventory correction with reason and approval.

Each movement should include:
- StoreProduct/Inventory identity;
- quantity in the canonical SaleUnit;
- movement type and signed quantity;
- source entity and source line;
- actor/system actor;
- timestamp and reason;
- idempotency key or unique source-event constraint;
- optional inspection/disposition reference.

A duplicate event must not create a second movement. Current stock is the controlled aggregate of movements (or a transactionally maintained balance backed by the ledger). A direct edit to the balance must not be the only audit record.

### 3.4 Return case minimum lifecycle

A later return module should define at least:
- requested;
- authorized/rejected;
- in_transit/awaiting_receipt (where courier return applies);
- received;
- inspected;
- partially_accepted / accepted / rejected;
- closed.

Restock is triggered only by an authorized receipt/inspection operation, not by request creation or status change alone. Return authorization, refund/payment reversal, and inventory acceptance are related but distinct decisions.

## 4. Transaction and concurrency requirements

Preserve existing protections in `finalize_payment()`:
- lock the parent Order;
- serialize payment against cancellation;
- validate all child VendorOrders before any stock decrement;
- lock resources in deterministic order;
- decrement all stock atomically;
- mark paid only after all checks and decrements succeed;
- retain idempotent repeated payment behavior.

For cancellation/return:
1. Lock parent Order, then VendorOrder, then Inventory/StoreProduct rows in deterministic primary-key order.
2. Re-read persisted status and payment state after locks.
3. Validate allowed transition and actor permission inside the service boundary, not only in the view.
4. Create the state transition, status/audit record, and inventory movement in the same transaction.
5. Enforce uniqueness/idempotency at database level for each restoration/receipt source event.
6. Never restock shipped goods merely because a cancellation endpoint was called.
7. Handle payment refund state separately; current `Order.paid` Boolean is not sufficient for real payment/refund accounting.

## 5. Required regression and acceptance tests

### Vendor status
- New Vendor's initial lifecycle state is explicit and intentional.
- A suspended Vendor's Stores are not publicly discoverable or purchasable.
- Store approval does not reactivate a suspended Vendor.
- Activating a Vendor does not automatically approve inactive Stores.
- Cart and checkout reject stale items after Vendor suspension.
- Payment finalization rechecks Vendor state under transaction locks.
- Admin recovery and historical order access remain possible.
- Existing legacy Vendor rows are migrated only from reviewed provenance.

### Cancellation and stock
- Paid pending cancellation restores exact quantities once.
- Paid processing cancellation restores exact quantities once.
- Shipped-to-cancelled follows the existing DM-055 transition contract, but does not restore stock immediately; it creates/links a return or recovery case.
- Completed cancellation is rejected.
- Return request does not restock.
- Receipt without inspection does not restock.
- Inspection accepts only the sellable quantity.
- Partial return restores only accepted quantity.
- Duplicate receipt/inspection event cannot restock twice.
- Concurrent cancellation and payment remain serialized.
- Concurrent return receipt and duplicate event remain serialized.
- Unpaid cancellation never restores stock.
- STAFF cannot cancel; OWNER/MANAGER retain the approved cancellation permission under DM-056. Inventory effects remain state-aware and do not imply physical return.

## 6. Migration sequencing

1. Document current state and capture a verified backup.
2. Resolve Vendor lifecycle semantics and map each legacy Vendor with provenance.
3. Add target Vendor lifecycle fields/constraints in a staged migration (design only until separately approved).
4. Backfill reviewed Vendor states; verify active Store behavior and seller access.
5. Introduce inventory ledger structures without removing the legacy stock field.
6. Backfill opening balances with explicit `opening_balance` provenance; do not invent historical movements.
7. Introduce safe pre-dispatch cancellation movements and return receipt movements.
8. Update service layer and views together; retain compatibility until tests pass.
9. Run targeted unit, integration, permission, transaction, and PostgreSQL concurrency tests.
10. Reconcile stock balances against ledger and source Orders before cutover.
11. Retire legacy stock mutation paths only after reconciliation.

## 7. Scope boundaries and remaining implementation inputs

The v1 policy choices for payment/refunds/settlement, customer cancellation window, no courier integration, and no partial shipments are approved in the Finance, Delivery, and Architecture Decision Queue documents. This design leaves the following implementation inputs for later technical/legal validation:
- exact jurisdictional retention/accounting treatment for damaged or unsellable goods;
- whether suspended Vendor dashboard access is read-only or further restricted (historical orders and legal/financial records must remain accessible to authorized support roles);
- return carrier/receipt evidence format if an external carrier is used in a later release.

No implementation, migration, or data mutation is authorized by this design.


## 6. Approved Vendor lifecycle policy (2026-11-18)

Separate two independent dimensions.

**Platform account lifecycle**
- PENDING_REVIEW: onboarding not yet approved; Store publication remains independently reviewed.
- ACTIVE: eligible for normal marketplace operation, subject to each Store's own ACTIVE/open state.
- SUSPENDED: immediate block on new discovery and checkout across all Stores owned by Vendor; retain seller access only for permitted remediation, support, records, and settlement review.
- CLOSED: no new sales; historical Orders, ledger, disputes, refunds, and legal records remain accessible under restricted permissions.

**Payout verification**
- UNVERIFIED, PENDING, VERIFIED, REJECTED, EXPIRED.
- Verification is required before payout, but does not rewrite captured Orders or hide historical Store records.
- Vendor may operate while payout verification is pending only where policy/law permit; proceeds remain held and cannot be withdrawn.
- Vendor suspension is distinct from payout verification and always blocks new sales.

**Effective eligibility:** Vendor account ACTIVE AND Store ACTIVE AND Store operationally open (where checkout requires open) AND Offer/Variant sellable. Payout additionally requires payout verification VERIFIED and no financial/legal hold.

**Legacy mapping:** all existing Vendor rows remain UNREVIEWED until creation/approval/suspension history is inspected. The observed default-false Boolean is not mapped to SUSPENDED or PENDING automatically. Existing active Stores do not prove Vendor verification. No bulk activation/deactivation.


## 8. Section 22 provenance conclusion

Section 22 confirms all three current Vendor records were created on 2026-11-13 with `is_active=false`, while linked Users are active and all seven associated Stores are active/open. The source model default is false and registration `get_or_create` does not explicitly activate Vendor. No Vendor Admin log entries exist. This strongly supports treating the legacy false value as `LEGACY_STATE_UNRESOLVED` (likely default/uninitialized), not as proof of suspension. It does not exclude out-of-admin changes. Store Admin logs show the approval field `تایید شده توسط ادمین` was edited for Store IDs 3–9; current active values are separately confirmed. Store ID 2 has a deletion log.

Migration rule: do not map these Vendor rows to target SUSPENDED and do not bulk-activate them. Preserve the raw legacy Boolean and provenance; resolve eligibility through the new Vendor review workflow before enforcing Vendor gating on legacy Stores. A controlled transition plan is required so the rollout does not unexpectedly hide all seven currently active Stores.


---

## 8. Implementation drift and Logistics cross-domain release blocker (verified 2026-11-30)

This addendum records a source-level reconciliation against Product repository `main`. It clarifies that the target policy in Sections 3–5 is **not yet correctly implemented** in the inspected source snapshot.

### 8.1 Exact source evidence

Inspected source snapshot:
- `orders/models.py` blob: `90f5543c55097bd0f0433627b7ec4b8ae1558178`
- `orders/tests.py` blob: `1c7879a19ace29fed3dde5bcd8f42360142ee557`
- `orders/services.py` blob: `d5b257ca19ff6eb4811d56c63bcd23828e3bcd9e`

In `VendorOrder.change_status()`, whenever `new_status == 'cancelled'` and the parent Order is paid, the current code sums all OrderItem quantities and increments `Product.stock`. It does this without checking whether the previous status was `pending`, `processing` or `shipped`.

The same source permits `shipped -> cancelled`. Therefore a paid VendorOrder can be physically with a Courier or recipient while a cancellation status change immediately makes its full quantity available for sale again.

The test suite verifies stock restoration for paid cancellation while the VendorOrder is still in its initial `pending` state:
- `StatusTests.test_cancel_after_payment_restores_stock` exercises a pending paid VendorOrder.
- `VendorOrderStatusViewTests.test_cancel_requires_reason_and_restores_stock_once` also exercises the pending-state UI cancellation flow.
- The duplicate-cancellation test proves only that the same cancellation does not restore twice. The inspected test suite does not include a shipped-to-cancelled stock-safety test. The implementation branch is nevertheless unconditional for every prior status, so the missing shipped-path test leaves the defect undetected.

The existing transaction locks and duplicate-status guard are useful concurrency/idempotency controls, but they do not establish physical return or make post-dispatch stock restoration correct.

### 8.2 Required correction — release blocker

The target invariant already approved in Sections 3–5 remains mandatory:
- Paid cancellation before physical handover may reverse the exact committed quantity once, subject to the authoritative no-handover result.
- Once physical handover may have occurred, cancellation alone must not restore stock.
- An UNKNOWN handover outcome must be reconciled before any stock effect.
- After handover, Logistics owns physical Custody/recovery/return coordination.
- Stores records actual return receipt and inspection.
- Stock Owner authorizes sellable/non-sellable disposition; only accepted sellable quantities may generate stock-restoration movements.
- Finance refund and commission/payable reversal remain independent from physical receipt and inventory disposition.

The correction must preserve the approved customer cancellation window, OWNER/MANAGER authorization and STAFF restriction. Do not solve this by simply removing `shipped -> cancelled` without defining the separate commercial cancellation and physical Shipment/return representation.

### 8.3 Required implementation and test work

1. Replace status-only stock arithmetic with an auditable, source-linked inventory movement path.
2. Distinguish pre-handover cancellation from post-handover cancellation/refusal/recovery using authoritative fulfillment/handover evidence; do not assume the legacy `shipped` status is sufficient proof unless explicitly mapped.
3. Ensure the cancellation operation, inventory movement and audit record are atomic and idempotent.
4. Add tests proving no stock restoration for confirmed handover, UNKNOWN handover, return-in-transit, receipt without inspection, and damaged/non-sellable return.
5. Add positive tests for exact pre-handover reversal, accepted partial return, duplicate receipt/disposition and concurrent operations.
6. Replace the existing tests that currently expect unconditional paid-cancellation restoration; preserve tests for valid pre-handover restoration.
7. Run targeted Django tests and PostgreSQL concurrency tests; record exact commands, environment, results and commit SHA.

### 8.4 Release status

- Source-level defect: **CONFIRMED** in the listed inspected blobs.
- Corrective implementation: **NOT DONE**.
- Regression/concurrency proof for corrected behavior: **NOT DONE**.
- Shared Product/Orders–Logistics contract: **NOT PUBLISHED**; effective version/time and approval reference **UNSET**.
- Product delivery Section 11: remains operative until the prospective shared boundary is formally approved and effective.
- No code, tests, migration, schema or data were changed by this documentation addendum.

This is a release blocker, not a new business-policy decision and not authorization to modify production or live data.
