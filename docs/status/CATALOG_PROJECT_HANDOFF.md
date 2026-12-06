> **Canonical location:** docs/status/CATALOG_PROJECT_HANDOFF.md. The former root path CATALOG_PROJECT_HANDOFF.md is retained as a compatibility pointer. Always verify the live branch HEAD before using this historical checkpoint.

# Catalog Project Handoff — 2026-12-06

## Purpose and authority

This file is a transfer checkpoint for continuing the PinMarket Product Catalog work in a dedicated ChatGPT Project. It is a navigation and handoff record, not a replacement for the detailed roadmap, decision register, implementation status, or gate evidence.

- Repository: `reza-7367/pinmarket-product`
- Authoritative continuation branch: `feature/f1-provisioning-installer`
- Verified live branch HEAD before the documentation-structure reconciliation batch: `76932031e18fbdbaffa3c02c9fbbbd561b4872ad`
- Repository default branch: `main`, currently at `1e0a46d5f47fc2f76c32cdeab16694a169a1d576`
- The active feature branch is not merged into `main`. Do not treat `main` as the current Catalog source.

Before every new implementation step, re-read the current branch HEAD and the canonical documents below. If HEAD has moved, revalidate this handoff against the new state.

## Current gate

**C8.1 — Global Lock Graph / Runtime Privilege / Verifier Safety: OPEN / BLOCKING — NO-GO.**

**C8.2 remains blocked.** Do not start C8.2 adapter/service implementation until C8.1 is formally accepted against its documented exit criteria.

No authorization is given by this handoff for:
- production verifier DDL or production role/grant changes;
- signing-key provisioning, production deployment, or merge;
- broad Runtime table DML grants merely to make a synthetic CI harness pass;
- skipping unresolved lock-graph, direct-DML, deferred-FK, sequence, verifier, or actual Runtime privilege requirements.

## What is complete at this checkpoint

