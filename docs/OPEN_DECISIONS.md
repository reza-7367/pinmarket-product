# PinMarket Product Catalog — Open Decisions and Gates

**Purpose:** One concise register of unresolved decisions, acceptance gates, dependencies, and deferred work. Detailed evidence and acceptance criteria remain in the linked specialist documents.

## 1. Active blocking gate — C8.1

**OPEN / BLOCKING — NO-GO**

C8.1 (global lock graph, Runtime privilege boundary, and verifier safety) is not accepted. **C8.2 Category Transfer adapter/service implementation must not start until C8.1 is formally accepted.**

Remaining evidence/work:
1. Reconcile concrete transaction paths for the 11 FK strongly connected components, including deferred constraint-trigger/key-share timing and the two inbound Commerce-to-Catalog foreign keys.
2. Reconcile remaining unique/partial-index, trigger, and sequence waits without repeating already-passing schedules.
3. Freeze per-object Runtime DML/DDL/EXECUTE dispositions, including the PUBLIC EXECUTE routine surface.
4. Complete the actual-schema fixed verifier contract and prerequisites: operation 1, signed Scope operations 4/5, signer/Actor binding, replay/atomicity/rollback, and owner/migrator-only bootstrap.
5. Prove denied direct DML and successful ordinary application workflows under the intended actual non-owner Runtime identity.

Authoritative evidence:
- [C8.1 final gate disposition](reports/CATALOG_C8_1_FINAL_GATE_DISPOSITION_2026-12-05.md)
- [Post-0050 evidence reconciliation](reports/CATALOG_C8_1_POST_0050_EVIDENCE_2026-12-06.md)
- [Post-0050 lock-graph inventory](reports/CATALOG_C8_1_POST_0050_LOCK_GRAPH_INVENTORY_2026-12-06.md)
- [Lock-order reconciliation plan](design/CATALOG_LOCK_ORDER_RECONCILIATION_PLAN_V1.md)
- [Schedule coverage matrix](reports/CATALOG_LOCK_ORDER_SCHEDULE_COVERAGE_2026-12-05.md)

## 2. C8.2 — blocked

Category Transfer application integration (SUBMIT/DECIDE/REJECT/STALE/APPLY) remains blocked by C8.1 and the signed verifier/Scope/bootstrap prerequisites. The existing synthetic proof is not a substitute for actual Django schema and Runtime-login acceptance. Do not implement an ORM fallback or a second Audit/Outbox append.

## 3. F1 Stage 8 B9 — Phase B not closed

The B9 architecture baseline is approved, but Phase B implementation-level design is not closed. PB-01/PB-03/PB-07 cross-contract gaps, AR-01…AR-06 adversarial findings, trust/bootstrap, lease/replay, least-privilege database capabilities, lock-order integration, and failure/failover evidence remain open. Phases C–J have not started and require their own gates.

Authoritative contracts and evidence:
- [B9 final execution-readiness and acceptance package](design/F1_STAGE8_B9_FINAL_EXECUTION_READINESS_AND_ACCEPTANCE_PACKAGE.md)
- [B9 Phase B implementation-level design](design/F1_STAGE8_B9_PHASE_B_IMPLEMENTATION_LEVEL_DESIGN.md)
- [B9 Phase B cross-contract reconciliation](design/F1_STAGE8_B9_PHASE_B_CROSS_CONTRACT_RECONCILIATION_v1.md)
- [B9 Phase B review findings](design/F1_STAGE8_B9_PHASE_B_DESIGN_REVIEW_FINDINGS_v1.md)

## 4. Wholesale / B2B party and offer design — OPEN

The shared Retail/Wholesale requirement is approved, but authoritative seller/buyer identity, typed party references, wholesale offer aggregate, pricing terms, and its relationship to StoreProduct/StoreOffer remain detailed-design decisions. Do not implement a generic wholesale model before these are resolved.

See [Project Architecture](PROJECT_ARCHITECTURE.md), [Decision Register](decisions/CATALOG_COMMERCE_DECISION_REGISTER.md), and [Dependency Contract](design/CATALOG_COMMERCE_DEPENDENCY_CONTRACT_v1.md).

## 5. Deferred work — not authorized by the current Catalog gate

- **Inventory implementation:** target ownership is approved by DM-117, but detailed schema, data-preservation/migration plan, transaction contracts, and a separate implementation gate remain. Do not start it in parallel with current Catalog completion.
- **Stores / Cart / Orders / Logistics integration:** deferred to controlled integration; preserve existing canonical implementations and protected source boundaries. The historical main-branch reconciliation records the prospective delivery boundary, confirmed post-dispatch stock-restoration blocker, and Stores source-contract gaps; none is an authorization to begin integration. See [Product–Logistics reconciliation](reports/PRODUCT_LOGISTICS_MAIN_BRANCH_RECONCILIATION_2026-11-30.md).
- **C9 Catalog acceptance and Commerce integration:** follow only after the current C8 critical gates close.
- **F1 rollout and production operations:** feature flag, production provisioning, migrations, roles/grants, key/secret operations, deployment, and restore remain separately gated. No approval is implied by documentation or CI evidence.

## 6. Closing an item

Close an item only when its own acceptance criteria and evidence are met and the authoritative source is updated. Update this register, PROJECT_STATE.md, and PRODUCT_ROADMAP.md in the same documentation batch. Do not convert a proposal, synthetic proof, or focused test into broader acceptance than it demonstrates.
