# PinMarket Product Catalog — Project State

**Snapshot date:** 2026-12-06  
**Repository:** reza-7367/pinmarket-product  
**Authoritative continuation branch:** feature/f1-provisioning-installer  
**Default branch:** main  
**Status:** Active development; not release-complete.

> Always read the live GitHub branch ref at the start of a new chat. The commit recorded below is the verified baseline for this documentation-standard implementation, not a substitute for checking the live ref again.

## 1. Verified repository baseline

- Active branch HEAD at completion of the main-only documentation reconciliation batch: **45e09ccf5683861138e3fcdaeba64f296122ea5f**.
- The documentation-standardization commits after code baseline **a855086af2afdd210bda3220431c4439d1541be0** were reviewed and contain documentation-only changes; the application code baseline was not changed.
- Default branch baseline at the comparison checkpoint: **main @ 1e0a46d5f47fc2f76c32cdeab16694a169a1d576** (the last of the eight main-only documentation commits reviewed).
- At the live comparison immediately before this reconciliation batch, the active branch and main were diverged: active branch 633 commits ahead and 8 behind. The eight main-only commits were reviewed individually; they are documentation-only and their substantive findings are now preserved in [Product–Logistics main-branch reconciliation](reports/PRODUCT_LOGISTICS_MAIN_BRANCH_RECONCILIATION_2026-11-30.md). No merge or cherry-pick was performed. Recheck live refs before any future transfer or merge.
- No application code, migration, database, workflow, role, grant, key, or deployment change was made in this documentation-standard work.

## 2. Current active stage

**C8.1 — Global Lock Graph / Runtime Privilege / Verifier Safety: OPEN / BLOCKING — NO-GO.**

**C8.2 remains blocked.** Do not start Category Transfer adapter/service implementation until C8.1 is formally accepted against its exit criteria.

## 3. Latest evidence-backed checkpoint

The post-0050 inventory was captured from a disposable PostgreSQL 18.6 / PostGIS 3.6.4 CI database after applying Catalog migrations 0001–0050 and Measurement migrations 0001–0004. It is not an actual target Runtime database.

- 171 validated, initially deferred Catalog/Measurement foreign keys;
- 11 non-trivial referential strongly connected components;
- two inbound deferred Commerce-to-Catalog foreign keys;
- 45 partial unique indexes;
- 49 Catalog/Measurement sequences;
- 93 routines with effective EXECUTE under the synthetic Runtime identity, due to PUBLIC EXECUTE entries;
- synthetic Runtime has no effective table or sequence privileges, so ordinary Django workflow compatibility is not proven.

These are inventory observations, not proof of deadlock cycles or an approved deployable Runtime grant model.

See [post-0050 evidence](reports/CATALOG_C8_1_POST_0050_EVIDENCE_2026-12-06.md), [lock graph inventory](reports/CATALOG_C8_1_POST_0050_LOCK_GRAPH_INVENTORY_2026-12-06.md), and [final C8.1 disposition](reports/CATALOG_C8_1_FINAL_GATE_DISPOSITION_2026-12-05.md).

## 4. Next authorized work

Continue C8.1 only:

1. Map the 11 FK SCCs to concrete ORM/service/direct-DML transaction paths and analyze deferred key-share/constraint-trigger timing, including both Commerce inbound edges.
2. Reconcile the 45 partial unique indexes with owning write paths and existing concurrency evidence; preserve passing schedules.
3. Classify all 49 sequences and the 93 effectively executable routines, including the five non-trigger helpers and PUBLIC EXECUTE surface.
4. Define the intended Runtime read/write execution model and exact per-object privileges.
5. Complete the actual-schema fixed verifier contract and prove both denied direct DML and successful ordinary workflows under the intended non-owner Runtime identity.
6. Only after those prerequisites, revisit blocked schedule rows 6/12 and issue a formal C8.1 decision.

Do not repeat passing schedules without a relevant uncovered edge. Do not start C8.2.

## 5. Other important open/deferred work

- F1 Stage 8 B9 Phase B is not closed; see OPEN_DECISIONS.md.
- Wholesale/B2B seller-buyer identity and offer design remains open.
- Inventory is an approved independent target domain but implementation is deferred.
- Stores, Cart, Orders, and Logistics integration remains deferred to a controlled stage. The historical source audit confirms a post-dispatch cancellation/stock-restoration release blocker and records Stores source-contract gaps; see [Product–Logistics reconciliation](reports/PRODUCT_LOGISTICS_MAIN_BRANCH_RECONCILIATION_2026-11-30.md). These findings do not authorize cross-domain implementation.
- Production provisioning, role/grant changes, signing-key operations, deployment, rollout, and restore remain separately gated.

## 6. Documentation-standard implementation record

This documentation-only standard is being established on the active feature branch. The canonical documents are listed in DOCUMENT_INDEX.md. The current live branch HEAD must be queried directly before each new continuation. The 2026-12-06 documentation-structure commit is docs-only; no application code, migrations, database, workflow, role, grant, key, or deployment files were changed. This file is updated at each completed project stage; its own commit may be newer than the baseline recorded in section 1.


## 7. Main-only documentation reconciliation — 2026-12-06

The eight commits unique to `main` at the comparison checkpoint were reviewed. All eight changed documentation only. Their substantive Product–Logistics delivery alignment, post-dispatch stock-restoration defect, cancellation-test coverage gap, and Stores source-contract findings were preserved in `reports/PRODUCT_LOGISTICS_MAIN_BRANCH_RECONCILIATION_2026-11-30.md`. The cited `orders/models.py`, `orders/tests.py`, `orders/services.py`, `stores/models.py`, `stores/services.py`, and `orders/views.py` source snapshots were checked against the active branch; the cited key blobs match. No merge, cherry-pick, application-code change, test, migration, or deployment was performed. The active feature branch remains the continuation source; do not merge `main` solely to import those historical documentation commits.
