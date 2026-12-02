# Catalog–Logistics Shared Core Integration Policy

**Status:** Accepted architectural direction  
**Version:** 1.0  
**Scope:** PinMarket product architecture — Catalog, Commerce, Stores, Orders, and Logistics  
**Recorded:** 2026-12-02

## 1. Architectural context

Catalog and Logistics are not separate products. They are separate modules/capabilities of the same PinMarket product and are being developed in separate GitHub repositories/branches temporarily. They are intended to be integrated into one coherent codebase.

The separate repositories are development workspaces, not a decision to maintain permanently independent implementations of shared domains.

## 2. Shared Stores and Orders

The final integrated PinMarket codebase must have one canonical implementation of the shared `stores` and `orders` modules.

- Catalog/Commerce and Logistics must use the same canonical Stores and Orders models, contracts, and data in the integrated product.
- We must not create or retain parallel, competing copies of Stores or Orders merely because work is currently happening in separate repositories.
- Existing Logistics changes to Stores and Orders are part of the integration input and must be preserved when compatible with the agreed domain boundaries.
- Catalog/Commerce changes must be reconciled with those existing changes; they must not overwrite, discard, or silently replace Logistics behavior.
- Where responsibilities overlap or contracts conflict, resolve the conflict explicitly before implementation rather than choosing one repository's version by default.

## 3. Domain ownership boundaries

The shared codebase should preserve clear ownership:

- **Catalog:** canonical product identity and catalog-owned product information, attributes, variants, publication, and catalog governance.
- **Commerce:** store-specific sellable product/offer, commercial packaging, price/availability, inventory, and inventory movements.
- **Stores:** canonical store identity and store-owned operational/business information.
- **Orders:** canonical order lifecycle and order records/snapshots shared by the PinMarket modules.
- **Logistics:** delivery planning, courier assignment, pickup, tracking, handoff, and delivery execution, using shared Stores and Orders contracts.

These boundaries are a direction for integration. They do not authorize an unrelated redesign of existing modules or removal of currently required behavior.

## 4. Integration and change-control procedure

Before Catalog/Commerce work changes a shared Stores or Orders file:

1. Fetch and inspect the latest relevant state of both active development lines:
   - `reza-7367/pinmarket-product`, branch `feature/f1-provisioning-installer`
   - `reza-bagheri66/LOGISTICS`, branch `main`
2. Identify the exact files, models, migrations, contracts, and tests changed by each line.
3. Classify each change by domain ownership and identify overlaps or incompatible assumptions.
4. Prepare a reconciliation plan that preserves valid behavior from both sides.
5. Implement against the agreed canonical shared module; do not make an isolated duplicate.
6. Validate migration ordering/dependencies and run focused tests for the changed domain plus relevant cross-module compatibility tests.

If a required change extends outside the Catalog app (including Commerce, Stores, Orders, or Logistics-owned code), disclose the affected modules/files, reason, and expected impact before making that change.

## 5. Migration and data safety

- Do not copy one repository's migration history over the other or renumber/delete migrations merely to make histories appear aligned.
- Reconcile migration graphs deliberately during integration, preserving data and dependency ordering.
- Do not remove legacy models or fields until all consumers have been identified, migrated, and verified.
- Do not treat a passing isolated app test as proof that the integrated Stores/Orders/Logistics contracts are compatible.

## 6. Timing

Continue the current focused Catalog/Commerce work in its active feature branch. Do not prematurely merge repositories or rewrite shared modules now.

The shared Stores/Orders reconciliation is a required integration checkpoint when Catalog/Commerce reaches the point where it must modify or depend on the Logistics-modified Stores/Orders files. At that checkpoint, use the latest versions from both development lines and work toward one canonical implementation.

## 7. Non-goals

This policy does not:
- merge the repositories immediately;
- authorize overwriting either repository's files;
- declare the current two repository copies already synchronized;
- require every module to be owned by one monolithic Django app;
- settle unresolved domain decisions that require product-owner approval.

## 8. Acceptance condition

The integration is acceptable only when the final PinMarket codebase has one canonical Stores implementation and one canonical Orders implementation, Catalog/Commerce and Logistics use their agreed contracts, valid behavior from both development streams is preserved, and the relevant migration and cross-module tests pass.
