# PinMarket — Catalog/Commerce/Inventory Dependency Contract v1

**Repository:** `reza-7367/pinmarket-product`  
**Branch:** `feature/f1-provisioning-installer`  
**Status:** Approved technical boundary, amended by owner-approved DM-117 and DM-118  
**Date:** 2026-12-02

## 1. Purpose

This document defines the dependency direction and cross-boundary contracts between Catalog, Commerce, Inventory, Measurement, Media infrastructure, Store, Cart, and Orders. The Inventory ownership provisions below are amended by DM-117 (2026-12-05); SaleUnit ownership and dependency direction are amended by DM-118 (2026-12-05).

It is intentionally narrower than the broader migration plan and schema blueprint. DM-117 is the later owner-approved authority for Inventory ownership and supersedes conflicting statements in this document.

## 2. Normative ownership baseline

### Catalog owns

- Product
- ProductModel
- ProductVariant
- Product and child revision/governance
- canonical Brand
- canonical attributes and attribute revisions
- Category and category revisions
- VariantPackage
- GTIN assignments
- canonical media usage and Catalog media governance

### Catalog owns SaleUnit (DM-118)

- The controlled canonical SaleUnit identity used by ProductVariant.
- The ProductVariant and ProductVariantRevision references to that SaleUnit.
- The SaleUnit-to-MeasurementUnit association. Generic units and conversions remain Measurement-owned.

SaleUnit is a canonical sellable-Variant characteristic, not an offer, price, package, or stock record. Commerce and Inventory consume the Catalog-owned contract; neither creates a duplicate SaleUnit registry.

### Commerce owns

- StoreProduct
- StoreOffer
- CommercialPackage
- store-specific commercial title/description/SKU/media
- price and commercial availability

### Inventory owns (DM-117)

- Stock-holding locations and warehouse structure.
- Inventory identities and balances associated with a stock-holding context and canonical ProductVariant.
- Immutable InventoryMovement / stock ledger.
- Receiving, transfers, adjustments, stock counts, reservations, and other inventory operations as delivered in approved stages.

Inventory is a separate bounded context and dedicated Django app `inventory/` in the same modular monolith. It is not a microservice requirement. Inventory does not require StoreOffer to exist and stock is not owned by StoreOffer, CommercialPackage, or StoreProduct.

### Shared/reusable infrastructure

Measurement remains a reusable foundation:

- MeasurementDimension
- MeasurementUnit
- MeasurementUnitRevision
- conversion/compatibility infrastructure

Media infrastructure remains shared:

- MediaAsset
- MediaDerivative
- storage and derivative services

Catalog-specific media ownership/policy remains in Catalog.

Store remains the owner of Store identity, membership, lifecycle, and store operational data.

Cart and Orders are consumers of Catalog/Commerce contracts; they do not become owners of Catalog or Commerce identity.

## 3. Dependency direction

The allowed direction is:

```
Catalog
  -> Measurement foundation
  -> Media infrastructure

Commerce
  -> Catalog ProductVariant / published revision contract
  -> Inventory application contract
  -> Measurement foundation (as required)
  -> Media infrastructure

Inventory
  -> Catalog ProductVariant identity / required immutable revision contract
  -> Measurement and canonical unit contract
  -> Store identity reference/contract

Store
  -> Commerce StoreProduct / StoreOffer context
  -> Catalog published identity for display/context

Cart
  -> Commerce StoreProduct / StoreOffer
  -> Catalog published identity/revision data required for cart validation

Orders
  -> Commerce StoreOffer / CommercialPackage contract
  -> Inventory reservation/commit contract
  -> Catalog published identity/revision data
  -> immutable order snapshots
```

The following reverse dependencies are prohibited:

- Catalog -> Commerce models
- Catalog -> Cart
- Catalog -> Orders
- Measurement foundation -> Catalog, Commerce, or Inventory business workflows
- Media infrastructure -> Catalog/Commerce business ownership
- Commerce -> Cart/Orders
- Inventory -> Commerce internal models or StoreOffer as a stock-ownership dependency
- Store -> Catalog internal write services
- Cart/Orders -> legacy `stores.Product` after the Commerce cutover

