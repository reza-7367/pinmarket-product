# Catalog–Logistics Shared Core Integration Policy

**Status:** Accepted architectural direction; workstream isolation is mandatory  
**Version:** 1.2  
**Scope:** PinMarket product architecture — Catalog, Commerce, Inventory, Stores, Orders, and Logistics  
**Recorded:** 2026-12-05

## 1. Architectural context

Catalog and Logistics are not separate products. They are separate modules/capabilities of the same PinMarket product and are being developed in separate GitHub repositories/branches temporarily. They are intended to be integrated into one coherent codebase.

The separate repositories are development workspaces, not a decision to maintain permanently independent implementations of shared domains.

**This does not authorize cross-repository activity during ordinary Catalog/Product development.** The current Catalog/Product workstream is restricted to `reza-7367/pinmarket-product`, branch `feature/f1-provisioning-installer`. In the current Catalog/Product chat/workstream, the Logistics repository is strictly off-limits: do not browse, fetch, search, inspect, clone, write to, or otherwise interact with it. No Logistics repository operation is permitted, even read-only.

## 2. Shared Stores and Orders

The final integrated PinMarket codebase must have one canonical implementation of the shared `stores` and `orders` modules.

- Catalog/Commerce and Logistics must use the same canonical Stores and Orders models, contracts, and data in the integrated product.
- We must not create or retain parallel, competing copies of Stores or Orders merely because work is currently happening in separate repositories.
- Existing Logistics changes to Stores and Orders are part of the eventual integration input and must be preserved.
- Catalog/Commerce development must not modify, replace, refactor, reformat, delete, or otherwise touch any file under `stores/` or `orders/`.
- Catalog/Commerce must not introduce duplicate Stores or Orders implementations to avoid the boundary.
- Any future shared-core reconciliation is a separate, explicitly authorized integration activity, not part of the current Catalog/Product workstream.

## 3. Domain ownership boundaries

The shared codebase should preserve clear ownership, as amended by DM-117:

- **Catalog:** canonical product identity and catalog-owned product information, attributes, variants, publication, and catalog governance.
- **Commerce:** StoreProduct, StoreOffer, CommercialPackage, store-specific merchandising, price, and commercial availability.
- **Inventory:** independent stock/warehouse bounded context; stock locations, balances, immutable stock movements, reservations, and inventory operations. Inventory is a dedicated Django app in the modular monolith, separate from Commerce, under owner-approved DM-117.
- **Stores:** canonical store identity and store-owned operational/business information.
- **Orders:** canonical order lifecycle and order records/snapshots shared by the PinMarket modules.
- **Logistics:** delivery planning, courier assignment, pickup, tracking, handoff, and delivery execution, using shared Stores and Orders contracts.

These boundaries are a direction for integration. They do not authorize an unrelated redesign of existing modules or removal of currently required behavior.

## 4. Current Catalog/Product change-control procedure

For the active Catalog/Product workstream:

1. Work only in repository `reza-7367/pinmarket-product`, branch `feature/f1-provisioning-installer`.
2. Keep implementation changes within `catalog/` and `commerce/`, plus their directly related tests and documentation. The independent `inventory/` app is an approved target boundary under DM-117, but implementation is gated on a separately approved Inventory design and migration plan.
3. Do not modify `stores/`, `orders/`, or their migrations, tests, interfaces, or supporting files.
4. Do not access the Logistics repository in any way. This prohibition includes read-only inspection, GitHub search, fetches, comparisons, branch/commit lookups, and writes.
5. If Catalog/Commerce needs behavior from Stores, Orders, Cart, or Logistics, define and document the required contract or adapter boundary without changing those modules. Cart and other adjacent integration code also remain outside the current implementation scope unless separately authorized.
6. If a necessary change would extend beyond `catalog/`, `commerce/`, or the separately gated `inventory/` app, stop, identify the exact files/modules and reason, and obtain the product owner's explicit approval before proceeding. DM-117 does not authorize implementation before its design/migration gate is closed.

## 5. Separate future integration procedure

A future shared-core integration must be opened as a separate work item with explicit product-owner authorization and a clearly defined repository-access scope. It is not automatically triggered by Catalog needing an interface.

Only in that separately authorized integration activity may the responsible integration process inspect both development lines, reconcile overlapping changes, and prepare one canonical Stores and Orders implementation. That process must preserve the valid behavior and migration history from both streams. The current Catalog/Product workstream and this chat must not perform that repository inspection or integration.

## 6. Migration and data safety

- Do not copy one repository's migration history over the other or renumber/delete migrations merely to make histories appear aligned.
- Reconcile migration graphs deliberately during the separately authorized integration phase, preserving data and dependency ordering.
- Do not remove legacy models or fields until all consumers have been identified, migrated, and verified.
- Do not treat a passing isolated app test as proof that the integrated Stores/Orders/Logistics contracts are compatible.
- During Catalog/Product development, do not edit migrations belonging to Stores or Orders.

## 7. Timing

Continue focused Catalog/Commerce work in its active feature branch without prematurely merging repositories or rewriting shared modules. Inventory design and implementation proceed as a distinct bounded context under DM-117, without altering the protected shared Stores/Orders modules.

Catalog, Commerce, and Inventory should be developed within their own bounded contexts and connected through explicit contracts. Their future connection points to Stores, Cart, Orders, and Logistics should be expressed as stable contracts, interfaces, and documented integration requirements. Actual shared-core reconciliation is deferred to a separately authorized integration phase.

## 8. Non-goals

This policy does not:

- merge the repositories immediately;
- authorize access to or modification of the Logistics repository during Catalog/Product development;
- authorize Catalog/Commerce changes to `stores/` or `orders/`;
- authorize overwriting either repository's files;
- declare the current two repository copies already synchronized;
- require every module to be owned by one monolithic Django app;
- settle unresolved domain decisions that require product-owner approval.

## 9. Acceptance condition

The eventual integration is acceptable only when the final PinMarket codebase has one canonical Stores implementation and one canonical Orders implementation, Catalog, Commerce, Inventory, and Logistics use their agreed contracts, valid behavior from both development streams is preserved, and the relevant migration and cross-module tests pass.

Until that separately authorized integration phase, the Catalog/Product workstream remains isolated to the Product repository and must not touch the Logistics repository, `stores/`, or `orders/`.
