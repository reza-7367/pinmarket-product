# PinMarket — Payment, Refund, Commission, and Vendor Settlement Design v1

**Status:** Finance architecture and v1 policy approved under owner delegation (2026-11-18); implementation pending  
**Approved constraints used:** One customer payment for the parent Order (DM-048/DM-050); separate VendorOrder per Store; separate accounting/settlement per Vendor; stock deducted atomically at payment (DM-052); payment simulator only today (DM-060)  
**Safety:** Documentation only. No code, migration, schema, or data changed.

## 1. Decisions already fixed (do not reopen)

1. Customer checks out once and pays once for the parent Order, even when multiple Stores are included.
2. One parent Order contains one VendorOrder per Store.
3. Each Store fulfills its own VendorOrder and has its own delivery fee.
4. Platform accounts for and settles with each Vendor separately.
5. Inventory is deducted only at successful payment finalization.
6. If any item is unavailable at finalization, no inventory is deducted from any item; payment must not be captured as a successful completed purchase without a compensating refund/recovery path.
7. Current payment integration is a simulator; real gateway integration is not implemented.

This resolves the old OPEN-005 sub-question "one payment vs per Store": the approved model is one parent-order payment. The payment gateway may still have multiple attempts, callbacks, and refunds, but not one independent customer checkout payment per Store.

## 2. Bounded finance domains

Separate these concerns:
- **Customer payment:** money collected from customer for the parent Order.
- **VendorOrder allocation:** attribution of the parent payment amount to each Store shipment.
- **Commission calculation:** platform fee / commission policy for each VendorOrder or line.
- **Vendor payable:** amount owed to Vendor after commission, refunds, adjustments, and holds.
- **Settlement:** actual payout/transfer to Vendor.
- **Refund:** money returned to customer; does not automatically imply inventory restock.
- **Inventory disposition:** stock returned only after physical receipt and inspection where dispatch occurred.

Never represent all of these with one `Order.paid` Boolean.

## 3. Logical entities

| Entity | Main fields / relations | Invariant |
|---|---|---|
| Payment | Order FK, amount, currency, state, idempotency key | Parent-order customer payment intent/record |
| PaymentAttempt | Payment FK, gateway/provider, provider reference, requested amount, state, timestamps | Many attempts may belong to one Payment |
| PaymentEvent | Attempt/Payment FK, provider event ID, event type, raw safe payload, verified timestamp | Provider callbacks are idempotent and auditable |
| PaymentAllocation | Payment FK, VendorOrder FK, allocated gross amount, currency | Allocations sum exactly to captured customer amount, with explicit treatment of shared delivery/tax/discount |
| Refund | Payment FK, amount, reason, state, idempotency key | Refund cannot exceed captured refundable amount |
| RefundAllocation | Refund FK, PaymentAllocation or VendorOrder/OrderItem FK | Identifies which vendor allocations/lines are reversed |
| CommissionRule | Versioned rule, scope, rate/fixed amount, effective interval | Rule applied at order time is pinned |
| CommissionAssessment | VendorOrder/line FK, rule revision, base amount, commission, calculation snapshot | Immutable result for that order |
| VendorLedgerEntry | Vendor FK, source financial event, signed amount, currency | Append-only vendor balance ledger |
| VendorSettlement | Vendor FK, period/batch, payout state, total | Groups payable entries for payout |
| VendorSettlementLine | Settlement FK, VendorLedgerEntry FK | Each ledger entry settled at most once (or partially under explicit model) |
| PayoutAttempt | Settlement FK, provider/bank reference, state | Actual payout attempts are idempotent |

Provider raw payloads must be minimized, encrypted or access-restricted where necessary, and must not retain secrets or card data prohibited by the gateway contract.

## 4. Payment state machine

Recommended Payment states:
- `CREATED`
- `PENDING`
- `AUTHORIZED` (only if provider supports separate authorization)
- `CAPTURED`
- `PARTIALLY_REFUNDED`
- `REFUNDED`
- `FAILED`
- `CANCELLED`
- `REQUIRES_REVIEW`

Rules:
- A browser redirect is never proof of payment.
- Only a server-verified provider callback or server-to-server verification can transition to CAPTURED.
- Provider event IDs and idempotency keys are unique.
- Replayed callbacks do not double-capture, double-decrement stock, double-create allocations, or double-credit vendor ledgers.
- A payment can have multiple attempts, but only one successful capture should settle the parent Order unless the gateway's documented split-capture model is explicitly adopted.
- Order payment state is derived from Payment records; legacy `Order.paid` remains a compatibility projection during transition, not the financial source of truth.

## 5. Atomicity across payment and inventory

The difficult case is: provider has captured money, but inventory finalization cannot succeed.