Composition roots such as Django settings, URL configuration, admin registration, and deployment tooling may reference multiple apps. They are not domain dependencies.

## 4. Catalog-to-Commerce contract

Commerce may reference Catalog identity but must not mutate Catalog-owned state directly.

The minimum stable reference is:

- ProductVariant identity
- exact published ProductVariant revision where revision-sensitive behavior is required
- Variant's exactly-one SaleUnit contract
- Variant lifecycle/publication eligibility

Commerce may additionally consume:

- canonical Product/ProductModel display identity
- canonical category/brand data
- canonical VariantPackage identity when a CommercialPackage explicitly corresponds to it

Commerce must never create a second ProductVariant/SaleUnit registry to satisfy store-specific commercial needs.

## 5. Commerce-to-Catalog read contract

Commerce may read Catalog through explicit application services/query contracts or direct Django relations where the modular-monolith implementation architecture permits them.

The contract must provide:

1. stable ProductVariant identity;
2. published-state validation;
3. exact revision resolution where required;
4. SaleUnit compatibility;
5. package compatibility;
6. enough canonical display data for StoreOffer/StoreProduct workflows.

Commerce must not depend on Catalog draft/pending revisions for customer-facing purchasing.

## 6. SaleUnit contract — amended by DM-118

SaleUnit is Catalog-owned. The target model is `catalog.SaleUnit`; both ProductVariant and ProductVariantRevision reference this canonical identity. Measurement owns generic MeasurementUnit and MeasurementUnitRevision definitions. The current `commerce.SaleUnit` model is transitional.

Migration requirements:

1. Do not duplicate SaleUnit or Measurement registries.
2. Preserve existing SaleUnit primary keys and the one-to-one MeasurementUnit relation.
3. Update ProductVariant and ProductVariantRevision references coherently to `catalog.SaleUnit`.
4. Preserve exact MeasurementUnitRevision pins and the Decimal(18,6) quantity precision/increment contract.
5. Correct the stale `ProductVariantRevision.sale_unit -> measurement.SaleUnit` source reference; the Measurement SaleUnit model was removed by migration 0004.
6. Remove `commerce.SaleUnit` only after all references, migrations, tests, and data-preservation checks pass.

See [DM-118](../decisions/DM-118_CATALOG_OWNED_SALEUNIT_DECISION.md) and the [SaleUnit reconciliation](../decisions/CATALOG_SALEUNIT_OWNERSHIP_RECONCILIATION_v1.md).

## 7. Measurement boundary

Measurement foundation is not Catalog-owned and is not Commerce business logic.

It provides:

- dimensions;
- units;
- revisioned unit definitions;
- compatibility;
- conversion.

It must not decide:

- which ProductVariant is sellable;
- which StoreOffer exists;
- which price applies;
- whether inventory is available;
- whether a legacy Product maps to a target identity.

ProductVariant.SaleUnit and AttributeDefinition measurement units remain distinct concepts even when they use the same physical unit.

## 8. CommercialPackage contract

CommercialPackage is Commerce-owned.

It represents the store's commercial selling configuration and has a positive explicit conversion factor to the ProductVariant's SaleUnit.

It may reference a canonical VariantPackage when the commercial configuration corresponds to that canonical trade item.

It does not:

- create Catalog identity;
- own GTIN;
- redefine VariantPackage;
- own Inventory.

Inventory stock identity is based on the stock-holding context/location and canonical ProductVariant; quantity is expressed in the Catalog-owned Variant SaleUnit. Offers may consume shared stock only through the Inventory contract.

## 9. StoreProduct and StoreOffer contract

A StoreProduct belongs to one Store and references one ProductVariant.

Required uniqueness:

```
(Store, ProductVariant)
```

StoreOffer is the commercial offer layer and owns store-specific commercial conditions such as price and availability.

Multiple offers may share one StoreProduct; they may consume the same underlying Inventory through the Inventory contract. Stock ownership remains independent of StoreProduct.

Catalog revisions must not silently overwrite Store-specific commercial fields.

## 9A. Shared retail and wholesale Commerce requirement

**Owner-confirmed product requirement (2026-12-05):** Retail stores selling to end customers and wholesalers selling to stores must use the same Catalog, Commerce, and Inventory domains. They are two commercial markets within one Commerce bounded context, not separate copies of the three apps and not separate microservices.

