# PinMarket Product Catalog — Approved Product Decisions

**Purpose:** Entry point to approved product and architecture decisions. The detailed records linked below remain authoritative; this file is an index and concise summary, not a replacement for them.

## 1. Primary decision register

The consolidated [Catalog / Commerce / Inventory Decision Register](decisions/CATALOG_COMMERCE_DECISION_REGISTER.md) is the primary index of approved Catalog and Commerce decisions, including DM-065 through DM-076 and the later binding amendments.

Read the relevant detailed decision record before changing behavior. A later date alone does not supersede an earlier decision; supersession must be explicit and scoped.

## 2. Current binding domain decisions

| Decision | Approved outcome | Authoritative record |
|---|---|---|
| DM-117 | Inventory is an independent bounded context and dedicated Django app, separate from Commerce. The decision does not authorize migration/cutover of transitional Commerce models. | [DM-117](decisions/DM-117_INVENTORY_INDEPENDENT_DOMAIN_DECISION.md) |
| DM-118 | Catalog owns canonical Variant SaleUnit; Measurement owns generic dimensions/units/conversion; Commerce and Inventory consume the Catalog contract. The ownership migrations and focused populated-data proof are implemented. | [DM-118](decisions/DM-118_CATALOG_OWNED_SALEUNIT_DECISION.md) |
| DM-065–DM-076 | Catalog identity, taxonomy, typed attributes, revisions, packages, GTIN, publication, and Catalog/Commerce separation. Apply later scoped amendments DM-117/DM-118 where they supersede earlier ownership language. | [Decision register](decisions/CATALOG_COMMERCE_DECISION_REGISTER.md) |
| DQ-10-B | Protected Catalog/Measurement writes use typed, operation-specific SECURITY DEFINER coordinators and signed operations; Runtime must not receive broad table UPDATE grants as a shortcut. | [Decision register](decisions/CATALOG_COMMERCE_DECISION_REGISTER.md) and [lock-order plan](design/CATALOG_LOCK_ORDER_RECONCILIATION_PLAN_V1.md) |

## 3. Shared Retail and Wholesale requirement

Owner-confirmed requirement: Retail B2C and Wholesale B2B use the same Catalog, Commerce, and Inventory domains. Market-specific offers, pricing, quantity thresholds, package multiples, and B2B relationship/contract terms belong within the shared Commerce domain. The exact wholesale party identity and offer aggregate remain open design work; see [OPEN_DECISIONS.md](OPEN_DECISIONS.md).

## 4. Decision authority

- Owner-approved decision records define product and architecture authority.
- The decision register summarizes and links; it does not override detailed approved contracts.
- Technical proposals, audits, and synthetic proofs do not become owner-approved product decisions by themselves.
- If a conflict or missing approval is found, stop at that decision gate and report the evidence and consequences.

## 5. Historical-status caution

Some older paragraphs in the consolidated register preserve decision-time status and are superseded by later implementation addenda. In particular, use the current [implementation status](status/CATALOG_IMPLEMENTATION_STATUS.md), [document index](DOCUMENT_INDEX.md), and dated reconciliation addenda when interpreting DM-118 implementation status. Do not repeat the completed SaleUnit migration audit without a relevant new defect or change.
