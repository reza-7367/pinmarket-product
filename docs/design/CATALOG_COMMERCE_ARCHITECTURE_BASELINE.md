# Catalog, Commerce, and Inventory Architecture Baseline

**Status:** Consolidated architecture reference  
**Repository:** reza-7367/pinmarket-product  
**Branch:** feature/f1-provisioning-installer  
**Recorded:** 2026-12-04

This document consolidates the Catalog/Commerce-relevant portions of the former root technical baseline, architecture reconciliation addendum, relational schema blueprint, Django/PostgreSQL implementation architecture, dependency contract, and SaleUnit ownership reconciliation. It is a navigation and consistency baseline; detailed contracts remain authoritative within their specific scope.

## 1. Domain separation

Catalog and Commerce are separate bounded domains in one PinMarket product.

### Catalog owns canonical product identity

- Product identity and its product hierarchy.
- Optional ProductModel and sellable ProductVariant.
- Canonical categories and category governance.
- Brand and GTIN identity.
- Attribute definitions, typed values, choices, and revision binding.
- VariantPackage and canonical package identity.
- Canonical SaleUnit identity used by ProductVariant (DM-118); generic unit definitions and conversion remain Measurement-owned.
- Canonical media usage and publication/revision governance.
- Product relationships and duplicate-resolution identity.

A Product must have at least one ProductVariant before publication. ProductModel is optional. ProductVariant is the sellable identity. Each ProductVariant has exactly one SaleUnit. A fundamental change to the sale basis requires a new Variant rather than mutating the existing sellable identity.

### Commerce owns commercial offers and terms for both markets

Commerce is one bounded context supporting retail B2C and wholesale B2B transactions. It owns seller/buyer commercial terms, offers, prices, availability, package configurations, and market-specific selling policies. It does not own canonical ProductVariant SaleUnit or physical stock.

### Current retail/store-specific commercial entities

- StoreProduct: the association between a Store and a Catalog ProductVariant.
- StoreOffer: store-specific price and availability.
- CommercialPackage: a store's sellable package and explicit conversion factor to the Variant SaleUnit.
- Store-specific title, description, SKU, and commercial media.

### Inventory owns independent stock and warehouse state

Inventory is a separate bounded context and dedicated Django app (`inventory/`) in the same modular monolith. It owns stock-holding locations, balances, immutable stock movements, and inventory operations. Stock identity is associated with a stock-holding context and canonical ProductVariant, not with StoreOffer or CommercialPackage. Multiple offers may consume shared stock through an explicit Inventory contract.

Inventory can operate for a ProductVariant that has no active StoreOffer. Commerce owns commercial offers and consumes Inventory capabilities; it does not own stock state. The current Inventory models under `commerce/` are transitional implementation state pending a separately designed, data-preserving migration.

The binding owner-approved decisions are [DM-117](../decisions/DM-117_INVENTORY_INDEPENDENT_DOMAIN_DECISION.md) for independent Inventory ownership and [DM-118](../decisions/DM-118_CATALOG_OWNED_SALEUNIT_DECISION.md) for Catalog-owned SaleUnit. They establish target ownership; neither claims that the data-preserving model migrations have been implemented.


The same canonical ProductVariant may be offered by multiple stores. StoreProduct uniqueness is (Store, ProductVariant). Catalog identity must not be duplicated to represent store-specific price, stock, or merchandising.

## 2. Product, Variant, and package invariants

- Product is the stable canonical product identity.
- ProductModel is optional and is not independently sellable.
- ProductVariant is the only sellable Catalog identity.
- Every Product has at least one ProductVariant before publication.
- A ProductVariant has one immutable SaleUnit.
- VariantPackage belongs to Catalog and represents canonical package/GTIN identity.
- CommercialPackage belongs to Commerce and references a VariantPackage only when the package identity matches the StoreProduct's ProductVariant.
- CommercialPackage conversion factors are explicit, positive Decimal values and convert the commercial package quantity to the Variant SaleUnit.
- GTIN belongs to VariantPackage, not directly to Product or ProductVariant.

## 3. Measurement and attribute units

Measurement dimensions and units are shared measurement infrastructure, not Catalog-owned models. Catalog attribute definitions may declare a canonical compatible unit and allowed compatible units. Attribute values are normalized and conversions are allowed only between compatible dimensions.

Attribute measurement units are distinct from a Variant's SaleUnit. SaleUnit defines the basis on which the Variant is sold; an attribute unit describes a property of the product.

The implementation must preserve explicit dimensional compatibility. Numeric precision and minimum increments must follow the approved measurement decisions and the current model/contract, not be inferred from display formatting.

## 4. Catalog revisions, publication, and media

Stable identity rows are distinct from immutable revision rows. Published revision content is immutable; an edit creates a new revision. Revision dependencies must pin exact immutable versions of parent and dependent data where required.

Publication must preserve consistency between the published product revision, category/attribute snapshots, package identity, and canonical media references. Media binary storage is infrastructure; Catalog owns canonical media usage/association, not the entire media storage subsystem.

