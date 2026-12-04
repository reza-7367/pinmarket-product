# Catalog Code Boundary Audit v1

**Repository:** `reza-7367/pinmarket-product`  
**Branch:** `feature/f1-provisioning-installer`  
**Audited HEAD:** `7d8f5cf72cd5dfecdd99c4012cde1b85cd30c50c`  
**Audit date:** 2026-12-02  
**Audit type:** Read-only source/tree/architecture reconciliation  
**Disposition:** Core Catalog is already concentrated in `catalog/`, but the wider code boundary is not fully aligned. Do not perform a broad move or schema refactor as part of this audit.

## 1. Executive finding

The repository does **not** have all Catalog-adjacent code inside `catalog/`. However, it would be inaccurate to say that the Catalog implementation is scattered indiscriminately.

The canonical Catalog domain is already substantially centralized in the Django app `catalog/` (115 tracked files at the audited commit). It owns the Product / optional ProductModel / ProductVariant identity hierarchy, Category and attributes, revisions, relationships, VariantPackage and GTIN workflows, governance/publication, CatalogMediaUsage, Catalog services, Catalog security entry points, migrations, tests, views, URLs and templates.

The files outside `catalog/` fall into different classes and must not all be moved into that app:

1. Shared technical infrastructure used by more than one domain.
2. A controlled measurement vocabulary with one ownership mismatch around SaleUnit.
3. Legacy store-owned Product/catalog-like functionality that is still used by Cart and Orders.
4. Project composition, operational tooling, tests/proofs and documentation.

**Conclusion:** preserve the existing `catalog/` app as the single home for Catalog domain behavior. Tighten ownership contracts and integration boundaries rather than mechanically moving every related file into that folder.

## 2. Evidence and current application layout

The recursive Git tree was read at the audited commit. It contained 485 tracked files and was not truncated. The top-level Django apps include:

- `accounts/`
- `stores/`
- `cart/`
- `orders/`
- `measurement/`
- `media_assets/`
- `catalog/`
- `common/`

There is no `commerce/` Django app at this commit.

The project composition root registers the apps in `FreshMarket/settings.py`; `FreshMarket/urls.py` mounts the Catalog URL configuration at `/catalog/`. These are expected integration points and are not misplaced Catalog domain logic.

## 3. Boundary inventory and disposition

| Current location | Observed contents / evidence | Classification | Decision |
|---|---|---|---|
| `catalog/models/` | Product, ProductModel, ProductVariant, Category, AttributeDefinition/Choice, revisions, attribute values, GTIN, VariantPackage, relationships, governance, publication and CatalogMediaUsage | Canonical Catalog domain | **Keep in `catalog/`.** |
| `catalog/services/` | Revision, category transfer, attributes, GTIN, publication, review, lifecycle, media usage, audit/outbox, authorization and signed Product-create services | Canonical Catalog application/domain behavior | **Keep in `catalog/`.** |
| `catalog/security/` | Catalog Product-create payload, signer client/daemon integration and cryptographic envelope code | Catalog-specific protected write boundary | **Keep in `catalog/`.** |
| `catalog/migrations/`, tests, forms, views, URLs, templates, management commands | Catalog schema, behavior and UI | Canonical Catalog app implementation | **Keep in `catalog/`.** |
| `media_assets/` | MediaAsset, MediaDerivative, upload/storage processing, shared lifecycle and tests. MediaAsset has CATALOG, STORE and BOTH usage scopes. | Shared media infrastructure | **Keep separate.** Catalog-specific ownership/usage and authorization remain in `catalog/`; binary storage and reusable asset processing remain in this shared app. |
| `measurement/` | MeasurementDimension, MeasurementUnit, MeasurementUnitRevision, conversion services, admin, migrations and tests; also currently contains SaleUnit | Shared controlled measurement vocabulary plus an ownership ambiguity | **Keep the shared dimension/unit/revision registry separate. Resolve SaleUnit ownership explicitly before moving it.** |
| `stores/models.py` | Legacy `stores.Product` has Store FK, legacy Category FK, price, integer stock, image and active flag; legacy Store Category is distinct | Legacy store listing/product implementation | **Do not move into `catalog/`.** It is not the canonical Catalog Product. Retain until a separately planned compatibility and data cutover moves store listings to Commerce/StoreProduct. |
| `stores/forms.py`, `stores/views.py`, `stores/templates/stores/*product*` | Legacy ProductForm and add/detail/edit/list flows use `stores.Product` | Legacy Store UI/application flow | **Do not re-label as Catalog.** Replace through a planned StoreProduct/Commerce integration, not a blind file move. |
| `cart/models.py`, `orders/models.py` | Both import `stores.Product`; CartItem and OrderItem point to the legacy Product. Order stock restoration also updates legacy Product.stock. | Existing legacy integration dependency | **Out of scope for this boundary-only audit.** This is a Catalog/Commerce migration blocker and must be handled as a separate compatibility workstream. |
| `FreshMarket/settings.py`, `FreshMarket/urls.py` | App registration and Catalog URL mounting | Project composition root | **Keep at project level.** |
| `ops/catalog_security_installer/`, `ops/signer/` | Installer, SQL, manifests and signer service examples | Operational/deployment tooling | **Keep outside the Django Catalog package.** These are not runtime domain models/services. |
| `devtools/*catalog*`, `.github/workflows/catalog-postgres-tests.yml` | PostgreSQL proof harnesses and CI workflows | Development/verification infrastructure | **Keep outside `catalog/`.** |
| Root-level Catalog decision, blueprint, audit and status documents; `docs/design/*` | Architecture and implementation records | Documentation | **Keep in documentation locations**, not in the Python package. |

