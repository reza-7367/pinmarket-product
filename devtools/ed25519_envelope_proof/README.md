# Canonical Ed25519 envelope — disposable proof

This package is a **disposable, layered PostgreSQL 18 proof**, not production integration. The current CI harness verifies canonical envelope encoding/parsing, exact-byte Ed25519 signatures, multi-key lifecycle, replay/idempotency, signed ROLE_GRANT/ROLE_REVOKE mutations, and signed Product Category transfer apply (operation 6), including paired Audit/Outbox effects. It uses synthetic proof tables and ephemeral CI keys; it does not connect to the real Django Catalog schema, production credentials, production keys, or user data.

## Wire contract v1

All fixed-width integers use network byte order (big-endian). UUIDs use the 16 bytes in RFC 4122/network order. No padding, alignment, optional extension area, duplicate fields, or trailing bytes are permitted.

| Order | Field | Encoding / constraint |
|---|---|---|
| 1 | Domain prefix | 8 bytes, ASCII PMCATSGN |
| 2 | Envelope version | unsigned 16-bit; exactly 1 |
| 3 | Algorithm | unsigned 8-bit; 1 = Ed25519 |
| 4 | Key-ID length | unsigned 16-bit; 1..64 |
| 5 | Key ID | ASCII [A-Za-z0-9][A-Za-z0-9._-]{0,63} |
| 6 | Operation | unsigned 16-bit closed registry: 1 Audit/Outbox append, 2 role grant, 3 role revoke, 4 Category Scope create, 5 Entity Scope create, 6 Product Category transfer apply, 7 Category transfer submit, 8 Category transfer decision |
| 7 | Issued-at | signed 64-bit Unix microseconds; v1 encoder accepts non-negative values |
| 8 | Expires-at | signed 64-bit Unix microseconds; strictly later than issued-at |
| 9 | Command ID | 16-byte non-zero UUID |
| 10 | Nonce | 16 non-zero bytes |
| 11 | Actor type | unsigned 8-bit closed registry: 1 USER, 2 SYSTEM |
| 12 | Actor ID | unsigned 64-bit wire field; restricted to 1..2^63-1 |
| 13 | Target-present | unsigned 8-bit tag; exactly 0 or 1 |
| 14 | Target type and ID | present only for tag 1; type is unsigned 8-bit closed registry (1 USER, 2 CATEGORY, 3 PRODUCT, 4 PRODUCT_MODEL, 5 PRODUCT_VARIANT), ID restricted to 1..2^63-1 |
| 15 | Scope type | unsigned 8-bit closed registry: 1 GLOBAL, 2 CATEGORY, 3 ENTITY |
| 16 | Scope ID | unsigned 64-bit wire field; restricted to 1..2^63-1 |
| 17 | Payload schema version | unsigned 16-bit; 1..65535 |
| 18 | Payload length | unsigned 32-bit; 1..1,048,576 |
| 19 | Payload | exactly the declared number of opaque bytes |

The maximum command lifetime in this candidate v1 is five minutes (300,000,000 microseconds). This is a format-level bound, not a clock check: a future PostgreSQL verifier must compare issued-at/expiry against database time and a separately approved clock-skew policy. Unknown envelope versions, algorithms, operation/type codes, malformed encodings, truncated fields, overlong payloads, and trailing bytes fail closed.

The detached Ed25519 signature covers the complete envelope byte sequence, from the domain prefix through the final payload byte. It is not over a JSON rendering, a parsed object, or a digest supplied independently. The eventual database API must accept only the envelope bytes and signature bytes for the signed command; all operation/actor/target/scope values must be derived from the exact verified byte string.

## Running the proof

Requires Python 3.10+ and PyNaCl 1.5.0:

```bash
python3 -m pip install 'PyNaCl==1.5.0'
python3 -m unittest -v devtools.ed25519_envelope_proof.test_codec
```

