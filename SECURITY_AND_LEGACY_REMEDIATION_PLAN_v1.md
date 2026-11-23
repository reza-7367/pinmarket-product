# PinMarket — Security and Legacy Remediation Plan v1

**Status:** Approved remediation sequence; no implementation performed
**Target:** Isolated PM branch/database only
**Baseline:** Read-only audit and source review dated 2026-11-18
**Safety:** Design and planning only. No Python code, migration, schema, or data changed.

## 1. Purpose and execution order

This plan closes the known high-severity risks before Catalog/Commerce cutover. It deliberately separates urgent legacy safety fixes from the larger Catalog migration. Every code fix must be delivered in a narrowly scoped PR with focused regression tests; schema changes require a disposable PostgreSQL clone and a verified restore point.

Priority order:
1. Authorization correctness and payment-simulator fail-closed behavior.
2. Shipped-cancellation inventory defect.
3. Historical Order retention/snapshots.
4. Cart consistency and idempotency.
5. Phone identity, verification, and authentication throttling before public launch.
6. Catalog/Commerce schema and migration only after the above gates.

## 2. RISK-01 — Vendor order-detail authorization query hardening (defense in depth)

**Observed source path:** `orders.views.order_detail` performs a membership-based join with an OWNER-specific Vendor.user condition; canonical helpers exist in `stores.permissions`.

**Required remediation:**
- Replace bespoke relationship joins with one canonical permission selector/service that returns only VendorOrders the requester may view.
- Evaluate the exact StoreMembership row: active membership; MANAGER/STAFF are valid for their own Store; OWNER is valid only if the same Store's Vendor.user is the requester.
- Avoid combining unrelated multi-valued relation predicates across different SQL join aliases.
- Keep customer access restricted to their own parent Order. A Vendor must never see sibling VendorOrders from other Stores in the same parent Order.
- Apply the same selector to list, detail, status, cancellation, exports, and any future API endpoints.
- Re-check permission at service boundary for mutations; view-level filtering alone is insufficient.

**Required regression matrix:**
- Customer sees own order, not another customer's order.
- MANAGER and STAFF see only their Store's VendorOrder.
- OWNER sees only when Vendor.user matches.
- A forged/stale OWNER membership with mismatched Vendor.user is denied.
- A user with legitimate membership in Store A and forged OWNER row in Store B cannot use Store A membership to satisfy Store B access.
- Cross-Store parent Order never leaks other VendorOrder lines or address beyond the intended Store scope.
- Inactive membership is denied immediately.
- Status mutation and cancellation re-check exact Store scope under transaction.

Source review nuance: `order_detail` uses chained predicates across the multi-valued `store__memberships` relation, which can produce an over-broad candidate redirect when different membership rows satisfy different predicates. However, the redirect target `vendor_order_detail` re-runs `get_store_membership_or_404()` and validates OWNER against the same Store's Vendor.user before rendering any data. Therefore the reviewed path does not currently establish a confirmed cross-Store data disclosure; the remaining issue is defense-in-depth, an avoidable redirect/404 discrepancy, and a fragile query pattern. Replace the candidate query with the canonical selector and test that the initial route itself denies forged cross-Store membership. Do not describe this as a proven data leak unless a regression test demonstrates one. Do not weaken existing OWNER/MANAGER/STAFF permissions.

## 3. RISK-02 — Payment simulator must fail closed in production

**Observed defect:** `FreshMarket/settings.py` allows an explicit `PAYMENT_SIMULATION=1` even when `DEBUG=0`, and `simulate_payment()` checks only `PAYMENT_SIMULATION`. Therefore a production misconfiguration can expose a payment-success simulator.

**Required behavior:**
- Simulator endpoint is available only when both DEBUG is true and an explicit PAYMENT_SIMULATION flag is true.
- In every non-debug environment, simulator endpoint returns 404 regardless of a misconfigured flag.
- PAYMENT_SIMULATION defaults to false when absent.
- Django system/deployment check must report an error when PAYMENT_SIMULATION is true while DEBUG is false.
- The simulator must never be reachable through a public route, callback, or alternate endpoint in production.
- Real gateway callbacks must use server-side signature verification and provider verification; browser redirects are never payment evidence.

**Tests:** DEBUG false + flag true denies; DEBUG false + flag false denies; DEBUG true + flag false denies; DEBUG true + flag true permits only the simulator path. Add configuration/system-check tests.

## 4. RISK-03 — Shipped cancellation and inventory restoration

**Observed defect:** `VendorOrder.ALLOWED_TRANSITIONS` currently permits `shipped → cancelled`, and `change_status()` restores every OrderItem quantity to `Product.stock` for any paid cancellation without checking the previous state. Thus a dispatched shipment can be cancelled and its stock incorrectly made available again. The status log is written atomically, but there is no physical-return evidence or InventoryMovement ledger.

Preserve the approved status transition contract unless a later decision explicitly supersedes it. A transition from shipped to cancelled is not proof that goods have returned.

- Before dispatch (pending/processing): paid cancellation may reverse the exact sale movement once.
- After dispatch: cancellation does not restore inventory.
- Post-dispatch refusal/return requires a ReturnCase, physical receipt, inspection, and accepted saleable quantity.
- Partial return restores only inspected accepted quantity.
- Damaged/unsellable goods are recorded as a disposition and never added to sellable balance.
- Use immutable InventoryMovement with unique source-event idempotency.
- Payment refund, Vendor payable reversal, and inventory restock remain separate events.

**Tests:** shipped cancellation no restock; duplicate return receipt no duplicate movement; partial accepted quantity only; damaged quantity not restocked; concurrent duplicate event serializes safely; pre-dispatch cancellation restores exactly once.

## 5. RISK-04 — Order history and deletion protection

