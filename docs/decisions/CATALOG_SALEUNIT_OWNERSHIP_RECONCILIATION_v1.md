# Catalog SaleUnit Ownership and Canonical Unit Contract

**Repository:** `reza-7367/pinmarket-product`  
**Branch:** `feature/f1-provisioning-installer`  
**Status:** RESOLVED — DM-118 implemented; focused populated-data migration proof passed in PostgreSQL 18 CI  
**Date:** 2026-12-05  
**Authority:** [DM-118 — Catalog Ownership of the Canonical Variant SaleUnit](DM-118_CATALOG_OWNED_SALEUNIT_DECISION.md)

## 1. Binding decision

The canonical `SaleUnit` identity used by a Catalog `ProductVariant` is **Catalog-owned** and its target model is `catalog.SaleUnit`.

The prior v1 reconciliation that assigned SaleUnit to Commerce is superseded by DM-118. The current physical implementation in `commerce.SaleUnit` is transitional and does not define the target domain owner.

This decision resolves the dependency blocker identified by DM-117: Catalog and Inventory can consume the same canonical Variant unit contract without depending on Commerce.

## 2. Why this is the correct boundary

A ProductVariant is the canonical sellable identity. Its SaleUnit determines the basis on which that Variant is identified, quantified, and sold. The selected unit and its exact MeasurementUnitRevision are part of the immutable ProductVariantRevision contract.

SaleUnit is not a price, offer, commercial package, or stock balance:
- Catalog decides which canonical sale basis belongs to a ProductVariant.
- Measurement defines generic dimensions, units, revisions, compatibility, and conversion.
- Commerce defines the commercial package, price, offer, and buyer/seller terms.
- Inventory records physical quantities and movements in the canonical Variant unit.

A fundamental change to the sale basis requires a new ProductVariant. It is not a mutable Store-level or Offer-level setting.

## 3. Target ownership

### Catalog — SaleUnit owner
- Controlled SaleUnit identity and eligibility for use by ProductVariant.
- One-to-one reference from SaleUnit to MeasurementUnit.
- ProductVariant.sale_unit reference.
- ProductVariantRevision.sale_unit reference and exact MeasurementUnitRevision pin.
- Per-Variant minimum/maximum quantity and sale increment.

### Measurement — reusable foundation
- MeasurementDimension
- MeasurementUnit
- MeasurementUnitRevision
- Decimal conversion and dimensional compatibility

Measurement does not decide which units Catalog permits as canonical Variant sale bases.

### Commerce — commercial use only
- Reads ProductVariant's canonical SaleUnit.
- Owns CommercialPackage and its explicit positive conversion factor to the Variant SaleUnit.
- Owns StoreProduct, StoreOffer, prices, availability, and commercial selling terms.
- Must not define or duplicate SaleUnit identity.

### Inventory — physical use only
- Uses ProductVariant identity and its canonical SaleUnit for stock quantities, movements, and reservations.
- Must not depend on Commerce models or offers.

## 4. Required dependency graph

```text
Catalog  -> Measurement
Commerce -> Catalog + Measurement + Inventory contract
Inventory -> Catalog + Measurement + Store identity contract

Catalog -X-> Commerce
Inventory -X-> Commerce
```

Commerce may call Inventory's explicit availability/reservation/commit contract. Inventory must not call back into Commerce or derive stock identity from StoreOffer, StoreProduct, or CommercialPackage.

## 5. Invariants retained

- Exactly one SaleUnit per ProductVariant.
- A SaleUnit maps to exactly one MeasurementUnit.
- The ProductVariantRevision pins the exact published MeasurementUnitRevision used by the Variant.
- SaleUnit and its unit dimension must be compatible.
- Published revisions are immutable.
- A fundamental sale-basis change requires a new ProductVariant.
- Quantity precision and sale increment remain Decimal(18,6), under DQ-06.
- Attribute units are distinct from ProductVariant SaleUnit.
- CommercialPackage conversion is positive and dimensionally compatible.
- Inventory quantities and movements use the canonical Variant unit contract.

## 6. Verified source-level implementation facts

The branch currently contains a transitional model relocation and a remaining inconsistency:

1. `commerce/models.py` defines `SaleUnit` with a OneToOneField to `measurement.MeasurementUnit`.
2. `commerce/migrations/0002_saleunit.py` copied rows from the historical `measurement.SaleUnit` into `commerce.SaleUnit`, preserving primary keys.
3. `catalog/migrations/0045_productvariant_commerce_saleunit.py` changes `ProductVariant.sale_unit` to `commerce.SaleUnit`.
4. `measurement/migrations/0004_remove_saleunit.py` deletes the old `measurement.SaleUnit` model.
5. The current `catalog/models/revisions.py` still declares `ProductVariantRevision.sale_unit` against `measurement.SaleUnit`. That target model was deleted by the migration above. This is a concrete source/model-state mismatch requiring correction.

This is a source inspection finding only. No migration graph check or runtime test was run in this documentation update.

## 7. Required migration plan

The target move from Commerce to Catalog must be additive and data-preserving:

