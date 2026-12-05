# DM-117 — Inventory as an Independent Modular Domain

**Status:** APPROVED BY OWNER — binding architecture decision  
**Approval:** Explicit owner approval in ChatGPT conversation, 2026-12-05  
**Repository:** `reza-7367/pinmarket-product`  
**Branch:** `feature/f1-provisioning-installer`  
**Scope:** PinMarket Catalog / Commerce / Inventory architecture  
**Supersedes:** The Inventory and InventoryMovement ownership portions of DM-075 and any conflicting Commerce-owned Inventory statements in earlier contracts and blueprints  
**Does not authorize:** Code changes, model moves, migrations, data cutover, deployment, or changes to Stores, Cart, or Orders

## 1. Decision

Inventory and warehouse management shall be an **independent, modular bounded context**, separate from Commerce.

The initial implementation topology is a dedicated Django application/package named `inventory/` inside the existing PinMarket modular monolith. Inventory is not required to be a separately deployed microservice. A shared database may be used while domain ownership, service boundaries, and transaction contracts remain explicit.

This is an approved target architecture, not merely a future option or a non-binding recommendation.

## 2. Domain ownership

### Catalog owns
- Canonical Product and ProductVariant identity and their governed revisions.
- Canonical product attributes, taxonomy, brand, GTIN, and VariantPackage identity.
- Product publication and canonical product information.

### Commerce owns
- StoreProduct: the commercial association between a Store and a Catalog ProductVariant.
- StoreOffer: store-specific price, availability, and selling conditions.
- CommercialPackage and its commercial conversion rules.
- Store-specific merchandising and commercial presentation.

Commerce does **not** own stock balances, stock ledgers, warehouse locations, reservations, or stock-changing operations.

### Inventory owns
- Stock-holding locations and warehouse structure within the approved Store/tenant boundary.
- Inventory items/balances associated with a stock-holding location and canonical ProductVariant identity.
- Immutable InventoryMovement / stock ledger records.
- Receiving, put-away, transfers, adjustments, stock counts, reservation lifecycle, and other inventory operations as they are introduced in approved implementation stages.
- Inventory consistency, stock invariants, idempotency, and concurrency control.

Inventory must be useful independently of whether a ProductVariant currently has a StoreOffer. A product may be received, stored, transferred, counted, or adjusted before it is commercially offered.

## 3. Inventory identity and stock ownership

1. Stock is not owned by StoreOffer, CommercialPackage, or an individual offer.
2. Multiple offers for the same store/product may consume the same underlying stock according to an explicit allocation/fulfillment policy.
3. Inventory identity must represent the stock-holding context (for example Store and warehouse/location) plus the canonical ProductVariant, rather than a commercial offer row.
4. The exact stock-item/location schema, support for multiple warehouses, and whether a Store has a default location are detailed-design items; this decision does not prescribe premature table shapes.
5. Inventory quantities must use the canonical sale/stock unit contract and explicit dimensional compatibility. SaleUnit ownership is not changed by this decision and is an explicit architecture dependency to resolve before Inventory implementation proceeds.

## 4. Dependency and integration rules

- Inventory may consume canonical ProductVariant identity and the required immutable product/unit contracts from Catalog and shared Measurement infrastructure.
- Commerce consumes Inventory capabilities through an explicit application contract for availability, reservation, release, and stock commitment as applicable.
- Commerce must not directly mutate Inventory models or duplicate Inventory rules.
- Cart and Orders remain separate domains and consume the approved Commerce/Inventory contracts. This decision does not authorize edits to their code.
- Store remains the source of truth for Store identity and membership. Inventory must not create a competing Store identity.
- Avoid circular dependencies and generic cross-domain writes. The exact transaction/outbox/idempotency protocol for checkout, reservation, cancellation, and fulfillment must be designed and approved before implementation.
- Inventory's domain API must not require a StoreOffer to exist.

## 5. Implementation and migration constraints

The current repository already contains transitional `Inventory` and `InventoryMovement` models under `commerce/`. Their current physical location is implementation state and does not override this approved target ownership.

No model is to be moved or deleted as part of this documentation decision. Before implementation:
1. design the Inventory bounded-context API and data model;
2. resolve SaleUnit ownership/dependency direction;
3. map current Commerce inventory rows and all references, constraints, migrations, and historical stock semantics;
4. prepare an additive, data-preserving migration and compatibility bridge;
5. define rollback and reconciliation evidence;
6. plan any Cart/Orders/Store integration separately and obtain the required scope approval.

Do not edit `stores/`, `cart/`, or `orders/` as part of the Inventory separation. Do not edit other repositories. Changes outside `catalog/` and `commerce/` continue to require prior explicit approval under the workstream-isolation policy.

## 6. Phased capability strategy

The architecture is designed for a full inventory/warehouse domain, while delivery may be incremental:
- Foundation: stock locations, stock identity, balances, immutable movement ledger, atomic/idempotent adjustments, and read contracts.
- Operational flows: receiving, put-away, transfer, stocktake/count reconciliation, and reservation lifecycle.
- Advanced capabilities when justified: multi-warehouse policies, batch/lot and expiry tracking, serial tracking, replenishment, damage/waste, and audit workflows.

The capability list is a target evolution path, not authorization to implement every feature in the first release.

## 7. Relationship to previous decisions

DM-117 supersedes DM-075 **only** for the ownership of Inventory and InventoryMovement and for statements that make stock a Commerce responsibility. DM-075 remains valid for the Catalog versus StoreProduct / store-specific commercial-data boundary.

DM-117 does not change:
- Catalog ownership of canonical ProductVariant identity;
- Commerce ownership of StoreProduct, StoreOffer, and CommercialPackage;
- DM-071 ProductVariant/SaleUnit cardinality;
- the existing SaleUnit ownership decision recorded in `CATALOG_SALEUNIT_OWNERSHIP_RECONCILIATION_v1.md`.

However, because Inventory is now independent, the existing Commerce-owned SaleUnit decision creates a dependency question. SaleUnit ownership and the canonical unit contract must be reconciled before Inventory's production schema/API is finalized. No silent transfer of SaleUnit ownership is approved here.

## 8. Acceptance criteria for future design

The detailed Inventory design is not implementation-ready until it demonstrates:
- no dependency on StoreOffer for stock identity or stock operations;
- shared stock across multiple commercial offers without duplicated balances;
- explicit Store/warehouse/location isolation;
- canonical ProductVariant and unit references without duplicated identity registries;
- atomic and idempotent stock movements;
- concurrency-safe non-negative balance and reservation rules;
- explicit integration semantics for checkout, cancellation, returns, and fulfillment;
- migration preservation of existing stock and historical movements;
- no unauthorized changes to Stores, Cart, or Orders.

**Binding outcome:** Inventory is an independent modular domain and dedicated Django app, separate from Commerce, within the PinMarket modular monolith unless a later owner-approved deployment decision changes that topology.


## 9. Later SaleUnit dependency resolution — DM-118 (2026-12-05)

DM-117 identified SaleUnit ownership and dependency direction as a prerequisite to independent Inventory design. That prerequisite is now resolved by [DM-118 — Catalog Ownership of the Canonical Variant SaleUnit](DM-118_CATALOG_OWNED_SALEUNIT_DECISION.md). Catalog owns the canonical SaleUnit identity; Measurement owns generic unit definitions/conversion; Commerce and Inventory consume the Catalog-owned Variant unit contract. DM-118 supersedes the earlier Commerce-owned SaleUnit assignment only. No SaleUnit code migration is claimed by this amendment.
