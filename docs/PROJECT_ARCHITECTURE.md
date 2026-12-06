# PinMarket Product Catalog — Project Architecture

**Purpose:** High-level architecture map. Detailed contracts and owner-approved decision records remain authoritative for implementation.

## 1. Domain boundaries

### Catalog — canonical product identity

Catalog owns canonical product identity and its governed lifecycle:

- Product and optional ProductModel;
- sellable ProductVariant;
- category taxonomy and category governance;
- attribute definitions, choices, typed values, and revision binding;
- Brand and GTIN identity;
- VariantPackage and canonical package identity;
- canonical Variant SaleUnit (DM-118);
- revision, publication, and canonical media-use governance.

A ProductVariant is the sellable Catalog identity. Store-specific price, availability, merchandising, and physical stock must not be represented by duplicating Catalog identity.

### Commerce — commercial offers and terms

Commerce owns commercial relationships and terms, including StoreProduct, StoreOffer, CommercialPackage, price, availability, and retail/wholesale market-specific terms.

Retail B2C and Wholesale B2B use the same Commerce bounded context. They are market modes, not separate product or stock registries. The authoritative wholesaler party/offer model remains a design gate; the existing store-centric entities must not be assumed to cover all B2B requirements.

### Measurement — shared measurement vocabulary

Measurement owns generic dimensions, MeasurementUnit definitions, revisions, and dimension-safe conversion. Catalog owns the Variant's canonical SaleUnit identity; this is distinct from generic unit definitions and from attribute measurement units.

### Inventory — independent stock domain

DM-117 establishes Inventory as a separate bounded context and dedicated Django app in the same modular monolith. It owns stock locations, balances, movements, and inventory operations. Existing commerce.Inventory and commerce.InventoryMovement are transitional implementation state; the approved target decision does not itself authorize their migration or cutover.

## 2. Binding ownership decisions

- **DM-117:** Inventory is independent of Commerce.
- **DM-118:** Catalog owns canonical Variant SaleUnit; Measurement owns generic unit definitions/conversion; Commerce and Inventory consume the Catalog contract.
- **Retail/Wholesale requirement:** B2C and B2B share Catalog, Commerce, and Inventory; the exact wholesale party/offer aggregate remains open.

The approved decision index is [PRODUCT_DECISIONS.md](PRODUCT_DECISIONS.md). Detailed decision records and technical contracts are linked from there.

## 3. Protected integration boundaries

Stores, Cart, Orders, and Logistics are existing shared domains. Catalog/Commerce work must not duplicate their models or change their source as a shortcut. Integration is deferred to a controlled, separately scoped stage governed by the [workstream isolation policy](design/CATALOG_PRODUCT_WORKSTREAM_ISOLATION_v1.md) and the [Catalog–Logistics shared-core policy](design/CATALOG_LOGISTICS_SHARED_CORE_INTEGRATION_POLICY_v1.md).

## 4. Technical architecture references

- [Catalog/Commerce architecture baseline](design/CATALOG_COMMERCE_ARCHITECTURE_BASELINE.md)
- [Catalog/Commerce dependency contract](design/CATALOG_COMMERCE_DEPENDENCY_CONTRACT_v1.md)
- [Relational schema blueprint](design/CATALOG_COMMERCE_RELATIONAL_SCHEMA_BLUEPRINT_v1.md)
- [Catalog code-boundary audit](design/CATALOG_CODE_BOUNDARY_AUDIT_v1.md)
- [Governance protected-operation contract](design/CATALOG_GOVERNANCE_PROTECTED_OPERATION_CONTRACT_v1.md)
- [Lock-order reconciliation plan](design/CATALOG_LOCK_ORDER_RECONCILIATION_PLAN_V1.md)

## 5. Architecture change rule

This file is a concise map, not a second technical specification. Change detailed behavior only in the relevant approved decision or technical contract; update this map only when domain boundaries or navigation materially change. Never turn a proposal into an approved decision without the required owner approval.
