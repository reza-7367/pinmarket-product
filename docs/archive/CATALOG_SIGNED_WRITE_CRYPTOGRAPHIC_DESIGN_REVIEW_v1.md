# PinMarket — Signed-Write Cryptographic Design Review v1

**Status:** Security design review; recommended direction pending disposable PostgreSQL proof  
**Branch:** `architecture/reconciliation-v3.2`  
**Related:** `POSTGRES_PRIVILEGED_WRITE_BOUNDARY_DECISION_v2.md`, `POSTGRES_SIGNED_WRITE_HARNESS_SECURITY_REVIEW_v1.md`, `CATALOG_GOVERNANCE_PROTECTED_OPERATION_CONTRACT_v1.md`

## 1. Executive finding

The current disposable proof uses HMAC-SHA256. The same secret is:

- loaded by `verify.py` as `PROOF_SIGNING_KEY_HEX`;
- used by Python to create signatures;
- inserted by `provision_verifier.sql` into `proof_private.signing_keys`;
- read by the `pinmarket_verifier` SECURITY DEFINER routine to recompute HMAC.

This is a valid proof of a shared-secret verifier boundary against a Runtime role that cannot read the verifier schema or assume the verifier role. It is **not** a public-key signature design. The verifier-side HMAC key is also a signing secret: any principal that obtains it can create valid HMACs.

Therefore the existing proof does not demonstrate the stronger invariant that the signing private key is absent from PostgreSQL. The architecture documents must not call the HMAC secret a public/verifier-only key.

## 2. Required distinction

Three different boundaries must not be conflated:

1. **Runtime SQL isolation:** SQL execution as `pinmarket_runtime` cannot read signing material, call a generic signer, or bypass fixed verifier operations.
2. **Signer/Verifier key separation:** PostgreSQL can verify a command without possessing the private material that creates valid commands.
3. **Django process isolation:** the signer is outside the entire Django process, so full Django-process compromise cannot obtain signing authority.

The currently selected threat model requires (1) and should require (2). It explicitly excludes full Django-process compromise, so (3) is not mandatory unless the threat model is expanded.

## 3. Options

### Option A — Keep HMAC-SHA256

**Mechanism:** one shared secret is used by the signer and the PostgreSQL verifier.

**Advantages:**
- The current proof already demonstrates this mechanism.
- `pgcrypto.hmac()` is available in PostgreSQL builds that include OpenSSL support.
- No additional signature-verification extension is required.

**Security limitation:**
- The verifier must possess the same secret that can create signatures.
- The secret is therefore present inside PostgreSQL (even if only readable by a non-login verifier owner).
- This does not satisfy a strict requirement that the signing secret/private key never enter PostgreSQL.

**Disposition:** acceptable only if the owner explicitly accepts a shared HMAC secret in the database's protected verifier boundary and revises the architecture claim. It is not the preferred design for the stated signer/database separation.

### Option B — Ed25519 asymmetric signatures (recommended candidate)

**Mechanism:**
- The application Signer holds the Ed25519 private key outside PostgreSQL.
- PostgreSQL stores only the corresponding public key and key metadata.
- The verifier checks the detached signature over the exact canonical envelope bytes.
- A valid signature proves that the trusted Signer approved those exact bytes; PostgreSQL still independently checks current authorization, scope, target, assignment, state, expiry, and replay invariants.

The `pgsodium` extension exposes libsodium's detached public-key signature functions, including `crypto_sign_detached` and `crypto_sign_verify_detached`. Its documentation states that the secret key must never be shared and the public key can be shared. The documented extension baseline requires libsodium 1.0.18 or newer and PostgreSQL 14 or newer; current PGXN metadata lists pgsodium 3.1.11 as a stable release dated 2026-06-10.

**Advantages:**
- PostgreSQL needs only the public verification key.
- A database read compromise does not reveal material capable of creating signatures.
- Key rotation can publish overlapping public verification keys identified by a signed `key_id`.
- It matches the intended separation between application signing authority and database verification.