Before weakening legacy FKs or changing Product/Store ownership:
- Add immutable Order, VendorOrder, and OrderItem snapshot fields or normalized snapshot tables.
- Snapshot customer/address values as captured at checkout with privacy and retention policy.
- Snapshot Store name/address/contact and delivery method/fee/distance/dispatch choice.
- Snapshot Product title/description/category/unit, Catalog/Variant revision, StoreOffer/package, exact unit price, quantity, currency, and line total.
- Keep source FKs for navigation where useful, but history rendering and financial reconstruction must not depend on live mutable records.
- Reconstructed legacy fields must carry provenance and confidence; current Product/Store data is not represented as guaranteed historical truth.
- Change dangerous CASCADE behavior only after snapshot coverage and FK dependency audit; use PROTECT/RESTRICT or nullable SET_NULL only when justified.
- Prevent ordinary Admin deletion and bulk deletion for Orders, VendorOrders, OrderItems, Products, Stores, payment, ledger, audit, and inventory movement records.
- Anonymization is a controlled retention workflow, not cascading deletion.

**Exact audited legacy order evidence:** OrderItem prices and quantities are captured; delivery fee/distance/dispatch flag are captured. The 1,041,500 Toman parent total is derived, not a separately persisted legacy field. Preserve source components and derivation provenance.

## 6. RISK-05 — Legacy Cart consistency

Before Cart cutover:
- Reconcile multiple Cart rows per user and define one canonical active cart.
- Make cart line identity unique by cart + StoreOffer + package choice.
- Use Decimal quantity and validate exact Variant sale increment.
- Recalculate totals server-side from current StoreOffer, but surface price/availability changes and require customer confirmation before checkout.
- Cart is not an inventory reservation and must never imply stock is held.
- On expiry/unavailability, preserve or clearly mark unavailable lines; never silently substitute another Variant.
- Add transactional handling for session-cart/database-cart synchronization and concurrent add/update requests.

## 7. RISK-06 — Authentication and mobile identity

Before public production:
- Use the custom AUTH_USER_MODEL with normalized mobile as the login identifier, consistent with the identity decision.
- Normalize Persian/Arabic digits and canonicalize country prefix before uniqueness checks.
- Phone verification is a separate state; unverified numbers cannot perform protected high-risk actions.
- OTPs are short-lived, single-use, hashed at rest, rate-limited by account, phone, IP, and device/session signals, and never logged.
- Add login, OTP request, OTP verification, password reset, and account recovery throttling.
- Use secure password hashing and remove any ASCII-only restriction unless a documented security reason exists.
- Prevent account enumeration through uniform responses and timing controls.
- Recovery and phone-change flows require re-verification and audit.

## 8. Test baseline recovery

The historical full suite reported 335 tests with 14 failures. This is not a green baseline and must not be represented as passing.

Required sequence:
1. Capture exact current commit, Python/Django/PostgreSQL versions, settings module, and database name.
2. Run focused suites for stores permissions, order services, cancellation, payment, and model constraints on an isolated test database.
3. Classify each known failure as product defect, stale test, environment issue, or expected behavior change. No blind test deletion or weakening.
4. Fix one coherent failure group per PR and preserve failing output.
5. Run full suite after targeted failures are understood; capture exact result and ensure tests use PostgreSQL for locking/constraints.
6. Run migration tests from both empty DB and restored legacy snapshot.
7. Run concurrency tests with independent DB connections; SQLite is not an acceptable substitute for PostgreSQL locking verification.

## 9. Backup and restore gate

Before the first schema migration:
- Create a fresh logical backup of isolated pm_dev.
- Record PostgreSQL version, database encoding, extensions, schema version, and checksum.
- Restore into a second disposable database with a distinct name/user.
- Run manage.py check, showmigrations, row-count reconciliation, FK integrity checks, and a representative order rendering/query.
- Record restore duration and exact commands.
- Never overwrite the source pm_dev during rehearsal.
- Keep the original PinMaarket database completely outside the migration workflow.

## 10. Stop conditions

Stop a phase if:
- any authorization test leaks cross-Store data;
- payment simulator is reachable outside DEBUG;
- stock can be restored without physical return/inspection after dispatch;
- Order history depends on mutable Product/Store values;
- payment or inventory idempotency is not enforced at database level;
- source/target monetary or quantity reconciliation differs;
- test baseline failures are unexplained;
- backup restore is not verified.

No implementation or migration is authorized by this document alone. The owner has delegated policy decisions, but schema/code work still proceeds through isolated, reviewed implementation PRs and verified disposable databases.


## 11. Source-review evidence and severity calibration

Reviewed current source files in the isolated PM branch:
- `FreshMarket/settings.py`: `PAYMENT_SIMULATION` accepts an explicit environment value of `1` even when `DEBUG=False`; `orders.views.simulate_payment` only checks the flag. This is a confirmed fail-open configuration path.
- `orders/models.py`: `shipped → cancelled` is allowed; the cancellation branch in `VendorOrder.change_status` restores Product.stock without checking the prior state. This is a confirmed post-dispatch restock defect.
- `orders/views.py`: `order_detail` builds a candidate through chained multi-valued membership filters, but redirects to `vendor_order_detail`, which calls the canonical `get_store_membership_or_404` before rendering. The reviewed flow is a hardening issue, not a confirmed cross-Store disclosure. Test both the first endpoint and redirect target.
- `stores/permissions.py`: canonical helpers correctly require active membership and match OWNER to the same Store's `Vendor.user`; retain this as the single authorization source.

RISK-02 and RISK-03 are confirmed blockers. RISK-01 is a defense-in-depth/query-correctness hardening task and should not be represented as a demonstrated data breach without a failing exploit test.
