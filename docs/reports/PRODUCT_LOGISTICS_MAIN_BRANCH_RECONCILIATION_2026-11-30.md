# Product–Logistics Main-Branch Reconciliation — 2026-11-30 Findings

**Recorded in the active Product branch:** 2026-12-06  
**Review baseline:** `reza-7367/pinmarket-product`, `feature/f1-provisioning-installer` at `c64467b37eed547769c5244ed0f9906b7716667d`  
**Compared source line:** the eight documentation commits unique to `main` at the time of comparison  
**Disposition:** findings preserved; no merge or cherry-pick; cross-domain implementation remains deferred.

## 1. Purpose and scope

This report preserves the substantive information in the eight commits that existed on `main` but not on the active continuation branch when the branches were compared on 2026-12-06. Those commits were documentation-only. Their content was reviewed and reconciled against the active branch's current source and canonical documents.

This is a historical/source-reconciliation record, not a new business-policy decision, implementation authorization, or declaration that the future Product–Logistics contract is effective.

## 2. The eight main-only commits

| Commit | Commit message | Information preserved here |
|---|---|---|
| `eef80cbbf2f82f048eaeeec11e9eca640c4bbc2b` | docs(orders): record prospective Logistics V1 delivery alignment | Current vs prospective delivery policy; domain responsibility; historical/in-flight compatibility; release gates |
| `4bb6ea51bbf7f54349685bbae06f0fc78c17bd59` | docs(orders): record verified post-dispatch stock implementation drift | Paid post-dispatch cancellation stock-restoration defect; required invariant and remediation/test criteria |
| `0d5870e7aef48454e54a2ead659002f115aa64d8` | docs(architecture): record Logistics V1 cross-domain release reconciliation | Cross-domain release status and non-claims |
| `cc4cb469e8bb4f61d27da323916d1095694ed1a6` | docs(readme): surface Logistics V1 release blocker | Release-blocker summary and distinction between target behavior and runtime support |
| `c168760ce8d5daa3d4742db0f0e0a1b90001f9aa` | docs(orders): clarify cancellation test coverage gap | Existing cancellation tests cover pending-state restoration, not shipped-state safety |
| `4e9a84b8dc7425180225568e9102a739bbf5ab6d` | docs(stores): record Logistics source contract gaps | Store hours, pricing semantics, missing readiness/Courier/fulfillment source facts |
| `e45fce84421029858962e042788f467df33da038` | docs(architecture): record Stores source gaps for Logistics | Source evidence and interpretation of the Stores contract gaps |
| `1e0a46d5f47fc2f76c32cdeab16694a169a1d576` | docs(readme): surface Stores source gaps for Logistics | Summary of the same Stores source gaps |

All eight commits changed Markdown documentation only. They did not change application code, migrations, schemas, tests, workflows, or data. Their information is retained in this report rather than reintroducing obsolete root-level documents or merging the branch history.

## 3. Delivery responsibility: operative policy vs prospective Logistics V1

The preserved alignment is:

- Until one shared Product/Orders–Logistics contract is formally approved, versioned, published, and assigned an explicit timezone-aware effective timestamp, the existing Store-managed-only Product V1 delivery policy remains operative for newly authorized Product fulfillment.
- Orders and fulfillment generations authorized before the shared effective boundary retain the policy applicable when authorized. Publication must not silently convert in-flight or historical fulfillment.
- The prospective Logistics V1 direction recorded in the main-only addendum allows PinMarket-managed Couriers and qualified Store-introduced Couriers, both admitted and controlled under PinMarket Logistics rules.
- A Store-introduced Courier is not a Store-only fulfillment path and is not exempt from Logistics assignment, custody, operational controls, tracking, or proof requirements.
- No third-party carrier integration or customer pickup is implied.

The recorded responsibility boundary is:

| Domain | Responsibility |
|---|---|
| Product / Orders | Parent Order, VendorOrder, commercial status, customer payment relationship, and authorization of each fulfillment generation |
| Stores | Store readiness, package preparation, physical handover confirmation, return receipt, and inspection evidence |
| Logistics | Shipment, Mission, Courier eligibility/assignment, operational execution, custody, tracking, delivery attempts, final proof, recovery, and return transport |
| Stock Owner / Inventory | Inventory disposition and whether received goods may return to sellable stock |
| Finance | Refund, Vendor payable, Courier earning, commission, and settlement; refund is not proof of physical return or inventory acceptance |

The Parent Order and one VendorOrder per Store remain intact. Each authorized VendorOrder fulfillment generation retains its own Shipment identity; Mission coordination must not merge commercial or custody identities.

**Release gates remain open:** both repositories must record the same immutable contract ID/version, effective timestamp/timezone, and approval references; Product/Orders must accept fulfillment-generation and historical-compatibility clauses; the post-dispatch stock defect must be corrected and independently accepted; runtime support must not be claimed before implementation and acceptance evidence exist.

**Status:** target direction was recorded as owner-approved in the historical addendum; the shared contract is NOT PUBLISHED, its effective version/time and cross-repository approval references remain UNSET. This report does not make it effective.

## 4. Confirmed post-dispatch cancellation / stock-restoration defect

The main-only documentation commits cited these source blobs:

- `orders/models.py`: `90f5543c55097bd0f0433627b7ec4b8ae1558178`
- `orders/tests.py`: `1c7879a19ace29fed3dde5bcd8f42360142ee557`
- `orders/services.py`: `d5b257ca19ff6eb4811d56c63bcd23828e3bcd9e`

The active feature branch at the review baseline was checked directly. Its `orders/models.py`, `orders/tests.py`, and `orders/services.py` have those same blob SHAs; therefore this is not merely an obsolete finding from a different code snapshot.

In `VendorOrder.change_status()`, a paid order being changed to `cancelled` causes the method to sum the VendorOrder's item quantities, lock the corresponding Products in sorted order, and increment Product stock. The restoration is conditioned on the new status being `cancelled` and the parent order being paid; it does not distinguish the previous VendorOrder status or establish physical return, Store receipt, inspection, or Stock Owner disposition.

The inspected tests include:
- `StatusTests.test_cancel_after_payment_restores_stock`, which exercises a pending paid VendorOrder;
- `VendorOrderStatusViewTests.test_cancel_requires_reason_and_restores_stock_once`, which exercises pending-state UI cancellation;
- a duplicate-cancellation test, which verifies that a repeated cancellation does not restore stock twice.

The inspected tests do **not** establish safe stock behavior for a shipped-to-cancelled transition. The unconditional implementation path is the defect; the missing shipped-path test allowed it to remain undetected.

### Required invariant and remediation boundary

1. A paid cancellation before physical handover may reverse the exact committed quantity once, subject to authoritative no-handover evidence.
2. Once physical handover may have occurred, cancellation alone must not restore stock.
3. An UNKNOWN handover outcome must be reconciled before any stock effect.
4. After handover, Logistics owns physical custody, recovery, and return coordination.
5. Stores records actual return receipt and inspection.
6. Stock Owner authorizes sellable/non-sellable disposition; only accepted sellable quantities may generate stock-restoration movements.
7. Finance refund and commission/payable reversal remain independent of physical receipt and inventory disposition.
8. Preserve the approved customer cancellation window and OWNER/MANAGER authorization, including STAFF restrictions. Do not solve this merely by deleting a status transition without defining the commercial cancellation and physical Shipment/return representation.

Required implementation and evidence include an auditable, source-linked inventory movement path; authoritative handover/fulfillment evidence; atomic and idempotent cancellation, movement, and audit behavior; negative tests for confirmed/unknown handover, return-in-transit, receipt without inspection, and damaged/non-sellable return; positive tests for valid pre-handover reversal and accepted partial return; and focused concurrency tests.

**Current disposition:** defect remains present in the active branch source snapshot identified above. Corrective implementation and corrected regression/concurrency proof are NOT DONE in the evidence reviewed for this reconciliation. This is a release blocker, not authorization to change code, schema, migrations, or live data as part of this documentation-only batch.