**Constraints and risks:**
- `pgsodium` is an additional native PostgreSQL extension, not a built-in PostgreSQL function.
- Availability, packaging, patching, extension installation privileges, managed-host support, and PostgreSQL 18 compatibility must be verified in the actual deployment target.
- The extension and every callable function must be independently reviewed for version provenance, SECURITY DEFINER/search_path safety, schema placement, and EXECUTE privileges. Do not grant PUBLIC execution.
- If pgsodium cannot be installed or maintained in the target environment, do not silently fall back to HMAC while claiming private-key separation. Evaluate a separately reviewed verifier extension or revise the architecture decision explicitly.

**Disposition:** preferred candidate, conditional on a disposable PostgreSQL proof and extension security review.

### Option C — External verifier service

A separate service could hold verification/signing logic outside PostgreSQL. However, a verifier that runs outside the database cannot itself perform protected writes in the caller's open PostgreSQL transaction. A two-phase or transaction hand-off would change the current atomicity contract.

**Disposition:** not selected for the current synchronous architecture. Reconsider only if the threat model expands to full Django-process compromise and a transaction-preserving design is proven.

## 4. Recommended Ed25519 envelope contract

The exact serialization is a separate versioned contract. The following fields must be signed:

- envelope version;
- operation literal;
- key ID;
- issued-at and expiry timestamps;
- nonce / command ID;
- event ID and correlation ID where applicable;
- actor type and stable actor ID snapshot;
- action and event type;
- aggregate type and ID;
- optional revision type and ID;
- permission/authority evidence references;
- target user, role, and Scope fields for governance operations;
- before/after state;
- reason;
- exact event payload and schema version.

The signer must construct the envelope from typed, closed service inputs and a frozen event registry. It must not sign arbitrary caller-provided dictionaries or labels.

### 4.1 Canonical bytes

Choose one canonical serialization version before implementation. The signer must reject duplicate JSON keys, invalid Unicode, unsupported numeric forms, unknown fields, and non-object payloads before signing. The verifier must verify the signature over the exact received byte sequence before trusting parsed fields.

The database must not verify a signature over a reserialized `jsonb::text` value unless that serialization is explicitly proven byte-for-byte equivalent to the signer format. The signed bytes and the parsed fields must be bound to the same verifier operation; do not accept a signature over one payload while executing values supplied in separate unsigned parameters.

Cross-language golden vectors must cover every field type, Unicode, nullability, timestamps, UUIDs, integer bounds, arrays, and nested event payloads.

### 4.2 Public-key registry

The verifier-side key registry contains public material only:

- `key_id`;
- public key bytes;
- algorithm identifier (fixed to the selected Ed25519 suite for this version);
- activation time;
- optional retirement/revocation time;
- status and rotation metadata.

The private key must never be stored in PostgreSQL, Runtime settings, SQL session state, GUCs, Audit/Outbox payloads, or logs. Provision it to the application Signer through the selected secret-management mechanism. A future HSM/KMS signer may replace local key custody without changing the signed command contract.

### 4.3 Rotation and replay

- Every envelope cryptographically binds `key_id`.
- Multiple public keys may be accepted during a controlled overlap window.
- New signatures use only the active signing key.
- Revoked keys are rejected according to a documented emergency policy.
- Nonce/command consumption and protected writes occur in one database transaction.
- Expiry and replay-retention rules must prevent a captured envelope from being accepted after its intended validity window.
- Key rotation, revocation, rollback, compromise response, and historical verification policy require explicit tests.

## 5. PostgreSQL proof changes required

The current disposable proof must not be treated as an Ed25519 proof. A new isolated proof iteration must:

1. Install a pinned, reviewed pgsodium release in a disposable PostgreSQL 18 environment, or document why the target deployment cannot support it.
2. Generate a disposable Ed25519 keypair outside the database.
3. provision only the public key to the verifier-owned key registry; assert no private key bytes exist in any database schema, role setting, session setting, or proof SQL.
4. Sign canonical envelopes in the trusted Python Signer.
5. Verify signatures using the fixed, schema-qualified pgsodium verification function from a SECURITY DEFINER routine.
6. Prove Runtime cannot read or replace public-key registry rows, alter verifier routines, change extension functions, or execute arbitrary privileged functions.
7. Reject forged, altered, expired, wrong-key, wrong-operation, changed-actor, changed-scope, changed-payload, malformed, and replayed envelopes.
8. Prove the verifier rejects valid signatures when current DB authorization or domain invariants no longer hold.
9. Prove atomic grant/revoke, Scope creation, Audit/Outbox append, and rollback under independent Runtime connections.
10. Run an independent extension/function privilege and search_path review.

