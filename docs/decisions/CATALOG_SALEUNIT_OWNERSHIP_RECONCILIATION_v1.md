# Catalog / Commerce SaleUnit Ownership Reconciliation v1

**Repository:** `reza-7367/pinmarket-product`  
**Branch:** `feature/f1-provisioning-installer`  
**Baseline:** `52ff8cd2594e1be58c7bff30da38a3093a739027`  
**Status:** Reconciled; implementation relocation not yet authorized  
**Date:** 2026-12-02

## 1. Decision

SaleUnit ownership remains **Commerce-owned under this specific decision**, pending any later explicit owner-approved amendment. This decision is not superseded for SaleUnit by DM-117.

**Inventory ownership amendment (2026-12-05):** DM-117 makes Inventory and InventoryMovement an independent bounded context and dedicated `inventory/` app. The earlier references below that describe Inventory as Commerce-owned are superseded only for Inventory ownership. They remain historical context for the original SaleUnit decision; they must not be used to make Inventory a Commerce subdomain.

The existing `measurement/` Django app remains the reusable measurement foundation for dimensions, measurement units, revisions, and generic conversion capability. The current physical location of `SaleUnit` inside `measurement/` is therefore treated as an implementation-state mismatch, not as the target ownership decision.

No duplicate SaleUnit model or parallel unit registry is permitted.

## 2. Evidence

The approved relational schema blueprint defines:

- ProductVariant as the only sellable Catalog identity.
- Exactly one SaleUnit per ProductVariant.
- SaleUnit as a shared controlled measurement reference owned by the Commerce measurement vocabulary.
- Inventory quantities expressed in the Variant SaleUnit.
- CommercialPackage as Commerce-owned and converting to the Variant SaleUnit.

Architecture Reconciliation DM-071 confirms exactly one SaleUnit per ProductVariant and DM-074 explicitly distinguishes Attribute measurement units from ProductVariant.SaleUnit.

The historical DM-075 assigned StoreProduct, StoreOffer, CommercialPackage, Inventory and InventoryMovement to Commerce. DM-117 supersedes that assignment for Inventory and InventoryMovement only; Commerce continues to own StoreProduct, StoreOffer, and CommercialPackage.

The approved Decision Queue further fixes per-Variant sale increment and Decimal(18,6) storage precision, with SaleUnit dimension compatibility enforced.

## 3. Target ownership boundary

### Measurement foundation — remains in `measurement/`

- MeasurementDimension
- MeasurementUnit
- MeasurementUnitRevision
- reusable Decimal conversion/compatibility infrastructure

These are shared controlled measurement primitives.

### Commerce — owns SaleUnit

Commerce owns the domain concept that answers:

> In what unit is this Variant commercially sold and in what unit is its Store inventory maintained?

SaleUnit is therefore not a generic synonym for MeasurementUnit.

### Catalog

Catalog may reference the Commerce-owned SaleUnit from ProductVariant/ProductVariantRevision according to the approved revision contract. Catalog must not create a second SaleUnit registry.

## 4. Why no immediate move

The current code already has Catalog and Measurement references to `measurement.SaleUnit`, while no `commerce/` app exists yet.

Moving the model now would create unnecessary migration and dependency churn before the Commerce boundary exists.

The correct sequence is:

1. finalize the Commerce contract;
2. introduce the Commerce app/model boundary;
3. migrate SaleUnit ownership with an explicit Django migration;
4. update Catalog and future Commerce references atomically;
5. verify migration state, data preservation, constraints, and tests;
6. only then remove the old ownership location.

## 5. Invariants

- Exactly one SaleUnit per ProductVariant.
- A Variant's SaleUnit cannot be changed as a silent mutation when the fundamental sale basis changes; create a separate Variant.
- SaleUnit must have a compatible MeasurementDimension.
- Inventory is stored as Decimal quantity in the Variant SaleUnit.
- Per-Variant sale increment uses Decimal(18,6) storage precision.
- CommercialPackage conversion factor is positive and dimensionally compatible with the Variant SaleUnit.
- Attribute measurement units remain a separate concept even when the physical unit is identical.
- No duplicate SaleUnit/unit registry may be introduced.

## 6. Current implementation disposition

**Current state:** keep `measurement.SaleUnit` temporarily.

**Target state:** Commerce-owned SaleUnit.

**Required future action:** dedicated ownership migration as part of Commerce foundation, not as part of the Catalog code-boundary audit.

**Forbidden action:** broad move of the entire `measurement/` app into `catalog/` or duplication of SaleUnit.

## 7. Next dependency step

With SaleUnit ownership reconciled, the next architecture task is to record the dependency contract:

```
Catalog
  -> Measurement foundation
  -> Commerce SaleUnit reference

Commerce
  -> Catalog ProductVariant identity/revision
  -> Measurement foundation
  -> Media infrastructure

Cart / Orders
  -> Commerce StoreProduct / StoreOffer contracts
  -> immutable order snapshots
```

This document does not authorize implementation of Commerce or database migration by itself.