## 5. Stores source-contract gaps for Logistics V1

The original read-only audit cited these Product source blobs:

- `stores/models.py`: `c1912811a263e00874874a8f028ae3247a2cae0a`
- `stores/permissions.py`: `4e95e44b90bcd4e166fddc036e3a6daea5e15f4d`
- `stores/services.py`: `4d3651dcc1aabe52e35763169d6c4aac62e8c825`
- `orders/views.py`: `085b090a5c066e430bf5e042f2a9666b5bab1b3d`

The active branch's `stores/models.py`, `stores/services.py`, and `orders/views.py` were checked at the review baseline and matched the cited blobs. The main-only audit's findings therefore remain relevant to the inspected active source snapshot.

### Existing facts

- Store has `is_active` (admin approval) and `is_open` (manual operational open/closed flag).
- `StoreWeeklyHours` represents weekly hours with seven weekday rows and CLOSED, OPEN_24H, or REGULAR status; REGULAR supports up to two shifts.
- Legacy `Store.delivery_mode` means free/paid delivery-fee pricing, with base fee, per-kilometre fee, free threshold, and delivery radius. It is a **pricing mode**, not a Courier responsibility mode.
- Store membership roles are OWNER, MANAGER, and STAFF. OWNER validity is checked against the actual Vendor owner; cancellation permission is limited to OWNER/MANAGER.
- Checkout calculates the legacy Store delivery fee and creates a VendorOrder with `deliver_at_opening`, `delivery_fee`, and `delivery_distance_km`.

### Missing or unproven source facts

The inspected source does not expose:
- a Store-owned preparation lead-time / expected preparation-duration field;
- a date-specific holiday/exception schedule separate from weekly hours and manual `is_open`;
- an immutable, revisioned Store readiness or working-hours snapshot/acknowledgement contract for Logistics;
- a Courier identity/registration relation or Store-introduced Courier qualification/authorization relation;
- a Courier responsibility choice distinct from the free/paid delivery-fee setting;
- a VendorOrder delivery-responsibility snapshot or explicit fulfillment-generation/source revision field.

The inspected VendorOrder model does not itself contain a delivery-responsibility mode or a revisioned Logistics readiness snapshot. The Parent Order stores destination fields in the current legacy model.

### Required interpretation

1. Weekly hours and manual open/closed facts may be consumed as legacy inputs only after source authority, freshness, effective-time, and revision/acknowledgement semantics are agreed.
2. Never interpret `Store.delivery_mode = free/paid` as “Store Courier vs PinMarket Courier”.
3. The previously recorded Store preparation waiting-time requirement remains a target source fact, but its source field was not present in the inspected Product model. Identify or add it through a Stores-owned workflow before Logistics consumes it.
4. Store-introduced Couriers must be admitted and controlled by Logistics; Store membership or a Store account is not Courier qualification.
5. Missing fields are source-contract gaps, not authorization to invent a schema or silently modify Product.

**Status:** the historical source inspection is preserved; the Stores source contract and preparation-time source remain OPEN. No Product code, schema, migration, or data change is authorized by this report.

## 6. Branch reconciliation decision

At the comparison checkpoint, the active feature branch and `main` were diverged (633 commits ahead and 8 behind). The eight commits unique to `main` were reviewed individually. Their substantive information is preserved above and linked from the canonical index, open-decisions register, project state, and roadmap.

**Do not merge `main`, cherry-pick these documentation commits, or use `main` as the export source solely to preserve this information.** The active feature branch remains the continuation and snapshot source. This report deliberately preserves the findings without reintroducing obsolete root-level documents or changing branch history.

## 7. Change and test record

- Documentation-only reconciliation.
- No application code, test, migration, schema, workflow, database, role, grant, key, deployment, or live data changed.
- No tests were run; they are not warranted for this documentation-only change.
- This report does not close the post-dispatch defect, approve the shared Product–Logistics contract, or authorize the deferred Stores/Orders/Logistics integration.