## 4. Two ownership issues requiring deliberate treatment

### 4.1 Measurement and SaleUnit

Current code places all of the following in `measurement/`:

- MeasurementDimension
- MeasurementUnit
- MeasurementUnitRevision
- SaleUnit
- Measurement conversion services

Catalog directly references `measurement.SaleUnit` from ProductVariant and ProductVariantRevision, and pins exact MeasurementUnitRevision references in versioned Catalog records.

The architecture records are not perfectly aligned on the ownership boundary:

- `CATALOG_COMMERCE_RELATIONAL_SCHEMA_BLUEPRINT_v1.md` describes SaleUnit as a controlled reference in the **Commerce measurement vocabulary**.
- `ARCHITECTURE_RECONCILIATION_v3.2.md` treats dimensions/units as centrally defined and distinguishes Attribute measurement units from ProductVariant.SaleUnit.
- Current source code implements SaleUnit inside the `measurement` app, and there is no `commerce/` app in this tree.

**Disposition: OPEN ownership reconciliation; no move authorized by this audit.**

Recommended target boundary:

- Keep MeasurementDimension, MeasurementUnit, MeasurementUnitRevision and generic Decimal conversion in a reusable `measurement` foundation.
- Treat SaleUnit as a Commerce-owned sellable-unit concept if that remains the intended owner decision in the approved relational blueprint.
- When a Commerce app is introduced, decide whether SaleUnit is implemented there or remains a shared reference model with an explicitly documented owner. If it moves, prepare a dedicated migration and update all Catalog, Commerce and test references atomically.
- Do not duplicate SaleUnit or create parallel unit registries.

The exact ownership choice must be reconciled against the current approved decision records before schema changes.

### 4.2 Media assets and Catalog media usage

Current implementation separates:

- `media_assets.MediaAsset` / `MediaDerivative`: physical asset identity, storage/processing and shared usage scope.
- `catalog.CatalogMediaUsage`: attachment of an asset to an exact Catalog revision, including Catalog-specific owner and usage rules.
- `catalog.services.media`: Catalog-specific authorization, lifecycle and audit/outbox behavior.

This is a sound bounded separation. The fact that Catalog uses MediaAsset does not make the generic file-storage subsystem Catalog-owned. The Catalog-specific media semantics already live under `catalog/`.

**Disposition: KEEP THE CURRENT SPLIT.** Do not move `media_assets/` wholesale into `catalog/`. Ensure future StoreProduct media usage is owned by Commerce/StoreProduct and does not bypass Catalog usage rules.

## 5. Legacy Product is not a misplaced Catalog model

The legacy `stores.Product` is store-owned and stores price, integer stock and image directly. It is used by the existing Store product UI, CartItem and OrderItem.

The approved target architecture distinguishes:

- Catalog Product / ProductModel / ProductVariant: canonical shared product identity and attributes.
- Commerce StoreProduct / StoreOffer / CommercialPackage: store-specific commercial listing and price.
- Inventory: independent stock/warehouse domain; see the DM-117 supersession notice below.
- Store: store identity and management.

The current code has not completed that transition: Cart and Orders still point to `stores.Product`, and no Commerce app exists in the audited tree.

**Disposition: keep the legacy implementation where it is for now, mark it as legacy, and plan a separate compatibility/cutover stage.** Moving the legacy model into `catalog/` would make the ownership boundary worse, not better.

## 6. Target package shape

The intended application boundary is:

```text
pinmarket/
├── catalog/                 # all canonical Catalog domain behavior
│   ├── models/
│   ├── services/
│   ├── security/
│   ├── migrations/
│   ├── management/
│   ├── tests / test_*.py
│   ├── forms.py
│   ├── views.py
│   ├── urls.py
│   └── templates/catalog/
│
├── measurement/             # reusable dimension/unit/revision foundation
├── media_assets/            # shared binary asset and derivative infrastructure
├── commerce/                # target StoreProduct, StoreOffer, CommercialPackage, etc.
├── inventory/               # independent stock and warehouse domain (DM-117)
├── stores/                  # Store identity/management; legacy Product UI removed only at cutover
├── cart/
├── orders/
├── accounts/
├── ops/                     # installers and operational tooling
└── devtools/                # proofs and developer harnesses
```

This is a **target boundary sketch**, not a claim that `commerce/` already exists or authorization to create/migrate it in this audit.

Rule: Catalog domain-specific models, services, validators, policies, events, APIs, admin, tests and templates belong under `catalog/`. Other apps may expose explicitly owned shared infrastructure or consume Catalog through stable interfaces, but must not reimplement Catalog rules.

## 7. Safe execution plan

1. **Completed by this audit:** inventory current app tree and source-level references; classify each external location; compare the findings with the approved Catalog/Commerce and measurement records.
2. **Next — decision reconciliation:** resolve SaleUnit ownership against the blueprint and reconciliation records. No schema change until resolved.
3. **Next — dependency contract:** document the allowed direction of dependencies: Catalog → shared Measurement and Media infrastructure; Commerce → Catalog identities plus shared infrastructure; Cart/Orders → Commerce contracts rather than legacy Product once cutover is approved.
4. **Later — Commerce and Inventory cutover:** introduce/complete Commerce-owned StoreProduct and StoreOffer; design/implement independent Inventory under DM-117; then migrate Cart/Orders and Store UI in a compatibility-preserving sequence. Preserve historical order snapshots and stock semantics.
5. **Only after dependency and data audits:** perform any model/app relocation through explicit Django migrations, migration-state checks and PostgreSQL regression. Do not rename app labels or rewrite migration history casually.

## 8. Verification and limits

- Read the recursive Git tree at the audited HEAD; GitHub reported `truncated=false`.
- Read the relevant Catalog, Measurement, MediaAsset, Stores, Cart and Orders source files and the project settings/URL composition points.
- Compared findings with `Technical-Baseline-English.md`, `CATALOG_IMPLEMENTATION_STATUS.md`, `CATALOG_COMMERCE_RELATIONAL_SCHEMA_BLUEPRINT_v1.md`, `ARCHITECTURE_RECONCILIATION_v3.2.md` and `ARCHITECTURE_DECISION_QUEUE_v1.md`.
- No Python source, Django model, migration, database, environment, role/grant, installer, signer, key, flag or deployment setting was changed.
- No tests were run because this commit records a read-only architectural audit and changes no executable code.
- This audit does not claim that legacy data has been inventoried or migrated, that Commerce has been implemented, or that all current runtime dependencies have been exhaustively tested.

## 9. Final decision

**Catalog stays as one cohesive Django app under `catalog/`.** The app is already the home of canonical Catalog domain logic. Shared MediaAsset infrastructure and the generic Measurement registry should remain separate; SaleUnit ownership is an explicit reconciliation item. The legacy `stores.Product` remains in Stores only as a legacy implementation until a separately designed Commerce cutover replaces its role.

Do not perform a bulk move of `measurement/`, `media_assets/`, `stores.Product`, Cart or Orders into `catalog/`. That would conflate distinct ownership boundaries and risk existing data and order behavior.


---

## Supersession notice — Inventory ownership (2026-12-05)

This audit is retained as historical code-boundary evidence. Its former target-tree statements that place Inventory under Commerce are superseded by owner-approved [DM-117 — Inventory as an Independent Modular Domain](../decisions/DM-117_INVENTORY_INDEPENDENT_DOMAIN_DECISION.md).

The target modular-monolith boundary now includes a dedicated `inventory/` Django app, separate from `commerce/`. Commerce owns StoreProduct, StoreOffer, and CommercialPackage; Inventory owns stock locations, stock balances, and InventoryMovement. The current `commerce.Inventory` and `commerce.InventoryMovement` code is transitional and must not be treated as the final domain boundary.

This notice does not authorize moving models, changing migrations, or editing Stores, Cart, or Orders. The SaleUnit ownership issue remains governed by its separate reconciliation decision and must be resolved before Inventory implementation.
