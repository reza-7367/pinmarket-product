# PinMarket — Delivery Responsibility and Fulfillment Design v1

**Status:** v1 delivery policy approved under owner delegation on 2026-11-18  
**Confirmed constraints:** One VendorOrder per Store; each Store fulfills its own goods; each Store has its own delivery fee; checkout may defer dispatch to first opening (DM-050, DM-053, DM-058, DM-040)  
**Safety:** Documentation only. No code, migration, or data changed.

## 1. Existing behavior and boundary

Implemented today:
- one parent Order can include multiple Stores;
- each Store receives a separate VendorOrder;
- each VendorOrder has its own delivery fee and calculated distance;
- Store controls free/paid pricing, per-km formula, free threshold, radius;
- Store open/closed and weekly schedule affect checkout; customer may choose wait for first opening or remove the Store;
- current status flow is pending → processing → shipped → completed, with cancellation allowed from non-final states;
- no courier integration, dispatch slot, proof of delivery, delivery assignment, or delivery responsibility model is implemented.

A delivery fee formula does not define who physically delivers the parcel, who bears loss/damage, who tracks it, or who is responsible for failed delivery.

## 2. Delivery responsibility options (decision history; v1 choice in Section 11)

| Option | Description | Benefits | Costs / risks |
|---|---|---|---|
| A. Store-managed delivery | Each Store arranges and performs delivery; PinMarket records status and delivery evidence | Fastest operational start; fits current per-Store fulfillment | Variable quality; limited tracking; dispute resolution needs evidence |
| B. Platform-managed courier | PinMarket contracts/dispatches couriers and coordinates pickup/dropoff | Consistent tracking and service levels | Courier network, support, insurance, payments, operational complexity |
| C. Third-party courier integration | Store or platform requests a courier through provider API | Less fleet operation; tracking may be integrated | Provider coverage, API dependency, service failure and fee changes |
| D. Hybrid by Store/region | Store chooses supported delivery method from platform-approved modes | Flexible rollout across regions/categories | More complex checkout, fee responsibility, status, refund and SLA rules |

The owner-delegated v1 choice is Store-managed delivery only (see Section 11). The other options are future-release alternatives, not active v1 modes.

## 3. Approved v1 approach and future extensibility

### Phase 1 — Store-managed delivery with platform recordkeeping
For a limited launch, the simplest operational scope is:
- Store remains responsible for packing, dispatch, and delivery;
- VendorOrder records the promised dispatch window, fee, and delivery details captured at checkout;
- Store records dispatch timestamp and tracking/reference text if available;
- customer sees status and support contact;
- proof-of-delivery and dispute evidence are retained where available.

This is the approved v1 policy. It avoids inventing a courier network before the marketplace has operational coverage.

### Phase 2 — Pluggable delivery method
Add a DeliveryMethod identity/configuration and a VendorOrder delivery snapshot:
- method: STORE_DELIVERY, CUSTOMER_PICKUP, PLATFORM_COURIER, THIRD_PARTY;
- responsibility owner;
- dispatch origin and destination snapshots;
- fee payer and fee recipient;
- expected dispatch/delivery window;
- provider/courier reference;
- tracking events;
- proof-of-delivery metadata;
- cancellation/failed-delivery reason.

The v1 schema/workflow must expose only STORE_DELIVERY. Keep a future-compatible abstraction, but CUSTOMER_PICKUP, PLATFORM_COURIER, and THIRD_PARTY remain unavailable until a separately approved release.

## 4. Target delivery entities

| Entity | Purpose |
|---|---|
| DeliveryMethod | Stable definition of a supported method |
| StoreDeliveryConfiguration | Store-specific supported methods, service area, hours, fee policy |
| VendorOrderDeliverySnapshot | Immutable method, address, fee, promised window and responsibility at checkout |
| Shipment | Physical parcel or grouped consignment; supports future partial shipment |
| ShipmentItem | OrderItem quantity assigned to a shipment |
| CourierAssignment | Courier/provider assignment, if applicable |
| DeliveryEvent | Append-only picked-up, in-transit, attempted, delivered, failed, returned events |
| DeliveryProof | Signature/photo/OTP/geolocation evidence with strict privacy and retention controls |
| DeliveryFeeAllocation | Links charged fee to VendorOrder and any courier payable |

