# Catalog / Commerce / Inventory Decision Register

**Status:** Consolidated decision index  
**Repository:** reza-7367/pinmarket-product  
**Branch:** feature/f1-provisioning-installer  
**Recorded:** 2026-12-05

This register consolidates the Catalog/Commerce decisions formerly scattered through the root architecture reconciliation, decision queue, decision log, and individual decision records. It is an index and concise statement of outcomes; the linked detailed contracts remain authoritative for implementation.

## 1. Catalog architecture decisions

The approved Catalog decision set DM-065 through DM-076 establishes:

| Decision | Subject | Normative outcome |
|---|---|---|
| DM-065 | Catalog authorization roles | Catalog governance authorization is role- and scope-aware; implementation must use the approved protected-write boundary. |
| DM-066 | Attribute data types | Attribute values use explicit typed definitions and validation rather than untyped free-form values. |
| DM-067 | Attribute ownership scope | Attribute definitions have explicit ownership scope and controlled reuse. |
| DM-068 | Choice entity | Choice values are represented by governed choice identities rather than duplicated arbitrary strings. |
| DM-069 | Category attribute inheritance | Category attribute inheritance is explicit and deterministic. |
| DM-070 | Attribute values and revision binding | Attribute values are bound to the appropriate immutable revision context. |
| DM-071 | Product hierarchy and Variant SaleUnit | ProductModel is optional; ProductVariant is the sellable Catalog identity; a Product requires at least one Variant before publication; each Variant has exactly one Catalog-owned SaleUnit (ownership clarified by DM-118). |
| DM-072 | VariantPackage and CommercialPackage | VariantPackage is Catalog-owned; CommercialPackage is Commerce-owned and has an explicit positive conversion factor to SaleUnit. |
| DM-073 | Brand and GTIN | Brand is canonical Catalog identity; GTIN belongs to VariantPackage. |
| DM-074 | Attribute value units | Measurement dimensions/units are shared infrastructure; attribute values use canonical compatible units and dimension-safe conversion. |
| DM-075 | Catalog and StoreProduct separation | Catalog owns canonical product identity; Commerce owns StoreProduct, StoreOffer, CommercialPackage, and store-specific commercial data. Inventory ownership is superseded by DM-117; SaleUnit ownership is amended by DM-118. |
| DM-076 | Publication and media consistency | Publication must preserve revision/media consistency; media storage infrastructure remains distinct from Catalog media usage. |

### DM-117 — Inventory as an independent modular domain (2026-12-05)

**APPROVED BY OWNER — BINDING.** Inventory and warehouse management are an independent bounded context, implemented as a dedicated Django app `inventory/` inside the PinMarket modular monolith. It is separate from Commerce and is not required to be a separately deployed microservice.

- Inventory owns stock locations, stock identity/balances, immutable InventoryMovement ledger, and inventory operations.
- Stock belongs to a stock-holding context and ProductVariant, not StoreOffer or CommercialPackage. Multiple offers may consume shared stock under an explicit policy.
- Commerce owns StoreProduct, StoreOffer, and CommercialPackage, and consumes Inventory through an explicit contract; it must not own or directly mutate Inventory state.
- Inventory can operate without an offer being published.
- The current `commerce.Inventory` and `commerce.InventoryMovement` implementation is transitional; no model move, migration, or cutover is authorized by this decision.
- SaleUnit ownership was resolved after DM-117 by DM-118: Catalog owns the canonical Variant SaleUnit. The ownership migration is implemented through Catalog 0047; local PostgreSQL verification through 0046 is recorded in the implementation status. Focused tests and populated-data preservation proof remain pending.
- Stores, Cart, and Orders remain protected domains; this decision authorizes no code changes in them.

DM-117 supersedes DM-075 only for Inventory and InventoryMovement ownership and supersedes conflicting Commerce-owned Inventory statements in earlier contracts/blueprints. The full binding decision and acceptance criteria are in [DM-117 — Inventory as an Independent Modular Domain](DM-117_INVENTORY_INDEPENDENT_DOMAIN_DECISION.md).

See [Catalog Identity and Category Authority](CATALOG_IDENTITY_CATEGORY_AUTHORITY_DECISION_v1.md), [SaleUnit Ownership Reconciliation](CATALOG_SALEUNIT_OWNERSHIP_RECONCILIATION_v1.md), and the [Catalog/Commerce Architecture Baseline](../design/CATALOG_COMMERCE_ARCHITECTURE_BASELINE.md).


### DM-118 — Catalog-owned canonical Variant SaleUnit (2026-12-05)