The tests include a fixed 113-byte golden vector, round-trip and absent-target canonicality, UTF-8 payload byte preservation, Ed25519 verification over exact bytes, mutation of every signed byte, and malformed/unknown/truncated/trailing input rejection.

## Remaining proof gates

- Retention cleanup semantics and a proof that cleanup cannot reopen a replay window.
- Production schema/privilege integration and Django signer/application integration.
- Production signer custody, isolation from the Django process, and operational key-management procedures.
- Signed Category Transfer submission and decision operations (planned operation codes 7 and 8); operation 6 currently proves apply only.
- Signed CATEGORY/ENTITY Scope creation (operation codes 4 and 5) and a closed, semantic `AUDIT_OUTBOX_APPEND` implementation (operation 1).
- Production compatibility with the existing JSON event consumers, plus backup/recovery and monitoring evidence.

The disposable PostgreSQL proof re-evaluates Catalog authorization and performs signed ROLE_GRANT/ROLE_REVOKE and Product Category transfer-apply fixture mutations with paired Audit/Outbox appends inside the replay transaction. Category transfer submission and reviewer decisions are not yet signed operations. None of these fixtures is production Django schema integration.

Do not copy this proof codec directly into application code. The PostgreSQL parser proof is in `postgres_parser.sql`; it independently parses target-present/absent golden vectors and rejects NULL, malformed, truncated, and trailing input. This parser-only routine does **not** verify Ed25519 signatures. Its parsed fields remain untrusted until a future verifier checks the detached signature over the exact original envelope bytes. Production flow must not use these fields for authorization or mutation before that verification. This work does not authorize application integration, migration, production grants/credentials, deployment, merge, or PR readiness.


**Bootstrap boundary:** creation of the GLOBAL Scope and first-admin assignment is an owner/migrator-only bootstrap procedure, not a Runtime signed operation in this v1 registry. It is intentionally excluded from the operation codes; a future separately reviewed bootstrap contract must not be reachable through the Runtime verifier.


## PostgreSQL parser execution

The PostgreSQL 18 CI workflow runs `postgres_parser.sql` against the isolated cluster after extension setup. It creates only the `proof_envelope_v1` schema in the disposable CI database, revokes PUBLIC access to its schema/functions, and checks field-for-field parity with the same fixed Python vectors. This script must never be run against a development or production database.

## Role-governance payload parser proof (candidate v1)

The proof codec now has explicit target-type codes for every current Catalog ENTITY identity supported by `CatalogScope`: USER=1, CATEGORY=2, PRODUCT=3, PRODUCT_MODEL=4, PRODUCT_VARIANT=5, ATTRIBUTE_DEFINITION=6, ATTRIBUTE_CHOICE=7, BRAND=8, VARIANT_PACKAGE=9, PRODUCT_RELATIONSHIP=10. Existing codes 1–5 remain unchanged.

The role payloads are strict binary structures covered by the outer Ed25519 signature:

- ROLE_GRANT: role code (u8), authority Assignment ID (u64), authority Scope ID (u64), correlation UUID (16 bytes), reason byte length (u16), and NFC UTF-8 reason (1–512 bytes).
- ROLE_REVOKE: target Assignment ID (u64), authority Assignment ID (u64), authority Scope ID (u64), correlation UUID (16 bytes), reason byte length (u16), and NFC UTF-8 reason (1–512 bytes).

Python encoders/decoders and independent PostgreSQL parsers share fixed golden vectors. Both reject unknown role codes, invalid IDs, malformed UTF-8, noncanonical reason text, truncated payloads, and trailing bytes. GitHub Actions run `44931423333` on commit `2a4442fdea08445bdae4589cc65906709fcf3756` passed 17 Python tests and the PostgreSQL payload-parser proof.

**Limitation:** the Python/PostgreSQL payload parsers are serialization proofs; the separate end-to-end role mutation proof validates the role payloads against current database authorization and commits the synthetic role mutation with paired Audit/Outbox rows. Production Django integration and compatibility with the live event consumers remain unproven.


