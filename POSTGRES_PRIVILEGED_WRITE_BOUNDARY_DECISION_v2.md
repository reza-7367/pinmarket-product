# PinMarket — PostgreSQL Privileged Write Boundary Decision v2

**Status:** Architecture decision for review — implementation not authorized  
**Branch:** `architecture/reconciliation-v3.2`  
**Date:** 2026-11-21  
**Supersedes for reconciliation:** conflicting Runtime EXECUTE / separate Governance statements in the v1 boundary design and proof plan. The v1 documents remain historical evidence.

## 1. Decision

Adopt **Option A: narrowly scoped signed database write APIs** as the target architecture for the current threat model, subject to the implementation gates in this document.

The threat model is arbitrary SQL execution using the ordinary Django Runtime database identity, not full compromise of the Django application process. Under that model, Runtime may have EXECUTE on a small, fixed set of verifier routines, but it must not have direct DML privileges on protected governance/audit tables and must not be able to mint an acceptable signed envelope.

This is a deliberate refinement of the earlier absolute statement that Runtime must never EXECUTE a privileged routine. The security invariant is not “Runtime cannot call the verifier”; it is:

> A SQL session authenticated as Runtime cannot create an accepted privileged write unless it presents a valid, unexpired, non-replayed signature over the exact operation and all security-relevant fields, where the signing key and signing authority are outside the SQL/database trust boundary.

This decision does **not** claim protection against full compromise of the Django process, host, signer key, deployment identity, or PostgreSQL owner.

## 2. Why this option is selected

The current application performs Catalog domain mutations and their audit/outbox appends synchronously inside the same Django transaction. The existing call sites include media usage, publication, review, and role grant/revoke.

A separate Governance/Event worker cannot join an already-open Django transaction. Moving those writes to an asynchronous worker would require a transactional hand-off/outbox redesign and would alter the current atomicity contract. That is possible, but is not the least disruptive safe design for the current architecture.

A constrained signed API can execute inside the caller's existing PostgreSQL transaction while PostgreSQL enforces that Runtime cannot directly modify the protected tables. The signature supplies an authorization proof that a caller-settable GUC or arbitrary actor ID cannot supply.

## 3. Trust boundaries and principals

| Principal | Responsibility | Allowed |
|---|---|---|
| `pinmarket_owner` | Non-login owner of schema objects | Own objects; no application login |
| `pinmarket_migrator` | Deployment-only migration login | Assume owner for reviewed migrations |
| `pinmarket_runtime` | Ordinary Django DB identity | Normal domain DML; SELECT as required; EXECUTE only on explicitly allowlisted signed verifier routines |
| `pinmarket_verifier` | Non-login SECURITY DEFINER function owner and verifier-key reader | Own verifier routines and read verifier key material; no login |
| Application signer | Django service-side signing component, outside PostgreSQL | Sign only canonical commands/events after the corresponding domain service has completed authentication, authorization, validation, and lock acquisition |

A separate `pinmarket_catalog_governance` login is **not required** for this synchronous design. It remains a possible future option if the threat model expands to include compromise of the ordinary Django application process and an independently authenticated service can be introduced without weakening transaction semantics.

The signing key must not be stored in PostgreSQL, exposed through SQL/session state, or included in ordinary database settings. It must be supplied to the intended application process through a dedicated secret-management mechanism. This design accepts that compromise of that process can compromise the signing authority; that limitation must be explicit.

## 4. Separate verifier APIs by operation class

Do not implement one generic “write anything” function. At minimum, define two distinct contracts:

### 4.1 Signed domain audit/outbox append

- Runtime has no direct INSERT/UPDATE/DELETE on Catalog Audit or Outbox.
- Runtime may EXECUTE a narrowly scoped routine that appends exactly one audit row and its corresponding outbox row.
- The signed envelope binds event ID, correlation ID, actor, action, entity type/ID, exact revision type/ID, before/after state, reason, event type, schema version, and payload.
- The routine validates the operation allowlist, field lengths/types, exact revision-to-identity ownership, event uniqueness, and replay protection.
- It must not accept arbitrary SQL, arbitrary table/column names, or caller-selected database objects.
- Domain-specific authorization remains in the service that performs the mutation; the signer is not a general-purpose signing oracle.