1. Catalog migration 0050, `0050_product_category_assignment_lock_order.py`, is integrated on the active branch. It changes the TRANSFER assignment trigger to lock sorted Category endpoints, then Product, then Transfer, and revalidates the transfer identity.
2. A focused PostgreSQL 18 trigger lock-order test passed in Actions run [47568137455](https://github.com/reza-7367/pinmarket-product/actions/runs/47568137455) (1 test).
3. Five focused partial-unique-index concurrency tests passed in Actions run [47568363254](https://github.com/reza-7367/pinmarket-product/actions/runs/47568363254) (5 tests).
4. A disposable PostgreSQL 18.6 / PostGIS 3.6.4 inventory workflow applied Catalog migrations 0001–0050 and Measurement 0001–0004 and captured inventories in run [47568479854](https://github.com/reza-7367/pinmarket-product/actions/runs/47568479854), artifact `15952798672`.
5. The post-0050 structural FK inventory found 171 Catalog/Measurement-source deferred FKs and 11 non-trivial referential SCCs. These SCCs are not, by themselves, proof of deadlocks. Two inbound deferred FKs from Commerce into Catalog identities must be included in the global wait analysis.
6. The synthetic Runtime inventory has no effective table or sequence privileges, while 93 Catalog/Measurement routines are effectively executable through PUBLIC EXECUTE. This is not proof of a deployable Runtime model or actual target database grants.

**Scope caveat:** the focused test runs above used isolated disposable branches based on active-branch code, not the active branch itself. The inventory workflow used its own isolated inventory branch and its manifest identifies migration snapshot `697fba3b74f327975cf08e0a636302e10a5e3ece`. Preserve these evidence boundaries.

## Next authorized work

Continue C8.1 only:

1. Map the 11 FK strongly connected components to concrete ORM/service/direct-DML transaction paths, with priority on Category/CategoryRevision, Product/ProductRevision, ProductVariant/ProductVariantRevision, VariantPackage/VariantPackageRevision, MeasurementUnit/MeasurementUnitRevision, and GTINAssignment/GTINChangeRequest.
2. Include the two Commerce-to-Catalog inbound FKs and determine deferred constraint-trigger/key-share lock timing at commit.
3. Reconcile the 45 partial unique indexes with their owning write paths and existing concurrency evidence. Do not repeat already-passing schedules without a relevant code/schema change.
4. Classify the 49 Catalog/Measurement sequences separately for ownership, nextval/identity usage, and privilege requirements.
5. Classify the 93 effectively executable routines: 88 attached trigger functions and 5 other helper functions. Determine whether PUBLIC EXECUTE is required or should be restricted, without changing production ACLs.
6. Design the intended Runtime read/write execution model and prove both denials and successful ordinary application workflows under the actual intended non-owner Runtime identity. The synthetic inventory alone is insufficient.
7. Update the roadmap, implementation status, gate disposition, lock-order plan, schedule matrix, and this handoff after each meaningful checkpoint.

Do not run the Full Suite merely to refresh documentation. Add only targeted tests justified by a newly identified unresolved edge.

## Canonical document hierarchy

For every new chat, follow the root [ChatGPT Working Agreement](../../CHATGPT_WORKING_AGREEMENT.md), then read [DOCUMENT_INDEX.md](../DOCUMENT_INDEX.md) and all eight core documents listed there. The index is the canonical navigation map; do not use the old docs/README or docs/WORKING_AGREEMENT copies as separate sources.

For technical continuation of the current C8.1 stage, also read:

1. [Product Roadmap](../PRODUCT_ROADMAP.md) — stage sequencing and next authorized action.
2. [C8.1 final gate disposition](../reports/CATALOG_C8_1_FINAL_GATE_DISPOSITION_2026-12-05.md) — definitive NO-GO and exit criteria.
3. [Catalog implementation status](CATALOG_IMPLEMENTATION_STATUS.md) — integrated implementation and evidence history.
4. [Post-0050 evidence reconciliation](../reports/CATALOG_C8_1_POST_0050_EVIDENCE_2026-12-06.md) — migration/inventory evidence and limitations.
5. [Post-0050 lock-graph inventory](../reports/CATALOG_C8_1_POST_0050_LOCK_GRAPH_INVENTORY_2026-12-06.md) — structural inventory and FK SCCs.
6. [Lock-order reconciliation plan](../design/CATALOG_LOCK_ORDER_RECONCILIATION_PLAN_V1.md) — bounded technical analysis plan.
7. [Lock-order schedule coverage](../reports/CATALOG_LOCK_ORDER_SCHEDULE_COVERAGE_2026-12-05.md) — existing coverage; preserve passing evidence.
8. [Catalog / Commerce decision register](../decisions/CATALOG_COMMERCE_DECISION_REGISTER.md) — owner-approved decision index.

Detailed decisions in ../decisions/ and approved contracts in ../design/ remain authoritative within their scope. Historical proposals/audits under ../archive/ are provenance only unless explicitly reinstated. Do not rewrite historical records merely to make their dates look current; add explicit superseding checkpoints to canonical documents.

## Branch and transfer assessment

At this checkpoint the repository reports 19 branches. The only branch designated for continuing current Catalog work is `feature/f1-provisioning-installer`. Several `catalog-test-run/*` and `catalog-inventory-run/*` refs are isolated test/inventory snapshots; their evidence is linked above and in the reports. They are not separate ongoing product workstreams.

The branch comparison shows:
- `feature/f1-provisioning-installer` is 629 commits ahead of `main` and 8 commits behind it; the refs have diverged.
- The 8 commits unique to `main` modify four documentation files: `DECISION_LOG_EN_final.md`, `DELIVERY_RESPONSIBILITY_AND_FULFILLMENT_DESIGN_v1.md`, `README.md`, and `VENDOR_STATUS_AND_ORDER_LIFECYCLE_REMEDIATION_DESIGN_v1.md`. Their commit subjects concern Logistics V1 cross-domain release and Stores source gaps. These files are absent from the active branch and must not be merged blindly into the Catalog handoff; review separately only if their Product-side contract remains in scope.
- `ci/main-and-pr-triggers` has two commits not on the active branch, including an earlier Product audit baseline. It is not the continuation branch.
- The old `design/f1-signed-product-create` and `fix/logistics-post-dispatch-stock-safety` refs are behind the active branch and have no commits ahead of it in the branch comparison.

For a clean move to another GitHub account, use the archive of the exact active branch, not the default-branch archive. The ZIP archive carries the repository files but not the Git commit history or branch refs. Keep this original repository intact as the provenance/evidence source. A clean new repository should start from the extracted active-branch files on its default branch; do not migrate the temporary test branches unless a later forensic requirement specifically calls for them.

Active branch archive URL:
https://github.com/reza-7367/pinmarket-product/archive/refs/heads/feature/f1-provisioning-installer.zip

## Update rule

After every completed stage, update this handoff and the relevant canonical project documents in the same active branch, commit/push, then verify the resulting branch HEAD and file contents. Never report a GitHub update as complete without verifying it.
