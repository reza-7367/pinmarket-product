# PinMarket — Signed Product Category Transfer Operation v1

**Status:** Disposable PostgreSQL proof contract; production integration remains gated  
**Branch:** `architecture/reconciliation-v3.2`  
**Baseline:** `Product.category` identity authority, transfer aggregate/decisions, append-only assignment history, Ed25519 exact-byte verifier, replay ledger, and paired Audit/Outbox role-mutation proof.

## 1. Purpose and boundary

This contract defines the next signed operation for the existing Product Category Transfer aggregate. It does not enable a production write path, change Django models, or authorize a migration against a user database.

The current code contains the transfer aggregate models, PostgreSQL guards, and read-only lock/leaf helpers, but no production Django service for SUBMIT, reviewer DECISION, or APPLY. Under the intended least-privilege Runtime identity, transfer/decision inserts are blocked because the database guards require the trusted owner/verifier context. Approval would only change aggregate status to `APPROVED`; it must not change `Product.category`. All three write operations must be signed and verified before the feature is usable.

The first implementation increment is a disposable PostgreSQL 18 proof using synthetic Category, Product, transfer, decision, authority, Audit, and Outbox rows. It must use the existing fixed `consume_signed_command(envelope_bytes, signature_bytes)` API and the already-proven Ed25519/key-lifecycle/replay infrastructure. It must not use a second verifier API or caller-settable GUC.

## 2. Operation registry extension

Add proof operation `CATEGORY_TRANSFER_APPLY` with operation code **6**. Existing operation codes 1–5 are immutable and must not be renumbered.

The outer v1 envelope must bind:

- actor type `USER` and actor ID equal to the transfer submitter;
- target type `PRODUCT` and target ID equal to the transfer's Product;
- scope type `CATEGORY` and scope ID equal to the immutable source Category;
- operation `CATEGORY_TRANSFER_APPLY`;
- command ID, globally unique nonce, key ID, issue/expiry timestamps, schema version, and exact signed payload bytes.

The operation-specific payload is a closed binary v1 structure in network byte order:

| Field | Encoding | Meaning |
|---|---|---|
| transfer_id | u64 | Exact approved transfer aggregate |
| product_id | u64 | Expected Product identity |
| source_category_id | u64 | Expected current/source Category |
| target_category_id | u64 | Approved destination Category |
| source_decision_id | u64 | Exact SOURCE approval row |
| target_decision_id | u64 | Exact TARGET approval row |
| source_authority_assignment_id | u64 | Exact authority Assignment captured by SOURCE decision |
| target_authority_assignment_id | u64 | Exact authority Assignment captured by TARGET decision |
| correlation_id | 16-byte non-zero UUID | Shared Audit/Outbox correlation identity |
| reason_length | u16 | UTF-8 reason length, 1..512 bytes |
| reason | exact UTF-8 bytes | Must equal the immutable transfer request reason |

No optional fields, padding, coercion, unknown values, trailing bytes, or duplicate representations are allowed. IDs are positive signed-bigint values. Reason text is trimmed, NUL-free, strict UTF-8, and Unicode NFC. The parser must reject malformed or noncanonical payloads. The command ID is the event ID for the single committed transfer event; this avoids a second caller-supplied event identity.

The signed envelope and payload must agree exactly:
- envelope target = `("PRODUCT", product_id)`;
- envelope scope = `("CATEGORY", source_category_id)`;
- envelope actor = transfer.submitted_by_id;
- payload Product/source/target IDs = immutable transfer aggregate values.

### 2.1 Full lifecycle operation map

The complete transfer lifecycle requires three distinct signed operations. Operation 6 is the only one implemented in the current disposable proof; operations 7 and 8 are the next implementation gates.