### 4.2 Signed Catalog role grant/revoke

- Runtime has no direct INSERT/UPDATE/DELETE on `catalog_catalogroleassignment`.
- Runtime may EXECUTE only the dedicated role-governance verifier routine with a valid signed envelope.
- The envelope binds operation, actor, target user, role, exact scope, reason, idempotency/correlation ID, expiry, nonce, and schema version.
- The Django authorization service must authenticate the actor, verify active state, check `catalog.permission_manage` in the exact target scope, reject self-escalation and invalid transitions, and acquire the established lock order before signing.
- The DB routine independently validates the envelope, actor/target active state, allowed role/scope shape, duplicate-active constraints, last-global-admin protection, and replay state.
- It must not accept unsigned IDs or a caller-controlled GUC as authorization.
- Grant/revoke, audit, and outbox writes must occur in one transaction.

The two APIs may share low-level signature/replay helpers, but must have separate payload schemas, allowlists, and authorization contracts.

## 5. Transaction and concurrency contract

The Django service owns the outer `transaction.atomic()`. It must:

1. Load and lock the domain rows using the documented lock order.
2. Authenticate the actor and perform the full scope-aware permission check.
3. Validate the requested state transition and construct the canonical typed envelope.
4. Sign the exact canonical bytes using the application signer.
5. Call the relevant verifier routine through the same Django database connection and transaction.
6. Continue/commit the surrounding domain operation only if the verifier succeeds.

The PostgreSQL routine must not commit independently. Any failure in domain mutation, verifier, audit, or outbox append rolls back the entire transaction.

For role grant/revoke, the verifier must lock and re-read all rows needed for DB-enforceable invariants. The application-side permission check and DB routine must use a documented lock order that is consistent with existing authorization/lifecycle services. A valid signature is evidence that the trusted service authorized a specific command; it is not permission to ignore stale state or database constraints.

For ordinary domain events, the signed envelope must be created only after the service has validated the exact mutation and its event data. It must not be reusable for a different entity, revision, actor, action, or payload.

## 6. Cryptographic and verifier requirements

- Specify one canonical serialization format and version it. Sign exact bytes; do not independently reserialize ambiguous JSON on the database side and assume equivalent semantics.
- Bind every security-relevant field, operation type, expiry, nonce, and schema version into the signature.
- Use constant-time MAC/signature comparison supported by the selected implementation.
- Keep signing key material outside PostgreSQL. The verifier key may be stored in a protected table readable only by the non-login verifier owner.
- Runtime cannot SELECT verifier keys, mutate keys, replace routines, alter triggers, assume verifier/owner/migrator roles, or perform DDL.
- SECURITY DEFINER routines use a fixed safe `search_path`, schema-qualified references, no unsafe dynamic SQL, revoked PUBLIC execution, and exact Runtime EXECUTE grants only.
- Replay nonce consumption and protected writes are atomic.
- Define key IDs, rotation overlap, revocation, and emergency rotation before production use.
- Do not log raw signing keys or complete sensitive envelopes.

## 7. Audit semantics and event truthfulness

The audit API prevents arbitrary SQL from forging records, but it cannot independently prove that a domain mutation occurred unless the signed envelope is bound to a transactionally verified mutation.

Before implementation, each event family must identify:
- the authoritative domain row(s) and exact state transition;
- which fields are included in the signed before/after snapshot;
- whether the event is emitted before or after the mutation inside the same transaction;
- the event schema and consumer compatibility policy;
- idempotency behavior for retries.

The initial implementation must cover the existing synchronous call sites without silently dropping events or moving them outside their domain transaction.

## 8. Required acceptance tests before implementation can be accepted

### Runtime SQL compromise tests
- Direct INSERT/UPDATE/DELETE on assignment, Audit, and Outbox denied.
- GUC spoofing cannot change the denial.
- Runtime cannot read verifier keys, assume privileged roles, alter routines/triggers, or perform DDL.
- Runtime can EXECUTE only the explicitly allowlisted signed routines.
- Missing, forged, altered, expired, wrong-key, wrong-key-version, wrong-operation, changed-actor, changed-scope, changed-entity, changed-revision, and replayed envelopes rejected.
- Reusing a valid signature with any altered field rejected.
- A valid envelope is accepted only for its exact operation and exact payload.
- Any failure between assignment, audit, and outbox writes rolls back all writes.