## Signature-bound PostgreSQL verifier proof

The disposable SQL pair `postgres_verifier_provision.sql` and `postgres_verifier_runtime.sql` extends the parser proof with one fixed API: `verify_and_parse(envelope_bytes, signature_bytes)`. The API obtains the key ID from the envelope, looks up the public key in a verifier-owned registry, verifies the Ed25519 signature over the **exact original envelope bytes**, and returns the parsed command only after verification succeeds.

The CI workflow creates fresh signer and wrong-signer keypairs in Python memory for each run. Only the public key, envelope bytes, and signatures are passed to PostgreSQL; private key bytes are not written to the repository, CI environment file, or database. During the isolated verifier-only increment, Runtime is granted EXECUTE on the fixed verifier API. The replay increment then revokes that direct verifier grant and exposes only the atomic consume API, which performs verification internally before reserving replay state. Runtime cannot read or mutate the key/replay ledgers, directly invoke pgsodium or the parser, assume the verifier role, or replace the verifier function.

The passing PostgreSQL 18 run `44927345680` on commit `abf4389932561d9aafbf996e6f6f087b11d6cef7` verified the canonical envelope and exact-byte signature path with multiple keys, including a second independently generated keypair, and retained the Runtime privilege boundary.

The verifier remains a disposable proof. Key lifecycle, expiry, replay, signed role mutations, and Category transfer apply are covered by separate CI stages, but production signer custody, production key provisioning, replay-retention cleanup, Scope creation, generic event append, Category transfer submission/decisions, and Django schema integration remain open. The deterministic golden vector is not a production command. No application integration, migration, production grant/credential, deployment, merge, or readiness transition is authorized.

## Multi-key lifecycle proof

The disposable CI harness includes `postgres_key_lifecycle_proof.sql`. It extends the verifier-owned public-key registry with PENDING/ACTIVE/RETIRING/REVOKED states, immutable key material and validity bounds, forward-only lifecycle transitions, a 30-second database-clock skew rule, expiry checks, and the retiring-key issue-time cutoff. Runtime has no registry SELECT/DML and no EXECUTE on the internal key-policy helper. The proof checks pending/revoked rejection, retiring-key issue-time cutoff, and immutable key material.

**Verification status:** PASS on PostgreSQL 18 / pgsodium 3.1.11 in GitHub Actions run `44930291797`, commit `753592c17938c82d94dbf2e496fee2aeaa203068`. This is a disposable CI proof only; it is not a production key-management implementation.

## Replay and idempotency proof

The disposable replay increment adds `postgres_replay_provision.sql`, `postgres_replay_runtime.sql`, and `test_postgres_replay_concurrency.py`. It uses verifier-owned append-only command, nonce, and synthetic outcome ledgers. Runtime's direct `verify_and_parse` grant is revoked after the replay API is provisioned; Runtime can execute only `consume_signed_command(envelope_bytes, signature_bytes)`.

The proof checks exact-envelope SHA-256 identity, globally unique command IDs and nonces, exact idempotent retry returning the original durable outcome, command-ID conflict rejection, nonce-reuse rejection, rollback after a synthetic domain failure, and two-connection races for duplicate commands and duplicate nonces. A further two-session proof exercises both orderings of consume-versus-revocation: (1) consumption locks first and revocation waits until commit, after which retries are rejected; (2) revocation locks and commits first, after which consumption is rejected. The verifier locks the selected key row `FOR SHARE` through the enclosing transaction.

**Verification status:** PASS on PostgreSQL 18 / pgsodium 3.1.11 in GitHub Actions run `44930291797`, commit `753592c17938c82d94dbf2e496fee2aeaa203068`. The CI run verified one winner for duplicate command and nonce races, both key-revocation race orderings, and final ledger consistency (4 commands, 4 nonces, 4 durable synthetic outcomes). The synthetic outcome is not a production domain mutation, Audit append, or Outbox append. Retention cleanup, payload schemas, domain authorization, real mutation/Audit/Outbox, signer custody, and Django integration remain unverified. Do not run these scripts against any development or production database.

