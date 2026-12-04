# PinMarket — Ed25519 Key Lifecycle and Replay Proof Contract v1

**Status:** Disposable PostgreSQL proof contract — implementation in progress; production acceptance incomplete  
**Branch:** `architecture/reconciliation-v3.2`  
**Date:** 2026-11-21  
**Depends on:** `CATALOG_SIGNED_WRITE_CRYPTOGRAPHIC_DESIGN_REVIEW_v1.md`, `POSTGRES_PRIVILEGED_WRITE_BOUNDARY_DECISION_v2.md`

## 1. Scope and safety

This contract extends the passing canonical-envelope and exact-byte Ed25519 verifier proof. It is limited to disposable CI PostgreSQL. It does not authorize Django integration, production schema/grants/credentials, any migration against a user database, deployment, merge, or a readiness transition.

The selected trust boundary remains Option A from `POSTGRES_PRIVILEGED_WRITE_BOUNDARY_DECISION_v2.md`: Runtime may call only fixed signed verifier APIs; Runtime cannot directly read or mutate the verifier registry, replay ledger, or protected governance tables. Private signing keys remain outside PostgreSQL. Full Django-process/host compromise remains outside the current threat model.

## 2. Public-key registry

Each key row contains immutable `key_id`, algorithm, 32-byte Ed25519 public key, lifecycle status, validity timestamps, and provenance metadata. The database stores public keys only.

Allowed states and transitions:

| From | To | Meaning |
|---|---|---|
| PENDING | ACTIVE | Owner activates a provisioned and independently checked public key |
| PENDING | REVOKED | Owner rejects or withdraws a key before activation |
| ACTIVE | RETIRING | Owner ends signing eligibility while preserving bounded verification overlap |
| ACTIVE | REVOKED | Emergency immediate rejection |
| RETIRING | REVOKED | Emergency immediate rejection |

No transition returns a key to PENDING or ACTIVE. RETIRING is terminal except for REVOKED. Key identity, algorithm, and public-key bytes are immutable after insertion. Rows are never deleted or reused for a different key. Runtime has no registry SELECT/DML or lifecycle-function EXECUTE privilege.

A key is provisioned as PENDING. Activation sets `not_before` and makes it eligible for verification only from that instant. Rotation activates the replacement key and marks the old ACTIVE key RETIRING with one database-generated `retired_at` instant. Signing policy outside PostgreSQL must select exactly one designated ACTIVE key; RETIRING keys are verification-only. The overlap is bounded by the old key's `not_after`.

Verification rules (all fail closed):

- PENDING: reject.
- ACTIVE: accept only if `not_before <= issued_at`, `not_after > database_now`, and the command is otherwise time-valid.
- RETIRING: accept only if `issued_at <= retired_at`, `not_before <= issued_at`, and `not_after > database_now`.
- REVOKED or any non-NULL `revoked_at`: reject immediately, regardless of envelope timestamps.
- Unknown key, unsupported algorithm, malformed public key, missing required timestamp, contradictory status/timestamp fields, or invalid interval: reject.
- A retiring key cannot sign new commands after `retired_at`; a signature created earlier can verify during the overlap only until `not_after`.

## 3. Database-time contract

The verifier uses a single `clock_timestamp()` wall-clock sample per verification attempt. It must not use transaction-start `now()`/ `CURRENT_TIMESTAMP` for validity decisions in a potentially long-running transaction.

Candidate v1 clock skew is fixed at **30 seconds** and applies only to a slightly future `issued_at`:

- `issued_at <= database_now + 30 seconds` (inclusive upper edge);
- `issued_at >= key.not_before` (inclusive lower edge);
- `expires_at > database_now` (exclusive expiry edge);
- `expires_at > issued_at`;
- `expires_at - issued_at <= 300,000,000 microseconds`;
- `key.not_after > database_now` (exclusive key-expiry edge);
- for RETIRING, `issued_at <= retired_at` (inclusive cutoff);
- any revocation timestamp overrides every other condition.

Use exact numeric microsecond conversion from the database clock; do not round through floating-point. Test each boundary at one microsecond before, exactly at, and one microsecond after where applicable. The 30-second allowance does not extend key validity or envelope expiry.

## 4. Command identity, nonce, and replay semantics