One VendorOrder may initially map to one Shipment. If partial shipments are later approved, a VendorOrder may have multiple Shipments and ShipmentItems whose quantities sum to the VendorOrder's fulfillable quantities.

## 5. Lifecycle separation

Do not overload VendorOrder fulfillment status with every courier event.

VendorOrder high-level status:
- pending
- processing
- shipped
- completed
- cancelled

Shipment state:
- planned
- ready_for_pickup
- picked_up
- in_transit
- delivery_attempted
- delivered
- failed
- returning
- returned

A VendorOrder can be marked shipped when the parcel is handed to the delivery responsibility owner (exact event depends on chosen method). It becomes completed only when delivery completion is evidenced under the chosen policy.

A post-dispatch cancellation/refusal follows the existing approved status transition where appropriate, but does not restock inventory. A separate return/recovery workflow tracks physical parcel movement; restock only follows receipt and inspection.

## 6. Approved delivery fee accounting policy

Current fee calculation (base + per-km, rounded up to 500 Toman; optional free threshold and radius) remains the approved legacy-compatible calculation for v1, subject to checkout snapshotting and explicit customer display.

- Delivery is performed and arranged by the Store; the Store receives the delivery fee as a pass-through, excluded from commission.
- Failed-delivery cost follows fault: Store fault, customer unavailable/redelivery, or platform error. Record the reason and allocation; do not silently net it against unrelated Vendor funds.
- Delivery fee refund treatment follows the reason and the approved refund policy: unperformed delivery fee is refundable on Store/platform cancellation; customer-caused failed delivery/redelivery may incur a documented fee only when disclosed before checkout and permitted by law.
- Each VendorOrder displays its own fee; the parent Order aggregates the captured child fees.
- No guaranteed time slot is offered without verified Store capacity.

## 7. Scheduling and service windows

Existing `deliver_at_opening` means customer selected dispatch at the Store's next opening. It is not a delivery appointment or guaranteed delivery slot.

Future scheduling should distinguish:
- order acceptance time;
- earliest dispatch time;
- promised dispatch window;
- courier pickup slot;
- estimated delivery window;
- actual dispatch and delivery timestamps.

Do not promise a delivery time unless the Store/courier has capacity and the promise can be enforced. Timezone and Jalali display are presentation concerns; persist canonical timezone-aware timestamps.

## 8. Security and evidence

- Customer address and coordinates are sensitive; limit access to the Store responsible for that VendorOrder and authorized support.
- Courier sees only the minimum address/contact information needed for assigned deliveries.
- Tracking identifiers must be unguessable externally and must not expose sequential order IDs without authorization.
- Proof-of-delivery media and OTPs require retention, access, and redaction policy.
- Delivery events are append-only; corrections create compensating events with actor and reason.
- VendorOrder access remains scoped to Store membership and approved role permissions.

## 9. Acceptance tests

- One parent Order with several Stores creates one VendorOrder per Store and separate delivery snapshots.
- Delivery fee and method snapshot do not change when Store configuration later changes.
- Closed Store wait-for-opening choice is preserved separately from promised delivery time.
- Store can view only its own delivery records.
- Courier/provider can view only assigned shipments.
- Shipment events are idempotent and append-only.
- Failed delivery does not automatically restock.
- Return receipt plus inspection restores only accepted sellable quantity.
- Delivery fee refund and Vendor/courier ledger adjustments follow the chosen policy.
- Partial shipment quantities cannot exceed OrderItem quantity; total fulfilled/returned quantities reconcile.

## 10. Superseded delivery decision checklist (historical; Section 11 is normative)

1. Initial delivery responsibility: Store-managed, platform courier, third-party courier, or hybrid.
2. Whether customer pickup is supported in v1.
3. Who receives the current delivery fee and bears failed-delivery cost.
4. What event qualifies as "shipped" and "completed" for each delivery method.
5. Whether partial shipment is supported.
6. Delivery windows/SLA and whether they are estimates or guarantees.
7. Evidence required for delivery completion and disputes.

These questions are resolved for v1 by the approved policy in Section 11. The design remains extensible for later pickup/courier modes, but they are not part of initial implementation.


## 11. Approved v1 delivery policy (2026-11-18)