## 5. Governance and protected writes

Catalog governance operations require explicit authorization, scope validation, transaction boundaries, and durable audit/outbox behavior. DQ-10-B selects typed SECURITY DEFINER lock coordinators and signed write operations for protected Catalog/Measurement write paths. Coordinators must be operation-specific, use typed arguments and a fixed safe search_path, hold locks within the caller's transaction, and revalidate security-relevant state after locking. Runtime must not receive broad UPDATE grants merely to make ORM row locks work. Protected state transitions must not rely on an application-only check where a database-level invariant is required.

The signed Product Create path and protected Catalog writes are governed by the current F1 contracts and installer documentation. The Feature Flag and production rollout gates stated by those documents remain binding; functional verification of a disposable or CI environment is not production deployment approval.

## 6. Dependency direction

- Catalog is the canonical source for product identity and product information.
- Commerce may read Catalog identities and immutable data through explicit contracts.
- Catalog must not depend on store-specific prices, inventory, or offers.
- Commerce owns store-specific offers and commercial packages; it consumes Inventory contracts and must not own or directly mutate stock state.
- Inventory owns stock balances, stock locations, and stock movements independently of Commerce and StoreOffer.
- Inventory consumes canonical ProductVariant, Catalog-owned SaleUnit, and Measurement unit contracts. DM-118 resolves the SaleUnit ownership/dependency prerequisite; Inventory must not depend on Commerce models.
- Stores, Cart, and Orders remain separate domains. This workstream may define contracts and adapters inside Catalog/Commerce, but must not edit protected application directories.
- Measurement and media infrastructure remain separate supporting modules; changes outside catalog/ and commerce/ require the approval specified by the workstream isolation policy.

## 7. Engineering and change-control requirements

Commerce follows the same engineering standards as Catalog: modular organization, explicit boundaries, small incremental changes, focused tests, transaction/concurrency correctness, idempotency where appropriate, and maintained documentation. No broad refactor or out-of-scope edit is implied by this baseline.

The binding operational scope is defined by [Catalog/Product Workstream Isolation](CATALOG_PRODUCT_WORKSTREAM_ISOLATION_v1.md). The cross-domain dependency direction is detailed in [Catalog/Commerce Dependency Contract](CATALOG_COMMERCE_DEPENDENCY_CONTRACT_v1.md).

## 8. Source documents and precedence

This baseline synthesizes the Catalog/Commerce sections of:

- Technical-Baseline-English.md (former root document; Catalog/Commerce target architecture sections).
- ARCHITECTURE_RECONCILIATION_v3.2.md (former root addendum; DM-065 through DM-076).
- CATALOG_COMMERCE_RELATIONAL_SCHEMA_BLUEPRINT_v1.md.
- DJANGO_POSTGRES_IMPLEMENTATION_ARCHITECTURE_v1.md.
- CATALOG_COMMERCE_DEPENDENCY_CONTRACT_v1.md.
- CATALOG_SALEUNIT_OWNERSHIP_RECONCILIATION_v1.md.
- DM-117 — Inventory as an Independent Modular Domain.

Where this summary conflicts with a later owner-approved decision or a narrower current contract, the latter prevails. Historical documents are retained in Git history; this baseline is the current navigation-level statement, not a substitute for detailed implementation contracts.


## 9. Shared retail and wholesale market support

PinMarket has two commercial markets: retail stores sell to end customers (B2C), and wholesalers sell to stores/businesses (B2B). Both markets use the same Catalog, Commerce, and Inventory bounded contexts.

Commerce is the shared commercial domain. It must support seller and buyer roles, offers, market-specific price/quantity rules, and transaction terms without duplicating product identity or stock. Retail and wholesale are market/transaction modes within Commerce, not separate Django apps or separate copies of Catalog and Inventory.

A business may act as seller or buyer depending on the relationship; a store may purchase wholesale and resell retail. Wholesale capabilities may require buyer eligibility/relationships, price lists and tiered pricing, minimum order quantities, package multiples, quotations/contracts, and B2B payment/credit terms. These are capability requirements, not a final schema.

The current StoreProduct/StoreOffer implementation is store-centric. It is not yet proven to be a sufficient generic seller/buyer model for wholesale. The authoritative wholesaler identity/onboarding source, typed commercial-party reference contract, and wholesale offer aggregate must be designed before implementation. Do not duplicate Store identity or force wholesaler identity into Stores without an approved decision. No Stores, Cart, or Orders code changes are authorized by this architecture requirement.

## 10. SaleUnit dependency resolution

DM-118 assigns the canonical Variant SaleUnit to Catalog. Catalog depends on Measurement for generic unit definitions; Commerce and Inventory consume the canonical Catalog unit contract. This removes the prohibited Catalog-to-Commerce dependency and lets Inventory remain independent of Commerce. The code migration from the current transitional `commerce.SaleUnit` model remains a separate data-preserving implementation task; see the SaleUnit reconciliation and DM-118.