| Operation | Code | Purpose | Envelope target/scope | Event |
|---|---:|---|---|---|
| `CATEGORY_TRANSFER_APPLY` | 6 | Commit an already APPROVED transfer | PRODUCT / source CATEGORY | `PRODUCT_CATEGORY_TRANSFER_COMMITTED` |
| `CATEGORY_TRANSFER_SUBMIT` | 7 | Create a new SUBMITTED transfer request | PRODUCT / source CATEGORY | `PRODUCT_CATEGORY_TRANSFER_SUBMITTED` |
| `CATEGORY_TRANSFER_DECIDE` | 8 | Record one SOURCE/TARGET APPROVE or REJECT decision | PRODUCT / side-specific CATEGORY | Side approval or transfer rejection event |

Existing operation codes 1–6 are immutable. Codes 7 and 8 are reserved for these exact operations and must not be reused for generic writes.

### 2.2 SUBMIT payload v1 — operation code 7

Closed binary structure, network byte order:

| Field | Encoding | Meaning |
|---|---|---|
| transfer_id | u64 | PK reserved from the transfer sequence before signing |
| product_id | u64 | Product identity |
| source_category_id | u64 | Expected current Product Category |
| target_category_id | u64 | New destination Category |
| correlation_id | 16-byte non-zero UUID | Shared Audit/Outbox correlation identity |
| reason_length | u16 | UTF-8 reason length, 1..512 bytes |
| reason | exact UTF-8 bytes | Trimmed, NUL-free, NFC request reason |

The envelope actor is the submitter; its target is PRODUCT/product_id and its scope is CATEGORY/source_category_id. The application reserves transfer_id with `nextval` on the model's BigAutoField sequence before signing (sequence gaps are acceptable); the verifier inserts that exact PK and sets `operation_id = command_id`, making the signed command the request's idempotency identity. The submit event uses `catalog.product_category_transfer.submitted.v1`, aggregate `catalog.productcategorytransfer`, and the closed registry payload `transfer_request_id, product_id, source_category_id, target_category_id, required_approvals`.

SUBMIT must lock Category identities in ascending PK order, then Product, then every active source-scope or permitted GLOBAL `catalog.edit_draft` Assignment in ascending PK order, then the submitter User row. The existing database insert guard must independently revalidate Product source, target published leaf, source-pointer integrity, active submitter, and current edit permission.

### 2.3 DECIDE payload v1 — operation code 8

Closed binary structure, network byte order:

| Field | Encoding | Meaning |
|---|---|---|
| decision_id | u64 | PK reserved from the decision sequence before signing |
| transfer_id | u64 | Exact transfer request |
| product_id | u64 | Expected Product identity |
| source_category_id | u64 | Immutable source Category |
| target_category_id | u64 | Immutable target Category |
| side | u8 | 1 SOURCE, 2 TARGET |
| decision | u8 | 1 APPROVE, 2 REJECT |
| authority_assignment_id | u64 | Exact active reviewer authority Assignment |
| authority_scope_id | u64 | Exact CatalogScope PK captured by the decision |
| correlation_id | 16-byte non-zero UUID | Shared Audit/Outbox correlation identity |
| comment_length | u16 | UTF-8 comment length, 0..512 bytes |
| comment | exact UTF-8 bytes | Empty or trimmed, NUL-free, NFC comment |

The envelope actor is the reviewer; target is PRODUCT/product_id; scope is CATEGORY/source_category_id for SOURCE or CATEGORY/target_category_id for TARGET. The application reserves decision_id with `nextval` on the decision BigAutoField sequence before signing (sequence gaps are acceptable); the verifier inserts that exact PK and appends the corresponding event in the same transaction. The decision's `authority_scope_id` is the CatalogScope row ID, not the Category identity ID.

- SOURCE + APPROVE emits `PRODUCT_CATEGORY_TRANSFER_SOURCE_APPROVED` / `catalog.product_category_transfer.source_approved.v1`.
- TARGET + APPROVE emits `PRODUCT_CATEGORY_TRANSFER_TARGET_APPROVED` / `catalog.product_category_transfer.target_approved.v1`.
- Either side + REJECT emits `PRODUCT_CATEGORY_TRANSFER_REJECTED` / `catalog.product_category_transfer.rejected.v1`.

