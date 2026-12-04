# PinMarket — Audit and Governance Write-Boundary Options v1

**Status:** Architecture analysis — candidate pattern, not implementation approval  
**Date:** 2026-11-21  
**Related:** `POSTGRES_RUNTIME_PRIVILEGE_BOUNDARY_DESIGN_v1.md`, `POSTGRES_RUNTIME_PRIVILEGE_PROOF_PLAN_v1.md`

## 1. Decision problem

The ordinary Django Runtime currently calls `record_catalog_event()` from multiple domain workflows. Revoking Runtime INSERT on both Audit and Outbox would therefore break legitimate operations. Keeping unrestricted INSERT would let arbitrary SQL authenticated as Runtime forge audit and outbox records.

Catalog role grant/revoke is a narrower, more sensitive write: it changes authorization state and must be protected from Runtime INSERT/UPDATE/DELETE. Bootstrap is a one-time privileged operation and must not be part of ordinary web requests.

These are related but not identical write classes. One blanket grant/revoke rule is insufficient.

## 2. Source call-site inventory

Confirmed direct `record_catalog_event()` call sites include:

| Service | Operations observed | Event purpose |
|---|---|---|
| `catalog/services/media.py` | Add/remove Catalog media usage | Audit media attachment lifecycle |
| `catalog/services/publication.py` | Create publication group; publish revisions and group | Audit publication lifecycle |
| `catalog/services/review.py` | Submit/review/approve/reject/withdraw and related request transitions | Audit governance/review lifecycle |
| `catalog/services/authorization.py` | Grant/revoke Catalog role | Audit privileged authorization changes |
| `catalog/management/commands/bootstrap_catalog_admin.py` | First global Catalog Admin bootstrap | Audit break-glass initialization |

The audit and outbox rows are currently inserted synchronously inside the same Django transaction as the domain operation. This preserves atomicity today.

## 3. Required security properties

Any acceptable design must preserve all of the following:

1. Ordinary Runtime SQL cannot create, mutate, reactivate, or delete Catalog role assignments.
2. Ordinary Runtime SQL cannot forge an audit event claiming an arbitrary actor, action, entity, revision, or before/after state.
3. Ordinary Runtime SQL cannot forge a privileged governance command or replay an already-consumed command.
4. Legitimate media, review, and publication workflows can append their audit/outbox records.
5. Domain mutation, audit row, outbox row, and (for role changes) assignment mutation remain atomic.
6. Runtime cannot assume the owner, migrator, governance, or event-verifier role.
7. Privileged DB routines have a non-login owner, fixed safe `search_path`, schema-qualified object references, no unsafe dynamic SQL, and no PUBLIC execution.
8. Keys used to authenticate write envelopes are not readable from the Runtime database role or stored in ordinary application tables.
9. A database-only SQL compromise cannot mint a valid signed envelope. Full application-process compromise is a separate threat and must not be claimed as covered.
10. Replay prevention, key rotation, transaction rollback, and audit evidence are testable.

## 4. Candidate patterns

### Option A — Signed, narrowly scoped database write API (preferred candidate for disposable proof)

The application service first performs its normal actor authentication, domain permission checks, scope validation, and locking. It then constructs a canonical, short-lived command/event envelope and signs it using an application-held key that is not accessible to SQL through the Runtime role.

A narrowly scoped PostgreSQL SECURITY DEFINER routine, owned by a non-login verifier role, verifies the signature against a verifier key that Runtime cannot read. It validates the envelope schema, operation allowlist, expiry, unique command/event identifier, and replay state, then performs the minimum database writes in the caller's existing transaction.

Potential uses:
- a signed domain-audit append routine for media/review/publication events;
- a separate signed governance routine for role grant/revoke commands;
- no direct Runtime INSERT/UPDATE/DELETE on assignment, audit, or outbox tables.