## End-to-end signed Catalog role mutation proof

**Status:** PASS on PostgreSQL 18.7 / pgsodium 3.1.11, GitHub Actions run `44936911536`, commit `6bc6f05ee7fdb2a6503d1604ed5b42760f6a84fb`.

`consume_signed_command` dispatches ROLE_GRANT and ROLE_REVOKE through the verifier-owned mutation function. Current authorization is re-evaluated; the disposable assignment mutation, Audit append, Outbox append, replay reservation, and durable outcome share one transaction. The proof checks exact retry idempotency, current-permission revocation, Runtime least privilege, and rollback at three failure points: after domain mutation, after Audit, and after Outbox.

The successful run verified 9 command/nonce/outcome rows and exactly 5 committed role mutations with 5 paired Audit/Outbox records. A two-connection race of the same signed ROLE_GRANT produced one mutation and one replay with the same durable outcome. The role payload codecs and parser passed the 17-test Python suite.

**Scope limitation:** these are disposable proof tables, not the production Django Catalog schema or ORM services. Generic AUDIT_OUTBOX_APPEND remains a fixed synthetic replay fixture/no-op; only ROLE_GRANT and ROLE_REVOKE have this end-to-end disposable mutation proof. No production migration, grant, credential, deployment, merge, or readiness transition is authorized.


### Signed Product Category transfer payload (candidate v1)

The disposable proof adds operation code `CATEGORY_TRANSFER_APPLY=6` without renumbering existing operations. Its closed binary payload binds transfer, Product, source/target Category, exact SOURCE/TARGET decision rows, exact source/target authority Assignment rows, a non-zero correlation UUID, and the immutable request reason. The envelope independently binds the submitter actor, Product target, and source Category scope. Python and PostgreSQL parsers use the same golden vector and reject duplicate endpoints/decisions/authorities, invalid IDs, malformed UTF-8, non-NFC text, truncation, and trailing bytes.

This increment validates serialization only. It does not yet authorize or apply a transfer, mutate the Product identity, append Audit/Outbox rows, or connect to Django. See `CATALOG_CATEGORY_TRANSFER_SIGNED_OPERATION_v1.md`.


## End-to-end signed Product Category transfer apply proof

**Status:** PASS on PostgreSQL 18.7 / pgsodium 3.1.11, GitHub Actions run `44949613392`, commit `84bada1aeecacf1b5cf963bbc2bbe9ea001c43e1`.

Operation `CATEGORY_TRANSFER_APPLY=6` is now proven against disposable Category/Product/transfer/decision/authority fixtures. The verifier binds the envelope actor, Product target, source Category scope, exact transfer, both side decisions, both authority Assignment IDs, correlation ID, and immutable reason. It re-evaluates active submitter edit authority, both distinct active CATALOG_ADMIN reviewers, exact side-specific CATEGORY scopes, `catalog.permission_manage`, current Product source, and target published-leaf eligibility. Locks follow signing key → sorted Category identities → Product → transfer → decisions → reviewer/submitter authority Assignments → users.

One transaction updates Product.category, inserts one TRANSFER assignment-history row, marks the transfer COMMITTED, appends the registry-defined `PRODUCT_CATEGORY_TRANSFER_COMMITTED` Audit/Outbox pair, and records the replay outcome. The event uses `catalog.product_category_transfer.committed.v1` and aggregate `catalog.productcategorytransfer`, matching `CATALOG_SIGNED_EVENT_REGISTRY_v1.md`.

The CI proof passed exact retry, two distinct commands racing one transfer, rollback injection after Product update/history/transfer/Audit/Outbox, and rejection of malformed/mismatched envelopes, unapproved transfers, stale source, non-leaf/draft-only targets, wrong authority, inactive reviewer, revoked submitter authority, revoked reviewer authority, and revoked permission. Runtime has no direct DML on protected proof tables and cannot invoke internal verifier helpers.