1. **Responsibility:** Store-managed delivery only in v1. The Store is responsible for packing, dispatch, delivery execution, delivery evidence, and customer coordination.
2. **No v1 pickup/courier integrations:** customer pickup, platform fleet, and third-party courier integrations are deferred. Keep the model extensible through a delivery-method abstraction.
3. **Delivery fee:** charged per VendorOrder, passed through to the responsible Store, and excluded from platform commission. Platform-funded free-delivery promotion is a separate platform subsidy.
4. **Failed delivery:** Store fault (late/non-dispatch, wrong address handling, loss/damage under Store control) makes Store responsible for delivery-fee refund and applicable customer remedy. Verified customer unavailability may incur a reasonable, disclosed redelivery fee. Platform-caused failures are borne by platform.
5. **Partial shipment:** not supported in v1. One VendorOrder maps to one Shipment. ShipmentItem quantities may remain in the extensible schema, but v1 workflow enforces full shipment only.
6. **Milestones:** shipped means physical handoff to Store delivery operation; completed requires a recorded delivery-completion event/evidence. deliver_at_opening is only a dispatch-timing choice, not ETA or proof.
7. **Evidence:** record dispatch/delivery timestamps, actor, method, and minimal proof reference. OTP/signature/photo may be introduced where proportionate; minimize PII and enforce retention/access controls.
8. **Post-dispatch returns:** separate recovery case and physical receipt/inspection. Only accepted sellable quantities return to inventory.

Delivery fee is a Store pass-through and not commissionable. Platform promotions require explicit funding source. Mandatory consumer-protection or provider requirements supersede this baseline through a documented revision.


## 12. Normative v1 implementation boundary

The normative v1 policy is Section 11. Sections 2 and 3 retain option history only. Do not expose or accept non-STORE_DELIVERY methods in v1. One VendorOrder maps to one full Shipment; no partial shipment. Store-managed delivery fee is pass-through and excluded from commission. The shipment event model must distinguish dispatch, attempted delivery, delivered, failed, return initiated, physically received, and inspected. `deliver_at_opening` remains an operational scheduling choice and is not a fulfillment event or delivery timestamp.


---

## 13. Cross-domain Logistics V1 alignment — prospective, not yet effective (2026-11-30)

This section records the central owner's approved direction for the **new PinMarket Logistics V1**. It does not silently amend the currently effective Section 11 policy and does not authorize implementation.

### 13.1 Current effective policy versus target policy

- Until a shared Product/Orders–Logistics contract is formally approved, versioned and published with an explicit timezone-aware effective timestamp, **Section 11 remains the operative Product V1 delivery policy** for newly authorized Product fulfillment.
- The Store-managed-only rule is retained as historical policy for orders and fulfillment generations authorized before the shared effective boundary.
- Once the shared contract is approved and effective, the new Logistics V1 scope may prospectively support:
  1. PinMarket-managed Courier delivery; and
  2. Store-introduced Couriers who are identified, admitted and controlled under PinMarket Logistics rules.
- A Store-introduced Courier is not a Store-only delivery process and is not exempt from Logistics assignment, custody, operational controls, tracking or proof requirements.
- No third-party carrier integration or customer pickup is implied by this alignment.

### 13.2 Domain responsibility boundary

- **Product/Orders:** owns Parent Order, VendorOrder, commercial status, customer payment relationship and authorization of each fulfillment generation.
- **Stores:** owns Store readiness, package preparation, physical handover confirmation, return receipt and inspection evidence.
- **Logistics:** owns Shipment, Mission, Courier eligibility/assignment, operational execution, Custody, tracking, delivery attempt, final delivery proof, recovery and return transport.
- **Stock Owner / Inventory:** owns inventory disposition and the decision whether received goods may return to sellable stock.
- **Finance:** owns refund, Vendor payable, Courier earning, commission and settlement records. A refund is not evidence of physical return or inventory acceptance.

The commercial Parent Order and one VendorOrder per Store remain intact. Each authorized VendorOrder fulfillment generation retains its own Shipment identity; multiple Shipments may be coordinated in one Mission without merging their commercial or custody identities.

### 13.3 Historical and in-flight compatibility

