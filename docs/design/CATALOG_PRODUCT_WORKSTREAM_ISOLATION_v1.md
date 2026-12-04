# Catalog / Product Workstream Isolation and Repository Scope

**Status:** Binding working rule  
**Version:** 1.2  
**Recorded:** 2026-12-05  
**Repository:** `reza-7367/pinmarket-product`  
**Active branch:** `feature/f1-provisioning-installer`

## 1. Purpose

PinMarket Catalog/Product and Logistics are parts of one eventual product, but they are being developed independently. Logistics necessarily evolves parts of the shared Stores and Orders code. Catalog/Product must not create a second stream of edits to those same files, because that would increase conflicts and make the later integration harder and less reliable.

This document is the explicit scope guard for Catalog/Product, Commerce, and the owner-approved future Inventory workstream. Inventory ownership and target modular boundary are governed by DM-117.

## 2. Absolute repository restriction for this workstream

**The only repository that may be accessed or changed in this chat/workstream is:**

- `reza-7367/pinmarket-product`
- branch: `feature/f1-provisioning-installer`

**The Logistics repository is strictly prohibited in this chat/workstream.**

Do not access, browse, search, fetch, inspect, compare, clone, read, write, or otherwise interact with the Logistics repository. This prohibition includes read-only operations and applies regardless of whether an operation appears useful for architecture, verification, or future integration.

Do not create commits, branches, files, pull requests, issues, workflow runs, or any other changes in the Logistics repository. Do not use its contents as a source during this workstream. The user has expressly reserved that repository for the separate Logistics work.

## 3. Catalog/Product, Commerce, and Inventory implementation scope

### Allowed implementation areas

- `catalog/`
- `commerce/`
- `inventory/` — approved as the target independent Django app by DM-117; implementation is gated on a separately approved Inventory design and migration plan.

Also allowed, when directly related to these areas:

- Catalog/Commerce-specific tests and test fixtures;
- Inventory-specific tests and test fixtures, only after the Inventory implementation gate is approved;
- Catalog/Commerce architecture and implementation documentation;
- Catalog/Commerce-specific development tooling, when necessary and explicitly scoped.

### Protected areas — no edits

- `stores/` — no source, model, migration, test, interface, or supporting-file changes.
- `orders/` — no source, model, migration, test, interface, or supporting-file changes.
- `cart/` — remains outside this implementation phase; define contracts rather than changing its implementation.
- Logistics-owned code or artifacts — do not access or modify them.

The protection applies to indirect or seemingly minor changes too: no opportunistic cleanup, formatting, import correction, migration adjustment, test rewrite, or refactor in protected areas.

## 4. Changes outside the two implementation areas

Some Catalog/Commerce work may appear to require project-level composition or shared infrastructure changes, such as Django settings, root URL configuration, measurement, media infrastructure, or operational tooling.

These are not automatically included in the allowed scope.

Before any such change:

1. Stop before editing.
2. Name the exact file(s) and owning module(s).
3. Explain why the change is necessary and why it cannot remain inside Catalog/Commerce.
4. Describe the expected effect and integration risk.
5. Obtain explicit product-owner approval.

Without that approval, do not make the change. Prefer an internal contract, adapter, or documented integration requirement.

## 5. How to handle dependencies on Stores and Orders

Catalog/Commerce may define the future interfaces it needs from Stores, Cart, and Orders. It may add documentation, protocols, service contracts, boundary tests, or adapters that live within the allowed Catalog/Commerce scope.

It must not implement those contracts by changing the protected modules. It must not copy their models or create parallel replacements. A dependency that cannot be completed without a protected-area edit is deferred to the separately authorized integration phase.

## 6. Future integration

The eventual PinMarket codebase must contain one canonical `stores/` implementation and one canonical `orders/` implementation. The valid work already performed by Logistics in those modules must be preserved and reconciled with Catalog/Commerce requirements.

That future integration is a separate, explicitly authorized activity. It is not permission for this Catalog/Product workstream to inspect the Logistics repository. Repository access for any future integration must be granted explicitly by the product owner in the appropriate work context.

Until then:

- Catalog/Product progresses in `catalog/` and `commerce/`; Inventory may progress in `inventory/` only after its dedicated design and implementation gate is approved.
- Logistics progresses independently in its own workstream.
- Stores and Orders are not modified by Catalog/Product.
- Integration requirements are documented, not prematurely implemented in shared modules.

## 7. Commerce must follow the Catalog engineering rules

The user has explicitly approved that **all engineering rules, quality standards, scope restrictions, and working practices governing Catalog also apply to Commerce**. Commerce is not an exception or a lower-standard subsystem.

At minimum, this means:

- **Modular architecture:** keep domain models, services, selectors, policies, integrations/contracts, migrations, and tests separated by responsibility where appropriate. Avoid monolithic files, oversized services, and unrelated responsibilities bundled together.
- **Clear domain boundaries:** Catalog owns canonical product identity and product information; Commerce owns StoreProduct, StoreOffer, price, commercial availability, and CommercialPackage; Inventory independently owns stock locations, balances, stock movements, and inventory operations. Cross-domain dependencies must be explicit and controlled. Commerce consumes Inventory through contracts and must not own or directly mutate stock state.
- **Scope isolation:** Commerce work is subject to the same repository, branch, and protected-directory restrictions in this document. Do not edit `stores/`, `orders/`, or `cart/`.
- **Approval before out-of-scope edits:** any required change outside `catalog/`, `commerce/`, and the separately gated `inventory/` app must be explained and explicitly approved before editing. DM-117 approves Inventory as a target domain/app, but does not approve implementation before the Inventory design and migration gate is closed.
- **No unnecessary duplication or rewrites:** inspect the existing implementation first; preserve valid behavior and migration history, and refactor incrementally.
- **Quality and correctness:** use explicit contracts, enforce invariants at appropriate boundaries, and design state-changing operations for transactional safety, concurrency correctness, and idempotency where applicable.
- **Testing discipline:** add focused tests for changed behavior. Do not run the full suite or dispatch GitHub Actions without a concrete reason and prior explanation.
- **Documentation discipline:** record material architecture decisions, constraints, implementation changes, and completion status in the repository's relevant documentation.
- **Independent development and final integration:** keep Catalog and Commerce independently evolvable; defer cross-domain/shared-module integration until its separately authorized phase.

These rules apply to new Commerce code and to any Commerce refactoring. They do not authorize broad restructuring: changes must remain incremental, necessary, and within the approved scope.

## 8. Required pre-change checklist

Before every code change in this workstream, verify:

- [ ] Target repository is `reza-7367/pinmarket-product`.
- [ ] Target branch is `feature/f1-provisioning-installer`.
- [ ] Changed implementation files are confined to `catalog/`, `commerce/`, or the separately gated `inventory/` app; Inventory implementation must not begin before its design/migration gate is approved.
- [ ] No file under `stores/`, `orders/`, or `cart/` is changed.
- [ ] No Logistics repository or Logistics-owned artifact is accessed.
- [ ] Catalog and Commerce engineering standards in Section 7 are respected.
- [ ] Tests are targeted to the changed Catalog/Commerce behavior; do not run the full suite or dispatch GitHub Actions without a concrete need and prior explanation.

## 9. Governing rule

When in doubt, preserve isolation. Do not make a protected-area change to unblock Catalog/Commerce. Document the required contract, report the exact blocker, and ask for approval or defer it to integration.

This document supplements `docs/design/CATALOG_LOGISTICS_SHARED_CORE_INTEGRATION_POLICY_v1.md` and takes precedence for day-to-day Catalog/Product and Commerce workstream scope.