DECIDE must lock Category identities → Product → transfer → existing decisions → exact reviewer Assignment(s) in sorted PK order → reviewer/submitter User rows in sorted ID order. It must revalidate exact side authority, active reviewer, `catalog.permission_manage`, reviewer != submitter, and reviewer distinctness. The existing PostgreSQL decision triggers remain an independent guard; the second APPROVE must revalidate both authorities under locks before the aggregate can become APPROVED. A REJECT is terminal and never changes Product.category.

## 3. Authorization and domain revalidation

The verifier must re-read authoritative database rows. It must not trust signed IDs as proof that the referenced rows are valid.

Before applying, require all of the following:

1. Transfer exists, is `APPROVED`, and is not already `COMMITTED`.
2. Transfer Product/source/target IDs match the signed payload exactly and source differs from target.
3. Product currently belongs to the source Category. A stale source fails closed; it must never overwrite a newer Category assignment.
4. Actor is active, equals the transfer submitter, and still has effective `catalog.edit_draft` authority in the source Category scope or an allowed GLOBAL scope (the current submission guard permits either); it never substitutes for either side's exact approval.
5. The exact SOURCE and TARGET decision rows belong to this transfer, have the expected side, and are both `APPROVE`.
6. The two decisions have distinct reviewers; neither reviewer is the submitter.
7. Each decision references the exact signed authority Assignment ID and a CATEGORY Scope whose Category identity is exactly the corresponding source or target Category.
8. Both authority Assignments are active `CATALOG_ADMIN` assignments; both reviewers are active users; `catalog.permission_manage` is currently granted to `CATALOG_ADMIN`.
9. The target Category remains a valid current published leaf. The source Category must remain a valid identity; if it has a current published pointer, that pointer must satisfy the existing fail-closed published-leaf predicate. A draft-only source identity without a published pointer remains eligible as the source, matching the current aggregate's intentional draft-only Product support.
10. The request reason equals the signed payload reason. Historical ProductRevision pins are not rewritten.

Any failed check aborts the entire transaction, including replay reservation.

## 4. Lock order and concurrency contract

The global lock order is:

**Signing-key row (held by the envelope verifier) → Category identities (source and target ascending PK) → Product identity → transfer aggregate → exact decision rows → reviewer and submitter-authority Assignment rows (all ascending PK) → relevant user rows (ascending user ID).**

The verifier must:

- lock both Category identities in sorted order before any Product lock;
- lock Product and re-read `Product.category_id`;
- lock the transfer aggregate and exact decision rows;
- lock both reviewer authority Assignments and every active submitter Assignment that grants source-scope edit authority in one sorted PK order; revalidate active state, role, scope, and permission;
- lock reviewer/submitter user rows in sorted order and revalidate active state;
- re-evaluate target published-leaf validity and source current-pointer integrity/eligibility while the Category identity locks are held;
- avoid acquiring CategoryRevision locks after Product locks;
- retain all locks through domain mutation, assignment-history insert, Audit/Outbox append, and replay outcome commit.

Concurrent ProductRevision creation continues to use BrandRevision → Product ordering and must not acquire Category identity locks after Product. Category transfer must not reverse that ordering.

## 5. Atomic mutation and durable effects

On success, one transaction performs exactly:

1. `Product.category_id: source → target`;
2. one append-only Product Category assignment-history row with type `TRANSFER`, exact source/target, transfer ID, actor, and event ID (the signed command ID);
3. transfer status transition `APPROVED → COMMITTED` and `committed_at` assignment;
4. one immutable Catalog Audit row;
5. one immutable Catalog Outbox row paired by the same event ID;
6. one durable replay outcome referencing that event.

The event action/type pair is:

- action: `PRODUCT_CATEGORY_TRANSFER_COMMITTED`
- event type: `catalog.product_category_transfer.committed.v1`
- aggregate: `catalog.productcategorytransfer`
- aggregate ID: transfer request ID (the Product ID remains an explicit payload field)
- revision: none (ProductRevision history is unchanged)

