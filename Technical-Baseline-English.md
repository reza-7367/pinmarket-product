# PinMarket — Technical Baseline

**Project:** PinMarket  
**Previous name:** FreshMarket (the Django project package remains `FreshMarket/`)  
**Baseline version:** 3.0  
**Reconciled:** 2026-11-18  
**Status:** Current architectural baseline. This document distinguishes implemented behavior from approved target architecture and deferred implementation details.  
**Decision authority:** The approved decisions are recorded in the project decision history and the architecture decisions TD-01 through TD-13, together with the final consistency review (CR-F01, CR-F02, CR-001 through CR-008). Where this baseline and an older implementation note conflict, the approved decisions govern future design; existing code must not be described as already implementing them unless verified.

> **Important:** The repository's current application is still the legacy implementation in several domains. The Catalog/Commerce architecture below is approved, but its implementation has not thereby been authorized or completed. Do not infer migrations, models, services, or database constraints from an architectural decision alone.

---

## 1. Product Overview

PinMarket is a location-based, multi-vendor marketplace initially targeting Iran. Customers discover stores and offers around a delivery location, build a multi-store cart, and place a parent order that is split into store-specific shipments.

The intended system is a secure, maintainable **Django modular monolith** backed by PostgreSQL/PostGIS. The current application uses Django Templates and Leaflet. APIs and native mobile clients remain future directions.

Core priorities, in order:

1. Correct business rules and data integrity.
2. Security and authorization at service and object level.
3. Historical accuracy and auditability.
4. Clear ownership boundaries between domains.
5. Testability, maintainability, and proportionate scalability.
6. Avoiding speculative complexity.

---

## 2. Current Implementation Snapshot

This section describes the existing repository as last documented/reviewed. It is not a statement that every behavior has been independently re-tested against the current local database.

### 2.1 Technology and application structure

- Python and Django; exact dependency versions are recorded in `requirements.txt`.
- PostgreSQL is the intended and documented database. PostGIS is the target spatial engine but is not yet implemented.
- Django Templates, Bootstrap RTL, Leaflet, and OpenStreetMap-compatible map tiles.
- Modular monolith with the existing apps: `accounts`, `stores`, `cart`, `orders`, and `common`; project package: `FreshMarket/`.
- No approved requirement to split the application into microservices.
- DRF/mobile clients, Redis, Celery, and a dedicated search engine are not prerequisites for the currently approved domain model.

### 2.2 Accounts, vendors, stores, and membership

Implemented foundation:

- Custom user model with mobile number as the login identifier.
- Vendor is a domain entity separate from the user; the current implementation associates a Vendor with its user.
- A user may participate in multiple stores through store membership.
- Store membership roles: `OWNER`, `MANAGER`, and `STAFF`.
- A store has one current OWNER. Ownership transfer is an explicit workflow; MANAGER does not acquire ownership-transfer authority.
- Store registration approval and the StoreEditRequest admin-review workflow are implemented.
- Store weekly hours support up to two shifts per day, including overnight handling; the manual open/closed control is separate.
- Store categories are distinct from product/catalog categories.

Approved authorization policy:

| Role | Store operations |
|---|---|
| OWNER | Full store authority, including membership administration and ownership transfer |
| MANAGER | Operational management; may cancel store shipments; cannot transfer ownership |
| STAFF | May view store orders and perform permitted ordinary shipment-status changes; cannot cancel shipments or transfer ownership |

All access must be checked server-side and scoped to the specific store and membership. Do not rely on a role string supplied by the client or on a membership belonging to another store.

### 2.3 Current product, cart, and order implementation — legacy state

The current repository still contains the earlier product/commerce design:

- The legacy `Product` model is store-owned.
- Price and integer stock are stored directly on the legacy Product.
- Product category currently supplies the displayed sale unit.
- Cart behavior is session-based, with a database mirror for authenticated users; legacy cart items identify Products.
- The current order structure is parent `Order` → `VendorOrder` → `OrderItem`.
- The existing order implementation snapshots price and delivery fee, but historical product/store display data is not yet fully independent of live records.
- Payment is currently a simulator; there is no production gateway, vendor settlement, commission, or complete refund/return financial lifecycle.