A database transaction cannot atomically commit with an external payment provider. Use a state machine and compensating action:

1. Create Payment and PaymentAttempt with a unique idempotency key.
2. Request gateway operation using a stable merchant reference.
3. Verify provider result server-to-server.
4. In one local transaction, lock Order, Payment, VendorOrders, and Inventory rows in deterministic order.
5. If inventory and eligibility checks pass:
   - create sale InventoryMovements;
   - update balances;
   - create PaymentAllocations;
   - mark Payment CAPTURED and Order paid;
   - create vendor ledger entries/commission assessments as policy permits;
   - write AuditEvent and OutboxEvent.
6. If provider capture is confirmed but inventory cannot be committed:
   - mark Payment/Order `REQUIRES_REVIEW` or `REFUND_PENDING`;
   - do not decrement any inventory;
   - create a durable refund obligation and OutboxEvent;
   - retry refund idempotently;
   - reconcile provider state until refund succeeds or requires manual action.
7. Never tell the customer the payment failed merely because the local callback timed out; query provider state by merchant reference.
8. Never silently discard a successful capture.

The exact ordering between authorization and capture depends on gateway capabilities. Prefer authorize → reserve/validate → capture only if a reliable authorization/capture API exists, but do not introduce inventory reservation in v1 without explicit approval. If the gateway only supports immediate capture, the compensation path above is mandatory.

## 6. Payment allocation across VendorOrders

For a parent Order with several VendorOrders:
- Create one Payment for the total customer amount.
- Create one PaymentAllocation per VendorOrder.
- Each allocation includes item gross, that Store's delivery fee, and explicit allocations of shared discounts/taxes if applicable.
- Sum of allocations must equal captured amount exactly.
- Use deterministic rounding and allocate any residual minor unit using a documented stable rule.
- Delivery fee belongs to the relevant VendorOrder and must not be mixed into product commission base unless the commission policy explicitly says so.
- A parent Order with one VendorOrder still follows the same allocation structure.

## 7. Commission policy — alternatives considered (historical; Section 11 is normative)

The options below document the decision history. The approved v1 model is a percentage of eligible merchandise subtotal with a contract-specific Vendor rate, as defined in Section 11. No other option is active for v1.

| Model | Description | Advantages | Risks / open questions |
|---|---|---|---|
| A. Percentage of item subtotal | Rate × eligible product line subtotal; delivery excluded | Simple, scales with order value | Returns/discounts/tax treatment must be specified |
| B. Category-based percentage | Rate varies by Catalog Category | Supports different margins by category | Requires category revision pinning and rate governance |
| C. Per-Vendor negotiated rate | Contract rate for each Vendor, possibly with category overrides | Flexible commercial contracts | More complex versioning and admin operations |
| D. Fixed fee per order/line | Fixed amount per VendorOrder or item | Predictable | Can distort low-value orders; allocation/refund complexity |
| E. Hybrid | Base percentage plus fixed fee, caps/floors | Commercial flexibility | Highest complexity and dispute surface |

For any selected model, pin the exact CommissionRule revision and calculation basis to the order at payment time. Later rule changes must not rewrite existing payable balances.

## 8. Vendor ledger and settlement

Use an append-only VendorLedgerEntry rather than calculating current payable from mutable Orders on every screen.

Potential entry types:
- `SALE_PROCEEDS`
- `PLATFORM_COMMISSION`
- `DELIVERY_ADJUSTMENT` (only if platform collects/pays delivery)
- `REFUND_REVERSAL`
- `RETURN_ADJUSTMENT`
- `MANUAL_ADJUSTMENT` (requires reason and independent approval)
- `PAYOUT`
- `HOLD` / `RELEASE`

Every entry references a source event and uses a unique idempotency key. Vendor balance is derived from ledger entries; settlement batches consume payable balances but do not erase entries.

A payout must be represented separately from a settlement calculation:
- settlement calculates what is owed;
- payout attempts move money;
- a failed payout leaves the amount payable and retryable;
- duplicate provider callback cannot pay or settle twice.

## 9. Refund and return separation

Refund reasons can include:
- payment captured but order could not be fulfilled;
- pre-dispatch VendorOrder cancellation;
- post-dispatch return/refusal accepted;
- partial quantity refund;
- price/fee correction approved by support.

Refund and inventory effects are separate:
- refund may occur without physical stock return (e.g. lost/damaged goods);
- returned goods may be unsellable and not restocked;
- refund allocation must reverse the relevant vendor payable/commission according to the chosen contract;
- refund never rewrites the original OrderItem price/quantity.

## 10. Security, reconciliation, and audit