**APPROVED — binding.** The canonical SaleUnit assigned to ProductVariant is Catalog-owned (`catalog.SaleUnit`). Measurement owns generic dimensions, units, revisions, and conversion. Commerce owns offers, prices, CommercialPackage, and commercial terms; Inventory owns stock. Both Commerce and Inventory consume the Catalog-owned ProductVariant/SaleUnit contract. This removes the prohibited Catalog → Commerce dependency and the need for Inventory to depend on Commerce.

The former `commerce.SaleUnit` and `measurement.SaleUnit` registries have been removed from current model state. Catalog 0046 transfers ownership and both Variant foreign keys to `catalog.SaleUnit`, replaces the stale Measurement-table revision trigger, and provides reverse data restoration. Catalog 0047 adds the database-level immutable MeasurementUnit identity guard. Local PostgreSQL checks confirm the 0046 schema and foreign-key/trigger targets; applying 0047 locally, focused tests, and populated-data migration proof remain pending. See [DM-118](DM-118_CATALOG_OWNED_SALEUNIT_DECISION.md), the [SaleUnit reconciliation](CATALOG_SALEUNIT_OWNERSHIP_RECONCILIATION_v1.md), and [implementation status](../status/CATALOG_IMPLEMENTATION_STATUS.md).

### Owner-confirmed product requirement — shared Retail and Wholesale Commerce (2026-12-05)

Retail stores selling to end customers (B2C) and wholesalers selling to stores/businesses (B2B) use the same Catalog, Commerce, and Inventory bounded contexts. Retail and wholesale are market/transaction modes within one Commerce domain, not duplicate apps or independent product/stock registries. A business may act as seller or buyer depending on the transaction; a store may buy wholesale and resell retail. Commerce must support market-specific offers, pricing, quantity thresholds/package multiples, and B2B relationship/contract terms. The exact wholesaler identity source and wholesale offer aggregate remain detailed-design gates; current StoreProduct/StoreOffer is store-centric and is not assumed to cover B2B without extension. No Stores, Cart, or Orders code changes are authorized by this requirement.

## 2. Measurement and currency implementation decisions

The owner-delegated DQ-06 and DQ-07 decisions from 2026-11-18 are retained as approved technical constraints:

- **DQ-06 — SaleUnit precision and minimum increment:** per-Variant minimum sale increment uses explicit Decimal precision; dimensional compatibility is enforced rather than inferred.
- **DQ-07 — Measurement conversion and currency conventions:** conversions are dimension-safe; money is stored as integer Toman in application/database boundaries, with Rial conversion confined to provider adapters.

For exact field precision, conversion semantics, and current implementation constraints, use the relevant measurement and Commerce contracts and code. Do not treat this summary as a schema migration instruction.

## 3. Protected Catalog/Measurement write and Runtime lock model

- **DQ-10-B — APPROVED (2026-11-22):** select typed SECURITY DEFINER lock coordinators and signed write operations for protected Catalog/Measurement write paths, including Product creation.
- Each coordinator is operation/table-specific, accepts typed identity arguments only, uses a fixed safe search_path, and is owned by a non-login verifier principal.
- The coordinator acquires the required row lock inside the caller's existing transaction; it must not commit independently. Locks remain held until the outer transaction completes.
- The signed mutation re-reads and validates security-relevant state after acquiring locks. No generic caller-selected table, SQL, column, lock mode, or arbitrary predicate is allowed.
- Runtime receives only exact EXECUTE grants for fixed routines; broad table UPDATE grants must not be added merely to support ORM select_for_update(). Trigger-maintained history/counter writes must use narrowly scoped verifier-owned paths, not caller-settable GUC markers.
- This later approved DQ-10 decision supersedes the earlier candidate direction in POSTGRES_PRIVILEGED_WRITE_BOUNDARY_DECISION_v2.md where they conflict. That earlier document is retained only as historical design evidence.
- The disposable proof progress recorded in the former decision queue is not production acceptance. The real migrated schema, positive Django Runtime execution, and production role/grant rollout remain separate gates.

## 4. F1 signed Catalog write and Product Create decisions

The F1 signed Product Create architecture is part of Catalog governance. Its current authority is the sequence of approved F1 contracts and amendments in design/, not the historical root decision queue or decision log.

Key decision groups:

- **Signer and key custody:** private signing material is isolated from the Django application; the database stores public-key verification material. See the F1 Stage 3/5 contracts and the F1-P1 implementation record.
- **Command identity and replay:** the caller owns a stable command identity; the signed command/nonce/outcome ledgers enforce replay and idempotent result behavior.
- **Installer v5:** the current installer contract is the Stage 7 v5 contract. Its PostgreSQL 18 synthetic and real Django-migrated schema verification does not imply Staging/Production deployment.
- **B9 independent revocation and recovery:** DM-108 through DM-116 establish the approved architecture baseline for independent revocation authority, trust bootstrap, journal integrity/freshness, registry/witness recovery and reconciliation, root trust governance, witness independence, and the final acceptance package. Implementation and operational proof remain separately gated as stated in the current contracts.
- **Feature flag and rollout:** the signed Product Create feature flag remains OFF until a separate explicit rollout authorization. D4 and real Staging/Production operations remain subject to their own approval gates.