1. Perform a complete reference inventory across model definitions, migration history, database triggers/constraints, services, admin, tests, and SQL routines.
2. Create the Catalog-owned SaleUnit model with the same stable identity and one-to-one MeasurementUnit semantics.
3. Copy existing `commerce.SaleUnit` rows while preserving primary keys and verifying one-to-one MeasurementUnit mapping.
4. Update ProductVariant and ProductVariantRevision foreign keys to `catalog.SaleUnit` coherently.
5. Preserve ProductVariantRevision's exact MeasurementUnitRevision pin and all quantity/increment invariants.
6. Add migration assertions for row counts, ID preservation, relation preservation, and absence of orphan references.
7. Keep the old Commerce model and compatibility references until every consumer and historical migration dependency is proven safe.
8. Remove the old Commerce model only in a later verified migration.
9. Provide rollback/reconciliation evidence and focused PostgreSQL-backed tests.

Do not rewrite historical migrations or perform a destructive model move.

## 8. Implementation boundary

DM-118 approves the target ownership and dependency direction. It does not claim the code migration has been implemented, tested, or deployed.

No change to `stores/`, `cart/`, or `orders/` is authorized. No Inventory implementation or data cutover is authorized by this document. The first implementation task is the dedicated SaleUnit migration and stale-reference correction, after the complete dependency inventory and migration design are reviewed.

## 9. Supersession

This document supersedes the earlier v1 reconciliation only for SaleUnit ownership and dependency direction. DM-117 remains binding for Inventory ownership. DM-071 and DM-074 remain binding for Variant cardinality, measurement separation, and dimensional compatibility.


## 10. Audit supplement — trigger, admin, and test references (2026-12-05)

The read-only reference audit is recorded in [SaleUnit Reference Audit](../reports/CATALOG_SALEUNIT_REFERENCE_AUDIT_2026-12-05.md). It found additional concrete gaps beyond the two model fields:

- `measurement/admin.py` imports and registers `SaleUnit` from `measurement.models`, but the current Measurement model module no longer defines that class. The admin registration must move to Catalog.
- `catalog/test_measurement_pins.py` imports SaleUnit from the removed Measurement model and must be updated to the Catalog-owned model.
- `commerce/tests.py` still treats SaleUnit as Commerce-owned and must assert the new Catalog ownership contract.
- Catalog migration 0018 installs a ProductVariantRevision database trigger function that queries `measurement_saleunit`. Measurement migration 0004 deletes that table; Catalog migration 0045 changes only ProductVariant's FK and does not replace the trigger function. The new Catalog migration must replace the trigger SQL to query `catalog_saleunit` while preserving lock order, exact MeasurementUnitRevision pin validation, active-state checks, and revision immutability.

The audit did not run Django startup, admin autodiscovery, migration graph checks, or PostgreSQL. These must be tested after the additive migration is implemented. GitHub code-search indexing returned no usable results, so a complete local branch search for model imports, FK strings, raw table names, SQL functions/triggers, tests, and operational references remains a hard gate before implementation.

**Implementation sequence refined:** create Catalog SaleUnit and data-copy migration after the current ownership migrations; alter both ProductVariant and ProductVariantRevision FKs; replace trigger function; update app/admin/service/test references; verify preservation; only then remove Commerce SaleUnit in a later migration. Do not edit historical migrations or re-pin historical MeasurementUnitRevision values.

## 11. Implementation addendum — 2026-12-05

The implementation gate described above has been completed at source level on feature/f1-provisioning-installer:

1. Catalog 0046 creates catalog.SaleUnit, copies Commerce rows with the same primary keys and MeasurementUnit links, and validates copied values.
2. Both ProductVariant and ProductVariantRevision now reference catalog.SaleUnit.
3. The ProductVariantRevision Measurement trigger now reads catalog_saleunit while retaining MeasurementUnit/MeasurementUnitRevision checks.
4. Commerce 0003 and Measurement 0004 remove the former SaleUnit models. Their reverse operations restore the legacy rows from Catalog with preserved identifiers and associations.
5. Catalog 0047 restores database-level immutability for SaleUnit.measurement_unit_id.
6. Catalog admin and Catalog tests own SaleUnit administration and invariant coverage. Measurement admin/tests no longer reference the removed SaleUnit model. Commerce tests assert the Catalog ownership contract.

**Local evidence observed:** the user's PostgreSQL database has Catalog through 0046, Commerce through 0003, and Measurement through 0004 applied. catalog_saleunit exists, both old SaleUnit tables are absent, both Variant foreign keys point to Catalog and are validated, and the revision guard function references catalog_saleunit with no legacy measurement_saleunit reference.

**Verification update — 2026-12-05:** GitHub Actions run [47520868595](https://github.com/reza-7367/pinmarket-product/actions/runs/47520868595), commit `47fe82b6a0d5d793bba80f3a3bdffa86693e9c9a`, passed the focused `catalog.test_saleunit_ownership_migration` test on PostgreSQL 18 (1/1). The test exercises the populated canonical registry, verifies exact full-table equality after forward transfer, preserves IDs, MeasurementUnit links and active flags, checks both Variant foreign keys and the exact MeasurementUnitRevision pin, and verifies rollback restoration of Commerce and Measurement SaleUnit rows and references.

This closes the populated-data migration proof gate. It is targeted CI evidence only; it is not a Full Suite run or production deployment. The separate focused Catalog/Measurement regression batch remains a milestone-level follow-up. The historical audit findings above remain valid as a record of what was found at audit time; this addendum supersedes their required/pending implementation status. See ../status/CATALOG_IMPLEMENTATION_STATUS.md for the live checkpoint.
