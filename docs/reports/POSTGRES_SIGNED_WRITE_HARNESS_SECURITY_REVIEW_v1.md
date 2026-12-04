# PinMarket — Disposable Signed-Write Harness Security Review v1

**Status:** Static security review of proof-only SQL/Python — no production implementation authorization  
**Branch:** `architecture/reconciliation-v3.2`  
**Reviewed commit:** `7fc542061d437225d84dea8ffd6c9e9140ab6c41`  
**Related:** `POSTGRES_RUNTIME_PRIVILEGE_PROOF_REVIEW_v1.md`, `POSTGRES_PRIVILEGED_WRITE_BOUNDARY_DECISION_v2.md`

## 1. Scope

This review examines the disposable-only verifier routine and proof driver in:

- `devtools/postgres_privilege_proof/provision_verifier.sql`
- `devtools/postgres_privilege_proof/verify.py`
- `devtools/postgres_privilege_proof/prepare_fixtures.py`
- `devtools/postgres_privilege_proof/run.sh`

The workflow's successful result is valid for the assertions it actually runs. The findings below identify what that PASS does not establish and what must change before this SQL is adapted for application use. The disposable SQL must not be copied into a production migration unchanged.

## 2. Findings

### H-01 — Proof signer and Runtime SQL client are not process-isolated

**Evidence:** `run.sh` passes `PROOF_SIGNING_KEY_HEX` and `PROOF_RUNTIME_PASSWORD` into the same `verify.py` process. That process loads both values, constructs HMAC envelopes, and connects as `pinmarket_runtime`.

**Impact:** The proof demonstrates that the database Runtime role cannot SELECT the verifier's stored key and that forged signatures are rejected when the key is absent. It does not demonstrate a process boundary between the ordinary Runtime application and the signer. It also does not demonstrate that a compromised SQL session cannot access the application signing key through any application integration path.

**Required:** Keep this as a clearly labeled database-mechanism simulation. For application integration, define the signer API and secret injection boundary; add tests proving SQL-execution paths cannot request arbitrary signatures or read key material. Explicitly state that full Django-process compromise remains out of scope.

### H-02 — SQL verifier does not enforce Catalog permission authorization

**Evidence:** The routine checks that the signed `actor_id` refers to an active user. It does not query `CatalogPermission`, `CatalogRolePermission`, or the actor's active `CatalogRoleAssignment` rows to prove `catalog.permission_manage` in the exact target scope.

**Impact:** Anyone able to obtain a valid signature for an arbitrary role command could grant/revoke a role without the current application permission model being re-evaluated by SQL. The proof driver itself signs commands without calling `has_catalog_permission()`.

**Required:** The trusted Django service must perform full authentication, active-state, exact-scope permission, self-escalation, target/role validation, and lock-order checks before signing. Integration tests must prove unauthorized actors cannot obtain signatures. The signer must be a narrow internal API, not callable as a generic signing oracle.

### H-03 — Role grant verifier does not independently enforce self-escalation or authorization policy

**Evidence:** The grant branch validates the target is active, the scope exists, and the role string is in the four-value allowlist, then inserts the assignment. It does not reject `actor_id = target_user_id`, validate `catalog.permission_manage`, or independently evaluate whether the actor can manage the target scope.

**Impact:** The database routine is not a complete authorization engine. It relies on the trusted signer to authorize the exact command.

**Required:** Preserve the application service as the policy authority and bind all decision inputs to the signed command. Add explicit negative integration tests for self-grant, scope escalation, inactive actors/targets, unsupported scope shapes, duplicate active grants, and last-global-admin removal. Keep DB constraints as a second line of defense.

### H-04 — Domain-event branch accepts broad event/entity labels and does not validate target identity/revision existence

**Evidence:** The `DOMAIN_EVENT` branch accepts any non-empty action up to 64 characters, any event type beginning with `catalog.`, and any entity type beginning with `catalog.` with a positive numeric entity ID. It does not verify that the entity exists or that the revision belongs to that identity.

**Impact:** A signer bug or overly broad signing interface could produce apparently valid audit/outbox rows about nonexistent or mismatched entities. The current database model stores entity/revision labels and IDs rather than enforcing a generic foreign key, so the routine must not assume referential correctness.

**Required:** Define per-event-family schemas and allowlists. The application service must resolve and validate the exact entity and revision before signing. Where practical, the database routine should validate supported entity/revision pairs against real tables. Add negative tests for nonexistent IDs, mismatched identity/revision pairs, unsupported action/event-type combinations, and payload-field substitution.

### H-05 — The current proof covers only a GLOBAL scope fixture and a narrow set of positive cases

**Evidence:** `prepare_fixtures.py` creates two synthetic users and one GLOBAL scope. The positive grant/revoke proof therefore does not exercise CATEGORY or ENTITY scope behavior, real `catalog.permission_manage` assignment resolution, self-escalation, or service lock order.

