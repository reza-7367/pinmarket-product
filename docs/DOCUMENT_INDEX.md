# PinMarket Product Catalog — Document Index

**Repository:** `reza-7367/pinmarket-product`  
**Authoritative continuation branch:** `feature/f1-provisioning-installer`  
**Purpose:** First navigation point for every new ChatGPT conversation and every contributor.

Read all eight core documents at the top level of this directory at the start of a new project conversation. Then follow the specialist links relevant to the task.

## Core documents — read at the start of every chat

| Order | Document | Authority and purpose |
|---:|---|---|
| 1 | [Document Index](DOCUMENT_INDEX.md) | This navigation map; use it to find specialist documents |
| 2 | [Project README](PROJECT_README.md) | Product purpose, boundaries, and high-level orientation |
| 3 | [Product Roadmap](PRODUCT_ROADMAP.md) | Canonical stage sequence, completed work, blockers, and next authorized action |
| 4 | [Project Architecture](PROJECT_ARCHITECTURE.md) | High-level domain architecture and links to detailed contracts |
| 5 | [Product Decisions](PRODUCT_DECISIONS.md) | Index of approved decisions; detailed decision records remain authoritative |
| 6 | [Open Decisions](OPEN_DECISIONS.md) | Unresolved decisions, acceptance gates, dependencies, and stop lines |
| 7 | [Project State](PROJECT_STATE.md) | Latest verified branch/commit, current stage, blockers, and next action |
| 8 | [Development Guidelines](DEVELOPMENT_GUIDELINES.md) | Engineering, testing, documentation, and change rules |

**Collaboration contract:** Read [`CHATGPT_WORKING_AGREEMENT.md`](../CHATGPT_WORKING_AGREEMENT.md) in the repository root before these documents.

## Specialist document areas

| Folder | Contents | When to read |
|---|---|---|
| [design/](design/) | Architecture, domain boundaries, schemas, security, governance, and technical contracts | Before any design or implementation touching the relevant contract |
| [decisions/](decisions/) | Approved decision register and detailed owner-approved decisions | Before proposing or changing product/architecture behavior |
| [status/](status/) | Implementation status, evidence checkpoints, and project handoffs | Before continuing an implementation stage |
| [reports/](reports/) | Audits, test evidence, migration assessments, and reconciliation reports | When the current state or a gate depends on prior evidence |
| [runbooks/](runbooks/) | Installation, preflight, recovery, verification, and operational procedures | Before the corresponding operational activity |
| [archive/](archive/) | Superseded or historical documents retained for provenance | For historical context only; never treat as current execution authority unless explicitly reinstated |

## Authority and precedence

When sources conflict, do not choose a document merely because it has a newer date. Reconcile authority and evidence in this order:

1. Explicit owner-approved decisions and their detailed records in `decisions/`.
2. The latest approved, narrowly scoped technical contract or amendment in `design/`.
3. The current high-level architecture in [PROJECT_ARCHITECTURE.md](PROJECT_ARCHITECTURE.md) and its linked detailed baseline.
4. The latest implementation and test/migration evidence in `status/` and `reports/`.
5. The roadmap and state snapshot for sequencing and current navigation.
6. Historical or archived material as provenance only.

The roadmap controls sequencing, not product authority. The state file is a snapshot, not a replacement for source evidence. The decision index is not a replacement for detailed decision records.

## Current canonical project records

- [Master roadmap](PRODUCT_ROADMAP.md)
- [Current project state](PROJECT_STATE.md)
- [Approved decision register](decisions/CATALOG_COMMERCE_DECISION_REGISTER.md)
- [Implementation status ledger](status/CATALOG_IMPLEMENTATION_STATUS.md)
- [Current project handoff](status/CATALOG_PROJECT_HANDOFF.md)
- [C8.1 final gate disposition](reports/CATALOG_C8_1_FINAL_GATE_DISPOSITION_2026-12-05.md)
- [Post-0050 evidence reconciliation](reports/CATALOG_C8_1_POST_0050_EVIDENCE_2026-12-06.md)
- [Post-0050 lock-graph inventory](reports/CATALOG_C8_1_POST_0050_LOCK_GRAPH_INVENTORY_2026-12-06.md)
- [Lock-order reconciliation plan](design/CATALOG_LOCK_ORDER_RECONCILIATION_PLAN_V1.md)
- [Lock-order schedule coverage](reports/CATALOG_LOCK_ORDER_SCHEDULE_COVERAGE_2026-12-05.md)
- [Product–Logistics main-branch reconciliation (historical source findings and branch disposition)](reports/PRODUCT_LOGISTICS_MAIN_BRANCH_RECONCILIATION_2026-11-30.md)

## Maintenance rules

- Add every new document to this index in the same documentation batch that creates it.
- Update the purpose/status/authority here when a document is superseded, moved, or archived.
- Keep the top-level `docs/` core set small; specialist details belong in the existing subfolders.
- Do not delete historical evidence to make the index look cleaner. Mark it historical or superseded and preserve its provenance.
- If a link cannot be verified, mark it unresolved rather than inventing a destination.