These are **implementation facts/limitations**, not the approved future Catalog/Commerce architecture. The old Product model must not be used as the design authority for new Catalog work.

### 2.4 Location and discovery — current state

- Store discovery currently uses latitude/longitude and Python Haversine calculations.
- PostGIS, geometry/geography columns, and spatial indexes have not yet been implemented.
- Haversine is an interim implementation; PostgreSQL/PostGIS is the approved target.
- The location domain still needs governed geographic entities (such as province/city) rather than relying indefinitely on free-text values.
- Search and discovery remain basic; advanced ranking, scalable geo filtering, and richer catalog search are future work.

### 2.5 Security and operational status

Existing security mechanisms include server-side Django authentication, CSRF protection, store-scoped permission helpers, transactional business operations, and private storage for pending store-logo uploads.

Known areas requiring continued review before production include:

- Mobile OTP verification and authentication throttling/recovery.
- Payment simulator isolation from production configuration.
- Order-history retention and immutable snapshots.
- Cancellation/return correctness and exactly-once inventory effects.
- Production proxy/HTTPS configuration, upload limits, logging, monitoring, backups, and restore drills.
- Query efficiency, pagination, and concurrency coverage.

A previously identified order-status risk must remain visible during future Orders work: a cancellation request after dispatch must not automatically restore inventory. Restock after dispatch is allowed only after the returned goods have been received and inspected, and only the saleable quantity may return to sellable stock.

---

## 3. Approved Target Domain Architecture

The following decisions have been approved. They define the target architecture; they do not claim that the corresponding models and migrations already exist.

### 3.1 Identity and authentication

- Use a custom User identity with mobile as the primary login identifier.
- Phone verification uses OTP, with an SMS provider integration boundary.
- Vendor is separate from User.
- A User can belong to multiple Stores.
- A Store has exactly one current OWNER; ownership transfer is a dedicated, authorized, auditable operation.
- MANAGER is operational authority, not ownership authority.
- STAFF permissions are narrower and explicitly defined.

The detailed authentication provider, OTP expiry, attempt limits, and exact implementation mechanics remain implementation-level decisions unless recorded separately.

### 3.2 Catalog and Commerce are separate bounded domains

**Catalog** owns canonical product identity and shared product information:

- Product, optional ProductModel, ProductVariant.
- Category and CategoryAttribute.
- AttributeDefinition, AttributeOption, AttributeValue, and typed references.
- Canonical product media and media usage.
- Canonical identifiers, GTIN assignments, and VariantPackage.
- ProductRelationship.

**Commerce** owns each store's commercial offer and inventory:

- StoreProduct.
- StoreOffer and offer price history.
- Inventory and InventoryMovement.
- SaleUnit and CommercialPackage.
- Store-specific offer availability and commercial conditions.

A Catalog product is not a store listing. A StoreProduct references a **ProductVariant**. The same canonical ProductVariant may be offered by multiple stores. A StoreProduct belongs to one Store, and there is at most one StoreProduct for a given Store + ProductVariant identity.

Catalog changes must not silently rewrite store-specific prices, stock, or commercial conditions.

### 3.3 Product hierarchy and sellable identity (TD-02)

- Product has stable Identity and independently versioned Revisions.
- ProductModel is optional, has its own Identity, and belongs to exactly one Product.
- ProductVariant has its own Identity and belongs to exactly one Product and, optionally, one ProductModel of that same Product.
- A Product must have at least one ProductVariant.
- ProductVariant is the only Catalog level that can be offered for sale.
- StoreProduct references ProductVariant, not Product or ProductModel.
- A ProductVariant Revision references the exact Product Revision and, when applicable, the exact ProductModel Revision.

### 3.4 Identity and Revision model (TD-01)

Identity and Revision are separate concepts for versioned Catalog entities.

A Revision carries, at minimum:

- `id`, `entity_id`, `revision_number`, `status`
- `created_at`, `created_by_id`
- `published_at`, `published_by_id`

Approved integrity principles:

- Unique revision number per Identity.
- Exact, typed references to parent Identity and Revision.
- Composite referential integrity where a child must reference a Revision belonging to the stated parent Identity.
- Identity's current-published pointer must reference a Revision belonging to that same Identity.
- Published Revisions are immutable.
- No Last-Write-Wins conflict policy.
- Concurrent edits require explicit conflict detection/control; publication must revalidate dependencies atomically.

UUID choices, exact SQL/Django mapping, locking strategy, triggers, and detailed isolation/index design remain implementation details.

### 3.5 Category and attribute governance (TD-03, TD-04, TD-05)

- Category has stable Identity and versioned Revision; each Category has at most one parent.
- ProductRevision references an exact published leaf CategoryRevision.
- AttributeDefinition has stable Identity and versioned Revision.
- Supported data types: TEXT, INTEGER, DECIMAL, BOOLEAN, DATE, OPTION, REFERENCE.
- Ownership levels: PRODUCT, PRODUCT_MODEL, VARIANT.
- Cardinality: SINGLE or MULTIPLE.
- AttributeValue references the exact owner Revision and exact AttributeDefinition Revision.
- Exactly one typed payload is populated and it must match the AttributeDefinition's data type.
- SINGLE values are unique for their owner/attribute; MULTIPLE values have zero-based contiguous positions.
- CategoryAttribute binds an exact Category and AttributeDefinition revision. Effective inherited settings are computed through the category tree.
- A child category may restrict inherited settings/options but may not broaden or change their type, cardinality, or ownership.
- Conditional rules are versioned, declarative, acyclic, and fail closed: unresolved rules block publication.
- AttributeOption has independent Identity/Revision and belongs to one Attribute.
- OPTION values reference an exact OptionRevision.
- REFERENCE values use typed real foreign keys to their configured target type and exact target Revision; no generic foreign key.
- ProductRelationship is not an Attribute REFERENCE and must remain a separate domain concept.

### 3.6 Revision governance, publication, and retention (TD-06 to TD-08; CR-001 to CR-008)

- Revision History and Audit Log are distinct but related records.
- Published data is immutable; corrections are made by creating a new Revision.
- Two-Person Control is bound to the exact Revision. Any change invalidates approval.
- Publication rechecks permissions, validation, dependencies, and approvals inside the publication transaction.
- Related changes may be grouped into one atomic Publication Group.
- An Outbox event is committed in the same transaction; downstream projections update after commit.
- Dependency manifests/impact graphs and search projections are derived, rebuildable structures, not authorities replacing the source Revision links.
- Drafts are never publicly searchable.
- Published revisions and audit history are retained; cleanup applies only to eligible abandoned drafts under an explicit retention policy.
- Recovery and rollback create new revisions; they do not overwrite published history.

### 3.7 Media and asset management (TD-09)

- MediaAsset represents the stable identity of a physical file.
- MediaUsage links an asset to an exact Product, ProductModel, or ProductVariant Revision using typed foreign keys; exactly one owner is populated.
- MediaAsset lifecycle: UPLOADING, PROCESSING, READY, FAILED, QUARANTINED, DELETION_PENDING, DELETED.
- Only READY assets may be used in a new Revision.
- Upload handling requires MIME/content validation, scanning, generated storage keys, and checksums.
- Media derivatives are rebuildable.
- Usage roles: MAIN_IMAGE, GALLERY_IMAGE, DETAIL_IMAGE, DOCUMENT.
- StoreProduct media is Commerce-owned, not Catalog-owned.
- Inheritance is display behavior only; it never transfers MediaUsage ownership:
  - ProductModel inherits Product media.
  - ProductVariant inherits Product media and, when present, ProductModel media.
  - Child media has priority; parent media is inherited unless explicitly excluded by the child Revision.
  - MAIN_IMAGE priority: Variant → Model → Product.
  - Gallery ordering: Variant, then Model, then Product; preserve local order, identify source, deduplicate the same MediaAsset, and use deterministic ordering.
  - StoreProduct media takes priority for the customer-facing offer; otherwise use canonical Variant media and its deterministic inheritance.
- Excluding inherited media does not delete historical usage.

Object storage, CDN, upload protocol, and derivative-generation infrastructure remain implementation choices.

### 3.8 GTIN, canonical packages, and duplicate resolution (TD-10)

