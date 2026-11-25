# F1 — Architecture Amendment 001
## Signed Product Create Production Path

**Status:** Approved by architect  
**Date:** 2026-11-25  
**Base branch:** `feature/f1-provisioning-installer`  
**Base implementation commit:** `f61a9cf78a746f44bd93523ea3a82789b25ca1f5`

### Purpose

This amendment records the architectural decisions approved after the independent read-only audit of the F1 provisioning/production-path implementation.

The frozen F1 design document remains historically intact. This amendment is authoritative for the decisions listed below and must be used as the implementation baseline for subsequent F1 work.

No existing frozen decision is reopened unless explicitly stated here.

---

## A-001 — Runtime API boundary

**Decision:** Select **Option B** for D-F1-14.

The production Runtime API shall expose a **single authoritative signed-command entry point**:

`consume_signed_command(envelope_bytes, signature_bytes)`

The Runtime adapter shall not hold domain locks while Python constructs/signs the envelope.

Any preflight performed by the application layer is non-locking/read-only and is advisory only. The final `consume_signed_command` path is authoritative and shall revalidate the current authorization/scope under the approved Global Lock Order before applying the command.

### Consequences

- Runtime receives only the final consume EXECUTE privilege.
- `lock_product_create_authority` shall not remain a Runtime API dependency.
- The consume function must perform the final authoritative authorization checks.
- Scope/authority changes between preflight and consume are handled by the authoritative consume transaction.
- Lock duration during Python signing is removed.

This decision supersedes the previous open choice in D-F1-14.

---

## A-002 — Replay authorization target

**Decision:** For replay, authorization is evaluated against the **Category recorded in the original command ledger**, not the Product's current Category.

Replay remains subject to RP-2:

1. The fresh signed envelope authenticates the actor and command identity.
2. The original command ledger is located by stable `command_id`.
3. The semantic request identity must match the original ledger record.
4. Current authorization is re-evaluated for the recorded Category.
5. Revoked authorization results in the same generic authorization failure and does not disclose the prior outcome.
6. Replay creates no new Product, ledger effect, or commercial side effect.

This preserves the semantic identity of the original command even if the Product has subsequently been transferred to another Category.

---

## A-003 — Installer and trigger contract

**Decision:** Preserve the existing strict Installer/Trigger contract.

The current design principle remains:

- provisioning is versioned and performed by the SQL Installer, not Django migrations;
- protected function evolution is Installer-owned;
- no temporary ownership transfer to `pinmarket_owner`;
- trigger security attributes and ownership are verified fail-closed;
- migration files remain the source of truth for the existing trigger body unless a separately versioned Installer change explicitly changes that contract;
- no silent repair or privilege drift correction is permitted.

No new migration mechanism is introduced by this amendment.

---

## A-004 — P3 authorization lock-order correction

**Decision:** Implement **I-1** before feature-flag activation.

The existing P3 path in `authorization.py`, especially `revoke_catalog_role`, shall be brought into compliance with CL-1..CL-7 and the approved Global Lock Order.

The correction must eliminate the identified self-revoke/authority-target lock-order inversion and preserve the global ascending assignment-lock rule.

### Required proof

The implementation is not complete merely because the code has been changed. The following must be demonstrated before feature-flag activation:

- two-connection concurrency test for the identified P3/F1 deadlock pattern;
- assignment locks acquired in the approved deterministic order;
- self-revoke remains supported;
- no regression in existing authorization behavior;
- PostgreSQL CI is green.

---

## A-005 — Self-revoke

**Decision:** Self-revoke remains **allowed**.

It shall not be disabled merely to avoid the P3 deadlock.

The implementation must instead enforce the approved lock ordering so that self-revoke cannot create the previously identified lock inversion.

This confirms D-F1-25 with the safe-lock-order condition.

---

## A-006 — Timeout values

**Decision:** Do **not** hard-code arbitrary timeout values as an architectural assumption.

`lock_timeout` and `idle_in_transaction_session_timeout` shall be selected after the relevant LCK measurements/tests are completed.

The selected values must be:

- explicitly documented;
- appropriate for the actual transaction/lock profile;
- covered by CI or staging evidence;
- applied consistently with the signed-command production path.

D-F1-22 therefore remains an implementation-measurement gate rather than an unverified numeric assumption.

---

## A-007 — Implementation order

The following order is authoritative unless a later approved amendment changes it:

1. Record this amendment.
2. Execute real-schema contract tests that do not require the final signed-command path.
3. Implement/version the production key-management Installer components.
4. Implement/version the semantic command/nonce/outcome ledgers.
5. Implement `verify_and_parse` and `consume_signed_command` against the real schema, including RP-2.
6. Implement I-1 P3 lock-order correction and concurrency proof.
7. Integrate the Django adapter using the single Runtime consume API and stable caller-supplied `command_id`.
8. Tighten Runtime EXECUTE privileges to the final single API and perform the privilege census.
9. Perform staging validation and secret-management review.
10. Perform D4 Runtime INSERT revocation only as the final controlled step, with a separately tested rollback path and explicit approval.

No feature flag shall be enabled before the P3 concurrency gate and the other required production-path gates have passed.

---

## A-008 — Stable command_id

The implementation shall preserve the already-frozen D3 contract:

- `command_id` is caller-supplied and stable across retries/recovery;
- the adapter must not generate a fresh `command_id` for each invocation of the signed path;
- nonce remains fresh per attempt;
- automatic retry is not introduced in phase 1;
- same `command_id` + same semantic request replays the existing command;
- same `command_id` + different semantic request is rejected;
- concurrent reuse of the same `command_id` produces at most one commercial effect.

This amendment does not reopen D3.

---

## A-009 — Semantic digest

The already-frozen D-F1-6 contract remains unchanged and is mandatory for implementation:

`request_digest` is computed from the canonical semantic request containing:

- operation code;
- actor type;
- actor ID;
- target type;
- target ID;
- payload schema version;
- payload.

It excludes:

- scope;
- nonce;
- issued-at;
- expires-at;
- key ID.

Fresh signatures/nonces/timestamps for the same semantic command therefore must not create a different semantic request identity.

---

## A-010 — Authority of this amendment

For implementation decisions covered above, this amendment is authoritative over earlier **open/proposed** alternatives in the F1 design document.

The original frozen design document is not rewritten merely to erase historical alternatives. Any future change to these decisions requires a subsequent numbered amendment.

**Design history rule:** Frozen documents remain immutable except through explicit errata/amendment process.

---

## Approval record

Approved by the architect on 2026-11-25.

Approved decisions:

- D-F1-14 → **Option B / single Runtime consume API**
- D-F1-21 → **recorded Category for replay authorization**
- D-F1-13/15 → **preserve Installer/Trigger contract**
- D-F1-23 / I-1 → **P3 lock-order correction required before feature flag**
- D-F1-25 → **self-revoke remains allowed**
- D-F1-22 → **timeout values determined from measurement/evidence**

No production code, SQL, migration, privilege, role, or feature-flag change is authorized by this document alone; implementation must follow the staged gates above.