Primary current contracts:
- [F1 Stage 7 Installer v5](../design/F1_STAGE7_INSTALLER_V5_CONTRACT.md)
- [F1 Stage 8 B9 final execution-readiness and acceptance package](../design/F1_STAGE8_B9_FINAL_EXECUTION_READINESS_AND_ACCEPTANCE_PACKAGE.md)
- [F1 Stage 8 trust bootstrap and authority-key custody](../design/F1_STAGE8_B9_TRUST_BOOTSTRAP_AND_AUTHORITY_KEY_CUSTODY_CONTRACT.md)
- [F1 Stage 8 independent revocation authority](../design/F1_STAGE8_B9_INDEPENDENT_REVOCATION_AUTHORITY_CONTRACT.md)
- [F1 Stage 8 journal integrity and freshness](../design/F1_STAGE8_B9_JOURNAL_INTEGRITY_AND_FRESHNESS_CONTRACT.md)
- [F1 Stage 8 registry/witness reconciliation](../design/F1_STAGE8_B9_REGISTRY_WITNESS_COMMIT_RECONCILIATION_PROTOCOL.md)
- [F1 Stage 8 root trust governance](../design/F1_STAGE8_B9_ROOT_TRUST_GOVERNANCE_AND_EMERGENCY_REANCHORING_CONTRACT.md)
- [F1 Stage 8 witness independence](../design/F1_STAGE8_B9_WITNESS_INDEPENDENCE_AND_COMMON_MODE_FAILURE_CONTRACT.md)

## 5. Precedence and supersession

1. Explicit owner-approved decisions prevail over proposals and historical drafts.
2. A later approved amendment or contract supersedes only the scope it explicitly changes.
3. The Stage 7 Installer v5 contract supersedes older Installer v1–v4 execution instructions.
4. The F1 Stage 8 approved contracts supersede corresponding proposals where the contract explicitly records owner approval.
5. The Catalog/Commerce dependency and workstream-isolation contracts govern current implementation boundaries.
6. A later timestamp alone does not supersede an earlier decision. When status is ambiguous, stop and reconcile evidence rather than silently choosing a file.

## 6. Historical sources consolidated

This register consolidates the Catalog/Commerce-relevant decisions from:

- ARCHITECTURE_RECONCILIATION_v3.2.md (DM-065–DM-076).
- ARCHITECTURE_DECISION_QUEUE_v1.md (DQ-06, DQ-07, DQ-10, and F1 Stage 8 decision status).
- DECISION_LOG_EN_final.md (Catalog Product Create and F1 Stage 8 decision history).
- Technical-Baseline-English.md (Catalog/Commerce target architecture and engineering boundaries).

The former root copies are removed from the working tree after this consolidation. Their prior versions remain recoverable from Git history.


## DM-118 implementation-status reconciliation — 2026-12-05

The earlier DM-118 summary above records the decision-time state and its then-pending verification gates. That pending wording is now superseded by the verified implementation evidence:

- Catalog 0046/0047 own the canonical SaleUnit and its database identity guard.
- Commerce 0003 and Measurement 0004 remove their former SaleUnit models with reverse restoration paths.
- The focused populated-data PostgreSQL 18 migration test passed 1/1 in GitHub Actions run [47520868595](https://github.com/reza-7367/pinmarket-product/actions/runs/47520868595), tested commit `47fe82b6a0d5d793bba80f3a3bdffa86693e9c9a`.
- The subsequent focused Catalog/Measurement/Commerce test batch passed 36/36, with Django system checks and migration dry-run successful, in run [47522263636](https://github.com/reza-7367/pinmarket-product/actions/runs/47522263636), tested commit `c91c92375db7d1fa320e9245cbe462b05b93f1d5`. The Full Catalog/Measurement regression step was intentionally skipped; this is not a Full Suite result.

Therefore the SaleUnit populated-data migration proof and the focused ownership regression gate are CLOSED. Do not repeat them absent a relevant code/migration change or a concrete defect. See the current live checkpoint in `docs/status/CATALOG_IMPLEMENTATION_STATUS.md` and [SaleUnit ownership reconciliation](CATALOG_SALEUNIT_OWNERSHIP_RECONCILIATION_v1.md).