- GTIN belongs to a canonical **VariantPackage**, not directly to ProductVariant.
- VariantPackage has its own Identity and Revision and belongs to exactly one ProductVariant.
- A ProductVariant may have multiple VariantPackages only when they represent distinct canonical trade-item/package configurations.
- Each VariantPackage normally has one current verified GTIN.
- A GTIN must not identify two independent current valid trade items.
- Historical assignments are retained; uniqueness applies to current valid assignments, with controlled reassignment and history checks.
- ProductIdentifier uses typed Revision foreign keys, not generic polymorphic references.
- Identity signatures help detect duplicates but are not proof and never authorize automatic merging.
- Duplicate detection outcomes: STRONG_MATCH, POSSIBLE_MATCH, NO_MATCH.
- Merge is explicit, separately authorized, approved, and audited. Source identities/history remain preserved; Commerce records are not automatically transferred.

### 3.9 StoreOffer, Inventory, SaleUnit, and CommercialPackage (TD-11)

- A StoreProduct has one shared Inventory.
- Multiple active StoreOffers may exist for a StoreProduct. Each Offer has its own price and commercial conditions but shares the StoreProduct's Inventory.
- Offer price history is retained.
- Offer conditions may include validity dates, minimum/maximum quantity, and order step.
- Inventory quantities use Decimal precision and a SaleUnit; inventory is not stored on Catalog Product or ProductVariant.
- InventoryMovement is an immutable ledger. All stock changes go through transactional, concurrency-safe, idempotent services.
- VariantPackage is Catalog-owned and defines canonical trade-item/package identity and GTIN.
- CommercialPackage is Commerce-owned and defines a store-specific sale/packaging configuration. It may reference a canonical VariantPackage but cannot alter canonical identity or GTIN. A distinct bundle/trade item needing its own GTIN must first exist as a Catalog identity.
- Catalog lifecycle changes trigger controlled Commerce eligibility handling; no silent reassignment or deletion of historical commercial data.

Approved ProductVariant lifecycle effects:

| Catalog status | New StoreProduct / offer | Existing Commerce records |
|---|---|---|
| PUBLISHED | New StoreProduct may be created | Purchasability remains subject to Commerce rules |
| INACTIVE | New StoreProduct prohibited | New purchases temporarily prohibited; records/configuration preserved; reactivation restores eligibility only if the commercial configuration is valid |
| RETIRED | New StoreProduct and offers prohibited | Controlled discontinuation; preserve Inventory, price history, InventoryMovement, and historical Orders; no automatic reassignment |

Exact StoreProduct and StoreOffer lifecycle status names and transition mechanics are not yet finalized. Do not invent them.

### 3.10 Product relationships (TD-13)

ProductRelationship is independent from Attribute REFERENCE and Category hierarchy.

Approved relationship types:

- REPLACEMENT — directed.
- COMPATIBLE_WITH — bidirectional.
- SIMILAR_TO — bidirectional.
- ACCESSORY_FOR — directed.
- RELATED_TO — bidirectional.

Rules:

- Relationship types come from a controlled registry, not arbitrary strings.
- Endpoints may be Product, ProductModel, or ProductVariant.
- Each endpoint has typed real foreign keys to the Identity and exact Revision.
- Endpoints must be valid published entities; self-reference is prohibited.
- REPLACEMENT cycles are prohibited. Other cycle rules are type-specific; compatibility/similarity cycles are allowed.
- A bidirectional relationship is one logical relationship, not two conflicting records.
- Historical relationships are retained. Lifecycle changes trigger impact review.
- Search projections use published exact Revisions. Relationships have no direct Commerce side effects.

Exact endpoint schema, allowed endpoint combinations, metadata, and database-level cycle enforcement remain implementation details.

### 3.11 Catalog authorization and governance (TD-12)

Use least privilege, deny by default, server-side object-level authorization, separation of duties, and auditable operations.

Base roles:

- CATALOG_VIEWER
- CATALOG_EDITOR
- CATALOG_SUBMITTER
- CATALOG_REVIEWER
- CATALOG_APPROVER
- CATALOG_PUBLISHER
- CATALOG_ADMINISTRATOR

Sensitive independent permissions include:

- CATALOG_MERGE_REQUEST / CATALOG_MERGE_EXECUTE
- CATALOG_RECOVER
- CATALOG_AUDIT_READ
- CATALOG_MEDIA_MANAGE
- CATALOG_PERMISSION_ADMIN
- CATALOG_RETIRE

Authorization is role-based and scoped to GLOBAL, CATEGORY, or ENTITY. A permission without a valid scope grants no access. Category child scopes are explicit; access to an entity does not automatically grant access to its dependencies. Users may hold multiple roles, but separation-of-duties checks use the actual user identity.

Editors, submitters, reviewers, second approvers, publishers, administrators, auditors, and recovery operators have distinct responsibilities. No role automatically inherits every permission. An administrator cannot bypass validation, database constraints, or required approval. The creator cannot second-approve the same structural change. Publisher rechecks all conditions at publication.

Exact permission storage, role-to-permission mapping, break-glass process, rate limits, and audit-integrity implementation remain to be designed.

---

## 4. Commerce and Order Invariants

These approved rules apply to future implementation and to any correction of current behavior.

### 4.1 Cart and checkout

- Cart lines ultimately identify a StoreProduct/offer context, not the legacy store-owned Product.
- A cart may contain products from multiple stores.
- A changed price must be shown and explicitly confirmed; it must not be silently accepted.
- An unavailable/invalid offer may remain visible in the cart but is not purchasable.
- Checkout revalidates Catalog Variant lifecycle, StoreProduct, Offer, Inventory, quantity rules, and store eligibility.
- Geo/radius filtering belongs to Commerce discovery and is combined with Catalog ProductVariant data.
- Pagination occurs after all relevant filters.

### 4.2 Inventory

- One Inventory per StoreProduct, shared by its StoreOffers.
- Decimal quantity and SaleUnit.
- InventoryMovement is immutable.
- All changes are transactional, concurrency-safe, and idempotent.
- Stock deduction is **all-or-nothing at payment finalization**; partial deduction is prohibited and no stock reservation is used.
- A failed all-or-nothing checkout must not leave partial deductions.

### 4.3 Orders and immutable snapshots

The parent Order → per-store VendorOrder → OrderItem structure remains the approved shape.

Order placement must create immutable snapshots sufficient to render the historical transaction without relying on mutable Catalog or Commerce rows. At minimum, OrderItem snapshot data includes:

- Product, ProductModel, and ProductVariant identity and display names as applicable.
- Display title, brand, SKU, GTIN, and canonical/commercial package details as applicable.
- SaleUnit, quantity, unit price, and line total.
- Store and customer/delivery snapshots, plus delivery fee and other charged terms.

Historical pages and financial records read snapshots, not current Catalog/Commerce values. Live foreign keys may be retained for navigation where safe, but must not be required to reconstruct history and must not cascade-delete the Order history. Snapshot immutability begins at placement.

### 4.4 Cancellation, returns, and stock restoration

- Unpaid cancellation does not change inventory.
- Paid cancellation before dispatch restores the relevant stock exactly once.
- After dispatch, a cancellation request alone does not restore stock.
- A return restores stock only after the goods are received and inspected.
- Only the saleable returned quantity is added back to sellable stock; defective or uninspected goods are not.
- Partial returns use Decimal quantities and are linked to the relevant OrderItem and source event.
- Return/restock operations are transactional and idempotent.
- Refunds, payment reversals, commissions, and vendor settlement belong to the Finance workstream and must be designed consistently with these events.

**Known legacy mismatch to correct in the Orders workstream:** the earlier implementation was found to permit a shipped-to-cancelled transition and to restore Product stock on paid cancellation without the required pre-dispatch/return inspection distinction. Do not treat that legacy behavior as approved policy.

---

## 5. Location, Search, and Projections

- PostgreSQL/PostGIS is the approved geographic target.
- Python Haversine is interim only.
- Search is based on published Catalog Revisions combined with Commerce StoreProduct, StoreOffer, Inventory, and Store location data.
- Draft Catalog Revisions are never public.
- Attribute filters on the same multi-valued Attribute use OR semantics; different Attributes combine with AND.
- Variant-level conditions must be satisfied by the same Variant.
- Apply pagination after filtering.
- Search Projection, dependency graph/manifest, and cache are derived and rebuildable from source-of-truth Revisions.
- Cache keys include exact Revision dependencies.
- Search engine, Redis, cache technology, background jobs, ranking algorithm, and PostGIS migration schedule remain deferred implementation choices.