- Orders and fulfillment generations authorized before the effective timestamp retain the delivery policy applicable at authorization.
- Publication of the shared contract does not retroactively convert an in-flight Store-managed delivery into a Logistics-managed Shipment.
- No silent migration, mode conversion, or reinterpretation of historical delivery fees, liability, status or proof is permitted.
- The exact effective timestamp, contract ID/version and approval references remain **UNSET / PENDING** until the same immutable contract release is recorded in both repositories.

### 13.4 Release gates

Before this target policy becomes normative:
1. Product/Orders and Logistics must reference the same immutable contract ID and version.
2. Each repository must record the same effective timestamp/timezone and approval reference.
3. Product/Orders must explicitly accept the fulfillment-generation and historical-compatibility clauses.
4. The post-dispatch cancellation/stock defect recorded in the lifecycle remediation design must be corrected and accepted independently.
5. The release must not claim runtime support until implementation and relevant acceptance tests pass.

**Status:** target direction owner-approved; shared release NOT PUBLISHED; Section 11 remains currently operative; no Product code/schema/migration changed by this addendum.


## 14. Stores source-contract gap audit — Logistics V1 (2026-11-30)

Read-only source inspection of Product `main` found the following facts in `stores/models.py` blob `c1912811a263e00874874a8f028ae3247a2cae0a`, `stores/permissions.py` blob `4e95e44b90bcd4e166fddc036e3a6daea5e15f4d`, `stores/services.py` blob `4d3651dcc1aabe52e35763169d6c4aac62e8c825`, and `orders/views.py` blob `085b090a5c066e430bf5e042f2a9666b5bab1b3d`.

### 14.1 Existing Store facts

- Store has `is_active` (admin approval) and `is_open` (manual operational open/closed flag).
- Weekly hours are represented by `StoreWeeklyHours` with seven weekday rows and `CLOSED`, `OPEN_24H` or `REGULAR` status; REGULAR supports up to two shifts. The existing `next_opening_datetime()` derives the next opening from the weekly schedule.
- Legacy delivery pricing is Store-owned: `delivery_mode` values are `free` or `paid`, with base fee, per-kilometre fee, free threshold and delivery radius. In this model, `delivery_mode` is a **fee/pricing mode**, not a Courier responsibility mode.
- Store membership roles are OWNER, MANAGER and STAFF. OWNER validity is checked against the actual Vendor owner; cancellation permission is limited to OWNER/MANAGER.

### 14.2 Missing or unproven source facts for Logistics

The inspected Product source does not expose:
- a Store-owned preparation lead-time / expected preparation-duration field;
- a date-specific holiday/exception schedule separate from weekly hours and the manual `is_open` flag;
- an immutable, revisioned Store readiness or working-hours snapshot/acknowledgement contract for Logistics;
- a Courier identity/registration relation or a Store-introduced Courier qualification/authorization relation;
- a Courier responsibility choice distinct from the existing free/paid delivery-fee setting;
- a VendorOrder delivery-responsibility snapshot or explicit fulfillment-generation/source revision field.

At checkout, `orders/views.py` calculates the legacy Store delivery fee and creates a VendorOrder with `deliver_at_opening`, `delivery_fee` and `delivery_distance_km`. The inspected VendorOrder model does not itself contain a delivery responsibility mode or a revisioned Logistics readiness snapshot. The Parent Order stores the destination fields in the current legacy model.

### 14.3 Required interpretation

1. Logistics may consume the existing weekly hours and manual open/closed facts as legacy inputs only after their source authority, freshness, effective-time and revision/acknowledgement semantics are agreed.
2. Do not treat `Store.delivery_mode = free/paid` as “Store courier vs PinMarket courier”; these are different business dimensions.
3. The previously owner-approved Store preparation waiting-time requirement remains a target source fact, but its source field is **not present in the inspected Product model**. It must be added/identified through the Stores-owned workflow before Logistics can consume it.
4. Store-introduced Couriers must be admitted and controlled by Logistics; a Store membership role or Store account is not Courier qualification.
5. The current absence of fields is a source-contract gap, not authorization to invent a Product schema or silently add fields in this document.

**Status:** source inspection COMPLETE for the listed blobs; Stores source contract and preparation-time source remain OPEN. No Product code, schema, migration or data changed.