### Application authorization tests
- Inactive/unauthenticated actors cannot obtain signatures.
- Actors lacking `catalog.permission_manage` in the exact scope cannot obtain role-change signatures.
- Self-escalation and invalid target/role/scope combinations rejected.
- Duplicate active grant, repeated revoke, reactivation, and last-global-admin removal rejected.
- Concurrent grant/revoke races preserve one valid state and append-only history.
- A caller cannot use an event-signing path to mint a role-governance command.
- A caller cannot use a role-governance signature as a domain-event signature.

### Domain compatibility tests
- Media add/remove, publication, review, authorization grant/revoke each preserve the current Audit+Outbox contract.
- Domain mutation + audit + outbox remain atomic in success and forced-failure tests.
- Existing consumers receive the same documented event IDs, types, schema versions, and payload semantics.
- Full test suite and PostgreSQL concurrency tests pass under the actual least-privilege Runtime login.

## 9. Implementation sequence (not yet authorized)

1. Finalize the envelope specification and key lifecycle.
2. Implement and test signer interfaces in isolation without changing production grants.
3. Implement versioned PostgreSQL verifier routines through reviewed migrations or controlled DBA scripts in a disposable environment.
4. Add Django adapters for audit and governance services behind a feature flag disabled by default.
5. Run full application integration tests under the real Runtime role and disposable PostgreSQL.
6. Conduct independent security review and rollback rehearsal.
7. Obtain separate explicit approval for production role/grant/credential rollout and deployment.

## 10. Explicit non-authorization

This decision document authorizes architecture reconciliation only. It does not authorize application code changes, migrations, production role/grant/credential changes, deployment, merge, or PR readiness. The existing disposable proof remains a candidate-mechanism proof; it does not prove the signer/application integration described here.


## 11. Reconciliation addendum — owner-approved delegation and complete protected-write scope (2026-11-21)

This addendum is authoritative where earlier wording is incomplete or conflicts with the approved Catalog delegation policy.

### 11.1 Delegation invariants

- Delegation is independent: revoking the Grantor's authority does not automatically revoke assignments previously granted by that Grantor.
- Self-grant is prohibited for every role and scope, including redundant assignments.
- A Grantor may delegate only within the target Scope for which the Grantor currently has effective `catalog.permission_manage` authority. A delegated role must not expand the Grantor's effective authority or scope.
- No hidden lineage cascade, descendant revocation, or inherited expiry exists.
- Every grant command and Audit event must bind Grantor user ID, Grantor role, target user ID, granted role, target Scope, created Assignment ID, and the exact active authority Assignment ID and authority Scope ID that permitted the grant.
- The current `created_by` field is not sufficient provenance.
- If multiple active assignments qualify, Django and PostgreSQL must use the same deterministic selection rule (narrowest qualifying authority with a stable tie-breaker) or bind the complete qualifying set.
- PostgreSQL must independently re-read current `CatalogPermission`, `CatalogRolePermission`, active `CatalogRoleAssignment`, actor, target, and Scope rows and enforce the same authorization/delegation invariants. A valid signature is not a substitute for this check.

### 11.2 Complete protected-table and operation classes

The signed boundary is not limited to the three tables used by the original proof. The complete protected set is:

- `catalog_catalogscope`
- `catalog_catalogroleassignment`
- `catalog_catalogauditevent`
- `catalog_catalogoutboxevent`
- `catalog_catalogpermission`
- `catalog_catalogrolepermission`

Runtime receives no direct INSERT/UPDATE/DELETE on any of these tables. Permission and RolePermission are migration/owner-managed registries; the verifier may read them but Runtime must not mutate them.

Separate narrowly typed verifier operations are required for:
1. Domain Audit+Outbox append.
2. Role grant.
3. Role revoke.
4. CATEGORY/ENTITY Scope creation.

GLOBAL Scope creation and first-admin assignment remain a separate one-time owner/migrator-only bootstrap operation, not an ordinary Runtime capability. The bootstrap event must be explicitly included in the event registry or handled by a separately specified owner-only audit path.