---

## 6. Payment and Finance

Current implementation is a payment simulator only. The following remain future work:

- Real gateway integration and verified payment lifecycle.
- Refunds/reversals.
- Commission calculation and platform revenue model.
- Separate settlement and payouts to each vendor.
- Reconciliation, financial ledger, and payout audit.

A real gateway must never be integrated by bypassing the approved Order/Inventory transaction rules. Payment success must be based on server-side verification, not a client redirect or callback claim.

---

## 7. Implementation Status and Work Boundaries

| Area | Current status |
|---|---|
| Custom mobile-login User | Implemented foundation; OTP verification and hardening remain |
| Vendor / Store membership / ownership transfer | Implemented foundation |
| StoreEditRequest admin approval | Implemented |
| Weekly store hours and delivery settings | Implemented foundation |
| Legacy Product tied to Store | Current implementation; target replacement is approved but not implemented |
| Catalog Identity/Revision and Product/Model/Variant | Approved architecture; implementation not yet established |
| Attribute governance, typed values, options, references | Approved architecture; implementation not yet established |
| Catalog media and canonical GTIN/VariantPackage | Approved architecture; implementation not yet established |
| ProductRelationship | Approved architecture; implementation not yet established |
| StoreProduct / StoreOffer / Decimal Inventory / SaleUnit | Approved architecture; implementation not yet established |
| Catalog authorization and two-person governance | Approved architecture; implementation not yet established |
| Multi-store cart and Order hierarchy | Existing implementation foundation; must be migrated to target Commerce identities and snapshots |
| Immutable complete Order snapshots | Approved requirement; not yet fully implemented |
| InventoryMovement ledger and return workflow | Approved requirement; implementation not yet established |
| Payment gateway, refund, commission, settlement | Not implemented |
| Haversine discovery | Implemented interim |
| PostgreSQL/PostGIS | PostgreSQL intended/current configuration; PostGIS not implemented |
| Advanced Catalog search/projection | Approved target; implementation not yet established |
| Production deployment hardening | Incomplete; verify against current environment before release |

Do not mark an approved architecture item as “implemented” merely because it is documented here. Update this table only after code, migrations, constraints, services, and tests have been inspected.

---

## 8. Engineering and Change-Control Rules

1. Inspect the existing code and data model before proposing replacement.
2. Keep business requirements, approved architecture, implementation state, and recommendations clearly distinguished.
3. Do not silently change an approved decision. Explain the technical reason, affected domains, migration/data implications, and tests; obtain the owner's approval before changing it.
4. No code, migration, database, dependency, or deployment change without explicit authorization.
5. Migrations must preserve existing data and historical records. No destructive operation without a reviewed migration and recovery plan.
6. Put critical integrity rules in database constraints where feasible, with service-layer validation for workflow and authorization.
7. Test authorization at service and HTTP layers; include concurrency, idempotency, and regression tests for sensitive workflows.
8. Published Catalog Revisions and financial/order history are immutable.
9. Keep changes scoped. Avoid speculative infrastructure and unnecessary app splitting.
10. Report only tests actually run and results actually observed. Distinguish owner-reported results from independently verified results.
11. Maintain this baseline and the decision log when approved decisions or verified implementation status change.

---

## 9. Source Documents

- [README.md](README.md) — setup, current repository operations, and implementation notes.
- [DECISION_LOG_EN_final.md](DECISION_LOG_EN_final.md) — detailed decision history, risks, open questions, and work items.
- [WORKING_AGREEMENT.md](WORKING_AGREEMENT.md) — collaboration, approval, and change-control rules.
- This file — consolidated technical baseline and approved target architecture.

If two documents disagree, do not silently choose the older implementation description. Identify the conflict and use the latest explicitly approved decision as the architectural authority. The decision log should be updated when a decision changes; this baseline should be updated when the consolidated architecture or verified implementation status changes.

---

**End of PinMarket Technical Baseline v3.0**
