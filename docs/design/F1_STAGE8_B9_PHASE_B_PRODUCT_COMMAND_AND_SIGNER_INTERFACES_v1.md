# F1 Stage 8 — B9 Phase B Product Command, Idempotency and Signer-Custody Interfaces

**Status:** Phase B design supplement — proposed, provider-neutral, not independently approved.  
**Review finding:** PB-06.  
**Parents:** DM-108/109/116; approved B5 signer-custody baseline; approved B8 caller-owned command_id contract; F1-P1 implementation record.  
**Scope:** Product command identity and replay semantics, authorization re-evaluation, concurrency/single-effect guarantees, Product signer request/response and key-custody boundaries.  
**Not authorized:** implementation changes, code, SQL/schema/migrations, roles/grants, provider selection, credentials/keys/secrets, infrastructure, Staging/Production access, restore, D4, deployment or Feature Flag changes.  
**Feature flag:** CATALOG_SIGNED_PRODUCT_CREATE_ENABLED=0 — MUST remain OFF.

## 1. Governing identity and separation rules

1. A Product business command is identified by a caller-generated UUIDv4 command_id created before the first signed-create attempt and retained unchanged across timeout, response loss, refresh, retry and resubmission.
2. command_id identifies one Product command. It is not event_id, checkpoint_id, advancement_id, receipt_id, signer request identity, nonce or correlation ID. Those identities remain distinct.
3. Same command_id plus same canonical semantic request replays the original durable outcome and causes no second business effect. Same command_id with different semantics is a permanent conflict.
4. command_id is scoped to the authenticated actor and the PRODUCT_CREATE operation. Cross-actor or cross-operation reuse fails closed.
5. Authorization is re-evaluated before returning a protected replay result. Knowledge of a command_id never grants access to a prior result after the caller's permission is revoked.
6. Concurrent requests using the same command_id produce at most one Product/business effect. The database command/nonce/outcome ledger and transaction boundary are authoritative for single-effect behavior; a process-local lock is insufficient.
7. Product signing occurs in a dedicated non-human signer process/component separate from Django Web Workers and Runtime DB identity. Web Workers and Runtime never read or hold private seed material.
8. Product command keys are separate from Root, ERA and Authority Snapshot-Signing keys. The Product signer has no Root/ERA/authority private-key, journal, Registry, Witness or Recovery Gate administration capability.
9. The signer signs only the narrowly defined Product command envelope. It does not authorize the caller, create Product rows, consume commands, write ledgers or decide Recovery Gate readiness.
10. A revoked key must become unusable for new signing and its public-key identity must be rejected at the authoritative command-verification boundary. Signer disablement and database revocation are separate proofs.

## 2. Caller-owned command identity contract

### 2.1 Create and retain command_id

The caller generates a UUIDv4 command_id before the first signed Product-create attempt. It must durably retain the same ID across:

- initial submission;
- validation/response handling where the same logical intent is retained;
- network timeout or lost response;
- page refresh and browser resubmission;
- application retry after an unknown outcome;
- concurrent duplicate submission from the same logical intent.

For the approved first caller, the Django Product-management form retains an actor- and intent-bound server-side retry record in the DB-backed session. The browser receives only the opaque ID. Multiple open form intents may coexist. A hidden field or browser-only storage is not, by itself, proof of durable retry behavior.

Future API/mobile callers must use the same transport-independent application-service contract. No HTTP header name, route, API schema or transport-specific error format is mandated here.

### 2.2 Immutable command intent

Before the first execution attempt, the caller/service establishes an immutable command intent containing:

- protocol/command version;
- command_id (UUIDv4);
- authenticated actor identity;
- operation kind, fixed to PRODUCT_CREATE for this path;
- canonical semantic request digest;
- canonical payload or a reference to the exact immutable semantic payload;
- relevant domain scope/target identity;
- creation/intent reference and authenticated session context reference.

The semantic digest includes all fields that can change the resulting Product business effect. Transport-only fields, retry counters and timestamps do not change command semantics. A changed Category or any other business-significant field under the same command_id is a conflict, not a new attempt.

The caller cannot supply or mutate a previously accepted command's actor, operation or semantic digest on retry.

### 2.3 Command lookup and replay contract

The command execution boundary performs these checks in order:

1. Authenticate the current caller and establish current actor identity.
2. Re-evaluate current authorization for PRODUCT_CREATE and the exact target/domain scope.
3. Resolve the command_id within its actor/operation scope.
4. Compare the submitted canonical semantic digest with the immutable original digest.
5. If same ID/same actor/same operation/same digest has a durable terminal outcome, return that original protected result without a second business effect.
6. If the original operation is still in progress or its outcome is unknown, reconcile the same command identity; do not create a new command or claim failure from timeout alone.
7. If the ID is reused by another actor/operation or with different semantics, reject deterministically and audit the conflict without exposing protected prior result data.

