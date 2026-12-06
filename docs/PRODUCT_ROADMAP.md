> **Canonical location:** docs/PRODUCT_ROADMAP.md. The former root path CATALOG_MASTER_ROADMAP.md is retained as a compatibility pointer.

# PinMarket Catalog Master Roadmap

> **Canonical project roadmap and sequencing document.** This file is the canonical roadmap under docs/. The repository root retains only a compatibility pointer.
>
> **Mandatory maintenance rule:** update this file after every completed or materially changed stage, implementation batch, verification gate, architectural decision, newly discovered blocker, or scope change. Record the exact commit, test evidence, changed status, remaining blockers, and next authorized action. Do not leave the roadmap describing an earlier checkpoint after the underlying work has moved.
>
> **How to use this file:** start here before doing Catalog/Commerce/F1 work. Use the stage-specific source documents linked below for the detailed contract, decision, implementation steps, and acceptance criteria. This roadmap is the navigation and sequencing source of truth; it does not override owner-approved decisions or detailed technical contracts.

**Repository:** `reza-7367/pinmarket-product`  
**Active work branch:** `feature/f1-provisioning-installer`  
**Roadmap last reconciled:** 2026-12-06  
**Earlier evidence checkpoint (2026-12-05):** C8.1 focused PostgreSQL schedules are recorded in `docs/reports/CATALOG_LOCK_ORDER_SCHEDULE_COVERAGE_2026-12-05.md`: rows 2/4/5/7/8/10/11 have passing execution evidence; rows 1/3/9 have scoped structural closure. Direct-DML typed-value trigger proof passed in Actions run `47561078279` after migration 0048. The newly identified AttributeValueChoice trigger inversion was corrected in migration 0049; its focused MODEL direct-DML schedule passed in Actions run `47562430745` (1 test, PostgreSQL 18.6 / PostGIS 3.6.4). The tested migration/test blobs are integrated into the active branch. C8.1 remains OPEN on the remaining global implicit-wait graph and Runtime/verifier gates. The populated-data SaleUnit migration proof remains recorded in status/README.  
**Latest evidence checkpoint (2026-12-06):** The post-0050 inventory was captured from a disposable PostgreSQL 18.6 / PostGIS 3.6.4 database after applying Catalog 0001–0050 and Measurement 0001–0004. It reports 171 initially deferred Catalog/Measurement FKs, 11 referential SCCs, two inbound deferred Commerce-to-Catalog FKs, 45 partial unique indexes, 49 sequences, and 93 routines with effective EXECUTE under the synthetic Runtime identity through PUBLIC EXECUTE. The synthetic Runtime has no effective table or sequence privileges. This is not an actual target Runtime proof and does not establish an approved deployable grant model. See `reports/CATALOG_C8_1_POST_0050_EVIDENCE_2026-12-06.md` and `reports/CATALOG_C8_1_POST_0050_LOCK_GRAPH_INVENTORY_2026-12-06.md`.  
**Current high-level disposition (2026-12-06):** C8.1 remains OPEN / BLOCKING on the global actual-schema lock/wait graph, direct-DML dispositions, signed verifier integration and effective non-owner Runtime privileges; rows 6/12 remain blocked. C8.2 must not start. F1 Stage 8/B9 also remains OPEN; Catalog is not yet an end-to-end production/release-complete product.

---

## 1. Rules for status, evidence, and authority

### 1.1 Status vocabulary

| Status | Meaning |
|---|---|
| **DONE — verified** | The defined work is implemented and the required evidence for this stage is recorded. The exact scope of verification must still be stated. |
| **IMPLEMENTED — acceptance pending** | Code or design work exists, but the complete stage acceptance criteria have not yet been demonstrated. |
| **DESIGN APPROVED — implementation pending** | Owner-approved architecture exists; implementation and verification have not been completed or authorized. |
| **IN PROGRESS** | Work is actively being executed; list the exact open items. |
| **BLOCKED** | Work cannot safely proceed until a named dependency, evidence item, or decision is resolved. |
| **DEFERRED / OUT OF SCOPE** | Intentionally postponed; do not start it as part of another stage. |
| **NOT AUTHORIZED** | The action requires separate explicit authorization. Approval of a design is not operational authorization. |
| **HISTORICAL / SUPERSEDED** | Retained for provenance only; do not use as the current execution instruction where a later approved source supersedes it. |

A green focused test is not a full-suite result. A migration test is not a production migration. A functionally verified Installer is not a Staging/Production deployment. A design approval is not implementation approval.

### 1.2 Document and decision precedence

When sources conflict, use this order:

1. Explicit owner-approved decisions and the current decision register in `docs/decisions/`.
2. The latest approved, narrowly scoped technical contract or amendment in `docs/design/`.
3. The current Catalog/Commerce architecture baseline and dependency contracts.
4. Current implementation status and observed test/migration evidence in `docs/status/` and `docs/reports/`.
5. Historical audits, old proposals, old decision queues, and old runbooks are evidence only. They do not override later approved decisions or verified implementation addenda.

A later date or a later paragraph does not automatically supersede an earlier decision. Supersession must be explicit or supported by an approved decision/contract or verified implementation addendum.

**Important reconciliation already applied:** older sections of `CATALOG_IMPLEMENTATION_STATUS.md`, the SaleUnit reference audit, older code-boundary audits, and older decision-register paragraphs contain historical pending statements. The current DM-118 implementation addendum, SaleUnit ownership reconciliation addendum, current status checkpoint, and `DOCUMENT_INDEX.md` record the later migration and populated-data proof. Do not reopen that completed migration proof without a relevant code/migration change or a concrete new defect.

### 1.3 Mandatory update after every stage

At the end of each stage or coherent implementation batch:

1. Update the relevant detailed status/evidence document.
2. Update this root roadmap in the same documentation batch.
3. Record: stage status, exact scope changed, commit SHA, test command/scope/backend/result, skipped tests, and what was not proven.
4. Record new blockers and decisions without silently converting proposals into approved decisions.
5. Set one next action and link the exact source documents needed to execute it.
6. If no code/test was run, state that explicitly.
7. Do not repeat completed reviews or tests unless a relevant code, contract, migration, or environment change justifies them.

No Full Suite or GitHub Actions workflow should be started merely to refresh this document. Testing must follow the risk-based policy in `docs/status/CATALOG_IMPLEMENTATION_STATUS.md` and `../CHATGPT_WORKING_AGREEMENT.md`.

---

## 2. Executive checkpoint

| Workstream | Current status | What this means |
|---|---|---|
| Catalog core identities, taxonomy, attributes, revisions, publication, governance foundations | **IMPLEMENTED — acceptance is stage-specific** | A substantial implementation exists. Do not interpret this as proof that every end-to-end product workflow or every protected write path is production-ready. |
| Measurement and GTIN foundations | **IMPLEMENTED / focused evidence recorded** | Historical implementation and PostgreSQL hardening evidence are recorded in the status ledger. Only rerun relevant tests if affected code changes or a specific open gate requires it. |
| DM-118 canonical SaleUnit ownership | **DONE — focused migration proof and focused ownership tests passed** | Catalog owns canonical Variant SaleUnit; Measurement owns generic MeasurementUnit and conversion. Populated-data transfer proof passed in PostgreSQL 18 CI. Not a Full Suite or production deployment. |
| Catalog ↔ Commerce architecture | **APPROVED BOUNDARIES; remaining implementation/acceptance work** | Catalog owns canonical product identity; Commerce owns offers and commercial terms. Shared B2C/B2B market support is required, but wholesale party/offer design remains open. |
| F1 Stage 7 Installer v5 | **FUNCTIONALLY VERIFIED / ACCEPTANCE READY** | Synthetic PostgreSQL 18 and real Django-migrated schema verification passed. This does not authorize Staging/Production or enable the feature flag. |
| F1 Stage 8 B5/B8/B6/B7/B2/B10/B11 | **PARTLY IMPLEMENTED / OPERATIONAL EVIDENCE OPEN** | Implementation boundaries and policies exist, but real environment qualification, end-to-end proof, measured capacity and monitoring evidence remain. |
| F1 Stage 8 B9 | **OPEN — critical release blocker** | DM-108…DM-116 architecture is approved. Phase B implementation-level design is not closed; independent authority, Gate, Registry, Witnesses, restore and adversarial proof are not complete. |
| Inventory | **DESIGN TARGET APPROVED; IMPLEMENTATION DEFERRED** | DM-117 establishes a separate `inventory/` app. Detailed design, data migration plan and implementation gate remain. Do not start Inventory during the current Catalog completion work. |
| Stores / Cart / Orders / Logistics integration | **DEFERRED TO CONTROLLED INTEGRATION** | Shared-core contracts and source gaps are documented. Do not edit protected modules or duplicate their models as a shortcut. |
| Production release / signed Product Create | **NOT READY / NOT AUTHORIZED** | `CATALOG_SIGNED_PRODUCT_CREATE_ENABLED=0`; D4 and Staging/Production actions remain separately gated. |

### What is already established

- Canonical Catalog identity/revision and taxonomy/attribute foundations exist in the active branch.
- Catalog governance, publication, protected-write and lifecycle hardening have accumulated implementation and PostgreSQL evidence in the long status ledger.
- The measurement vocabulary/revision and GTIN lifecycle/hardening foundations have been implemented in earlier stages.
- DM-117 and DM-118 establish the current ownership boundaries.
- SaleUnit transfer is implemented through Catalog migration 0046/0047, Measurement 0004 and Commerce 0003; populated-data forward/rollback preservation was proven by the focused PostgreSQL 18 CI test.
- F1 Installer v5 has functional PostgreSQL 18 synthetic and real-schema verification.

### What still prevents calling the overall Catalog/F1 product complete

- Catalog acceptance must be completed against the current Blueprint and acceptance matrix, without confusing implemented foundations with finished end-to-end workflows.
- Category transfer execution through the signed verifier and remaining protected-write integrations still have open gates.
- Media is a private quarantine/rights-review foundation, not a complete production media platform.
- Wholesale seller/buyer party identity and wholesale offer contract are not finalized.
- F1 B5/B8 end-to-end and Staging qualification, B6 measured capacity, B7 monitoring, B2/B10/B11 platform preflight and B9 independent recovery remain incomplete.
- B9 Phase B still has blocking PB-01/PB-03/PB-07 and AR-01…AR-06 findings and requires independent review.
- No production rollout, D4, or feature-flag enablement is authorized.

---

## 3. Detailed roadmap — Catalog and its direct foundations

### C0 — Repository, architecture, and scope baseline

**Status: DONE — baseline documented.**

**Completed**
- Central documentation index and source-of-truth order established.
- Catalog, Commerce and Inventory domain separation documented.
- Catalog/Product workstream isolation and protected-directory rules documented.
- Shared-core integration is explicitly deferred to a controlled future phase.

**Do not repeat**
- Do not restart the repository-wide architecture audit unless a material repository change or a specific contradiction appears.
- Do not modify Stores, Cart, Orders or Logistics as part of ordinary Catalog implementation.