Important constraints:
- A routine accepting `actor_id` and arbitrary parameters without a cryptographic proof is explicitly unsafe and remains rejected.
- A caller-settable GUC is not a signature and is never accepted as proof.
- The signed bytes must be unambiguously bound to every security-relevant field, including actor, action, exact scope/target, operation, event ID, expiry, and schema version.
- The database must verify that parsed values exactly correspond to the signed bytes; the application must use a documented canonical serialization.
- A unique nonce/command ID must be consumed atomically to prevent replay.
- The verifier key must be inaccessible to Runtime, and the signing key must remain outside the database and SQL session.
- SECURITY DEFINER functions must use a fixed safe search path and explicit grants. No routine may become a general-purpose arbitrary SQL proxy.
- `pgcrypto` availability and operational key rotation need verification in the disposable PostgreSQL target before this option can be accepted.

Advantages:
- Can preserve a single PostgreSQL transaction for domain writes plus audit/outbox.
- Avoids a separate worker needing to join an already-open Django transaction.
- Runtime can invoke only a constrained operation, not write protected tables directly.

Risks/open questions:
- Canonical payload and signature verification must be rigorously specified.
- Replay state and idempotency must remain atomic.
- Function ownership, key storage, extension provisioning, and rotation add operational complexity.
- The application signing key protects against database-only SQL compromise, not arbitrary code execution inside the Django process.

### Option B — Separate governance/event executor with authenticated queue

A separate process receives an independently authenticated command, validates the actor and operation, then uses its own database credential to perform privileged writes.

Advantages:
- Strong process and credential separation.
- The Runtime process never holds the governance DB credential.

Risks:
- A worker cannot join the already-open Django transaction that mutates a revision or media usage.
- A database outbox row written by Runtime is not trustworthy by itself if Runtime can forge it.
- An external queue needs producer authentication, integrity protection, replay prevention, and a clear atomic hand-off protocol.
- If the domain transaction commits before the event is accepted, audit/outbox consistency semantics change and must be explicitly designed.

This remains viable for asynchronous workflows but is not automatically suitable for preserving current synchronous audit atomicity.

### Option C — Give Runtime direct INSERT on Audit/Outbox and rely on append-only triggers

Rejected as a complete security solution. Append-only triggers prevent later mutation/deletion, but do not prove who authorized the original event or whether its actor/payload is truthful. Arbitrary SQL under Runtime can still insert forged events unless a separate authenticated write proof is checked.

### Option D — Give Runtime direct assignment writes and rely on the existing GUC

Rejected. The caller can set the custom GUC itself. It is defense in depth only.

## 5. Recommended next experiment

Do not implement any candidate in the application yet.

Build a disposable PostgreSQL proof for Option A first:

1. Provision owner, migrator, Runtime, and verifier/governance roles in an ephemeral PostgreSQL container.
2. Apply the real Django migrations as the migrator after assuming the non-login owner.
3. Revoke direct Runtime INSERT/UPDATE/DELETE on role assignments, Audit, and Outbox.
4. Create a non-login-owned SECURITY DEFINER verification routine in the disposable database only.
5. Verify an invalid/forged signature is rejected even when Runtime invokes the routine with arbitrary actor and assignment fields.
6. Verify a valid signed domain event can be appended atomically with its outbox row.
7. Verify a valid signed role grant and revocation can be performed atomically with audit/outbox.
8. Verify replay, expired envelope, changed payload, changed actor, changed scope, changed operation, and duplicate nonce are rejected.
9. Verify Runtime cannot read verifier keys, alter the routine, replace triggers, assume privileged roles, or write protected tables directly.
10. Force a failure after each write and prove the complete transaction rolls back.
11. Verify ordinary Runtime still has the SELECT and domain DML privileges required for non-protected tables; do not infer whole-application viability from the narrow proof.

Only if this experiment passes should Option A be promoted to a concrete implementation design. If it fails, compare a separate authenticated service/queue and its transaction semantics.

## 6. Scope boundaries

This document does not authorize:
- changes to current Django services or models;
- changes to existing or new migrations;
- changes to any existing database role, grant, credential, or database;
- use of the user's current database for experiments;
- production extension installation or key provisioning;
- merge, PR readiness, or deployment.

The only authorized next activity under the current architecture phase is a disposable, isolated technical proof and further design refinement.