Authorization must be re-evaluated before a prior result is disclosed. If the caller is no longer authorized, return the approved generic authorization failure and do not reveal whether a protected command/result exists.

### 2.4 Stable response and outcome

The durable outcome binds command_id, actor/operation scope, canonical semantic digest, final result identity and the exact business effect reference. A successful replay returns the same logical Product/result identity; it must not create a second Product, revision/history row, command-ledger consumption, nonce-ledger effect or outcome record.

A rejected conflict does not mutate the original command intent or overwrite its outcome. A response timeout does not permit generating a replacement command_id for the same logical intent.

## 3. Concurrency and transaction contract

The database execution boundary must provide an authoritative single-effect decision for one command_id and semantic digest.

- Concurrent same-ID/same-digest requests converge on one durable command outcome and at most one business effect.
- Concurrent same-ID/different-digest requests cannot both pass; one immutable intent wins and the other is rejected as a conflict.
- Cross-actor/operation collisions fail closed and do not disclose another actor's result.
- Command identity, nonce identity, command ledger, Product effect, required history/revision effects and outcome must commit atomically according to the approved B8/B9 transaction contract.
- Failure at any write boundary leaves no partial business effect; a retry uses the same command_id and reconciles the exact durable state.
- Process-local mutexes, Django session locks or signer-side deduplication alone do not prove database single-effect behavior.
- Authorization is re-evaluated on every replay, including after the original command succeeded.

Unknown outcome is a first-class state. The caller must query/reconcile the original command_id and semantic digest. It must not create a new ID to bypass an unresolved result.

## 4. Product signer interface and custody boundary

### 4.1 Signer identity and allowed capability

The Product signer is a dedicated non-human process/component with its own OS/service identity. It is separate from Django Web Workers, Product Runtime DB identity, key-administration identity and the authority/Root/ERA trust domains.

The signer may:
- retrieve/use only the Product command-signing private key(s) explicitly assigned to it;
- validate the exact supported Product command envelope and key-purpose policy;
- produce a detached signature for the permitted Product-create operation;
- return authenticated signature metadata and a non-secret audit reference.

The signer may not:
- access Django settings/ORM or Product DB credentials;
- create or modify Product rows or command/nonce/outcome ledgers;
- administer Product public-key registry or key_audit_log;
- append authority revocation events or administer Registry/Witness/Gate;
- sign Root trust manifests, ERA authorizations, authority snapshots/checkpoints or arbitrary caller-supplied messages;
- export private seed material to Web Workers, Runtime, CI, logs or the caller.

### 4.2 Private-key retrieval and process isolation

The Product private seed is generated/held on the signing side and retrieved only through the approved platform Secret Manager using a protected file/mount or in-memory mechanism. Process environment variables are not the private-seed store. The seed is never stored in Product DB, Git, CI variables, application settings, Web Worker memory, Runtime memory, logs, shell history or ordinary artifacts.

The signer validates the key file/material and its ownership/access boundary before use. The exact Secret Manager provider, OS account, deployment identity, socket/IPC transport and host hardening remain implementation/qualification choices. The current F1-P1 code's local signer process and IPC are implementation evidence, not proof of operational deployment or provider qualification.

### 4.3 Sign request

The logical sign request binds:

- protocol version and immutable sign_request_id;
- command_id and canonical command semantic digest;
- authenticated caller/service identity and operation scope;
- immutable Product key_id and explicit PRODUCT_COMMAND_SIGNING purpose;
- exact canonical envelope digest and envelope bytes/reference;
- signer policy/configuration generation and request digest.

The signer rejects missing/unknown command identity, wrong key ID, wrong purpose, unsupported envelope version, unexpected fields, malformed payload, disallowed operation, caller identity failure or digest mismatch. The signer does not decide whether the actor is authorized to create a Product; that decision remains at the application/database authorization boundary.

Same sign_request_id and same envelope digest is an idempotent retry. Same sign_request_id with a different digest is a permanent conflict. sign_request_id is not a substitute for command_id and cannot authorize a second Product effect.

### 4.4 Sign response

The response binds:

- sign_request_id and command_id;
- exact envelope digest;
- Product key_id and PRODUCT_COMMAND_SIGNING purpose;
- detached signature;
- signer identity and signer configuration generation;
- authenticated response metadata and audit reference.

It contains no private seed or secret. The caller verifies that the returned key ID, purpose and envelope digest match the original request before passing the signed envelope to the authoritative command execution boundary.

### 4.5 Signer failure and revocation behavior