**Sources**
- [Documentation index](DOCUMENT_INDEX.md)
- [Working agreement](../CHATGPT_WORKING_AGREEMENT.md)
- [Catalog/Commerce architecture baseline](design/CATALOG_COMMERCE_ARCHITECTURE_BASELINE.md)
- [Catalog code-boundary audit](design/CATALOG_CODE_BOUNDARY_AUDIT_v1.md)
- [Catalog/Product workstream isolation](design/CATALOG_PRODUCT_WORKSTREAM_ISOLATION_v1.md)
- [Catalog–Logistics shared-core integration policy](design/CATALOG_LOGISTICS_SHARED_CORE_INTEGRATION_POLICY_v1.md)
- [Repository architecture and implementation-readiness audit](runbooks/F1_REPOSITORY_ARCHITECTURE_AND_IMPLEMENTATION_READINESS_AUDIT_2026-11-30.md)

### C1 — Canonical Product, Variant, identity and revision lifecycle

**Status: IMPLEMENTED — continue only against the current Blueprint acceptance criteria.**

**Implemented foundations**
- Product and ProductVariant identity foundations.
- Product and Variant revision lifecycle and publication integrity.
- Identity/revision separation and immutable historical revision references.
- Product identity-level Category authority was introduced in the implementation history; Category remains a governed identity and not merely a revision field.

**Remaining acceptance / integration**
- Verify every currently required Product/Variant creation and publication path against the current schema and authorization contracts.
- Do not assume that a signed verifier proof on synthetic PostgreSQL tables is equivalent to real Django-schema/runtime integration.
- Product category transfer is a separate governed two-sided operation; it is not a normal Product update and must not be treated as complete until its signed verifier path and real-schema evidence are complete.

**Sources**
- [Relational schema blueprint](design/CATALOG_COMMERCE_RELATIONAL_SCHEMA_BLUEPRINT_v1.md)
- [Catalog identity and category authority decision](decisions/CATALOG_IDENTITY_CATEGORY_AUTHORITY_DECISION_v1.md)
- [Catalog implementation status and chronological evidence](status/CATALOG_IMPLEMENTATION_STATUS.md)
- [Catalog protected-write-path audit v2](reports/CATALOG_PROTECTED_WRITE_PATH_AUDIT_v2.md)

### C2 — Taxonomy, Category authority, hierarchy and transfer

**Status: IMPLEMENTED FOUNDATIONS; governed transfer and full protected-write acceptance remain OPEN.**

**Implemented foundations / evidence in status history**
- Category identity and versioned CategoryRevision foundations.
- Category hierarchy and serialization/locking hardening.
- Product identity-level Category authority and immutable revision provenance pins.
- PostgreSQL constraints and triggers for key hierarchy/current-pointer invariants.
- Category creation/backfill inventory tooling and related audits.

**Open work**
- Complete the actual data-inventory and migration/backfill/quarantine gates wherever legacy Product rows remain relevant; never infer live counts from fixtures.
- Complete the governed Category transfer aggregate and its signed PostgreSQL verifier operation.
- Prove transfer authorization, two-sided approval, immutable assignment history and atomic Audit/Outbox effects on the real Django Catalog schema.
- Keep any unresolved signed-write/Runtime privilege boundary explicit. A synthetic PostgreSQL proof is not real application integration.

**Sources**
- [Catalog identity and category authority decision](decisions/CATALOG_IDENTITY_CATEGORY_AUTHORITY_DECISION_v1.md)
- [Relational schema blueprint](design/CATALOG_COMMERCE_RELATIONAL_SCHEMA_BLUEPRINT_v1.md)
- [Catalog implementation status — category and verifier history](status/CATALOG_IMPLEMENTATION_STATUS.md)
- [Catalog protected-write-path audit v2](reports/CATALOG_PROTECTED_WRITE_PATH_AUDIT_v2.md)

### C3 — Attribute definitions, category configuration, values and choices

**Status: IMPLEMENTED FOUNDATIONS; acceptance follows the current Catalog test/Blueprint gates.**

**Implemented foundations**
- AttributeDefinition identity/revision.
- CategoryAttribute configuration, inheritance and constraints.
- AttributeChoice identity/revision and category choice restrictions.
- Database cardinality guards for choice values and configured maximum selections.
- Relevant PostgreSQL concurrency and governance hardening is recorded in the status ledger.

**Known limitation to preserve**
- TEXT `text_pattern` matching is intentionally enforced in Python because Python and PostgreSQL regex semantics are not identical. Do not add an ad-hoc PostgreSQL regex constraint until a portable pattern contract is approved.

**Sources**
- [Relational schema blueprint](design/CATALOG_COMMERCE_RELATIONAL_SCHEMA_BLUEPRINT_v1.md)
- [Catalog implementation status — Attribute and choice stages](status/CATALOG_IMPLEMENTATION_STATUS.md)
- [Catalog acceptance and test references](DOCUMENT_INDEX.md)

### C4 — Measurement units, revision pins, and GTIN lifecycle

**Status: IMPLEMENTED — targeted and historical PostgreSQL evidence recorded.**

**Implemented foundations**
- Generic MeasurementUnit identity and revision lifecycle.
- Exact MeasurementUnitRevision pins used by Catalog SaleUnit.
- GTIN identity/lifecycle and database hardening.
- GTIN actor, approval-state and related integrity guards.
- Measurement/GTIN tests and PostgreSQL regression results are recorded in the status ledger.

**Open / conditional**
- Do not repeat the already-passed test batches absent a relevant change.
- If a later change affects Measurement pins, GTIN uniqueness/lifecycle, revision triggers or database guards, run the smallest relevant PostgreSQL test first and expand only according to risk.

**Sources**
- [Catalog implementation status](status/CATALOG_IMPLEMENTATION_STATUS.md)
- [Relational schema blueprint](design/CATALOG_COMMERCE_RELATIONAL_SCHEMA_BLUEPRINT_v1.md)
- [Catalog/Commerce dependency contract](design/CATALOG_COMMERCE_DEPENDENCY_CONTRACT_v1.md)

### C5 — Canonical SaleUnit ownership (DM-118)

**Status: DONE — focused populated-data migration proof PASSED. Do not reopen without a relevant regression.**

**Binding ownership**
- Catalog owns canonical SaleUnit identity assigned to ProductVariant.
- Measurement owns generic MeasurementUnit definitions and conversion.
- Commerce owns offers, CommercialPackage, prices and commercial terms.
- Inventory consumes Catalog's ProductVariant/SaleUnit contract.

**Implemented migration path**
- Catalog 0046 transfers the canonical registry and Variant/VariantRevision references to Catalog while preserving IDs and MeasurementUnit relationships.
- Catalog 0047 restores the database-level immutable MeasurementUnit identity guard.
- Measurement 0004 and Commerce 0003 remove the former registries with reverse paths that restore legacy rows and references.
- Admin, model and test ownership references were moved to Catalog.