The proof must fail closed if the required extension or function is absent. It must never silently switch to HMAC.

## 6. Current architecture-document correction

The current HMAC proof's private verifier table contains the same shared secret used by the Python signer. This is a proof limitation, not evidence of a private-key/public-key separation.

Until Option B is proven, describe the current result only as:
- Runtime cannot read the protected HMAC secret through tested privileges;
- the tested verifier rejects forged/altered/expired/replayed HMAC envelopes;
- the proof does not establish asymmetric signer/verifier key separation.

## 7. Recommendation

Proceed with **Option B (Ed25519 + pgsodium) as the preferred disposable-proof candidate**, not as a production commitment. Keep the current HMAC harness as historical evidence and a mechanism baseline, but do not reuse its shared-secret storage model in production while claiming the signing private key remains outside PostgreSQL.

The next gate is a disposable PostgreSQL 18 compatibility/security proof for pgsodium 3.1.11 (or a later reviewed compatible release), followed by independent review. No local database, extension, role, grant, credential, key, application code, migration, or deployment change is authorized by this document.

## 8. References reviewed

- PostgreSQL `pgcrypto` documentation: HMAC uses a shared key; the PGP implementation explicitly lists lack of signing support.
- pgsodium documentation and PGXN release metadata: detached public-key signatures, `crypto_sign_verify_detached`, and the public/private key distinction.
- libsodium public-key signatures documentation: detached signature verification uses the signer's public key.

## 9. Compatibility-proof dependency correction (2026-11-21)

The first PostgreSQL 18 CI build attempt exposed a release-specific dependency requirement that is stricter than the generic historical minimum above:

- The pinned `pgsodium v3.1.11` source includes the `crypto_ipcrypt_*` bindings.
- Those libsodium APIs were introduced in libsodium 1.0.21; the Ubuntu 24.04 archive package installed by the initial proof runner was 1.0.18 and therefore could not compile the extension.
- The upstream pgsodium v3.1.11 release notes explicitly describe IPcrypt support and the libsodium 1.0.22 bump. The compatibility workflow now builds libsodium 1.0.22 from the official upstream release archive, verifies its published SHA-256 before compilation, and records the actual pkg-config version.
- The pgsodium release tag resolves to commit `a8b8a2739bab1f7a07445b1c911e2bd1abf67784`. The upstream Git tag object is reported as unsigned; the CI workflow therefore asserts this exact commit after cloning the tag. This pins the tested source tree but must not be misrepresented as a verified signed release tag.

This correction is limited to reproducible test dependencies. It does not establish that pgsodium builds, installs, loads, or correctly verifies Ed25519 on PostgreSQL 18; those claims remain pending the successful CI run. Nor does it establish extension security, signer isolation, authorization enforcement, replay protection, or production suitability.

## 10. PostgreSQL 18 Ed25519 compatibility and verifier-boundary proof (2026-11-21)

The initial disposable GitHub Actions proof completed successfully on commit `be06d266bfee64eaf816506635436889b33a80a1` (run `44918557526`, job `136889357028`). A second negative-case expansion completed successfully on commit `51d71c5ba4091ebad4cf5b05fd244d60a5664cfe` (run `44918841426`, job `136890199267`). The tested environment reported PostgreSQL 18.7, libsodium 1.0.22, pgsodium source commit `a8b8a2739bab1f7a07445b1c911e2bd1abf67784` (v3.1.11 tag), and PyNaCl 1.5.0.

### 10.1 Proven in this disposable environment