Signer IPC failure, unavailable service, peer identity mismatch, timeout, malformed response, wrong key/purpose or policy uncertainty fails closed. There is no in-process Web Worker fallback and no environment-variable fallback.

For a revoked Product key, the signer control boundary must:
1. deny new signing admission for that exact key_id;
2. drain or conclusively fence any in-flight signing operation under the old signer generation;
3. prevent further retrieval/use of the revoked private seed, including already loaded in-memory material;
4. record an authenticated, durable signer-disablement receipt bound to the external revocation event and exact key_id;
5. preserve evidence without exposing key material.

The exact zeroization, process replacement, Secret Manager access revocation and receipt mechanism remain implementation design/qualification items. A successful database REVOKED update or secret deletion alone is not proof that an already running signer cannot use cached material.

## 5. Key-purpose separation and lifecycle

The following purposes are mutually exclusive and must use distinct immutable key identities and custody boundaries:

- PRODUCT_COMMAND_SIGNING;
- AUTHORITY_SNAPSHOT_SIGNING;
- ROOT_TRUST_MANIFEST_SIGNING;
- ERA_EMERGENCY_REANCHOR_AUTHORIZATION.

A key cannot be reused across purposes. A signer request naming any non-Product purpose is rejected. Root/ERA and authority private material is never available to the Product signer.

Product key rotation and compromise response follow the approved B5 ceremony and DM-108 revocation ordering. No fixed calendar rotation interval is invented. Revocation is immediate and one-way; replacement uses a new immutable key ID and separately authorized key ceremony.

## 6. Acceptance mapping and implementation evidence

The following acceptance tests are mandatory and map to DM-116:

| Acceptance | Required proof |
|---|---|
| AT-12 — command idempotency | Same ID/same request replays original result; same ID/different request conflicts; concurrent duplicates yield at most one business effect; cross-actor/operation reuse fails closed |
| AT-13 — authorization | Revoke caller permission after first success; replay re-evaluates authorization and does not disclose the protected prior result |
| AT-14 — signer custody | Web Worker/Runtime access denied; no private seed in app worker memory, settings, environment, logs or CI; Product key purpose separation verified |
| AT-15 — restore/revocation | Post-marker revocation persists; signer cannot use revoked seed; pre-signed/unconsumed command rejected with zero writes |
| AT-20 — flag-off regression | Legacy Product create remains functional with flag OFF; signed-create path remains disabled |

Real Django/real migrated PostgreSQL evidence is required for the actual form/application service, session-backed intent retention, Runtime identity, database concurrency and replay semantics. Synthetic adapter tests alone are insufficient. The exact CI run, commit, database backend, test list, skipped tests and outcome must be recorded.

## 7. Existing implementation status — not an acceptance claim

The repository's F1-P1 record describes:
- a separate Catalog Product-identity form and actor/category-bound server-side retry intent;
- a dedicated local signer process, protected seed-file checks, distinct OS identity and authenticated local IPC;
- no in-process signer fallback and no private-seed environment setting.

These are code-level implementation statements from F1-P1, not proof of operational signer deployment, real Secret Manager configuration, real key ceremony, Staging rehearsal or final B8/B5 acceptance. The form/Runtime real-schema acceptance and full AT-12/13/14 evidence must be observed before B8/B5 can close. The Feature Flag remains OFF.

## 8. PB-06 closure criteria

PB-06 can be considered design-complete only after independent review confirms:

- command_id is caller-generated UUIDv4, durable across the full retry lifecycle and distinct from all authority/signer IDs;
- actor/operation/payload scope and canonical semantic digest are unambiguous;
- same-ID/same-semantics replay, changed-payload conflict, unknown outcome and concurrent single-effect behavior are explicit;
- authorization is re-evaluated before any replay result is disclosed;
- signer request/response, identity, key purpose, allowed envelope and failure semantics are explicit;
- private seed is inaccessible to Web Workers and Runtime and never sourced from process environment;
- Product signer is separate from Root/ERA/authority keys and has no database/authority administration capability;
- revocation disables new signing and in-flight/cached key use with durable evidence;
- AT-12/13/14 and relevant AT-15/20 tests map to the contract and independent review finds no conflict with B5/B8/DM-108/109/116.

**Current disposition:** proposed provider-neutral design draft only. PB-06, Phase B and B9 remain OPEN pending independent review and cross-contract reconciliation. This does not authorize implementation, key operations, provider selection or deployment.

## 9. Explicit non-authorization

No code, schema, SQL, migration, role/grant, provider, credential, key/secret, infrastructure, Staging/Production access, restore, D4, deployment or Feature Flag action is authorized by this document.

CATALOG_SIGNED_PRODUCT_CREATE_ENABLED=0 MUST remain OFF. B9 remains OPEN.