**Observed evidence**
- Focused populated-data migration test `catalog.test_saleunit_ownership_migration`: **1/1 passed** on PostgreSQL 18 CI, run [47520868595](https://github.com/reza-7367/pinmarket-product/actions/runs/47520868595), commit `47fe82b6a0d5d793bba80f3a3bdffa86693e9c9a`.
- Focused ownership regression: **36/36 passed** (Catalog measurement pins 8, Measurement 27, Commerce ownership contract 1).
- The migration proof checks complete source/target row equality, primary keys, MeasurementUnit links, active flags, both Variant foreign keys, exact MeasurementUnitRevision pins, and rollback restoration.
- This is focused PostgreSQL evidence, not a Full Suite, production migration or deployment.

**Sources**
- [DM-118 binding decision](decisions/DM-118_CATALOG_OWNED_SALEUNIT_DECISION.md)
- [SaleUnit ownership reconciliation and implementation addendum](decisions/CATALOG_SALEUNIT_OWNERSHIP_RECONCILIATION_v1.md)
- [SaleUnit reference audit — historical findings and superseding addenda](reports/CATALOG_SALEUNIT_REFERENCE_AUDIT_2026-12-05.md)
- [Catalog implementation status](status/CATALOG_IMPLEMENTATION_STATUS.md)
- [Catalog/Commerce dependency contract](design/CATALOG_COMMERCE_DEPENDENCY_CONTRACT_v1.md)

### C6 — Product relationships and package/GTIN integrity

**Status: IMPLEMENTED FOUNDATIONS; verify only remaining acceptance criteria in the current Blueprint.**

**Implemented foundations**
- ProductRelationship identity and revision lifecycle.
- Package/Variant relationship and GTIN lifecycle constraints.
- Relationship endpoint ordering and concurrency hardening are recorded in the status history.

**Open acceptance**
- Confirm that relationship rewrite/redirect semantics required by identity merge are designed before implementing a merge execution path.
- Do not infer that a governance approval for a MERGE request performs an actual identity merge. The current record describes MERGE as a governance placeholder until execution semantics are designed.

**Sources**
- [Relational schema blueprint](design/CATALOG_COMMERCE_RELATIONAL_SCHEMA_BLUEPRINT_v1.md)
- [Catalog implementation status](status/CATALOG_IMPLEMENTATION_STATUS.md)
- [Catalog decision register](decisions/CATALOG_COMMERCE_DECISION_REGISTER.md)

### C7 — Media assets and Catalog media usage

**Status: IMPLEMENTED FOUNDATION — production media platform NOT COMPLETE.**

**Implemented**
- Private quarantine and rights-review foundation.
- Catalog media usage and revision consistency foundations.

**Explicitly deferred / not yet a complete media platform**
- Public delivery and CDN/provider integration.
- Asynchronous processing pipeline.
- External malware scanning.
- Retention/deletion workers and expiry/revocation workflows.
- Non-image asset support.
- StoreProduct/legacy media migration and downstream integration.

**Sources**
- [Catalog implementation status — Stage C media history](status/CATALOG_IMPLEMENTATION_STATUS.md)
- [Relational schema blueprint](design/CATALOG_COMMERCE_RELATIONAL_SCHEMA_BLUEPRINT_v1.md)
- [Catalog code-boundary audit](design/CATALOG_CODE_BOUNDARY_AUDIT_v1.md)

### C8 — Governance, protected writes, publication and Audit/Outbox

**Status: FOUNDATIONS IMPLEMENTED; GLOBAL LOCK GRAPH OPEN / BLOCKING; real-schema signed-write acceptance NOT COMPLETE.**

**Implemented foundations**
- Scope/role/permission and review workflow models and Django services.
- Closed Django event registry and semantic Audit/Outbox append helper.
- Product Category identity authority, immutable assignment history, transfer aggregate and two-sided decision schema/guards.
- Synthetic PostgreSQL signed-command proof for role grant/revoke and Category Transfer operations 2/3/6/7/8.
- Service-level lock-order corrections, including deterministic multi-object Assignment locking; the historical PostgreSQL full Catalog/Measurement regression passed at tested commit `e13121e4353d8421f94d1bb30bd0d0e75d4e4773` (run 45010691417).

**Important boundaries**
- Category Transfer has **no Django SUBMIT/DECIDE/REJECT/STALE/APPLY service or signed adapter**. The current service module contains only sorted endpoint-lock and published-leaf validation primitives. The model/trigger tests are not end-to-end application acceptance.
- Synthetic operation 6/7/8 proof is not proof against the real Django Catalog tables or actual Runtime DB identity.
- The complete global lock graph remains OPEN: trigger-acquired parent locks, FK/deferred checks, unique-index waits, sequence/implicit privileges, and direct-SQL child-first lock paths must be reconciled.
- The actual non-owner Runtime privilege matrix across the migrated Catalog/Measurement schema is not proven. The disposable harness and synthetic protected-table denial checks are not a substitute.
- Generic semantic Audit/Outbox verifier operation 1 remains OPEN / CRITICAL. Signed CATEGORY/ENTITY Scope-create operations 4/5 remain unimplemented in the disposable verifier. Owner/migrator bootstrap boundary and Outbox worker/lease protocol also remain open; Outbox dispatch stays disabled.
- The current trust model relies on Django authentication and `request.user` binding within the application boundary; PostgreSQL rechecks current authorization. The signature does not independently authenticate the browser session. Full Django-process compromise is outside the approved database-only SQL-compromise threat model.

**Required sequence before a Category Transfer adapter or production verifier DDL**
1. Close the global lock-order and implicit-wait graph using actual-schema inventories and independent-connection PostgreSQL schedules.
2. Define and review direct-DML dispositions and the effective privilege matrix for Runtime, verifier owner, and migrator identities. Do not grant privileges speculatively.
3. Freeze the actual-schema verifier/provisioning and signer/Actor-binding contract.
4. Implement the fixed verifier operations, generic event semantics, Scope-create operations, and owner/migrator bootstrap against real Django tables; prove atomicity, replay, rollback, and Runtime denial.
5. Only then expose typed Django Category Transfer SUBMIT/DECIDE/APPLY commands. No ORM fallback and no second Audit/Outbox append are permitted.
6. Complete focused adversarial PostgreSQL tests, then the coherent Catalog/Measurement regression milestone.

**Sources**
- [Lock-order reconciliation plan](design/CATALOG_LOCK_ORDER_RECONCILIATION_PLAN_V1.md)
- [Catalog protected-write-path audit v2](reports/CATALOG_PROTECTED_WRITE_PATH_AUDIT_v2.md)
- [Governance protected-operation contract](design/CATALOG_GOVERNANCE_PROTECTED_OPERATION_CONTRACT_v1.md)
- [Signed Catalog event registry](design/CATALOG_SIGNED_EVENT_REGISTRY_v1.md)
- [Catalog implementation status](status/CATALOG_IMPLEMENTATION_STATUS.md)
- [Catalog/Commerce decision register](decisions/CATALOG_COMMERCE_DECISION_REGISTER.md)

### C8.1 — Global lock graph and effective Runtime privilege boundary

**Status: OPEN / BLOCKING.**

The source inventory covers the Catalog and Measurement migration families, and the service-level Assignment lock batch has a passing PostgreSQL regression. That does not close trigger-acquired locks, FK/deferred waits, unique-index conflicts, sequences, or raw-SQL lock order.

**Exit criteria**
- Exhaustive current-schema FK, deferrability/action, unique-index, sequence, trigger, owner, role-membership and effective-privilege inventory.
- Explicit Runtime DML/DDL/EXECUTE disposition for every protected and trigger-sensitive table/function/sequence.
- Independent-connection schedules for the remaining unique-index, deferred-FK, trigger and cross-service wait edges, including Category Transfer and Scope-create races.
- Tests under the actual intended non-owner Runtime identity prove denied direct DML and only the exact fixed verifier API is executable.
- No unresolved deadlock cycle or privilege path that bypasses the intended write boundary.

**Primary sources:** [Lock-order reconciliation plan](design/CATALOG_LOCK_ORDER_RECONCILIATION_PLAN_V1.md), [lock-order schedule coverage matrix](reports/CATALOG_LOCK_ORDER_SCHEDULE_COVERAGE_2026-12-05.md).

The schedule-coverage reconciliation maps the 12 required interleavings to current tests. Rows 9 and 10 are now closed at their scoped boundaries: row 9 by structural proof (no valid opposite-member-order shared-row schedule), and row 10 by three passing independent-connection PostgreSQL 18 schedules with Audit/Outbox assertions. Preserve those proofs/tests; do not duplicate them. Remaining partial/open application schedules are rows 4, 5, 7, 8 and 11: CategoryAttribute vs ENTITY Scope creation, ProductRelationship edit vs ENTITY Scope creation, Scope creation vs revoke, revocation racing a duplicate Scope creator, and media-rights review overlap. Row 1 is now closed by the matching endpoint-revision/identity lock-prefix proof for both new and existing ProductRelationship paths. Reassess row 3 before adding a test. Category Transfer vs Scope (row 6) and actual Runtime-identity schedules (row 12) remain blocked by verifier/Runtime prerequisites.

### C8.2 — Category Transfer signed application integration

**Status: MODEL/TRIGGER FOUNDATION AND SYNTHETIC PROOF COMPLETE; DJANGO/REAL-SCHEMA INTEGRATION OPEN.**

- Models/migrations 0038/0039/0041 and PostgreSQL guards preserve exact source/target approval evidence and append-only assignment history.
- Synthetic PostgreSQL operations 6/7/8 passed in run 44979444345.
- Current `catalog/services/category_transfer.py` contains only lock and leaf-validation helpers; no application SUBMIT/DECIDE/REJECT/STALE/APPLY service exists.
- Complete only after C8.1 and the verifier/Actor-binding/provisioning prerequisites above.

**Primary sources:** [Governance protected-operation contract](design/CATALOG_GOVERNANCE_PROTECTED_OPERATION_CONTRACT_v1.md), [Signed Catalog event registry](design/CATALOG_SIGNED_EVENT_REGISTRY_v1.md), [Protected-write audit](reports/CATALOG_PROTECTED_WRITE_PATH_AUDIT_v2.md), [Implementation status](status/CATALOG_IMPLEMENTATION_STATUS.md).

### C8.3 — Generic Audit/Outbox, Scope creation and bootstrap

**Status: DJANGO EVENT REGISTRY IMPLEMENTED; DATABASE VERIFIER AND OWNER/MIGRATOR ACCEPTANCE OPEN.**

- Operation 1 must enforce exact event family semantics against persisted Catalog state; the current synthetic no-op fixture is insufficient.
- Operations 4/5 must implement signed CATEGORY/ENTITY Scope creation with target re-read/locking and exact authority.
- GLOBAL Scope/first-admin bootstrap must be owner/migrator-only and unavailable to Runtime.
- Outbox dispatch remains disabled until a separate worker/lease/retry contract and tests exist.

**Primary sources:** [Protected-write audit](reports/CATALOG_PROTECTED_WRITE_PATH_AUDIT_v2.md), [Governance protected-operation contract](design/CATALOG_GOVERNANCE_PROTECTED_OPERATION_CONTRACT_v1.md), [Signed event registry](design/CATALOG_SIGNED_EVENT_REGISTRY_v1.md).

### C9 — Catalog acceptance and coherent regression milestone

**Status: NOT YET DECLARED COMPLETE AS A SINGLE END-TO-END ACCEPTANCE MILESTONE.**

**Required before closing**
- Reconcile every current Catalog Blueprint stage with the acceptance matrix and implementation evidence.
- Close all critical protected-write, Category transfer, identity merge, media and lifecycle gaps that are in the agreed release scope.
- Run the agreed coherent Catalog/Measurement PostgreSQL regression batch once the implementation batch is ready; do not run a Full Suite after every isolated fix.
- Run `manage.py check` and `makemigrations --check --dry-run` where applicable.
- Record exact test modules, PostgreSQL version, results and tested commit.
- Explicitly list accepted/deferred media and merge capabilities so the product boundary is not overstated.

**Sources**
- [Catalog implementation status](status/CATALOG_IMPLEMENTATION_STATUS.md)
- [Catalog/Commerce relational schema blueprint](design/CATALOG_COMMERCE_RELATIONAL_SCHEMA_BLUEPRINT_v1.md)
- [Catalog/Commerce decision register](decisions/CATALOG_COMMERCE_DECISION_REGISTER.md)
- [Documentation index and acceptance references](DOCUMENT_INDEX.md)

---

## 4. Commerce and shared Retail/Wholesale requirements

### M1 — Commerce ownership and Catalog dependency

**Status: ARCHITECTURE APPROVED; implementation and integration acceptance remain stage-specific.**

**Binding boundaries**
- Catalog owns Product, ProductVariant, canonical identity, revisions, taxonomy, attributes and SaleUnit.
- Commerce owns StoreProduct, StoreOffer, CommercialPackage, prices and commercial terms.
- Commerce consumes Catalog's published/current identities and SaleUnit contract; it must not treat draft/pending Catalog revisions as purchasable.
- Inventory is independent of Commerce and owns stock state under DM-117.

**Sources**
- [Catalog/Commerce architecture baseline](design/CATALOG_COMMERCE_ARCHITECTURE_BASELINE.md)
- [Catalog/Commerce dependency contract](design/CATALOG_COMMERCE_DEPENDENCY_CONTRACT_v1.md)
- [Relational schema blueprint](design/CATALOG_COMMERCE_RELATIONAL_SCHEMA_BLUEPRINT_v1.md)
- [DM-118 SaleUnit decision](decisions/DM-118_CATALOG_OWNED_SALEUNIT_DECISION.md)

### M2 — Retail B2C and Wholesale B2B support

**Status: OWNER-CONFIRMED REQUIREMENT; detailed B2B design OPEN.**

**Confirmed**
- Retail stores selling to end customers and wholesalers selling to stores/businesses use the same Catalog, Commerce and Inventory domains.
- Do not create duplicate product registries or duplicate domain apps for wholesale.

**Open design gates**
- Authoritative wholesaler identity and onboarding source.
- Typed seller/buyer commercial-party references.
- Wholesale offer aggregate and pricing/terms model.
- Relationship to current store-centric StoreProduct/StoreOffer without forcing wholesalers into Stores or introducing an unsafe generic polymorphic reference.
- Contract tests for shared Catalog and separate retail/wholesale commercial behavior.

**Sources**
- [Catalog/Commerce architecture baseline](design/CATALOG_COMMERCE_ARCHITECTURE_BASELINE.md)
- [Catalog/Commerce dependency contract — wholesale section](design/CATALOG_COMMERCE_DEPENDENCY_CONTRACT_v1.md)
- [DM-117 Inventory decision](decisions/DM-117_INVENTORY_INDEPENDENT_DOMAIN_DECISION.md)
- [Relational schema blueprint](design/CATALOG_COMMERCE_RELATIONAL_SCHEMA_BLUEPRINT_v1.md)

### M3 — Commerce acceptance and future integration

**Status: IN PROGRESS / FUTURE GATE.**

- Verify Catalog publication/currentness rules at every Commerce purchase boundary.
- Verify StoreOffer/CommercialPackage/price ownership and consistency.
- Coordinate shared Store/Order changes only through an explicit integration stage.
- Do not use Commerce changes to silently rewrite Stores, Cart, Orders or Logistics.
- Resolve the pre-existing five Commerce `models.E034` index-name system-check findings as a separate scoped issue only if they block an explicitly authorized acceptance step. Do not change models or workflows merely to make an unrelated CI job green.

**Sources**
- [Catalog/Commerce dependency contract](design/CATALOG_COMMERCE_DEPENDENCY_CONTRACT_v1.md)
- [Catalog/Product workstream isolation](design/CATALOG_PRODUCT_WORKSTREAM_ISOLATION_v1.md)
- [Catalog–Logistics shared-core integration policy](design/CATALOG_LOGISTICS_SHARED_CORE_INTEGRATION_POLICY_v1.md)
- [Catalog implementation status](status/CATALOG_IMPLEMENTATION_STATUS.md)

---

## 5. F1 signed Product Create and release-readiness roadmap

### F1-7 — Stage 7 Installer v5

**Status: DONE — FUNCTIONALLY VERIFIED / ACCEPTANCE READY. Not a deployment.**

**Verified**
- Installer v5 contract is frozen and documented.
- PostgreSQL 18 synthetic Installer verification passed.
- Real Django-migrated schema verification passed.
- Local PostgreSQL 18 Django/adapter verification is recorded.
- The later repository audit records successful workflow run `46354693217` with all three jobs passing on tested code commit `3893ae56e70d3b33de79ca3e76d6269010bf9ad1`; later branch commits were documented as documentation-only at that checkpoint.

**Do not repeat**
- Do not rerun the full Installer workflow merely because the roadmap changes.
- Re-run only if Installer code/manifest/SQL/migration dependencies change or a later acceptance gate explicitly requires it.

**Still not authorized**
- Staging/Production provisioning or deployment.
- D4 Runtime Product INSERT revocation.
- Feature flag enablement.

**Sources**
- [Stage 7 Installer v5 contract](design/F1_STAGE7_INSTALLER_V5_CONTRACT.md)
- [Repository architecture and implementation-readiness audit](runbooks/F1_REPOSITORY_ARCHITECTURE_AND_IMPLEMENTATION_READINESS_AUDIT_2026-11-30.md)
- [Stage 6 staging readiness checklist](runbooks/F1_STAGE6_STAGING_READINESS_CHECKLIST.md)
- [Stage 8 platform preflight](runbooks/F1_STAGE8_B2_B10_B11_PLATFORM_PREFLIGHT.md)

### F1-8A — B5 signer custody and B8 command caller

**Status: IMPLEMENTATION BOUNDARIES RECORDED; ACCEPTANCE AND REAL-ENVIRONMENT PROOF OPEN.**

**B5**
- Approved target: dedicated non-human signer boundary; private seed must not be available to Django Web Workers or Runtime.
- F1-P1 implementation record describes a standalone AF_UNIX signer, distinct OS UID, SO_PEERCRED caller check and signer-owned protected seed file.
- No real key or service deployment is established by that record. Verify the latest code and tests before claiming the signer path accepted.
- Secret Manager integration, operational key ceremony, access audit and Staging proof remain separate gates.

**B8**
- Approved target: caller-generated UUIDv4 command_id created before first attempt and reused across retries.
- F1-P1 implementation record describes a Catalog Product form and DB-backed server-side session intents with changed-payload rejection.
- Durable browser retry behavior, real form-to-signer-to-real-schema E2E proof and Runtime session-table privileges must be verified as explicit acceptance items.

**Sources**
- [F1 implementation record](design/F1_P1_SIGNER_AND_PRODUCT_CREATE_IMPLEMENTATION.md)
- [B5 key custody security review](runbooks/F1_STAGE6_B5_KEY_CUSTODY_SECURITY_REVIEW.md)
- [B8 command_id caller inventory](runbooks/F1_STAGE6_B8_COMMAND_ID_CALLER_INVENTORY.md)
- [F1 Stage 7 Installer v5 contract](design/F1_STAGE7_INSTALLER_V5_CONTRACT.md)
- [F1 repository readiness audit](runbooks/F1_REPOSITORY_ARCHITECTURE_AND_IMPLEMENTATION_READINESS_AUDIT_2026-11-30.md)

### F1-8B — B6 retention and capacity

**Status: POLICY BASELINE APPROVED; MEASURED CAPACITY EVIDENCE OPEN.**

- Command, nonce and outcome ledgers remain online; no automatic deletion.
- key_audit_log remains append-only; no automatic deletion.
- No arbitrary TTL, row cap or calendar retention period may be invented.
- Archive/partitioning is not authorized in Phase 1.
- Required: real-schema row/index baseline, representative sustained and burst load, growth forecast, WAL/backup/PITR capacity, restore-duration evidence and DBA/platform confirmation.

**Sources**
- [B6 retention and capacity policy](runbooks/F1_STAGE6_B6_RETENTION_AND_CAPACITY_POLICY.md)
- [B9 final execution-readiness package](design/F1_STAGE8_B9_FINAL_EXECUTION_READINESS_AND_ACCEPTANCE_PACKAGE.md)

### F1-8C — B7 monitoring and alerting

**Status: PROPOSAL DRAFTED; APPROVAL AND OPERATIONAL PROOF OPEN.**

- Define security and operational signals, thresholds based on measured load, alert owners/on-call and tested routing.
- Include signed-command outcomes/replay/conflict rates, Installer/privilege drift, signer/key lifecycle, capacity, lock contention, backup/restore and clock health.
- Preserve read-only, least-privilege observation; redact secrets and payloads.
- Provider integration, owners, thresholds, dashboards, alert tests and incident drills remain open.

**Sources**
- [B7 monitoring and alerting proposal](runbooks/F1_STAGE8_B7_MONITORING_AND_ALERTING.md)
- [B6 retention/capacity policy](runbooks/F1_STAGE6_B6_RETENTION_AND_CAPACITY_POLICY.md)
- [B9 final execution-readiness package](design/F1_STAGE8_B9_FINAL_EXECUTION_READINESS_AND_ACCEPTANCE_PACKAGE.md)

### F1-8D — B2 / B10 / B11 platform preflight

**Status: PREFLIGHT PROCEDURE DOCUMENTED; REAL STAGING EVIDENCE OPEN.**

- B2: confirm supported PostgreSQL/pgsodium/PostGIS tuple, preload and provider-side key/getkey configuration.
- B10: prove application, signer and database clock synchronization; median skew target is under one second with independent NTP/provider evidence.
- B11: current CI baseline is PostgreSQL 18 + pgsodium 3.1.11 + PostGIS 3.6.x; real Staging version tuple is not yet evidenced. Same-major real-schema validation is required if the deployed major differs from the tested baseline.
- A provider or environment cannot be declared compatible from PostgreSQL >=16 alone.

**Sources**
- [B2/B10/B11 platform preflight](runbooks/F1_STAGE8_B2_B10_B11_PLATFORM_PREFLIGHT.md)
- [Stage 6 staging readiness checklist](runbooks/F1_STAGE6_STAGING_READINESS_CHECKLIST.md)
- [Stage 7 Installer v5 contract](design/F1_STAGE7_INSTALLER_V5_CONTRACT.md)

### F1-8E — B9 independent revocation, trust, Registry/Witness and recovery

**Status: OPEN — ARCHITECTURE APPROVED; IMPLEMENTATION, INDEPENDENT REVIEW AND RECOVERY PROOF INCOMPLETE.**

**Approved architecture baseline**
- DM-108…DM-116 are approved. This includes an external append-only revocation journal, signed snapshots, external fail-closed Recovery Gate, trust bootstrap/Root/ERA separation, independent monotonic Registry, two independently administered Witnesses (2-of-2), no degraded fallback, and restore/recovery generation rules.
- These approvals do not authorize provider selection, infrastructure, keys/secrets, migrations, grants, deployment or restore operations.

**Phase A**
- Candidate/evidence baseline is treated as complete in the B9 package.

**Phase B**
- Implementation-neutral interface/state/retry/error design exists, but Phase B is **NOT CLOSED**.
- PB-01 through PB-07 are draft interfaces and must be independently reconciled.
- The 2026-12-05 cross-contract review identifies blocking PB-01/PB-03/PB-07 gaps.
- AR-01…AR-06 from the PB-01 adversarial review remain open.
- AR-01 target identity/freshness contract was refined, but no concrete target attestation/freshness mechanism is selected or proven.
- AR-02 now has a receipt-driven logical activation sequence, but independent review and crash/fault-injection proof remain.
- Gate lease trust/bootstrap, lease scope/replay, least-privilege DB capabilities, P3 lock-order integration and L0 failure/failover behavior remain open.
- An independent reviewer must approve the Phase B design before Phase C.

**Phases C–J — not started / separately authorized**
- C: provider and failure-domain qualification.
- D: implement trust, journal, Registry, Witnesses and Recovery Gate.
- E: integrate Product command path and signer custody.
- F: measured retention/capacity (B6).
- G: monitoring and platform preflight (B7/B2/B10/B11).
- H: isolated adversarial acceptance.
- I: isolated restore/revocation recovery rehearsal.
- J: independent security sign-off and separate rollout decision.

**Sources**
- [B9 final execution-readiness and acceptance package](design/F1_STAGE8_B9_FINAL_EXECUTION_READINESS_AND_ACCEPTANCE_PACKAGE.md)
- [B9 Phase B consolidated implementation-level design](design/F1_STAGE8_B9_PHASE_B_IMPLEMENTATION_LEVEL_DESIGN.md)
- [B9 Phase B design-review findings](design/F1_STAGE8_B9_PHASE_B_DESIGN_REVIEW_FINDINGS_v1.md)
- [B9 Phase B cross-contract reconciliation](design/F1_STAGE8_B9_PHASE_B_CROSS_CONTRACT_RECONCILIATION_v1.md)
- [PB-01 adversarial admission-fence review](design/F1_STAGE8_B9_PHASE_B_PB01_ADMISSION_FENCE_ADVERSARIAL_REVIEW_v1.md)
- [PB-01 target identity/freshness contract](design/F1_STAGE8_B9_PHASE_B_PB01_AR01_TARGET_IDENTITY_AND_FRESHNESS_CONTRACT_v1.md)
- [B9 restore/revocation rehearsal runbook](runbooks/F1_STAGE8_B9_RESTORE_REVOCATION_REHEARSAL.md)
- [B5 key custody security review](runbooks/F1_STAGE6_B5_KEY_CUSTODY_SECURITY_REVIEW.md)
- [B8 command_id caller inventory](runbooks/F1_STAGE6_B8_COMMAND_ID_CALLER_INVENTORY.md)

---

## 6. Deferred domains and integration boundaries

### D1 — Inventory

**Status: TARGET ARCHITECTURE APPROVED; IMPLEMENTATION DEFERRED.**

- DM-117 establishes Inventory as a separate bounded context and dedicated Django app `inventory/`.
- Commerce owns StoreProduct, StoreOffer and CommercialPackage; Inventory owns stock locations, balances, reservations and stock movements.
- Existing `commerce.Inventory` and `commerce.InventoryMovement` are transitional physical implementation state. They have not been migrated or cut over by DM-117.
- SaleUnit dependency is now resolved by DM-118.
- Before implementation: complete detailed Inventory schema/tenancy/location model, opening-balance and data-preservation plan, reservation/checkout/cancellation/fulfillment transaction and outbox/idempotency contracts, then obtain the separate Inventory implementation gate.
- Do not begin Inventory in parallel with the current Catalog completion stage.

**Sources**
- [DM-117 Inventory decision](decisions/DM-117_INVENTORY_INDEPENDENT_DOMAIN_DECISION.md)
- [DM-118 SaleUnit decision](decisions/DM-118_CATALOG_OWNED_SALEUNIT_DECISION.md)
- [Catalog/Commerce dependency contract](design/CATALOG_COMMERCE_DEPENDENCY_CONTRACT_v1.md)
- [Relational schema blueprint](design/CATALOG_COMMERCE_RELATIONAL_SCHEMA_BLUEPRINT_v1.md)

### D2 — Stores, Cart, Orders and Logistics shared-core integration

**Status: DEFERRED — CONTRACTS AND SOURCE GAPS ONLY.**

- Preserve one canonical Stores implementation and one canonical Orders implementation.
- Do not duplicate Store/Vendor, Order or fulfillment models in Catalog/Commerce/Inventory.
- Changes to Stores, Cart, Orders or Logistics require their own explicit integration stage and review.
- Use the shared-core integration policy to reconcile contracts only after the domain workstreams are ready.

**Sources**
- [Catalog–Logistics shared-core integration policy](design/CATALOG_LOGISTICS_SHARED_CORE_INTEGRATION_POLICY_v1.md)
- [Catalog/Product workstream isolation](design/CATALOG_PRODUCT_WORKSTREAM_ISOLATION_v1.md)
- [Catalog/Commerce dependency contract](design/CATALOG_COMMERCE_DEPENDENCY_CONTRACT_v1.md)
- [Documentation index](DOCUMENT_INDEX.md)

### D3 — Wholesale/B2B party and offer model

**Status: REQUIREMENT CONFIRMED; DESIGN OPEN.**

Do not implement a generic wholesale model until the authoritative seller/buyer identity, typed party references, offer aggregate, pricing terms and relation to current StoreProduct/StoreOffer are decided.

**Sources**
- [Catalog/Commerce architecture baseline](design/CATALOG_COMMERCE_ARCHITECTURE_BASELINE.md)
- [Catalog/Commerce dependency contract](design/CATALOG_COMMERCE_DEPENDENCY_CONTRACT_v1.md)
- [Relational schema blueprint](design/CATALOG_COMMERCE_RELATIONAL_SCHEMA_BLUEPRINT_v1.md)

---

## 7. Immediate next actions and sequencing

The next action is **not** to rerun SaleUnit migration tests or any already-passed C8.1 service-level schedule. SaleUnit's focused migration proof is closed. C8.1 remains the active blocker; do not begin Category Transfer implementation.

1. **C8.1 — close the global lock graph and effective Runtime privilege boundary.** Preserve passing rows 2/4/5/7/8/10/11 and structural closures 1/3/9; continue from `docs/design/CATALOG_LOCK_ORDER_RECONCILIATION_PLAN_V1.md` and the [schedule coverage matrix](reports/CATALOG_LOCK_ORDER_SCHEDULE_COVERAGE_2026-12-05.md): reconcile actual-schema FK/deferred/unique-index/sequence/trigger waits, direct-DML dispositions and the complete Runtime/verifier/migrator privilege matrix. Add only the independent-connection PostgreSQL schedules marked OPEN/PARTIAL. Do not repeat the already-passed service-level Assignment batch.
2. **Freeze the actual-schema signed verifier and signer/Actor-binding/provisioning contract.** Use the approved database-only SQL-compromise threat model. Do not claim the signature independently authenticates a browser session; full Django-process compromise remains outside the current model.
3. **Implement and prove operation 1, operations 4/5, and owner/migrator bootstrap** against actual Django Catalog tables, with exact event semantics, atomic Audit/Outbox/replay, and actual Runtime-login denial. Keep Outbox delivery disabled.
4. **C8.2 — integrate Category Transfer SUBMIT/DECIDE/REJECT/STALE/APPLY** through the fixed verifier only. The synthetic proof is already complete; do not repeat it. No ORM fallback and no second Audit/Outbox append.
5. **Complete focused adversarial PostgreSQL acceptance**, then run the coherent Catalog/Measurement regression once the related implementation batch is complete. Do not run Full Suite or unrelated workflows.
6. **Complete C9 Catalog acceptance and Commerce integration** only after C8 critical gates are closed; wholesale party/offer design remains a separate open requirement.
7. Continue F1 B5/B8/B6/B7/B2/B10/B11 and B9 Phase B in dependency order. Stage 7 is not a deployment.
8. Keep Inventory and shared-core integration deferred until their separate gates are approved.

---

## 8. Release and safety stop lines

The following are not implied by any stage completion in this roadmap:

- `CATALOG_SIGNED_PRODUCT_CREATE_ENABLED` must remain **0 / OFF** until a separate explicit rollout decision.
- D4 Runtime Product INSERT revocation is not executed and requires separate explicit approval.
- No real Staging/Production provisioning, migration, restore, deployment, rollout, key/secret generation, provider selection, role/grant change or security ceremony may be inferred from design approval or CI success.
- No destructive database reset, backfill, data deletion, archive, partitioning or migration reversal without its own approved plan and authorization.
- No Stores, Cart, Orders or Logistics source changes as part of ordinary Catalog work.
- No Inventory implementation before its detailed design/data migration gate and separate authorization.
- Historical documents must not be followed as current runbooks when explicitly marked historical or superseded.

---

## 9. Current stage log

| Date | Stage / event | Result | Evidence |
|---|---|---|---|
| 2026-12-05 | DM-117 / DM-118 ownership decisions | Approved and binding | `docs/decisions/DM-117_INVENTORY_INDEPENDENT_DOMAIN_DECISION.md`; `docs/decisions/DM-118_CATALOG_OWNED_SALEUNIT_DECISION.md` |
| 2026-12-05 | SaleUnit ownership migration | Implemented; populated-data forward/rollback proof passed | CI run [47520868595](https://github.com/reza-7367/pinmarket-product/actions/runs/47520868595), commit `47fe82b6a0d5d793bba80f3a3bdffa86693e9c9a` |
| 2026-12-05 | Focused Catalog/Measurement/Commerce ownership tests | 36/36 passed | `docs/status/CATALOG_IMPLEMENTATION_STATUS.md` |
| 2026-12-05 | B9 Phase B cross-contract reconciliation | Internal review completed; Phase B not closed; PB-01/PB-03/PB-07 blockers remain | `docs/design/F1_STAGE8_B9_PHASE_B_CROSS_CONTRACT_RECONCILIATION_v1.md` |
| 2026-12-05 | Master roadmap baseline | Created as root navigation/sequence document; linked from root README | Commits: `52ac87ac7700fdf693ca2e2d335c9e97f453b70d` (roadmap), `050b97fadea261b163ea9cbaa2c099544b21a825` (README link) |
| 2026-12-05 | C8 governance / Category Transfer source reconciliation | Confirmed C8.1 global lock graph and actual Runtime privilege boundary are OPEN/BLOCKING; Category Transfer synthetic proof is complete but Django/real-schema integration is not | `docs/status/CATALOG_IMPLEMENTATION_STATUS.md`; `docs/design/CATALOG_LOCK_ORDER_RECONCILIATION_PLAN_V1.md`; `docs/reports/CATALOG_PROTECTED_WRITE_PATH_AUDIT_v2.md`; run 44979444345 (synthetic transfer proof); run 45010691417 (service-level lock batch); documentation commits `d8364cfe9e9b0f42e069091bc0a966d26a9e6dc6`, `3025d4a029fb5953bd6f9e4d9386caf11dcbf800`, `397007fe24ac66a9799417c5bf7b6f0f2ef2d311` |
| 2026-12-05 | C8.1 lock-order schedule coverage reconciliation | Mapped the 12 required interleavings to existing source tests; identified partial/open schedules without running tests | `docs/reports/CATALOG_LOCK_ORDER_SCHEDULE_COVERAGE_2026-12-05.md`; report commit `02161f186f4f6571c996181bcc3690a39ba555c8` |

**Verification performed for this roadmap update:** read-only source/document reconciliation and documentation authoring only. No application code, SQL, schema, migration, database, role/grant, key/secret, infrastructure, Staging/Production or Feature Flag change was made. No test suite or GitHub Actions workflow was run for this documentation-only change.

---

## 10. Required format for every future roadmap update

Append or revise the relevant stage entry using this structure:

- **Stage and date:**
- **Status before / after:**
- **Scope completed:**
- **Files and migrations changed:**
- **Commit SHA:**
- **Tests:** exact command or workflow, database/backend, count and result.
- **Not tested / not proven:**
- **New blockers or decisions:**
- **Source documents:**
- **Next authorized action:**

Do not mark a stage DONE unless its own acceptance criteria and evidence are satisfied. Keep historical notes for provenance, but ensure the executive checkpoint and current stage log always describe the latest verified state.


---

## 2026-12-05 — C8.1 static reconciliation: publication groups and review races

**Active stage remains C8.1. C8.2 Category Transfer remains blocked until C8.1 is accepted.**

Read-only source review completed for lock-coverage rows 9 and 10:

- **Row 9 (multi-member publication groups): PARTIAL.** The service acquires group, member, request, revision, dependent-identity, then permission locks in deterministic order. The existing reversed-member-order test already checks revision lock order; it must not be duplicated. It does not prove a concurrent two-connection schedule. First identify a concrete valid shared-row schedule; if uniqueness/immutability excludes one, document that waiver.
- **Row 10 (review decision/withdrawal vs group creation): OPEN.** These paths serialize on the same ReviewRequest row. Group creation requires APPROVED PUBLISH; withdrawal only accepts SUBMITTED/IN_REVIEW. The current tests lack deterministic independent-connection DECIDE-vs-group-create and WITHDRAW-vs-group-create proofs with atomic Audit/Outbox assertions.

**Next action:** add only the missing PostgreSQL two-connection schedules for row 10, then reassess row 9 for a concrete shared-row race. Keep existing tests; no duplicate sort-only test. After the coherent lock batch, run the smallest directly affected PostgreSQL tests and one coherent Catalog/Measurement regression at the milestone boundary. Do not run Full Suite.

**Evidence boundary:** static source/test inventory only; no tests, migrations, database operations, or GitHub Actions were run for this review. C8.1 remains OPEN/BLOCKING; actual non-owner Runtime privilege proof and signed verifier integration remain open. Prior source checkpoint: 1a02822245d8d48512a014eeecc783be98339cf3. Documentation commits below are not test evidence.


---

## 2026-12-05 — C8.1 rows 9/10: structural closure and row-10 test specification

- **Row 9 CLOSED by structural proof.** OneToOne group membership and unique ReviewRequest-per-revision constraints prevent distinct groups from sharing request/revision lock rows. Group creation and publication lock requests by PK; revisions by model-priority/PK; shared Category identities by PK; Product-family identities by Product → Model → Variant and ascending PK. Retain the existing reversed-member-order test; do not add a duplicate concurrency test. This is a scoped proof, not global FK/trigger closure.
- **Row 10 OPEN.** The minimum deterministic PostgreSQL test batch is: (1) DECIDE locks/approves first, group creation waits and succeeds; (2) group creation locks IN_REVIEW first, rejects, then DECIDE succeeds; (3) WITHDRAW locks first, group creation waits and rejects WITHDRAWN. Each test must verify a real lock wait via pg_stat_activity, final state, group/member absence or presence, and exact paired Audit/Outbox event IDs and audit_event_id linkage.
- **Next authorized design target:** implement only these three focused row-10 tests; do not alter production service lock order absent a reproduced defect. Run the smallest relevant PostgreSQL tests after implementation, not Full Suite.

Evidence boundary: static review and test specification only. No source code, migrations, tests, SQL, or GitHub Actions were changed/run in this step. C8.1 remains OPEN/BLOCKING; actual non-owner Runtime grants, signed verifier integration, and global trigger/FK/unique-index wait graph remain gates. C8.2 Category Transfer remains blocked.


---

## 2026-12-05 — C8.1 row-10 PostgreSQL test implementation

**Active stage: C8.1 — OPEN / BLOCKING. C8.2 Category Transfer remains blocked.**

- **Implemented:** three PostgreSQL-only independent-connection tests in catalog/test_review_workflow.py (CatalogReviewPublicationRaceConcurrencyTests) for DECIDE-first/group-create-second, group-create-first/DECIDE-second, and WITHDRAW-first/group-create-second.
- **Assertions:** actual lock wait observed through pg_stat_activity; exact final ReviewRequest/decision/group/member state; clean worker termination; one-to-one Audit/Outbox event identity and payload.audit_event_id linkage; no group-created event when group creation rejects.
- **Files changed:** catalog/test_review_workflow.py only. No production service/model/migration/SQL/grant/event contract/workflow change.
- **Source commit:** 3bc0627820bf2815616d2fe8af434d7c4b63855f.
- **Tests:** NOT RUN. This session has no checked-out repository/PostgreSQL test runtime, and the available GitHub connection has no workflow-dispatch action. No test pass is claimed.
- **Next action:** execute only python manage.py test catalog.test_review_workflow.CatalogReviewPublicationRaceConcurrencyTests against PostgreSQL; inspect and fix only failures demonstrated by this focused run. Mark row 10 closed only after all three schedules pass.
- **Current gates:** rows 1, 3 and 9 CLOSED by scoped structural proofs; rows 2, 4, 5, 7, 8, 10 and 11 PASS for their specified service-level PostgreSQL schedules. C8.1 remains OPEN/BLOCKING pending rows 6 and 12 prerequisites, the global database-level FK/deferred/trigger/unique-index wait graph, direct-DML dispositions, signed verifier integration, and actual non-owner Runtime privilege proof. C8.2 remains blocked.

No full suite, unrelated tests, migrations, SQL, or GitHub Actions workflow was run.

## 2026-12-05 — GitHub Actions workflow governance cleanup

**Scope:** `.github/workflows/` on `feature/f1-provisioning-installer` only. All five repository workflows remain manual-only (`workflow_dispatch`); no application, migration, SQL, database, role/grant, key/secret, infrastructure, or deployment change was made.

- `catalog-postgres-tests.yml`: retained as the focused PostgreSQL test runner. Removed obsolete `push`-event branches from step conditions; targeted vs full Catalog/Measurement scope is now selected only through explicit manual inputs. Full regression remains an explicit choice, never a default.
- `geo-tests.yml`: retained the focused PostGIS geo-test job; removed the separate `full-suite` job that ran the entire Django suite. Job label now correctly identifies manual execution.
- `f1-provisioning-installer.yml`: retained; it validates the catalog security installer, real migrated-schema path, and related Django integration.
- `pgsodium-ed25519-proof.yml`: retained; it exercises the repository's Ed25519/pgsodium proof assets under `devtools/ed25519_envelope_proof`.
- `postgres-privilege-proof.yml`: retained; it invokes the dedicated `devtools/postgres_privilege_proof/run.sh` proof.

**Deletion decision:** no remaining workflow was deleted. The three security/installer workflows have distinct, extant proof assets and deleting them would remove validation coverage rather than remove confirmed dead automation. The two test workflows are also distinct (Catalog/Measurement PostgreSQL vs Geo/PostGIS).

**Execution policy:** no workflow or test was run during this cleanup. Future execution requires an explicit manual dispatch and an agreed test scope. Full-suite execution is not part of routine validation.


## 2026-12-05 — C8.1 row-10 PostgreSQL verification update

**Active stage remains C8.1 — OPEN / BLOCKING. C8.2 Category Transfer remains blocked.**

The three independent-connection review/publication race tests have now passed on PostgreSQL 18.6. GitHub Actions run [47545642030](https://github.com/reza-7367/pinmarket-product/actions/runs/47545642030), tested commit `e006f0aade3b29498dadf449bdedc0cea025471f`, ran `catalog.test_review_workflow.CatalogReviewPublicationRaceConcurrencyTests`: **3/3 passed in 3.608 seconds**. The scenarios cover decision-first/group-create-second, group-create-first/decision-second, and withdrawal-first/group-create-second. They confirm actual ReviewRequest lock waiting, final request/decision/group/member state, worker termination, and paired Audit/Outbox event identity and linkage. Django checks and `makemigrations --check --dry-run` completed; a non-fatal `gis.W001` warning noted runner GDAL 3.8.4. The Full Catalog/Measurement regression was skipped; no Full Suite was run.

**Disposition:** lock-order schedule row 10 is CLOSED for the three tested same-ReviewRequest schedules. Row 9 remains CLOSED by its scoped structural proof. This does not close C8.1: rows 1, 4, 5, 7, 8 and 11 remain partial/open; rows 6 and 12 remain blocked by Category Transfer/verifier/Runtime prerequisites; global FK/deferred/trigger/unique-index wait graph and actual non-owner Runtime effective grants remain open. No production code, SQL, migration, role/grant, key/secret, database, deployment, or Feature Flag change was made.

**Next authorized action:** continue read-only reconciliation of the remaining partial/open schedules, beginning with row 1 (endpoint-revision publication vs relationship-revision creation). Identify the exact shared rows and lock prefixes before authorizing any additional test or source change. Do not repeat rows 9/10. Do not run tests until the exact next focused scope is agreed.

**Documentation verification:** this update records existing evidence only; no test, workflow, migration, database operation, or application change was executed for this documentation batch.

## 2026-12-05 — C8.1 row-1 endpoint lock-order reconciliation

Read-only source comparison closed lock-order schedule row 1 at the application-service level. Relationship revision creation and publication acquire endpoint revisions using the same `(typed level, identity PK, revision PK)` sort, then use the same Product → ProductModel → ProductVariant identity-chain helper and ascending PK order. Existing-relationship edits acquire the relationship identity after that shared prefix; new-relationship creation inserts a new identity only after the prefix and therefore adds no pre-existing aggregate lock. Preserve the existing endpoint-sort and relationship-edit/publication regressions; no duplicate test was added or run.

**Scope limit:** this structural proof does not close FK key-share/deferred waits, trigger-acquired locks, unique-index conflicts, direct SQL, or the actual Runtime privilege boundary. C8.1 remains OPEN/BLOCKING; C8.2 remains blocked. At the time of this row-1 review, rows 4, 5, 7, 8 and 11 were still awaiting their later focused PostgreSQL runs; those rows are now updated in the execution checkpoint below. Rows 6 and 12 remain blocked.

**Next authorized action:** continue read-only reconciliation of row 4 (CategoryAttribute creation vs AttributeDefinition ENTITY Scope creation). Identify the exact shared rows and lock prefixes before authorizing a test or source change. No tests, workflows, SQL, migrations, or database operations were run for this review.

## C8.1 row-4 reconciliation — 2026-12-05

The read-only audit found that row 4's existing test was already present in the active branch, contrary to the prior coverage-table entry. Preserve it; do not add a duplicate:

- Test: `catalog.test_governance.CatalogAttributeScopeLockOrderTests.test_category_attribute_and_entity_scope_creation_serialize_on_definition_identity`.
- `create_category_attribute()` locks CategoryRevision → AttributeDefinition → final edit-draft Assignment authorization.
- AttributeDefinition ENTITY Scope creation locks/re-reads AttributeDefinition → existing Scope (if any) → final scope-management Assignment authorization; new Scope creation checks authority before insertion.
- CategoryAttribute creation does not lock CatalogScope. The two service paths therefore serialize on AttributeDefinition and do not establish a reverse Scope-row edge.
- The existing test uses independent PostgreSQL connections, observes the Scope worker waiting on the AttributeDefinition row through `pg_stat_activity`, and checks both operations complete with exactly one CategoryAttribute and one ENTITY Scope.

**Status: PASS — the existing row-4 method passed in GitHub Actions run #19 on PostgreSQL 18.6 / PostGIS 3.6.4 (1 test, 2.106s).** The earlier workflow at `e006f0aade3b29498dadf449bdedc0cea025471f` ran only the ReviewRequest race class and remains unrelated. Do not add another test.

C8.1 remains OPEN / BLOCKING. Global database-level FK/deferred/trigger/unique-index waits, signed verifier integration and actual non-owner Runtime grants remain open; C8.2 remains blocked. **Next authorized review:** the service-level race for row 5 has since passed in Actions run #22. Move to the remaining global database-level FK/deferred/trigger/unique-index wait graph and actual non-owner Runtime privilege boundary; rows 6 and 12 remain blocked by their documented prerequisites.


## C8.1 row-5 reconciliation — 2026-12-05

**ProductRelationship edit vs ProductRelationship ENTITY Scope creation: PASS —** the exact two-connection PostgreSQL race passed in Actions run #22 (1 test, 2.595s). See the current execution checkpoint below.

Read-only source review at the active branch found:

- Edit path: endpoint revisions → endpoint identity set → ProductRelationship identity → batched final `catalog.edit_draft` Assignment locks.
- ENTITY Scope path: ProductRelationship identity → existing CatalogScope (if any) → scope-management Assignment; when no Scope exists, authority is checked before Scope insertion.

Both paths acquire the shared ProductRelationship identity before final Assignment authorization. Scope creation does not acquire endpoint rows; relationship editing does not acquire CatalogScope. No reverse shared-row edge was found in this pairwise service schedule.

Adjacent tests remain useful structural/semantic regressions: `test_existing_relationship_edit_locks_identities_before_assignments`, `test_relationship_entity_scope_grants_only_that_relationship`, `test_existing_scope_lookup_locks_scope_before_actor_assignment`, and edit-vs-publication coverage. The exact same-ProductRelationship edit-vs-ENTITY-Scope two-connection race was added and passed in Actions run #22 (1 test, 2.595s); preserve it and do not duplicate it.

C8.1 remains OPEN / BLOCKING because global database-level waits and actual non-owner Runtime grants remain open; C8.2 remains blocked. The row-5 focused race was subsequently added and passed in Actions run #22; row 7 is documented below.


### 2026-12-05 — C8.1 row-7 Scope grant/revoke reconciliation

Row 7 is **PASS**: the exact revoke-wins/existing-Scope-lookup race passed in Actions run #24 (1 test, 1.211s). The lookup waited on the existing Scope row, then rejected with `PermissionDenied` after the management Assignment was revoked. See the current execution checkpoint below.

At the time of the row-7 source-only review no test had run; the exact race was subsequently implemented and passed in Actions run #24. C8.1 remains OPEN / BLOCKING; C8.2 remains blocked. Row 8's combined race was then added and passed in Actions run #25.


### 2026-12-05 — C8.1 row-8 concurrent Scope creation / authority revocation

Row 8 is **PASS**: the exact two-actor Scope-creation race with authority revocation of the waiting loser passed in Actions run #25 (1 test, 2.069s). The loser waited on the target Category identity and was denied after revocation; exactly one Scope and creation event remained. See the current execution checkpoint below.

At the time of the row-8 source-only review no test had run; the exact combined race was subsequently implemented and passed in Actions run #25. C8.1 remains OPEN / BLOCKING; C8.2 remains blocked. Row 11's two valid media races were then added and passed in Actions run #28.


### 2026-12-05 — C8.1 row-11 media Asset/Derivative/Usage reconciliation

Row 11 is **PASS**: both valid same-Asset rights-review-vs-attach lock-winner orders passed in Actions run #28 (2 tests, 7.370s). See the current execution checkpoint below; the existing removal-vs-publication test remains preserved.

At the time of the row-11 source-only review no test had run; both valid rights-review-vs-attach interleavings were subsequently implemented and passed in Actions run #28. The row-7 and row-8 races also passed in runs #24 and #25. Rows 6 and 12 remain blocked by Category Transfer/verifier/Runtime prerequisites.


### 2026-12-05 — C8.1 VariantPackage schedule rows 2 and 3

- **Row 2 — PASS:** the exact independent-connection PostgreSQL test `test_concurrent_variant_package_creation_and_publication_do_not_invert_identity_assignment` passed in GitHub Actions run #18 on PostgreSQL 18.6 / PostGIS 3.6.4 (1 test, 2.435s). It observes package creation waiting behind publication's Product-family identity lock through `pg_stat_activity`, then asserts both workers complete. Preserve it; no duplicate test is needed.
- **Row 3 — CLOSED by scoped service-level structural proof:** VariantPackageRevision creation reads an immutable PUBLISHED ProductVariantRevision without locking it, then takes Product-family identity → VariantPackage → final Assignment locks. Publication locks target DRAFT revisions first, then the same Product-family identity/VariantPackage prefix. A newly created package revision cannot already be an approved publication-group member. The existing structural test proves the immutable pin is not row-locked; no valid opposite-order shared-row race was identified.

No code or test changed for this row-3 structural review. Row 3 closure does not close database-level FK/deferred/trigger/unique-index waits or the actual non-owner Runtime privilege gate. The later focused runs #18, #19, #22, #24, #25 and #28 have since passed the row-2/4/5/7/8/11 schedules. C8.1 remains OPEN / BLOCKING; C8.2 remains blocked. The next work is the global database-level wait graph and actual non-owner Runtime proof, not repeated service-level races. Do not run a Full Suite.


## 2026-12-05 — continuation checkpoint: test delegation and execution boundary

The active branch was rechecked at `d0fc2aec5c809a83a9dc2cb4736a2540029d1a44`. The exact row-2 test remains present as `catalog.test_publication.ProductRevisionPublicationLockOrderTests.test_concurrent_variant_package_creation_and_publication_do_not_invert_identity_assignment`; the exact row-4 test remains present as `catalog.test_governance.CatalogAttributeScopeLockOrderTests.test_category_attribute_and_entity_scope_creation_serialize_on_definition_identity`. Preserve both; do not add duplicates.

The owner has already delegated risk-based test selection and execution to ChatGPT: run the narrowest relevant test first, expand only when technically justified, and reserve Full Suite for a genuine last resort. Do not ask for separate authorization for each focused test. This standing delegation does not override environment limitations or authorize migrations, DDL, role/grant changes, deployment, or production operations.

This accurately described the earlier documentation-only checkpoint. It was superseded when the push-triggered PostgreSQL workflow was enabled and focused runs #18, #19, #22, #24, #25 and #28 completed; their evidence is recorded in the latest execution checkpoint below. The next executable batch, when a PostgreSQL runtime is available, is the exact row-2 method, followed by the existing row-4 method and then the specifically missing row-5/7/8/11 races according to the coverage matrix. Do not run a Full Suite merely to refresh documentation.

C8.1 remains OPEN / BLOCKING; rows 2, 4, 5, 7, 8 and 11 now have focused PostgreSQL execution evidence. Rows 6 and 12 remain blocked by their documented prerequisites, and the global database-level lock graph plus actual non-owner Runtime privilege proof remain unresolved. C8.2 remains blocked.


## 2026-12-05 — GitHub Actions focused PostgreSQL execution checkpoint

The existing `.github/workflows/catalog-postgres-tests.yml` was extended with a tightly scoped `push` trigger for branches matching `catalog-test-run/**`, filtered to changes to `.github/catalog-test-trigger.txt`. The existing manual `workflow_dispatch` interface remains available. The workflow change is committed on the active branch `feature/f1-provisioning-installer` at `c6a5e037d6d176c0eef844848cd11ced6c69fce8`. Tests were run on the isolated `catalog-test-run/c8-1` branch; no application source or test code was changed for this execution.

Focused results, both on PostgreSQL 18.6 / PostGIS 3.6.4:

- **Row 2 — PASS:** `ProductRevisionPublicationLockOrderTests.test_concurrent_variant_package_creation_and_publication_do_not_invert_identity_assignment`; 1 test, 2.435s, OK. GitHub Actions run #18: https://github.com/reza-7367/pinmarket-product/actions/runs/47551834691 (tested commit `1cbe528608b42a17722cc3d75efd8949cef4792e`). The test observed the real PostgreSQL lock wait and verified both worker operations completed.
- **Row 4 — PASS:** `CatalogAttributeScopeLockOrderTests.test_category_attribute_and_entity_scope_creation_serialize_on_definition_identity`; 1 test, 2.106s, OK. GitHub Actions run #19: https://github.com/reza-7367/pinmarket-product/actions/runs/47551964479 (tested commit `8fb856fc5a004cdb2790726894a9d5f56d00a7cd`). The test observed the real wait on `catalog_attributedefinition` and verified both operations completed with exactly one CategoryAttribute and one ENTITY Scope.
- Django system checks and `makemigrations --check --dry-run` passed in both runs. The only reported warning was the existing non-fatal `gis.W001` warning because the runner has GDAL 3.8.4; the workflow's PostGIS 3.6.4 requirement was met.
- Full Catalog/Measurement regression was intentionally skipped. No broad suite was run.

**Updated C8.1 disposition:** rows 2, 4, 5, 7, 8 and 11 now have focused PostgreSQL execution evidence. Rows 1, 3 and 9 remain closed by scoped structural proofs; row 10 remains covered by its three passing PostgreSQL schedules. C8.1 nevertheless remains **OPEN / BLOCKING**: rows 6 and 12 are blocked by their documented prerequisites; the global database-level FK/key-share/deferred/trigger/unique-index wait graph, direct-DML dispositions, signed verifier integration and actual non-owner Runtime effective-grant proof remain unresolved. C8.2 remains blocked.

For future focused runs, change the test label(s) in `.github/catalog-test-trigger.txt` and push that change to a branch matching `catalog-test-run/**`. The workflow reads the label(s) from that file and executes only those tests. Do not use this trigger to run a Full Suite.



## 2026-12-05 — C8.1 focused PostgreSQL execution checkpoint (latest)

The Catalog PostgreSQL workflow now supports controlled push-triggered execution on `catalog-test-run/**`, filtered to changes in `.github/catalog-test-trigger.txt`. Test labels are read one per line; the parsing issue found in the first trial was corrected. The original manual `workflow_dispatch` interface remains available.

**Validated on PostgreSQL 18.6 / PostGIS 3.6.4:**

| C8.1 row | Focused result | GitHub Actions |
|---|---:|---|
| 2 — VariantPackage creation vs Product-family publication | 1 test PASS, 2.435s | https://github.com/reza-7367/pinmarket-product/actions/runs/47551834691 |
| 4 — CategoryAttribute vs AttributeDefinition ENTITY Scope | 1 test PASS, 2.106s | https://github.com/reza-7367/pinmarket-product/actions/runs/47551964479 |
| 5 — ProductRelationship edit vs its ENTITY Scope | 1 test PASS, 2.595s | https://github.com/reza-7367/pinmarket-product/actions/runs/47552804587 |
| 7 — revoke management authority vs existing-Scope lookup | 1 test PASS, 1.211s | https://github.com/reza-7367/pinmarket-product/actions/runs/47552891935 |
| 8 — concurrent Scope creation vs revocation of the loser | 1 test PASS, 2.069s | https://github.com/reza-7367/pinmarket-product/actions/runs/47553033469 |
| 10 — same-ReviewRequest publication races | 3 tests PASS, 3.608s | https://github.com/reza-7367/pinmarket-product/actions/runs/47545642030 |
| 11 — media rights review vs attach, both lock-winner orders | 2 tests PASS, 7.370s | https://github.com/reza-7367/pinmarket-product/actions/runs/47553411070 |

Django system checks and `makemigrations --check --dry-run` passed in these focused runs. The only warning was non-fatal `gis.W001` due to runner GDAL 3.8.4. Full Catalog/Measurement regression was intentionally skipped; no Full Suite was run. The four newly added race tests are integrated into the active branch.

**C8.1 remains OPEN / BLOCKING.** Rows 6 and 12 remain blocked by their prerequisites. The global database-level FK/key-share/deferred/trigger/unique-index wait graph, direct-DML dispositions, signed verifier integration and actual non-owner Runtime effective-grant proof are not yet closed. C8.2 remains blocked. Next work should address the remaining database/Runtime gates, not repeat the passed service-level schedules.


### C8.1 supplemental trigger evidence — 2026-12-05

Catalog migration 0048 aligns typed attribute-value trigger locks with the parent-first revision order. The targeted direct-MODEL-DML PostgreSQL schedule passed in Actions run [47561078279](https://github.com/reza-7367/pinmarket-product/actions/runs/47561078279) (1 test). This is a scoped trigger-path proof only; it does not close the global FK/deferred/unique-index/sequence graph or Runtime privilege gate. See the implementation status, coverage report, and lock-order plan for the exact scope. C8.1 remains OPEN / BLOCKING.


## 2026-12-05 — AttributeValueChoice direct-DML trigger audit

A read-only source/migration review at the current checkpoint identified a separate lock-order inversion in the AttributeValueChoice INSERT path. Migration 0032's BEFORE INSERT cardinality trigger locks the AttributeValue row first; migration 0009's subsequent integrity trigger locks the joined owner revision chain and then CategoryRevision. The supported service path locks CategoryRevision → ProductRevision → dependent owner revision → AttributeValue. A direct-DML writer can therefore hold the value row while waiting for a parent revision that a service writer holds while waiting for the value row.

This is a new source-proven candidate wait cycle, not a reproduced deadlock. The previous migration 0048 / Actions run #32 covers direct typed AttributeValue INSERT only and does not cover AttributeValueChoice. No code, migration, test, database, or Runtime grant was changed in this audit batch; no test or workflow was run.

**Next authorized batch:** implement a forward-only migration after 0048 that redefines both AttributeValueChoice trigger functions to acquire CategoryRevision → ProductRevision → dependent owner revision → AttributeValue, with parent-pin revalidation; then run one focused independent-connection PostgreSQL schedule for MODEL-scope direct AttributeValueChoice INSERT. Source-review PRODUCT, VARIANT, and DELETE branches. Preserve all prior PASS evidence and do not run Full Suite.

C8.1 remains **OPEN / BLOCKING**. This finding adds to the direct-DML blocker list; it does not alter the existing 12-row schedule matrix or close any global FK/key-share/deferred/unique-index/sequence or non-owner Runtime gate. C8.2 remains blocked.


## 2026-12-05 — AttributeValueChoice trigger lock-order correction

The source-proven inversion in the two AttributeValueChoice BEFORE triggers was corrected in forward-only Catalog migration `0049_attribute_value_choice_trigger_lock_order.py`. Both `catalog_attribute_value_choice_cardinality_guard_fn()` and `catalog_attribute_value_choice_integrity_guard_fn()` now discover owner IDs without retained locks, then lock/revalidate CategoryRevision → ProductRevision → dependent Model/Variant revision → AttributeValue. The cardinality trigger no longer locks the value row before the parent chain. Existing trigger names/attachments and choice integrity checks are preserved; reverse SQL restores the prior function bodies.

**Focused evidence:** `catalog.test_attribute_trigger_lock_order.CatalogAttributeTriggerLockOrderTests.test_direct_model_choice_insert_obeys_parent_first_lock_order` passed in GitHub Actions run [47562430745](https://github.com/reza-7367/pinmarket-product/actions/runs/47562430745), run #33. The run tested isolated commit `b8612055aaec9b1ddf7fed9a42b408d5801f6904`, PostgreSQL 18.6 / PostGIS 3.6.4: **1 test, 4.256s, OK**. Django checks and `makemigrations --check --dry-run` passed; the existing non-fatal GDAL 3.8.4 `gis.W001` warning remained. Full Catalog/Measurement regression and Full Suite were skipped.

The exact tested migration and test blobs (`256809c6c775c0377ac81cae87f8a7100ee38cdd`, `def96b12ca7d9c02c643c0ee3b9d608e30383c79`) are integrated into active branch `feature/f1-provisioning-installer`. This proves the MODEL-scope direct INSERT schedule only; PRODUCT, VARIANT, and DELETE branches were source-reviewed, not separately scheduled. It does not close other trigger/FK/key-share/deferred/unique-index/sequence waits, signed verifier integration, or the actual non-owner Runtime privilege gate.

C8.1 remains **OPEN / BLOCKING**. Continue with the remaining actual-schema implicit-wait and trigger inventory, then the verifier/Runtime gates. Preserve all existing PASS evidence; do not rerun this test or any previously passing schedule absent a relevant change. C8.2 remains blocked.


## 2026-12-05 — C8.1 final gate decision

**The C8.1 investigation checkpoint is concluded; the gate decision is NO-GO. C8.1 remains OPEN / BLOCKING and C8.2 remains blocked.** The final evidence assessment is recorded in `docs/reports/reports/CATALOG_C8_1_FINAL_GATE_DISPOSITION_2026-12-05.md`.

The focused service-level schedules and the MODEL direct-DML proofs from migrations 0048/0049 remain valid and must not be repeated without a relevant change. They do not establish the exhaustive final-schema implicit-wait graph or the actual intended non-owner Runtime privilege boundary. The historical PostgreSQL inventory was run against a disposable migrated schema and predates the final 0048/0049 state; it is not proof of target Runtime grants or successful ordinary workflows under the final grant model. Generic verifier operation 1, signed CATEGORY/ENTITY Scope-create operations 4/5, owner/migrator bootstrap acceptance, Category Transfer row 6 and actual Runtime row 12 remain blocked.

**Next authorized work is limited to C8.1 closure:** refresh the final-schema inventory; finish the concrete FK/key-share/deferred/unique-index/trigger/sequence wait reconciliation; freeze per-object direct-DML dispositions; complete actual-schema verifier operations and signer/Actor binding; then prove effective privileges and ordinary workflows under the intended non-owner Runtime login. Only after these results are recorded and reviewed may C8.1 be accepted and C8.2 begin. No C8.2 adapter, production verifier DDL, production grant/key/deployment or merge is authorized by this checkpoint.


## 2026-12-05 — C8.1 schema inventory execution checkpoint

**Repository migration-derived schema inventory: PASS (disposable PostgreSQL only). C8.1: OPEN / BLOCKING. C8.2: BLOCKED.**

- The dedicated workflow `.github/workflows/catalog-schema-inventory.yml` was added and executed successfully in Actions run [47565654137](https://github.com/reza-7367/pinmarket-product/actions/runs/47565654137), tested commit `3771cbedfc34bd687a41a3d0b48ccfbe3939498c`.
- PostgreSQL 18.6 / PostGIS 3.6.4; all Catalog migrations 0001–0049 and Measurement migrations 0001–0004 applied successfully from an empty disposable database through `pinmarket_migrator → pinmarket_owner`.
- Read-only schema inventory was captured under Runtime, Migrator, Owner and Verifier identities and uploaded as artifact `15952370356`.
- Catalog + Measurement inventory: 49 tables; 171 validated DEFERRABLE INITIALLY DEFERRED FKs; 134 unique/primary indexes, 45 partial unique; 49 sequences; 648 constraints; 123 enabled non-internal triggers; 88 attached trigger functions; 93 functions with PUBLIC EXECUTE, all SECURITY INVOKER.
- The earlier 74-sequence figure remains unreconciled against the new counts (49 Catalog/Measurement; 79 across all public schemas). See `docs/reports/CATALOG_C8_1_SCHEMA_INVENTORY_2026-12-05.md`.
- **Boundary:** this proves the exact repository migration set and inventory SQL in a disposable database. It does not prove the actual target Runtime login, existing database ACLs, final grant matrix, positive Django workflows under least privilege, or the global wait graph. No production database/role/grant/key was accessed or changed.
- The first inventory attempt exposed a workflow-only newline quoting defect at the Owner-role capture; it was fixed before the successful retry. The successful run completed all steps and uploaded the artifact.
- **Next action:** complete the concrete FK/key-share, deferred-commit, unique/partial-index, trigger and sequence wait-for reconciliation using this frozen inventory. Add only missing independent-connection schedules for specific unresolved edges; preserve all existing PASS evidence and do not run Full Suite.


## 2026-12-06 — Post-0050 C8.1 evidence reconciliation

**Repository-derived inventory through Catalog 0050: PASS in disposable PostgreSQL CI only. C8.1 remains OPEN / BLOCKING — NO-GO; C8.2 remains blocked.** See `docs/reports/CATALOG_C8_1_POST_0050_EVIDENCE_2026-12-06.md`.

The PostgreSQL 18.6 / PostGIS 3.6.4 inventory workflow [47568479854](https://github.com/reza-7367/pinmarket-product/actions/runs/47568479854), artifact `15952798672`, applied Catalog migrations 0001–0050 and Measurement 0001–0004 from an empty disposable database. Its manifest identifies migration snapshot `697fba3b74f327975cf08e0a636302e10a5e3ece`. It captured read-only inventories under Runtime, Migrator, Owner, and Verifier identities. This supersedes the prior post-0049 checkpoint only for migration-application/inventory-capture freshness; post-0049 counts are not silently restated as newly recalculated post-0050 counts.

The synthetic Runtime can CONNECT and has schema USAGE but has no effective table DML/SELECT or sequence privileges in this harness. The function ACL capture includes PUBLIC EXECUTE; this is not a Runtime-specific grant nor proof of a fixed verifier allowlist. These synthetic grants do not prove actual target Runtime identity or successful ordinary Django workflows. No production role/grant/key/database was accessed or changed.

Migration 0050 and its focused trigger lock-order test are recorded separately: [run 47568137455](https://github.com/reza-7367/pinmarket-product/actions/runs/47568137455), 1 test, OK. Five partial-unique concurrency tests passed in [run 47568363254](https://github.com/reza-7367/pinmarket-product/actions/runs/47568363254), 5 tests, OK. Both test runs used isolated disposable branches based on the active-branch code, not the active branch itself. Preserve this scope distinction.

**Next authorized action:** use the captured post-0050 artifact and migration source to complete concrete FK/key-share/deferred/unique-index/trigger/sequence wait reconciliation and per-object privilege classification. Keep C8.2 blocked; do not broaden Runtime grants to make the synthetic harness pass.


## 2026-12-06 — Post-0050 filtered object counts and first FK graph pass

The Runtime inventory artifact was parsed by object scope. Catalog + Measurement totals through migration 0050 are: **49 tables; 171 validated DEFERRABLE INITIALLY DEFERRED FKs (all NO ACTION on UPDATE/DELETE); 134 unique/primary/exclusion indexes (45 partial unique); 648 constraints; 123 enabled non-internal triggers (117 on Catalog tables, 6 on Measurement tables); 88 distinct attached Catalog/Measurement trigger functions; 49 sequences; and 93 Catalog/Measurement routines with effective EXECUTE under the synthetic Runtime identity, all SECURITY INVOKER.** Whole-public-schema totals must remain separate (216 FKs, 191 unique/primary/exclusion indexes with 47 partial, 993 constraints, 126 triggers, 79 sequences, 872 PUBLIC EXECUTE ACL entries).

A source/target FK graph over the 171 Catalog/Measurement-source edges has 11 non-trivial strongly connected components, including the identity↔revision pairs for Category, Product, Model, Variant, AttributeDefinition, AttributeChoice, Brand, ProductRelationship, VariantPackage and MeasurementUnit, plus GTINAssignment↔GTINChangeRequest. CategoryRevision parent and GTINAssignment supersedes each add a self-reference. These are referential-dependency SCCs, not proof of deadlock cycles; all 171 constraints are initially deferred, so commit-time key-share/constraint-trigger timing must be analyzed explicitly.

Two inbound cross-domain FKs from Commerce tables into Catalog identities are present and must not be omitted: commerce_commercialpackage.variant_package_id → catalog_variantpackage.id and commerce_storeproduct.product_variant_id → catalog_productvariant.id (both deferred, NO ACTION). The full graph findings and bounded next analysis are recorded in docs/reports/CATALOG_C8_1_POST_0050_LOCK_GRAPH_INVENTORY_2026-12-06.md.

The 93 Catalog/Measurement routines are effectively executable by synthetic Runtime because of PUBLIC EXECUTE ACLs; this is not an explicit Runtime grant or fixed Verifier allowlist. 88 are trigger functions; the remaining helper functions need separate classification. Runtime still has no effective table or sequence privileges in the harness, so positive ordinary Django workflow compatibility is unproven. Do not treat this as a deployable grant model.

No new concurrency test was run in this structural pass. C8.1 remains OPEN / BLOCKING — NO-GO; C8.2 remains blocked.