- `command_id` is globally unique across all keys and operation types.
- `nonce` is globally unique across all keys and operation types; it is not scoped by key ID.
- Store SHA-256 of the exact original envelope bytes. Never hash a reserialized parsed object.
- The replay ledger is append-only for the retention period and is writable only inside the verifier's protected transaction.
- First valid use reserves both command ID and nonce. A uniqueness conflict is resolved by reading the existing command record under the same transaction/locking discipline.
- Same command ID + same exact-envelope digest is an idempotent retry candidate and must return the already committed durable outcome reference without executing the mutation again. The caller must still pass current cryptographic/key/time verification; an expired or revoked-key envelope is rejected rather than replayed as a success.
- Same command ID + different digest is a hard conflict.
- Same nonce with a different command ID is a hard replay rejection, even if the signing key differs.
- A command ID found with the same digest but an inconsistent nonce/key/operation record is treated as ledger corruption and fails closed.
- A duplicate nonce must never be interpreted as a second valid command.
- A reservation, protected mutation, Audit append, Outbox append, and durable outcome reference commit or roll back together. No autonomous commit or separate reservation transaction is permitted.
- A failed authorization/domain mutation leaves no committed replay reservation.
- Independent concurrent submissions of the same command or nonce may produce at most one mutation, enforced by database unique constraints and transactional conflict handling, not an application-only pre-check.

The durable outcome reference is opaque and immutable (for example, operation result type plus aggregate identifier and event identifier). This proof increment may use a synthetic outcome row; it must not claim production operation semantics.

## 5. Retention and cleanup

Do not delete a replay record before the associated envelope's `expires_at` plus the 30-second clock-skew allowance and a separately configured operational safety margin. The proof uses a conservative one-hour safety margin after expiry. Command-outcome retention is a separate domain/audit retention decision and must not be shortened merely to reclaim nonce rows.

Cleanup must be owner-controlled, bounded, observable, and unable to reopen a replay window. It may remove expired nonce material only after the minimum retention horizon, while preserving a durable command-ID/digest tombstone for the separately approved idempotency/audit retention period. No cleanup job is part of the first lifecycle proof.

## 6. Proof increments and acceptance

### Increment A — key lifecycle and time validity

1. Replace the single fixture key with a multi-key verifier-owned registry.
2. Prove PENDING/ACTIVE/RETIRING/REVOKED acceptance and rejection.
3. Prove owner-only state transitions, immutable key material, no delete/reuse, and Runtime denial of registry access and lifecycle changes.
4. Prove rotation overlap and retiring-key issue-time cutoff.
5. Prove database-clock future-issued, not-before, expiry, not-after, and revocation boundaries.

### Increment B — replay and idempotency

1. Add globally unique command-ID and nonce constraints plus exact-envelope SHA-256.
2. Implement the durable idempotent retry/conflict contract.
3. Prove rollback of replay reservation when the protected operation fails.
4. Race duplicate command IDs and duplicate nonces using at least two independent PostgreSQL connections.
5. Race protected consumption against key revocation in both lock orderings: consume-first must hold the key row lock through commit and make revocation wait; revoke-first must make the waiting consume re-read the revoked state and reject.
6. Prove one and only one mutation/outcome is committed and no partial Audit/Outbox state survives failures.

### Increment C — signed Catalog role mutation

A disposable end-to-end role-governance proof is now implemented and passing for ROLE_GRANT and ROLE_REVOKE. It connects the exact-byte verifier and replay API to current PostgreSQL authorization, protected assignment mutation, paired Audit/Outbox appends, and the durable outcome reference in one transaction.

Remaining gates are the generic AUDIT_OUTBOX_APPEND operation-specific schema/implementation, any additional signed domain operations, retention cleanup, production schema/privilege integration, and signer/application integration. The passing role proof does not authorize production use.

A successful lifecycle/replay proof is not production acceptance. The application signer, Django authorization, full protected-write set, operational key custody, backup/recovery, monitoring, and deployment review remain separate gates.

## 7. Disposable replay proof implementation

The current proof increment adds verifier-owned command, nonce, and synthetic outcome ledgers. The Runtime role receives only EXECUTE on `consume_signed_command(envelope_bytes, signature_bytes)`; it cannot read or mutate the ledgers. The verifier:

1. Re-verifies the exact signed envelope and key/time eligibility on every submission, including retries.
2. Locks the selected public-key row `FOR SHARE` through the enclosing transaction so a concurrent retirement/revocation cannot race between verification and protected consumption.
3. Computes SHA-256 over the exact original envelope bytes.
4. Inserts the command identity and nonce under database unique constraints.
5. Returns the prior immutable outcome reference only for a matching command ID, digest, nonce, key ID, and operation, with a matching durable outcome row.
6. Rejects a command-ID conflict or globally reused nonce.
7. Creates the synthetic outcome in the same transaction; a simulated domain failure raises and rolls back command, nonce, and outcome rows together.

The disposable CI proof includes two independent PostgreSQL sessions racing the same command and two distinct commands racing the same nonce. It also exercises both consume-versus-revocation lock orderings and proves that a revoked key cannot be used for a retry or a new command after revocation commits.

**Verified disposable CI status:** GitHub Actions run `44930291797` on commit `753592c17938c82d94dbf2e496fee2aeaa203068` passed on PostgreSQL 18 / pgsodium 3.1.11. The run verified the lifecycle policy, exact retry/conflict/rollback behavior, duplicate-command and duplicate-nonce races, consume-first and revoke-first races, Runtime privilege restrictions, and owner-only ledger consistency (4 commands, 4 nonces, 4 outcomes). This status applies only to that exact commit and disposable test harness.

**Explicit limitation:** this increment's `command_outcomes` row is a synthetic transaction outcome, not the production Audit/Outbox/domain mutation implementation. Operation-specific payload validation, domain authorization, real Audit and Outbox appends, retention cleanup, and Django integration remain later gates. The ledgers have no cleanup job in this proof; no replay retention window is reopened by automated deletion.


## 8. Disposable signed Catalog role-mutation proof

**Verification status:** PASS on PostgreSQL 18.7 / pgsodium 3.1.11 in GitHub Actions run `44936911536`, commit `6bc6f05ee7fdb2a6503d1604ed5b42760f6a84fb`.

The increment adds `postgres_signed_role_mutation_provision.sql` and owner-only assertions. Within `consume_signed_command(envelope_bytes, signature_bytes)`, operation codes ROLE_GRANT and ROLE_REVOKE now dispatch to the verifier-owned `apply_signed_role_command` function. The function revalidates the exact signed envelope and current actor/target/scope/authority state, applies the role assignment change, appends a paired Audit and Outbox event, and returns control so the immutable command outcome can be recorded before the same transaction commits.

The proof demonstrates:

1. Scope precedence, authority identity, delegation ceiling, active actor/target checks, self-grant denial, duplicate-grant rejection, revoke-target binding, and last-global-admin protection are re-evaluated from current database rows.
2. Four grants and one revoke commit as five assignment mutations with exactly five paired Audit/Outbox records. Each event ID is the durable command outcome reference.
3. Exact retry returns the original outcome without a second assignment mutation or duplicate Audit/Outbox event.
4. Failure injection after the assignment mutation, after Audit insertion, and after Outbox insertion rolls back the domain mutation, replay reservation, Audit, Outbox, and outcome together.
5. A newly signed grant is rejected after its database permission authority is revoked.
6. Runtime cannot SELECT protected authority, replay, Audit, or Outbox tables and cannot EXECUTE the verifier, authorization, or mutation helper functions. It can invoke only the fixed `consume_signed_command` API.
7. Two independent PostgreSQL sessions submitting the same signed ROLE_GRANT produced exactly one mutation and one exact replay response with the same durable outcome.

The passing run verified nine committed commands, nine nonce reservations, and nine durable outcomes; five of those commands were signed role mutations with five paired Audit/Outbox events. The codec/payload suite also passed 17 Python tests.

**Strict limitation:** this is a disposable PostgreSQL proof schema with fixture users, scopes, assignments, Audit, and Outbox tables. It is not the production Django Catalog schema, does not call Django ORM services, and does not prove production grants, migrations, or deployment. The generic operation code AUDIT_OUTBOX_APPEND remains a fixed synthetic replay fixture/no-op and is not an implemented production event operation. Only ROLE_GRANT and ROLE_REVOKE have the end-to-end disposable mutation proof described here.

Retention cleanup, production database integration, signer custody, Django integration, backup/recovery, monitoring, and operational key-management procedures remain unverified. Never run these proof SQL files against a development or production database.
