# DM-118 — Catalog Ownership of the Canonical Variant SaleUnit

**Status:** APPROVED — binding architecture decision  
**Approval basis:** Resolved under the owner's standing delegation for Catalog architecture decisions and repository decision maintenance, 2026-12-05  
**Repository:** `reza-7367/pinmarket-product`  
**Branch:** `feature/f1-provisioning-installer`  
**Scope:** Catalog / Commerce / Inventory / Measurement ownership and dependency direction  
**Supersedes:** The SaleUnit ownership portion of `CATALOG_SALEUNIT_OWNERSHIP_RECONCILIATION_v1.md` and conflicting statements in earlier contracts/blueprints  
**Does not perform:** Model relocation, migration execution, data cutover, or runtime deployment

## 1. Decision

The canonical `SaleUnit` concept attached to a sellable `ProductVariant` is **Catalog-owned**.

The target Django model is `catalog.SaleUnit`. Both `ProductVariant` identity and `ProductVariantRevision` must reference this one Catalog-owned SaleUnit identity. Catalog must not depend on Commerce to define the canonical identity or sale basis of its own ProductVariant.

This is a domain-ownership decision. It does not mean that Catalog owns prices, offers, commercial packages, customer-specific selling terms, or stock.

## 2. Why Catalog owns SaleUnit

- `ProductVariant` is the canonical sellable product identity and belongs to Catalog.
- Every ProductVariant has exactly one SaleUnit; the sale basis is a governed, stable characteristic of that canonical sellable identity.
- A fundamental change to the sale basis requires a new ProductVariant, not a silent mutation of an existing Variant.
- The SaleUnit choice and its exact measurement revision are pinned by Catalog's immutable ProductVariantRevision.
- Commerce consumes the Variant's canonical sale-unit contract to define offers and convert commercial packages.
- Inventory consumes the same canonical contract to express physical balances and movements.
- Keeping SaleUnit in Commerce would force Catalog to depend on Commerce and would make the independent Inventory domain depend on a commercial subdomain. Both directions are prohibited.

## 3. Ownership boundaries

### Catalog owns
- The controlled `SaleUnit` eligibility identity used by ProductVariants.
- The one-to-one association between a SaleUnit and a canonical `MeasurementUnit`.
- The ProductVariant-to-SaleUnit assignment and immutable revision pin.
- The per-Variant minimum/maximum quantity and sale-increment rules already governed by the Variant revision contract.

### Measurement owns
- `MeasurementDimension`
- `MeasurementUnit`
- `MeasurementUnitRevision`
- Dimension compatibility and generic exact Decimal conversion.

Measurement remains reusable infrastructure. It does not own Catalog's decision that a particular unit is an allowed canonical sale basis.

### Commerce owns
- `StoreProduct` and the commercial presence of a canonical ProductVariant.
- `StoreOffer`, price, availability, and selling conditions.
- `CommercialPackage` and its positive, dimensionally compatible conversion to the Variant's SaleUnit.
- Retail and wholesale commercial terms as defined by the shared Commerce domain.

Commerce references Catalog's ProductVariant/SaleUnit contract. It does not create or own a parallel SaleUnit registry.

### Inventory owns
- Stock locations, balances, immutable movements, reservations, and inventory operations.
- Quantities expressed against the canonical ProductVariant SaleUnit contract.

Inventory references Catalog and Measurement contracts; it does not depend on Commerce's internal models.

## 4. Required dependency direction

```text
Catalog  -> Measurement
Commerce -> Catalog + Measurement + Inventory contract
Inventory -> Catalog + Measurement + Store identity contract

Catalog -X-> Commerce
Inventory -X-> Commerce
Measurement -X-> business-domain workflows
```

Commerce may consume Inventory availability/reservation/commit capabilities. Inventory must never import Commerce models or use StoreOffer/CommercialPackage as stock identity.

## 5. SaleUnit invariants

1. Exactly one canonical SaleUnit is assigned to each ProductVariant.
2. SaleUnit references exactly one MeasurementUnit; no duplicate unit registry is allowed.
3. The selected MeasurementUnit and its exact published MeasurementUnitRevision must be dimensionally compatible and pinned by the ProductVariantRevision.
4. A published Variant revision is immutable.
5. A fundamental change in sale basis requires a new ProductVariant.
6. Per-Variant quantity precision and increment remain Decimal(18,6), subject to the approved DQ-06 constraints.
7. Attribute measurement units remain distinct from the ProductVariant SaleUnit, even when they refer to the same physical unit.
8. CommercialPackage conversion factors are positive and dimensionally compatible with the canonical SaleUnit.
9. Inventory quantity and movement semantics use the same canonical Variant unit contract.

## 6. Current code and migration evidence

The current repository implementation is transitional and inconsistent with this target:

- `commerce/models.py` currently defines `commerce.SaleUnit`.
- `commerce/migrations/0002_saleunit.py` copied the former Measurement SaleUnit rows into Commerce while preserving their primary keys.
- `catalog/migrations/0045_productvariant_commerce_saleunit.py` changed `ProductVariant.sale_unit` to `commerce.SaleUnit`.
- `measurement/migrations/0004_remove_saleunit.py` deleted the former Measurement model.
- The current `catalog/models/revisions.py` still declares `ProductVariantRevision.sale_unit` as `measurement.SaleUnit`, although that model was removed. This is a source-level model/migration mismatch and must be corrected as part of the dedicated ownership migration; it must not be hidden by documentation-only assumptions.

No claim is made that the current source is migration-clean or runtime-verified for this mismatch. The discrepancy is recorded as a concrete implementation gap.

## 7. Migration and implementation gate

The ownership target is approved, but this documentation change does not execute a model move or data migration.

Before changing code:
1. Inventory every SaleUnit FK, migration state, trigger, constraint, query, service, test, and historical reference in Catalog, Commerce, and Measurement.
2. Design an additive, data-preserving move to `catalog.SaleUnit`, preserving primary keys and the one-to-one MeasurementUnit relation.
3. Update both ProductVariant and ProductVariantRevision references to `catalog.SaleUnit` in a coherent migration sequence.
4. Preserve exact MeasurementUnitRevision pins and all existing Variant sale-increment semantics.
5. Provide a compatibility/rollback plan; do not create a second SaleUnit registry.
6. Verify migration graph consistency, `makemigrations --check`, PostgreSQL constraints, data preservation, and focused Catalog/Commerce tests.
7. Remove `commerce.SaleUnit` only after all references and historical migration dependencies are proven safe.

No change to `stores/`, `cart/`, or `orders/` is authorized.

## 8. Relationship to prior decisions

- DM-071 remains binding: ProductVariant is the sellable Catalog identity and has exactly one SaleUnit.
- DM-074 remains binding: Measurement is shared infrastructure and dimensional compatibility is explicit.
- DM-075 remains binding for Catalog versus Commerce ownership except where later decisions explicitly supersede it.
- DM-117 remains binding for independent Inventory ownership. DM-118 resolves the SaleUnit dependency that DM-117 identified as an Inventory design prerequisite.
- DM-118 supersedes only the prior Commerce-owned SaleUnit assignment; it does not move CommercialPackage or other Commerce-owned commercial state into Catalog.

**Binding outcome:** Catalog owns the canonical SaleUnit identity used by ProductVariant; Measurement owns generic units and conversions; Commerce and Inventory consume the same Catalog-owned unit contract without depending on each other.