- The pinned pgsodium source compiled and installed against PostgreSQL 18; the detached Ed25519 verifier function was available.
- A keypair and detached signature were generated in an external Python process. PostgreSQL accepted the valid signature and rejected a modified message.
- A separate disposable Runtime role invoked a fixed `SECURITY DEFINER` verifier owned by a NOLOGIN role. The verifier used a fixed search path and checked `session_user`.
- Runtime could not SELECT the public-key registry directly, could not obtain USAGE on the `pgsodium` schema, and could execute the granted verifier API. The verifier owner alone received schema USAGE on `pgsodium`.
- The initial boundary run exposed the extension's broad default schema USAGE grant to PUBLIC. The proof was corrected to revoke that grant and explicitly grant USAGE to the verifier owner; the corrected run passed all steps.

### 10.2 Exact limits — not yet proven

This is a compatibility and narrow privilege-boundary proof only. It does **not** yet prove:

- a complete signed command envelope, canonical serialization, duplicate-key handling, or binding of parsed operation fields to the exact signed bytes;
- expiry, nonce/replay, dynamic key rotation, or revocation behavior;
- that Runtime cannot modify verifier functions or key metadata, invoke the tested direct pgsodium verifier entry point, or use the pgsodium schema in this narrow disposable role setup; a complete extension-object and privileged-entry-point matrix remains unproven;
- PostgreSQL-side re-evaluation of actor, target, role, scope, current authority assignments, domain state transitions, and operation allowlists;
- atomic governance mutation plus Audit/Outbox append, rollback, or concurrent grant/revoke behavior;
- production extension availability, packaging, patching, operational key custody, or deployment suitability;
- isolation from compromise of the Django process.

The keypair and database cluster were ephemeral CI fixtures. No project database, production key, application code, migration, role, grant, or deployment was changed. The proof is not production authorization and does not lift the explicit implementation/production-approval gate in `POSTGRES_PRIVILEGED_WRITE_BOUNDARY_DECISION_v2.md`.

### 10.3 Negative-case expansion (run 44918841426)

The follow-up workflow on commit `51d71c5ba4091ebad4cf5b05fd244d60a5664cfe` completed successfully. Its job log records PASS for each of the following:

- valid external signature accepted;
- tampered message rejected;
- signature generated by a different private key rejected;
- 63-byte malformed signature rejected;
- unknown `key_id` rejected;
- Runtime cannot SELECT or UPDATE the public-key registry;
- Runtime has no USAGE on the `pgsodium` schema and cannot directly call the tested `pgsodium.crypto_sign_verify_detached` entry point;
- Runtime can execute the fixed verifier API;
- Runtime cannot replace the verifier function.

**Important qualification:** unknown-key rejection in this harness is currently enforced by the verifier's hard-coded condition `p_key_id IS DISTINCT FROM 'proof-ed25519-v1'`, before registry lookup. It proves rejection of an unrecognized identifier in this fixed one-key proof, not dynamic registry lookup, key lifecycle, or multi-key rotation behavior. Likewise, the negative privilege probes cover the tested objects and role setup only; they are not a complete audit of every pgsodium callable or PostgreSQL privilege path.

### 10.4 Updated next proof increment

The next increment is a versioned canonical command envelope, followed by database parsing and verification of the exact signed bytes. It must not accept separately supplied unsigned operation/actor/scope/payload parameters. The proposed wire contract and its security constraints are recorded in Section 11 below. Replay/expiry, dynamic key lifecycle, operation allowlists, PostgreSQL authorization re-evaluation, and atomic mutation plus Audit/Outbox rollback remain subsequent proof gates. No Django adapter or production change is authorized.


## 11. Canonical signed-command envelope — architecture proposal (2026-11-21)

This section defines the next **disposable-proof design target**, not an implementation authorization. The objective is to eliminate ambiguity between bytes signed by the external Signer and values consumed by PostgreSQL. A valid signature must authenticate the exact operation and all security-relevant command data; PostgreSQL must parse those same bytes and independently enforce current authorization and domain invariants.

### 11.1 Wire-format decision

Use a versioned, deterministic binary format with fixed field order and explicit lengths/tags. Do not use PostgreSQL `jsonb::text` or independently reserialize JSON on either side as the signature input. Do not allow the caller to provide a signed blob plus a second set of unsigned fields that control the write.

The proposed envelope layout (all integers unsigned/signed as stated and encoded big-endian) is:

1. 8-byte fixed magic/domain prefix: ASCII `PMCATSGN`.
2. 2-byte envelope version (initial candidate: 1).
3. 1-byte algorithm identifier (initial candidate: Ed25519 only).
4. 2-byte key-ID length, followed by key-ID bytes (restricted canonical ASCII; bounded length).
5. 2-byte operation code from a closed registry; unknown values reject.
6. 8-byte issued-at Unix timestamp in microseconds (signed 64-bit).
7. 8-byte expiry Unix timestamp in microseconds (signed 64-bit).
8. 16-byte command UUID.
9. 16-byte nonce (cryptographically random; unique for each signed command).
10. 1-byte actor-type code, followed by an 8-byte stable actor ID.
11. Explicit target-presence tag; when present, target-type code and 8-byte stable target ID.
12. Explicit scope-type code and 8-byte Scope ID; bootstrap-only operations use a separately specified representation and operation code.
13. 2-byte operation-payload schema version.
14. 4-byte payload length followed by the exact canonical operation-payload bytes.

The detached Ed25519 signature is carried separately from the envelope and covers the complete envelope byte sequence, including the magic/domain prefix, version, algorithm, key ID, operation, timestamps, command/nonce IDs, actor, target, Scope, payload schema version, length, and payload. The verifier API accepts only the envelope bytes and signature bytes (plus no caller-controlled authorization fields); it parses the envelope internally and returns or consumes a single parsed command representation derived from those verified bytes.

The above layout is a proposal for proof implementation. Before it is frozen, document maximum lengths, allowed code points, integer ranges, nullable-field encodings, unknown-version behavior, timestamp precision/clock-skew policy, and exact SQL parser bounds. Any malformed, truncated, overlong, duplicate, trailing, or unsupported encoding must fail closed.

### 11.2 Operation-specific payload encoding

The common envelope is not a generic dictionary container. Each operation code selects one closed payload schema with fixed field order and explicit type/length encoding. Examples of separate schemas include:

- Domain Audit+Outbox append: event-registry ID, aggregate type/ID, exact revision reference where applicable, event schema version, and canonical event payload bytes.
- Role grant: Grantor ID/role, target user ID, granted role ID, target Scope ID, created Assignment ID, exact active authority Assignment ID and authority Scope ID, and reason.
- Role revoke: actor/authority evidence, exact assignment ID, target identity, Scope, and reason.
- CATEGORY/ENTITY Scope creation: target identity type/ID, resolved authoritative category evidence where required, requested Scope type, and provenance.

Operation-specific fields that duplicate common actor/target/Scope fields must either be omitted from the body or be required to match exactly; they must never create two competing sources of truth. Payload schemas are versioned independently from the envelope. Event payloads must be produced from the closed event registry, not caller-selected arbitrary JSON.

### 11.3 Parser and signature binding

- The Signer constructs bytes from validated typed command objects; it does not sign caller-supplied raw dictionaries.
- PostgreSQL receives one envelope byte string and one detached signature. The database verifier checks size and fixed header bounds, verifies the signature over the exact received bytes, and only then trusts parsed values.
- The database parser must derive every value used by the protected operation from the same byte string that was verified. No separately supplied actor, role, operation, target, Scope, timestamp, nonce, or payload parameter may influence the write.
- The parser must reject unknown operation codes, unsupported versions/algorithms, invalid type tags, invalid UTF-8/ASCII where specified, integer overflow, invalid lengths, truncated values, and trailing bytes.
- The verifier must enforce the domain prefix to prevent cross-protocol signature reuse.
- Cross-language golden vectors must be generated by the Python Signer and independently parsed/verified by PostgreSQL. Include boundary values, Unicode payload content, null/absent distinctions, maximum lengths, and malformed/truncated variants.
- Signature verification alone is not authorization. After parsing, PostgreSQL re-reads current Actor, Target, Scope, Permission, RolePermission, and active authority Assignment rows, then applies the operation-specific policy and lock-order contract.

### 11.4 Replay, expiry, and idempotency model

The command UUID is the stable idempotency key; the independent 16-byte nonce prevents accidental or malicious reuse of the same signed envelope identity. PostgreSQL must persist consumption under a unique constraint in the same transaction as the protected mutation and Audit/Outbox append. A duplicate command UUID or nonce must not execute a second mutation.