- Verify gateway signatures and query transaction state server-to-server.
- Never trust client-provided amount, status, provider reference, or success flag.
- Use unique provider event IDs, merchant references, and idempotency keys.
- Store only safe provider metadata; never log secrets or full card data.
- Use decimal/integer minor-unit monetary representation with explicit Toman/Rial currency and rounding policy; no binary float.
- Separate roles: finance operator, finance approver, vendor, support, system callback.
- Sensitive refund, manual adjustment, and payout actions require permission and audit; high-risk actions require independent approval.
- Reconcile daily: provider captured/refunded totals ↔ Payment/Refund records ↔ Order totals ↔ PaymentAllocations ↔ VendorLedger ↔ Payouts.
- Unmatched transactions enter a review queue; no silent balancing entries.

## 11. Superseded decision checklist (historical; resolved by owner delegation)

### Business policy
1. Commission basis: percentage of product subtotal, category rates, vendor contract, fixed fee, or hybrid.
2. Commission rate(s), caps/floors, and effective-date policy.
3. Whether delivery fee is collected by platform, passed through to Vendor, or paid to a courier; who bears delivery refunds.
4. How discounts/promotions are funded and allocated across Stores.
5. Refund allocation across VendorOrders for a single parent payment.
6. Vendor payout timing: after payment, after shipment, after delivery, or after a return window.
7. Minimum payout threshold, payout schedule, and handling of bank transfer failure.
8. Whether negative Vendor balances are carried forward or withheld from future settlements.
9. Tax/VAT and invoice responsibilities.
10. Whether partial shipment and partial capture are supported.

### Technical/provider policy
1. Gateway provider and support for authorization/capture, partial refund, idempotency, signed webhooks, and query API.
2. Payment timeout and reconciliation schedule.
3. Exact currency code/storage convention and rounding.
4. Whether vendor payouts use platform bank transfer manually or a provider payout API.

The questions above were resolved for the v1 architecture under the owner's explicit delegation and are recorded in Sections 11–14. Contract-specific rates, provider procurement, and jurisdiction-specific tax/legal details remain operational/legal inputs; they do not reopen the logical architecture.


## 11. Approved v1 commission and settlement policy

- Commission is a percentage of eligible merchandise subtotal, excluding Store delivery fee and separately itemized tax.
- Vendor-funded discounts reduce the commission base; platform-funded discounts do not reduce Vendor gross. Discount funding source is captured per line/order.
- Commission rule is versioned and the exact applied rule/rate is pinned to each VendorOrder allocation. No global percentage is assumed.
- Each Vendor requires an accepted/signed commission contract rate before onboarding/payout. Missing rate blocks payout and new Vendor activation; do not fabricate or backfill a rate.
- Vendor payable begins only after confirmed payment capture. Release occurs after confirmed delivery plus a 7-calendar-day return/dispute hold, then weekly settlement.
- Negative Vendor balances carry forward and block payout; manual write-off requires dual approval.
- Refunds/chargebacks reverse the affected VendorOrder allocation and commission proportionally; delivery fee treatment follows fault and disclosed policy.

## 12. Amount denomination and legacy mapping

All current legacy `Product.price`, `OrderItem.price`, and `VendorOrder.delivery_fee` values are integer Toman. Target monetary amounts use integer Toman with explicit `amount_denomination=TOMAN` and `currency_identity=IRR`. Do not multiply legacy amounts by ten during database migration. Gateway adapters convert only at the provider boundary according to its documented unit. The legacy paid Boolean is not sufficient proof of gateway settlement; preserve it as legacy payment state and label provider evidence UNKNOWN.

## 13. Multi-Vendor payment, cancellation, and refund allocation

One successful parent Order capture remains the customer payment model. Allocation is recorded per VendorOrder. Customer cancellation may be requested for one PENDING VendorOrder; parent cancellation only while every child VendorOrder remains PENDING. A sibling VendorOrder may continue independently. After PROCESSING, cancellation requires support/Vendor review; after dispatch, return/receipt/inspection determines inventory acceptance. Refunds are allocated only to affected VendorOrder(s), with idempotent provider refund transactions and proportional commission reversal.

## 14. Reconciliation and idempotency invariants

- PaymentIntent and PaymentTransaction have provider-scoped unique idempotency keys; webhook event IDs are unique and signature-verified.
- A duplicate success callback cannot create a second capture, second stock decrement, or second Vendor payable.
- Refund requests are durable stateful records; retries reuse the same provider idempotency key and reconcile provider outcome before retrying.
- Parent capture amount equals the sum of VendorOrder allocations plus explicitly recorded taxes/fees/discounts; every allocation is reconcilable to source lines.
- Settlement batches are immutable once finalized; corrections are compensating ledger entries, never edits to settled rows.
- Gateway amount denomination and integer conversion are explicit; no float arithmetic.