### 11.3 Scope and Outbox boundaries

- Runtime CATEGORY/ENTITY Scope creation is a supported domain operation and therefore requires a dedicated signed verifier API. GLOBAL creation is bootstrap-only.
- Migration 0024's Scope trigger validates a ProductRelationship-specific shape on INSERT; it does not establish a general authorization or insertion boundary for Scope.
- No production Outbox dispatcher was found in the source audit. Signed append authority does not grant delivery-update authority. A separate worker principal or narrowly scoped delivery routine must own the delivery state machine before dispatch is enabled.

### 11.4 Signer separation and threat-model precision

The signer and signing key must be outside PostgreSQL and the SQL/session trust path. SQL execution, caller-settable GUCs, ordinary database credentials, and user-controlled payloads must not expose key material or provide a generic signing oracle. Only typed domain services that have completed authentication, authorization, validation, and lock acquisition may request a signature for the exact command.

The current threat model excludes full compromise of the Django process/host. Therefore it does not require a separate signer process at this stage; it does require tests proving that arbitrary SQL execution as Runtime cannot invoke signing for arbitrary commands or access the key. If full application-process compromise enters scope, a separately authenticated signer service or equivalent isolation becomes mandatory.

### 11.5 Acceptance gate updates

Before Django integration is accepted, PostgreSQL tests must prove:

- self-grant rejection and no authority expansion;
- exact authorizing Assignment/Scope provenance;
- independent delegation after Grantor revocation, with no cascade;
- database-side re-evaluation of `catalog.permission_manage` and delegation ceiling;
- Scope-create authorization and uniqueness under concurrency;
- Runtime direct-DML denial for all six protected tables;
- owner-only bootstrap and migration-only permission-registry writes;
- worker-only Outbox delivery transitions;
- atomicity and lock-order safety under independent PostgreSQL connections.

See `CATALOG_PROTECTED_WRITE_PATH_AUDIT_v2.md` for the source inventory and full test matrix, and `CATALOG_GOVERNANCE_PROTECTED_OPERATION_CONTRACT_v1.md` for Scope, bootstrap, Actor, and Outbox operation contracts.


### 11.6 Deterministic authority-assignment selection

When more than one active authority assignment could cover a target Scope, select the narrowest qualifying active `CATALOG_ADMIN` assignment in this order:

1. Exact matching ENTITY Scope.
2. Matching CATEGORY Scope (for an ENTITY target whose authoritative category is that category).
3. GLOBAL Scope.

For a CATEGORY target, only its matching CATEGORY or GLOBAL assignment can qualify. For a GLOBAL target, only GLOBAL can qualify. The current uniqueness constraint allows at most one active assignment per user/role/scope, so this precedence selects one authority row under the current role-permission registry. Django and PostgreSQL must implement the same precedence and lock order. Any future role-permission change that allows another role to hold `catalog.permission_manage` requires a versioned security-policy decision before deployment.


### 11.7 Cryptographic key-separation requirement

The disposable HMAC harness stores the same shared secret used by the Python signer in the verifier-owned PostgreSQL table. That is sufficient for the tested Runtime privilege proof, but it is not asymmetric key separation and must not be described as a database-only public verification key.

The preferred candidate is Ed25519: the application Signer holds the private key outside PostgreSQL; the verifier stores only public keys and validates detached signatures. Evaluate a pinned, reviewed `pgsodium` release and `crypto_sign_verify_detached` in a disposable PostgreSQL 18 proof. The extension's availability and security review are prerequisites, not assumptions. If unavailable, evaluate another reviewed verifier implementation or explicitly revise the security boundary; do not silently fall back to a shared HMAC secret while claiming the signing private key is absent from PostgreSQL.

See `CATALOG_SIGNED_WRITE_CRYPTOGRAPHIC_DESIGN_REVIEW_v1.md`.


### 11.8 Ed25519 disposable-proof status update (2026-11-21)

The PostgreSQL 18 compatibility and narrow Runtime/verifier-boundary proof has now passed two CI runs:

- Initial compatibility and public-key-only verifier boundary: run `44918557526`, commit `be06d266bfee64eaf816506635436889b33a80a1`.
- Negative-case and privilege expansion: run `44918841426`, commit `51d71c5ba4091ebad4cf5b05fd244d60a5664cfe`.

The second run passed valid-signature acceptance; tampered-message, wrong-private-key, unknown-key-ID, and malformed-signature rejection; Runtime denial for public-key registry SELECT/UPDATE, direct use of the tested pgsodium verifier entry point, and verifier-function replacement; and Runtime invocation of the fixed verifier API.

The unknown-key-ID case is currently rejected by a hard-coded one-key allowlist in the disposable verifier, not by a dynamic registry lifecycle. These runs therefore establish compatibility and a narrow privilege boundary only. They do not satisfy the implementation sequence or production acceptance gates in Sections 9–10.

The next architecture/proof increment is the versioned canonical binary envelope described in Section 11 of `CATALOG_SIGNED_WRITE_CRYPTOGRAPHIC_DESIGN_REVIEW_v1.md`. PostgreSQL must parse and authorize values from the exact signed byte string; caller-supplied parallel fields are prohibited. Replay/expiry, dynamic key lifecycle, PostgreSQL authorization re-evaluation, operation-specific verification, Audit/Outbox atomicity, and concurrency remain unproven. The PR remains Draft; no production implementation, migration, grant, credential, deployment, or merge is authorized.


### 11.9 Canonical envelope codec and PostgreSQL parser proof (2026-11-21)

The disposable v1 envelope proof package at `devtools/ed25519_envelope_proof/` now has a passing PostgreSQL 18 CI execution: commit `814914374a77cabd27f0661213b139136ae26c3f`, run `44921022518`.

Verified in that run:
- all 10 Python codec tests passed, including the fixed 113-byte golden vector and Ed25519 signature binding to every byte;
- PostgreSQL independently parsed the target-present and target-absent golden vectors into the expected typed fields;
- PostgreSQL rejected NULL, truncated, trailing, invalid-prefix, unsupported-version/algorithm, invalid-key-ID, unknown-operation, and invalid-target-presence forms;
- the existing pinned PostgreSQL 18 / pgsodium Ed25519 compatibility and narrow public-key-only Runtime/verifier boundary checks also passed.

The SQL parser is still a parser-only proof. It does not yet bind its parsed result to an Ed25519 verification operation. No parsed field may be used for authorization or mutation until the future database verifier validates the detached signature over the exact original envelope bytes. The next proof increment is a single fixed verifier API that accepts only envelope bytes and signature bytes, resolves the key ID through a verifier-owned public-key registry, verifies the signature over the exact bytes, and only then returns/uses the parsed command. It must test tampering, wrong-key signatures, unknown key IDs via actual registry lookup, malformed signature lengths, and Runtime inability to read the registry or call pgsodium directly.

This proof does not authorize Django integration, production schema/grants, migrations, credentials, deployment, merge, or PR readiness.


### 11.10 Signature-bound verifier API proof (2026-11-21)

The disposable envelope verifier API passed on commit `c9e4c44e961fd9578e91040ebfaef5c8d90438e7`, PostgreSQL 18.7 / pgsodium 3.1.11 / libsodium 1.0.22, run `44921685457`.

The fixed Runtime entry point accepts only envelope bytes and detached signature bytes. It parses within strict bounds, resolves the key ID through a verifier-owned public-key registry, verifies Ed25519 over the exact received envelope bytes, and only then returns the parsed command. A NOLOGIN verifier role owns the registry and SECURITY DEFINER API; Runtime cannot read the registry, use pgsodium, call the parser, assume the verifier role, or replace the API.

The CI proof uses per-run ephemeral signer and wrong-signer keys held in Python process memory; only public material and signed test vectors reach PostgreSQL. It passed valid-signature acceptance and tampered-payload, wrong-key, unknown-key-ID, and malformed-signature rejection.

This closes only the canonical byte-to-signature binding proof. The registry is still a one-key disposable table without lifecycle states/rotation/revocation. Expiry, replay, nonce/idempotency, domain authorization re-evaluation, operation-specific payload validation, lock ordering, Audit/Outbox atomicity, and concurrency remain open proof gates. No Django integration or production change is authorized.