The database must enforce:
- `issued_at <= database_current_time + allowed_clock_skew`;
- `expires_at > database_current_time`;
- `expires_at > issued_at`;
- a bounded maximum envelope lifetime;
- uniqueness of the accepted command identity/nonce for the full replay-retention horizon.

A replay record and protected mutation must commit or roll back together. Failed authorization or failed mutation must not leave a consumed nonce that blocks a legitimate retry unless the contract explicitly defines the command as terminally rejected. This distinction must be covered by tests. Retention cleanup must never remove replay evidence while an envelope could still be accepted; define retention as at least maximum envelope lifetime plus clock-skew and operational safety margin.

### 11.5 Key registry and rotation requirements

Unlike the current one-key proof's literal key-ID allowlist, the next proof must perform a real lookup in a verifier-owned public-key registry. The registry must support multiple keys and explicit states/timestamps (for example pending, active, retiring, revoked) with constraints that prevent ambiguous active signing authority. Runtime cannot directly read or mutate registry rows. The verifier resolves the envelope key ID, validates algorithm and key status against database time and the operation policy, and verifies the signature with that public key.

Tests must cover unknown IDs through actual registry lookup, inactive/not-yet-valid keys, retired keys under the documented historical policy, revoked keys, overlap during rotation, duplicate key IDs, malformed public-key lengths, and unauthorized registry mutation. Private key material remains exclusively outside PostgreSQL.

### 11.6 Proof sequence and explicit boundary

The next disposable proof should be built in small independently testable layers:

1. Python canonical encoder plus fixed golden vectors and negative vectors.
2. PostgreSQL bounded parser that produces typed fields from envelope bytes only.
3. External Ed25519 signature verification over those exact bytes.
4. Dynamic public-key registry lookup and key-state checks.
5. Expiry and replay/idempotency transaction tests.
6. Closed operation registry and per-operation payload validation.
7. PostgreSQL-side authorization re-evaluation and required lock ordering.
8. Atomic protected mutation + Audit/Outbox append, including injected failure rollback and independent-connection concurrency tests.

Do not combine all layers in one large first patch. Each layer must have explicit positive and negative assertions. This proposal does not authorize changes to Django application code, production database objects, migrations, grants, credentials, key custody, deployment, merge, or PR status. The PR remains Draft and unmerged.


## 12. Canonical envelope v1 — first executable codec proof (2026-11-21)

A separate disposable proof package now exists at `devtools/ed25519_envelope_proof/`. It implements only the deterministic Python-side v1 encoder/decoder and its fixed test vectors. It is deliberately isolated from Django, the existing HMAC harness, and any real database or key material.

The wire contract is explicit: big-endian fixed-width integers; 8-byte `PMCATSGN` domain prefix; version 1; Ed25519 algorithm code 1; bounded ASCII key ID; closed operation/actor/target/scope registries; signed 64-bit Unix-microsecond timestamps constrained to non-negative values; non-zero command UUID and 16-byte nonce; explicit target-presence tag; positive signed-BigInteger-compatible identity IDs; payload schema version; and a length-prefixed opaque payload bounded to 1 MiB. The candidate maximum command lifetime is five minutes. The detached signature covers every envelope byte, including the prefix and payload.

The package includes a fixed 113-byte golden vector, round-trip and absent-target checks, UTF-8 payload byte-preservation, Ed25519 signature verification over the exact encoded bytes, mutation of every signed byte, and malformed/truncated/unknown/trailing input rejection. Operation-specific payload validation is intentionally not implemented in this increment.

The GitHub Actions workflow now runs these tests after installing the pinned PyNaCl dependency. The first test execution (run `44920183383`) exposed an incorrect key-ID regex end anchor: valid IDs were rejected. The regex was corrected, and the subsequent code change also excluded owner/migrator-only GLOBAL bootstrap from the Runtime operation registry. The corrected Python codec and existing pgsodium boundary suite passed on commit `82bcdadafe12ac165cfd82237a8257cf1fba02f7`, run `44920379358`. The CI job also runs the independent PostgreSQL 18 pgsodium compatibility and narrow verifier-boundary checks.