- **Retail (B2C):** a business sells to an end customer under consumer-facing offer, price, package, and availability rules.
- **Wholesale (B2B):** a wholesaler sells to a store/business under buyer eligibility or relationship rules, wholesale price lists, quantity breaks, minimum order quantities, package multiples, quote/contract terms, and applicable payment/credit terms.
- A business may be a seller in one relationship and a buyer in another. A store may buy wholesale and resell through its retail offers.
- Both markets reference the same canonical ProductVariant and SaleUnit from Catalog and the same stock truth from Inventory. Different offers or prices must not duplicate ProductVariant identity or physical stock.
- Commerce owns the commercial terms and transaction context. Inventory owns physical stock, reservations, and movements. Wholesale package conversion remains Commerce-owned and converts to the canonical Variant SaleUnit.
- The existing StoreProduct/StoreOffer model is store-centric and must not be assumed to cover wholesaler identity or all B2B relationships without further design. The authoritative identity/onboarding source for wholesalers, the typed seller/buyer party contract, and the exact wholesale offer aggregate remain explicit design gates. Do not create a second Store identity or use GenericForeignKey as an integrity substitute.
- No edits to Stores, Cart, or Orders are authorized by this requirement. Their future integration must be handled through separately approved contracts/adapters.

## 10. Inventory contract

Inventory is an independent bounded context under owner-approved DM-117. It is not Commerce-owned and does not belong to StoreProduct.

Rules:

- stock identity is based on the stock-holding context/location and canonical ProductVariant, not StoreProduct, StoreOffer, or CommercialPackage;
- quantity uses the canonical unit contract for the ProductVariant, with explicit dimensional compatibility;
- Inventory can hold stock before a StoreOffer exists;
- multiple StoreOffers may consume shared stock only through explicit Inventory allocation/availability contracts;
- every stock-changing operation creates an immutable InventoryMovement;
- balance and movement writes are atomic, idempotent, and concurrency-safe;
- reservation and checkout coordination must be specified in the Inventory integration contract before implementation.

Legacy `stores.Product.stock` is not a target Inventory implementation. It is only a potential migration source for a validated opening balance. Existing `commerce.Inventory` and `commerce.InventoryMovement` rows require a separately approved data-preserving migration.

## 11. Cart contract

Cart is a consumer of Commerce.

During migration, Cart may temporarily retain legacy Product compatibility, but the target path is:

```
CartItem
  -> StoreProduct / StoreOffer
  -> ProductVariant identity/revision as needed
```

Cart must not become the owner of price, inventory, package conversion, or Catalog identity.

At checkout, Cart must revalidate the current Commerce and Catalog contracts rather than trusting stale cart values.

## 12. Orders contract

Orders consume Commerce and Catalog but own immutable transaction history.

The target order line must preserve the exact commercial context required to reproduce the transaction, including as applicable:

- ProductVariant identity/revision;
- StoreProduct identity;
- StoreOffer identity/revision;
- CommercialPackage;
- SaleUnit and quantity;
- unit price and monetary denomination;
- relevant canonical display snapshot;
- store-specific display snapshot.

Historical order rendering must not depend on mutable live Catalog/Commerce records being unchanged.

Order history therefore remains an independent snapshot boundary, not a live projection of current Catalog/Commerce state.

## 13. Legacy Product transition

`stores.Product` is legacy and remains outside the target ownership model.

The transition is staged:

1. establish Commerce models/contracts;
2. create explicit legacy Product mapping;
3. protect historical Order snapshots;
4. migrate StoreProduct/StoreOffer to Commerce and separately migrate stock records to independent Inventory under an approved data-preserving plan;
5. migrate Cart and checkout;
6. migrate new Order writes and immutable snapshots;
7. migrate Store product UI;
8. stop legacy Product writes;
9. remove legacy Product dependencies only after verification.

No source-code mass move of `stores.Product` into `catalog/` is permitted.

## 14. Dependency rules for implementation

### Allowed now

