# PinMarket documentation

**Repository:** reza-7367/pinmarket-product  
**Active development branch:** feature/f1-provisioning-installer

This directory is the single home for detailed project documentation. The repository root intentionally exposes both the project entry-point README.md and the canonical CATALOG_MASTER_ROADMAP.md alongside runtime, configuration, and tooling files.

## Documentation structure

- **design/** — approved architecture, domain boundaries, schemas, technical contracts, and implementation designs.
- **decisions/** — concise decision register and owner-approved architectural decisions.
- **runbooks/** — operational procedures, installation, preflight, recovery, and verification instructions.
- **reports/** — audits, test evidence, migration assessments, and historical findings.
- **status/** — maintained implementation status and handoff records.
- **archive/** — superseded or historical Catalog-specific material retained only when it carries unique evidence.

## Catalog, Commerce, and Inventory source-of-truth order

When documents differ, apply this order:

1. Explicit owner-approved decisions and the current decision register in decisions/.
2. The latest approved, narrowly scoped contract or amendment in design/ (including the F1 Stage contracts).
3. The current Catalog/Commerce architecture baseline in design/CATALOG_COMMERCE_ARCHITECTURE_BASELINE.md.
4. Current implementation and migration evidence in status/ and reports/.
5. Historical proposals and audits are evidence only; they do not override a later approved decision or current implementation.

A later file date alone does not supersede an earlier decision. Supersession must be explicit or supported by a later owner-approved decision, contract, or verified implementation.

**Inventory ownership rule (2026-12-05):** DM-117 is binding: Inventory/InventoryMovement belong to the independent Inventory domain. **SaleUnit ownership rule (2026-12-05):** DM-118 is binding: the canonical Variant SaleUnit belongs to Catalog; Measurement owns generic unit definitions/conversion. Commerce and Inventory consume that contract. The ownership migrations through Catalog 0047, Commerce 0003, and Measurement 0004 are implemented. On 2026-12-05, the focused PostgreSQL 18 CI test `catalog.test_saleunit_ownership_migration` passed at commit `47fe82b6a0d5d793bba80f3a3bdffa86693e9c9a`, proving the forward transfer, complete row-value equality against the populated pre-transfer registry, preserved primary keys/MeasurementUnit links, Variant and VariantRevision references, and rollback restoration. This is targeted migration evidence, not a Full Suite run or production deployment. See the current checkpoint in status/CATALOG_IMPLEMENTATION_STATUS.md. **Market requirement:** Retail B2C and Wholesale B2B use the same Catalog, Commerce, and Inventory domains; the B2B party/offer model remains a design gate.

## Current acceptance checkpoint

C8.1 is **OPEN / BLOCKING**. Focused PostgreSQL 18.6 / PostGIS 3.6.4 evidence is recorded for schedule rows 2, 4, 5, 7, 8, 10 and 11; rows 1, 3 and 9 have scoped structural closure. The global actual-schema lock/wait graph and effective non-owner Runtime privilege proof remain open; rows 6 and 12 and C8.2 remain blocked. Continue from the root `CATALOG_MASTER_ROADMAP.md` and the current [lock-order coverage matrix](reports/CATALOG_LOCK_ORDER_SCHEDULE_COVERAGE_2026-12-05.md). Do not repeat passing schedules.

## Primary Catalog / Commerce / Inventory documents

### Architecture and boundaries
- [Catalog/Commerce architecture baseline](design/CATALOG_COMMERCE_ARCHITECTURE_BASELINE.md)
- [Catalog code-boundary audit](design/CATALOG_CODE_BOUNDARY_AUDIT_v1.md)
- [Catalog–Logistics shared-core integration policy](design/CATALOG_LOGISTICS_SHARED_CORE_INTEGRATION_POLICY_v1.md)
- [Catalog/Product workstream isolation](design/CATALOG_PRODUCT_WORKSTREAM_ISOLATION_v1.md)
- [Catalog/Commerce dependency contract](design/CATALOG_COMMERCE_DEPENDENCY_CONTRACT_v1.md)
- [Relational schema blueprint](design/CATALOG_COMMERCE_RELATIONAL_SCHEMA_BLUEPRINT_v1.md)

### Decisions
- [Catalog/Commerce decision register](decisions/CATALOG_COMMERCE_DECISION_REGISTER.md)
- [DM-117 — Inventory as an Independent Modular Domain](decisions/DM-117_INVENTORY_INDEPENDENT_DOMAIN_DECISION.md)
- [DM-118 — Catalog-owned canonical Variant SaleUnit](decisions/DM-118_CATALOG_OWNED_SALEUNIT_DECISION.md)
- [Catalog identity and category authority](decisions/CATALOG_IDENTITY_CATEGORY_AUTHORITY_DECISION_v1.md)
- [SaleUnit ownership reconciliation](decisions/CATALOG_SALEUNIT_OWNERSHIP_RECONCILIATION_v1.md)

### Governance, security, and transaction boundaries
- [Catalog lock-order reconciliation plan](design/CATALOG_LOCK_ORDER_RECONCILIATION_PLAN_V1.md)
- [Catalog lock-order schedule coverage matrix](reports/CATALOG_LOCK_ORDER_SCHEDULE_COVERAGE_2026-12-05.md)
- [Governance protected-operation contract](design/CATALOG_GOVERNANCE_PROTECTED_OPERATION_CONTRACT_v1.md)
- [Signed Catalog event registry](design/CATALOG_SIGNED_EVENT_REGISTRY_v1.md)
- [Catalog protected write-path audit v2](reports/CATALOG_PROTECTED_WRITE_PATH_AUDIT_v2.md)

### Implementation and evidence
- [Catalog implementation status](status/CATALOG_IMPLEMENTATION_STATUS.md)
- [SaleUnit reference audit and migration design gate](reports/CATALOG_SALEUNIT_REFERENCE_AUDIT_2026-12-05.md)
- [Repository architecture and implementation-readiness audit](runbooks/F1_REPOSITORY_ARCHITECTURE_AND_IMPLEMENTATION_READINESS_AUDIT_2026-11-30.md)
- [Catalog protected write-path audit v2](reports/CATALOG_PROTECTED_WRITE_PATH_AUDIT_v2.md)
- [Legacy Catalog and migration evidence](reports/)

### F1 signed Product Create
The current F1 design, installer contracts, and operational evidence are maintained in design/ and runbooks/. In particular, the Stage 7 Installer v5 contract and Stage 8 B9 acceptance package are authoritative within their respective scopes. Historical F1 proposals and superseded contracts must not be used as execution instructions.

## Working agreement

See [WORKING_AGREEMENT.md](WORKING_AGREEMENT.md).

## Scope rule

Catalog and Commerce work must follow the binding [workstream isolation policy](design/CATALOG_PRODUCT_WORKSTREAM_ISOLATION_v1.md). Protected application directories and other repositories are not made writable by a documentation reorganization.