The exact registry payload must include transfer request ID, Product ID, source/target Category IDs, both decision IDs, both authority Assignment IDs, submitter user ID, source/target reviewer user IDs, and assignment-history ID. The common Outbox envelope carries event ID, correlation ID, and schema version. It must not contain arbitrary caller JSON.

If any step fails—including assignment-history insert, transfer status update, Audit insert, Outbox insert, or replay outcome insert—everything rolls back. No partial Product category change or event is permitted.

## 6. Idempotency and rejection behavior

- Exact retry of the same still-valid signed envelope returns the original durable outcome without repeating any domain write or event.
- Reuse of command ID with different bytes is a hard conflict.
- Reuse of nonce with another command is a hard replay rejection.
- A new command ID targeting an already COMMITTED transfer is rejected; it must not create another history or event.
- Expired or revoked-key envelopes are rejected even if their command ID already exists.
- A failed authorization/domain operation leaves no committed command, nonce, outcome, assignment history, Audit, or Outbox row.
- Two independent concurrent apply attempts for one transfer may commit at most one mutation/event. The losing attempt must fail or return the exact same replay outcome only when it is the same signed command.

## 7. Disposable PostgreSQL proof acceptance

The proof must run only in the isolated PostgreSQL 18 / pinned pgsodium CI environment. It must demonstrate:

- valid approved transfer commits exactly one Product category change, history row, Audit row, Outbox row, and replay outcome;
- malformed payloads, mismatched envelope/payload IDs, wrong actor, wrong target/scope, non-approved transfer, stale Product source, non-leaf Category, invalid/missing decisions, same reviewer, submitter-as-reviewer, wrong/revoked authority, inactive user, and permission revocation are rejected;
- assignment-history, Audit, Outbox, and outcome failure injection rolls back all preceding writes;
- exact retry, command conflict, nonce reuse, expired envelope, and revoked signing key are handled fail-closed;
- two independent PostgreSQL sessions racing the same command produce one mutation and one replay response;
- two independent commands racing the same transfer produce at most one committed transfer;
- Runtime can execute only the fixed consume API and cannot read/write fixture tables, replay ledgers, key registry, Audit, Outbox, or invoke internal verifier/mutation helpers;
- owner-only assertions verify the exact final row counts and referential/event linkage.

The synthetic proof is not production acceptance. The current passing increment covers operation 6 APPLY only. Before any transfer lifecycle can be exposed, separate signed SUBMIT (7) and DECIDE (8) operations must be implemented and tested, then all three must be mapped to the actual Django Catalog tables, signer adapter, database roles/grants, event registry, and real Django services. Production schema changes, migration/cutover, key provisioning, and deployment remain separate approvals.

## 8. Explicit non-goals

This operation does not:
- apply Category transfer through ordinary Django ORM or a caller-settable PostgreSQL GUC;
- alter old ProductRevision or CategoryRevision rows;
- clone, revoke, or move Catalog Scope/RoleAssignment records;
- expose transfer submission or reviewer decisions through unsigned ORM writes;
- create a generic arbitrary Audit/Outbox append operation;
- introduce an Outbox dispatcher or grant Runtime delivery-state DML;
- authorize a real database migration, backfill, merge, or deployment.


## 9. Proof status update — 2026-11-22

Operation 6 APPLY passed the disposable PostgreSQL 18 / pgsodium 3.1.11 CI proof in run `44949613392` on commit `84bada1aeecacf1b5cf963bbc2bbe9ea001c43e1`. This includes registry-aligned Audit/Outbox action, event type, and aggregate, plus atomic mutation, replay, rollback, concurrency, and submitter/reviewer authority revocation checks.

The proof harness's `audit_event_id` helper column is a disposable assertion aid. The production `CatalogOutboxEvent` model has no such column; production pairing is by the shared event_id and the `audit_event_id` value inside the canonical Outbox JSON envelope.

Operations 7 and 8 remain unimplemented. No production Django write path is enabled.