- Create the Commerce app boundary.
- Define Commerce-owned models/services/interfaces.
- Add Catalog references required by the approved contract.
- Reuse Measurement and Media infrastructure.
- Add focused contract tests.
- Add migration scaffolding only when the target model contract is concrete.

### Not allowed yet

- Destructive removal of `stores.Product`.
- Bulk migration of production/real data.
- Rewriting Cart/Orders before Commerce contracts exist.
- Duplicating SaleUnit or measurement registries.
- Moving all measurement code into Catalog.
- Moving all media infrastructure into Catalog.
- Changing historical Order semantics.

## 15. Implementation sequence

The next implementation sequence is:

### Step 1 — Commerce application boundary

Create the Django `commerce/` app and establish the module boundary without changing legacy runtime behavior.

### Step 2 — Commerce foundation

Introduce/complete the Commerce-owned models/contracts for:

- StoreProduct;
- StoreOffer;
- CommercialPackage;
- commercial offer and package rules.

SaleUnit ownership is resolved by DM-118: Catalog owns the canonical Variant SaleUnit. The data-preserving code migration remains a prerequisite before Inventory schema/API implementation.

Use explicit dependencies on existing Catalog and Measurement infrastructure.

### Step 3 — Independent Inventory foundation (separate bounded context)

After the data-preserving SaleUnit ownership migration, Inventory data model, and integration contracts are approved, introduce the dedicated `inventory/` app and its stock identity, locations, balance, and movement ledger. Do not move or delete the existing Commerce models until a data-preserving migration plan is approved.

### Step 4 — Contract verification

Add focused tests for:

- ProductVariant reference integrity;
- one SaleUnit per Variant;
- Store + Variant uniqueness;
- package conversion positivity and dimension compatibility;
- Decimal inventory quantities;
- immutable inventory movements;
- shared inventory across offers;
- Catalog revision isolation from Store-specific commercial fields.

### Step 5 — Migration bridge

Introduce the legacy Product mapping bridge without deleting or changing the legacy Product behavior.

### Step 6 — Cart/Orders cutover

Only after Commerce foundation and bridge contracts are verified.

## 16. Stop conditions

Implementation must stop and return to architecture review if any of these appear:

- Commerce requires Catalog to mutate Commerce state;
- Catalog requires a Commerce-owned entity to define Product identity;
- a second SaleUnit registry appears;
- Commerce or CommercialPackage starts owning Inventory state;
- Inventory stock identity depends on a StoreOffer or requires an offer to exist;
- Inventory and Commerce develop competing stock balances;
- Cart or Orders become authoritative for price/stock;
- a historical Order requires mutable live Catalog data to render correctly;
- a legacy Product row cannot be mapped without silently guessing identity, unit, or package semantics.

## 17. Relationship to existing architecture documents

This contract does not replace:
- [DM-117 — Inventory as an Independent Modular Domain](../decisions/DM-117_INVENTORY_INDEPENDENT_DOMAIN_DECISION.md);

- `ARCHITECTURE_RECONCILIATION_v3.2.md`;
- `ARCHITECTURE_DECISION_QUEUE_v1.md`;
- `CATALOG_COMMERCE_RELATIONAL_SCHEMA_BLUEPRINT_v1.md`;
- `CATALOG_COMMERCE_MIGRATION_PLAN_v1.md`;
- `CATALOG_COMMERCE_MIGRATION_READINESS_v1.md`;
- `CATALOG_SALEUNIT_OWNERSHIP_RECONCILIATION_v1.md`.

Where those documents define entity ownership or approved business decisions, this contract follows them. Its purpose is to make implementation dependency direction explicit and prevent accidental circular ownership.

## 18. Current gate

**Catalog/Commerce baseline contracts remain valid only within the ownership scope not superseded by DM-117 and DM-118.** Inventory ownership follows DM-117; canonical SaleUnit ownership and dependency direction follow DM-118.

**Next architecture gates:** (1) complete the data-preserving code migration from `commerce.SaleUnit` to `catalog.SaleUnit` and correct the stale ProductVariantRevision reference; (2) approve the detailed Inventory data/API and transaction contracts; and (3) design the authoritative wholesaler identity and B2B offer/party contract. Existing Commerce Inventory models remain transitional.

No database cutover, model move, or legacy deletion is implied.