**Proof boundary:** a passing Python codec test does not prove PostgreSQL parser parity, key-registry lifecycle, database-time expiry, replay protection, operation payload validity, database authorization re-evaluation, atomic Audit/Outbox writes, concurrency, or signer isolation. The GLOBAL Scope creation and first-admin assignment bootstrap remains owner/migrator-only and is intentionally not a Runtime signed operation in this v1 registry. A first independent PostgreSQL PL/pgSQL parser and golden-vector proof has now been added at `devtools/ed25519_envelope_proof/postgres_parser.sql`. It checks both target-present and target-absent encodings, bounded field parsing, NULL/truncation/trailing/malformed rejection, and is wired into the PostgreSQL 18 workflow. Its CI execution is pending; do not treat parser parity as proven until that step passes. The next increment after parser parity is established must bind Ed25519 verification to the exact envelope bytes before any parsed fields are trusted. No Django integration, production DDL/grants, migration, deployment, merge, or readiness transition is authorized.


### 12.1 Signature-bound PostgreSQL verifier proof (2026-11-21)

The next disposable increment passed on PostgreSQL 18.7 / pgsodium 3.1.11 / libsodium 1.0.22: commit `c9e4c44e961fd9578e91040ebfaef5c8d90438e7`, run `44921685457`.

The proof adds a verifier-owned public-key registry and a single Runtime API accepting only `(envelope_bytes, signature_bytes)`. The verifier obtains the key ID from the bounded parsed envelope, resolves it through the registry, checks the Ed25519 detached signature over the exact original envelope bytes, and returns the parsed command only after signature verification succeeds. The API has a fixed search path and is owned by a NOLOGIN verifier role. Runtime has only the required schema/type usage and EXECUTE on this API.

The CI signer now generates fresh valid and wrong-signer Ed25519 keypairs in Python memory per run. Only the public key, signed envelope, signatures, and a disposable Runtime password are passed to PostgreSQL; private key material is not serialized into the CI environment file or inserted into the database.

Passing assertions include:
- valid signed command accepted and returned fields matched the golden vector;
- tampered payload, wrong private key, unknown key ID (rejected by actual registry lookup), and 63-byte signature rejected;
- Runtime cannot read the public-key registry, use the pgsodium schema, invoke the parser directly, assume the verifier role, or replace the verifier API;
- Runtime can invoke the fixed verifier API, and the existing independent pgsodium public-key-only boundary proof still passes.

**Remaining limits:** the proof registry contains one disposable key and does not yet implement activation/retirement/revocation states, rotation overlap, emergency revocation, or historical verification policy. It does not implement database-time issued-at/expiry checks, replay/nonce retention, idempotent command consumption, operation-specific payload validation, PostgreSQL domain authorization re-evaluation, protected mutation plus Audit/Outbox atomicity, or concurrency. Parsing is bounded and side-effect-free before signature verification; parsed values are not returned or used for authorization until the exact-byte signature check succeeds. This remains proof code, not production implementation.


## 13. Next proof contract: key lifecycle, expiry, and replay (2026-11-21)

The successful signature-bound proof currently has a one-row public-key registry. The next increment must replace that fixed fixture with a multi-key lifecycle model. This is a disposable-proof design target; it does not authorize production schema or application changes.

### 13.1 Public-key registry lifecycle

Candidate verifier-owned registry fields:

- `key_id` — immutable unique ASCII identifier bound into the signed envelope;
- `algorithm` — closed algorithm code; v1 accepts Ed25519 only;
- `public_key` — exactly 32 bytes; public material only;
- `status` — one of `PENDING`, `ACTIVE`, `RETIRING`, `REVOKED`;
- `not_before`, `not_after` — database timestamps bounding key validity;
- `retired_at` — required when status is `RETIRING`;
- `revoked_at` — required when status is `REVOKED`, and an unconditional reject override;
- creation/provenance metadata for owner-managed lifecycle operations.

Verification policy proposal:

- `PENDING`: never accepted.
- `ACTIVE`: accepted only when database time is within the key validity interval and envelope `issued_at` is not before `not_before`.
- `RETIRING`: accepted only for commands issued no later than `retired_at`, and only while within `not_after`. This permits verification overlap while preventing the retiring key from signing new commands after rotation.
- `REVOKED`: always rejected, regardless of envelope timestamps; emergency revocation takes immediate effect.
- Unknown key IDs, unsupported algorithms, malformed public keys, invalid intervals, or inconsistent status/timestamp combinations fail closed.

Rotation is an owner-controlled transition: provision the new key as PENDING, validate its public key, activate it, move the old key to RETIRING with a precise `retired_at`, and later revoke/retire it according to retention policy. Runtime has no registry read/write privileges; only the fixed verifier API can resolve keys. Private keys remain outside PostgreSQL. Multiple ACTIVE/RETIRING verification keys may coexist during a bounded overlap, but signing policy outside the database must select only the designated ACTIVE key.

### 13.2 Database-time validity

The verifier must compare signed Unix-microsecond timestamps to database time, not application-server time:

- `issued_at <= database_now + allowed_clock_skew`;
- `issued_at >= key.not_before`;
- `expires_at > database_now`;
- `expires_at > issued_at`;
- `expires_at - issued_at <= five-minute v1 maximum`;
- key `not_after > database_now`;
- retiring-key commands must have `issued_at <= retired_at`;
- any `revoked_at IS NOT NULL` rejects immediately.

The allowed clock-skew value must be explicit, bounded, and tested at both edges. Use a database wall-clock reading at verification time; transaction-start timestamps alone can become stale in long-running transactions. No client-supplied timestamp can override database time.

### 13.3 Replay and idempotency

The envelope command UUID is the stable idempotency identity; the independent 16-byte nonce is the one-time anti-replay token. The proof must test unique constraints under independent concurrent connections, not only sequential calls.

Candidate replay record:
- command UUID (globally unique);
- nonce (globally unique, or explicitly scoped to key ID with a documented rationale);
- key ID;
- exact envelope digest;
- accepted timestamp and envelope expiry;
- resulting operation/aggregate identity and durable outcome reference as needed for idempotent retry.

Required semantics:
- same command UUID + same envelope digest may return the previously committed outcome without re-executing the mutation;
- same command UUID with different bytes is a hard conflict;
- duplicate nonce is rejected even if the command UUID differs;
- a replay reservation and protected mutation plus Audit/Outbox append commit or roll back in one transaction;
- failed authorization or failed domain mutation must not leave a committed replay reservation;
- concurrent duplicate submissions must result in at most one mutation, enforced by database uniqueness/locking;
- cleanup must retain replay evidence for at least maximum envelope lifetime + allowed clock skew + an operational safety margin.

The exact idempotent-retry result contract and nonce uniqueness scope must be fixed before implementation. Avoid autonomous commits or a separate replay transaction: transaction atomicity is part of the security boundary.

### 13.4 Proof sequence

1. Multi-key registry lookup with PENDING/ACTIVE/RETIRING/REVOKED states and owner-only lifecycle changes.
2. Rotation overlap, retiring-key issue-time cutoff, expiry, future-not-before, and immediate revocation tests.
3. Replay/idempotency schema and same-transaction rollback tests.
4. Two-or-more independent database connections racing the same command UUID and nonce.
5. Only then, operation-specific payload schemas and PostgreSQL authorization re-evaluation for Actor, Target, Scope, Permission, RolePermission, and exact authority Assignment.
6. Protected domain mutation + Audit/Outbox append in one transaction, with injected failures and concurrency checks.

These remain disposable proof gates. They do not authorize Django integration, production DDL/grants, migrations, credentials, deployment, merge, or a readiness transition.

## 14. Key lifecycle and replay contract

The detailed next-increment policy is frozen in `ED25519_KEY_LIFECYCLE_REPLAY_PROOF_CONTRACT_v1.md`. That contract fixes the multi-key state machine, 30-second database-clock skew, exclusive expiry boundaries, global command-ID and nonce uniqueness, exact-envelope SHA-256 identity, idempotent retry/conflict semantics, atomic replay reservation, and minimum retention. The next executable proof must implement and test those rules in the disposable PostgreSQL verifier; this documentation commit is not evidence that the rules are implemented or tested.