**Scope limitation:** this proves only the final APPLY operation. The transfer aggregate's SUBMIT and reviewer DECISION inserts are still not exposed through signed Runtime operations; the next proof increment must add those operations before claiming a complete transfer lifecycle. The proof uses synthetic tables, not the Django Catalog schema, and does not authorize production integration, migration, key provisioning, deployment, merge, or PR readiness.


## Reconciliation update — signed Category Transfer lifecycle proof (2026-11-22)

This update supersedes the earlier statements in this README that SUBMIT and reviewer DECIDE were still planned or that operation 6 was the only proven transfer operation.

The disposable proof now exercises the complete signed Product Category Transfer lifecycle:
- Operation 7: signed SUBMIT creates the immutable request identity and enters SUBMITTED.
- Operation 8: signed SOURCE/TARGET DECIDE validates each reviewer and authority; one approval remains SUBMITTED, two distinct side approvals reach APPROVED, and a rejection reaches terminal REJECTED without changing Product.category.
- Operation 6: signed APPLY revalidates the approved transfer and current authority, then atomically updates Product.category, appends immutable assignment history, commits the transfer, writes the exact Audit/Outbox pair, and records the replay outcome.

**Verified CI:** PostgreSQL 18 / pgsodium Ed25519 workflow run `44979444345`, tested commit `fac566dd6d2a211b8912a455e30ffae668c68001` — SUCCESS. The run log confirms:
- Full SUBMIT → SOURCE/TARGET approval → APPLY lifecycle.
- Rejection path preserves the original Product category.
- Current database authority is re-evaluated; revoked submitter/reviewer/authority and revoked permission cases are rejected.
- Two independent signed commands racing one transfer produce one commit and one rejection.
- Exact Audit/Outbox registry, replay, rollback, immutable history, and Runtime isolation checks pass.

The tested proof commit is an ancestor of the current Catalog branch head at the time of this update, so this evidence applies to the current disposable proof source.

**Remaining proof gates:** signed CATEGORY/ENTITY Scope creation (operations 4 and 5), semantic generic AUDIT_OUTBOX_APPEND (operation 1), and a separately controlled GLOBAL bootstrap path. This entire proof still uses synthetic proof tables and does not constitute integration with the real Django Catalog schema, actual application Runtime credentials, production signer custody, migrations, or deployment. Do not copy the proof SQL into production.

## Architecture reconciliation — Runtime-callable verifier and Actor trust boundary (2026-11-22)

The authoritative current architecture decision is POSTGRES_PRIVILEGED_WRITE_BOUNDARY_DECISION_v2.md. Under its database-only SQL-compromise threat model, the ordinary non-owner Runtime login may EXECUTE only the fixed consume_signed_command(envelope_bytes, signature_bytes) verifier API (and only after the real-schema implementation is separately reviewed and approved). It must not have direct protected-table DML or access to verifier internals, public-key registry, replay ledgers, or key-policy helpers.

The separate Governance LOGIN described in earlier v1 design/proof-plan documents is not part of this selected synchronous design. Those statements are retained as historical alternatives and must not be interpreted as current acceptance requirements.

The trusted Django application authenticates the request and binds request.user to the signed Actor fields before invoking its internal typed signer capability. PostgreSQL verifies the signature and independently rechecks current domain authorization/state. The signature does not independently authenticate the browser session. Full Django-process/host compromise is outside the current threat model; if that threat is added, a separately authenticated signer/identity boundary is mandatory.

**Proof limitation remains unchanged:** the successful disposable Ed25519 lifecycle run uses synthetic proof tables and a synthetic Runtime role. It is not actual Django schema integration, production signer custody, real Runtime-role acceptance, or deployment authorization. No production integration or rollout is authorized.