**Impact:** It is a focused privilege-mechanism proof, not a scope-authorization or concurrency proof.

**Required:** Add application-level PostgreSQL integration coverage using GLOBAL, CATEGORY, and ENTITY scopes, with actors who have permission in one scope but not another. Include concurrent grant/revoke and revocation-vs-authorization races using the same lock order as production services.

### H-06 — Signature comparison and canonical-envelope rules need a production-grade specification

**Evidence:** The routine computes HMAC-SHA256 over the exact UTF-8 payload and compares the resulting `bytea` to the supplied signature using SQL `IS DISTINCT FROM`. The Python proof serializes JSON with sorted keys and compact separators, but the SQL routine does not independently enforce that canonical representation.

**Impact:** The exact-byte MAC correctly binds the submitted byte sequence, but the current code does not define a complete cross-language canonicalization contract or demonstrate constant-time comparison behavior. Ambiguous JSON inputs, duplicate keys, numeric/string coercions, timestamp formatting, and Unicode normalization must not be left to incidental parser behavior.

**Required:** Specify canonical serialization and strict field typing/versioning. Reject duplicate keys and non-canonical encodings at the trusted signer boundary (and verify canonical bytes in SQL where feasible). Select and document a constant-time MAC verification strategy or explicitly assess timing leakage under the deployment network threat model. Add cross-language golden vectors and malformed-envelope tests.

### H-07 — Key lifecycle is not represented by the proof

**Evidence:** The SQL routine accepts only `proof-v1`; the verifier key table has a single key entry; the proof creates one ephemeral key and removes the container.

**Impact:** No evidence exists for production key IDs, rotation overlap, revocation, compromised-key response, or historical command verification policy.

**Required:** Design key versioning, rotation, rollback, revocation, secret delivery, and incident response before any persistent deployment. A key ID must be cryptographically bound to the payload and mapped to a verifier key under controlled rotation policy.

### H-08 — Proof-only broad SELECT grants must not become the production grant template

**Evidence:** The harness grants `SELECT ON ALL TABLES IN SCHEMA public` to Runtime to support its narrow checks, then specifically revokes DML on the three protected tables.

**Impact:** This is acceptable only as a disposable test shortcut. It does not prove a least-privilege production grant set and may expose unrelated tables if copied to production.

**Required:** Production grants must be generated from an explicit per-app/model operation inventory and tested under the actual Runtime login. Do not reuse the harness's broad SELECT grant.


### H-09 — HMAC proof stores the signing secret inside PostgreSQL (HIGH)

**Evidence:** `verify.py` loads `PROOF_SIGNING_KEY_HEX` and uses it to create HMAC-SHA256 signatures. `provision_verifier.sql` inserts the same bytes into `proof_private.signing_keys`; the SECURITY DEFINER verifier reads those bytes and recomputes HMAC.

**Impact:** The proof establishes that Runtime cannot read the shared secret through the tested privileges. It does not establish asymmetric signer/verifier key separation or that the signing secret is absent from PostgreSQL. The verifier-side HMAC key is itself capable of creating valid signatures.

**Required:** Keep the HMAC result labeled as a shared-secret proof only. The preferred production candidate is an asymmetric signature: private key outside PostgreSQL and public key inside the verifier registry. Evaluate Ed25519 with a pinned, reviewed `pgsodium` release and its `crypto_sign_verify_detached` function in a new disposable PostgreSQL proof. Fail closed if the extension is unavailable; do not silently fall back to HMAC while claiming private-key separation.

## 3. Reconciled interpretation of the CI PASS

The successful workflow proves:

- migration identity and owner-role separation in the disposable database;
- tested Runtime denial of direct protected-table DML and DDL;
- GUC spoofing does not bypass table privileges;
- the proof-only HMAC verifier rejects the tested forged, altered, expired, and replayed envelopes;
- the tested signed role/event writes and rollback behavior work atomically in the disposable database.

It does **not** prove:

- the current Django services call a signer or verifier;
- the signer is isolated from SQL execution or production Runtime secrets;
- actor permissions and exact scope are checked before every signed command;
- the database routine alone enforces full Catalog authorization;
- all existing event call sites preserve their behavior under least-privilege grants;
- production key rotation, monitoring, retention, or incident response.

## 4. Required next technical stage

Before implementation:
1. Freeze the signed-envelope schema and canonical serialization.
2. Design the application signer interface and prove that only authorized domain services can request signatures.
3. Split audit-event and role-governance signing contracts.
4. Add real Django/PostgreSQL integration tests for scope authorization, self-escalation, event truthfulness, and concurrency.
5. Narrow verifier grants and remove proof-only shortcuts in a new disposable proof iteration.
6. Re-run the full proof and independent security review.

No production SQL, migrations, credentials, grants, or Django service code is changed or authorized by this review.
