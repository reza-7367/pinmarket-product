# F1 Stage 4 — Semantic Command / Nonce / Outcome Ledgers / Installer v3 (contract)

Status: implemented on `feature/f1-provisioning-installer`; evidence = disposable-PostgreSQL tests only (not production proof).
Does not modify the frozen design (v4.1) or Amendment 001. No cryptography, no `verify_and_parse`, no `consume_signed_command`, no Product Create (Stage 5+).
Basis: Frozen §9 / §13, D-F1-3, D-F1-6, D-F1-7, Amendment 001.

## Objects (schema `catalog_security`, schema owner stays `pinmarket_key_registry`)
New NOLOGIN role `pinmarket_command_ledger` (no members, no memberships, no login) is the **sole owner and sole writer** of everything below.

| Object | Kind | Owner |
|---|---|---|
| `command_ledger` | table | `pinmarket_command_ledger` |
| `nonce_ledger` | table | `pinmarket_command_ledger` |
| `command_outcomes` | table | `pinmarket_command_ledger` |
| `compute_request_digest(int,int,int,bigint,int,bigint,int,bytea)` | IMMUTABLE INVOKER, `search_path = pg_catalog, pg_temp` | ledger |
| `lock_command_and_nonce(uuid,uuid)` | INVOKER-safe helper (advisory xact locks) | ledger |
| `record_command_attempt(...16 args)` | SECURITY DEFINER | ledger |
| `record_command_outcome(uuid,bytea,uuid,int,bigint,bigint)` | SECURITY DEFINER | ledger |
| `find_command(uuid)`, `find_nonce(uuid)` | STABLE SECURITY DEFINER | ledger |
| `command_ledger_insert_guard_fn()`, `command_ledger_complete_fn()` | trigger functions | ledger |

All functions: `REVOKE ALL FROM PUBLIC`, ACL = owner only, `search_path` pinned (`pg_catalog, catalog_security, pg_temp` for DEFINER functions). Tables have **empty ACLs** (no grants to anyone). **No EXECUTE is granted to any role by the package**: Stage 5 will grant EXECUTE on exactly the API it needs to `pinmarket_verifier` (D-S4-8). Runtime has no schema USAGE, no table privilege, no EXECUTE.

## Digest (Frozen §9.2)
`request_digest = SHA-256( "PMCATSEM" ‖ u16 digest_version ‖ u16 operation ‖ u8 actor_type ‖ u64 actor_id ‖ target ‖ u16 payload_schema_version ‖ u32 len(payload) ‖ payload )`, big-endian; `target = 0x00` (absent) or `0x01 ‖ u8 target_type ‖ u64 target_id`. Digest version 1. Excluded: scope, nonce, issued_at, expires_at, key_id, command_id, envelope. The function has no parameter for them. The digest is **computed by the database** (never supplied by the caller) and a CHECK (`command_ledger_digest_matches_semantics`) re-computes it from the stored columns. Validation errors: SQLSTATE 22023. Payload 1 B..1 MiB. Golden vectors (pinned in the tests, checked against an independent Python `struct` implementation):

| Case | sha256 |
|---|---|
| op 9, user 42, target (2,7), psv 1, payload 16×0x11 | `431f038bcb70709afdada58e088b946d3ca9bbb6c7301ca5b4d23aa4a0e0e1b9` |
| same, actor_type 2 (system) id 1 | `2b516c3d5bdd8fb5f378f246e881c2287ae1b98fc8756b6aea0b64b9b6aa213a` |
| op 1, no target, payload `x` | `bd63c9d2f98e3f714eba3e31c9744a060f2ac68cdd6aebd6c7f8dee018413cb9` |
| max ids / psv 65535 | `b4b8f2140cde6ec87a297420f4c8654184b125d2c17b81468a8509ef6e0dc54e` |
| payload 16×0x12 | `06ae3ff1ef8feb93c5c0e4cfc03da3340fa75b02951de5b44b4fde417f37630f` |
| psv 2 | `791f9e9ae1b521abe21f2f9ce81de60b04a5291c8c6b27b05c0c64a25a2f17df` |
| target id 8 | `e154b3af0009f6f5a6c350e8dbca195a202c1a97c994f4d36b976af4ea600b8b` |

## Schema
- `command_ledger`: `command_id uuid PK` (non-zero, caller supplied, stable), `digest_version` (=1), `request_digest` (32 B), `operation` (1..9), `actor_type` (1 user / 2 system), `actor_id ≥ 1`, `target_type/target_id` (both NULL or both set), `payload_schema_version`, `payload`, audit metadata (`recorded_at/txid/backend_pid/session_user`). `UNIQUE(command_id, request_digest)` for composite FKs.
- `nonce_ledger`: `nonce uuid PK` (non-zero), `command_id`+`request_digest` → FK `command_ledger(command_id, request_digest)` RESTRICT, `UNIQUE(command_id)` (exactly one **executed** attempt per command), `UNIQUE(nonce, command_id)`, `key_id`, `envelope_digest` (32 B), `issued_at < expires_at`, `scope_type 1..3`, `scope_id ≥ 0`, audit metadata. Scope/time/key live **here** (attempt metadata), not in the semantic identity.
- `command_outcomes`: `command_id PK`, `UNIQUE(nonce)`, FKs `(command_id, request_digest)` → command_ledger and `(nonce, command_id)` → nonce_ledger, all RESTRICT/NO ACTION; `outcome_status = 'SUCCEEDED'` (only successful commits are ledgered; failures roll back, see below), `result_schema_version = 1`, `result_entity_type/id`, `result_history_id` (replay-safe result: identities only, no payload copy), `committed_at/txid/…`.
- No sequences, no `ON DELETE CASCADE`, no cleanup function (no `purge/prune/expire/delete` objects exist; asserted).

## Enforcement (database-level)
- `*_no_update_delete` (type 27) and `*_no_truncate` (type 34) triggers → `append_only_guard_fn` (reused from Stage 3): UPDATE/DELETE/TRUNCATE rejected for **every** role, including the ledger role itself and the schema owner.
- `*_insert_guard` BEFORE INSERT → `command_ledger_insert_guard_fn`: only `current_user = pinmarket_command_ledger` (i.e. through the API functions) may insert; blocks a superuser that has not deliberately `SET ROLE`d.
- Deferred constraint trigger `command_ledger_complete` (AFTER INSERT on `command_ledger`, DEFERRABLE INITIALLY DEFERRED): a command cannot commit without its nonce row **and** its outcome row → command + nonce + outcome (+ the business effect written in the same transaction) are atomic.
- All of the above is part of the manifest and checked by `900_verify.sql` (owners, ACLs, `prosecdef`, `proconfig`, **volatility/strictness** (new), body hashes, constraints/columns/indexes via `table_defs.json`, triggers incl. deferrability, role census).

## Command lifecycle (what Stage 5 will wrap around the Product insert)
1. `lock_command_and_nonce(command_id, nonce)` (L1). Requires READ COMMITTED (25000 otherwise).
2. `find_command(command_id)`:
   - found, digest equal → **REPLAY**: return the recorded outcome identity; **no write at all, no nonce consumed** (a re-signed replay with a fresh nonce is allowed and leaves no trace — D-S4-5);
   - found, digest different → SQLSTATE 23505 `command_id` conflict, no effect.
3. not found: `find_nonce(nonce)` not null → nonce reuse → 23505 (also enforced by `nonce_ledger_pkey`).
4. `record_command_attempt(...)` inserts `command_ledger` then `nonce_ledger` (L6), computing the digest itself.
5. business effect (Stage 5), then `record_command_outcome(...)`.
6. COMMIT. Any error anywhere ⇒ the whole transaction rolls back; the failed attempt's nonce and command_id remain **unconsumed**, so a retry with the same `command_id` (same or new nonce) executes exactly once.
There is deliberately **no** `get_command_outcome(command_id, actor_id, request_digest)` (D-F1-6); recovery is a re-submitted signed envelope.

## Concurrency and lock order
Advisory transaction locks `hashtextextended('PMCMD:'||command_id,0)` and `hashtextextended('PMNON:'||nonce,0)` are taken in **ascending numeric order** (one lock if equal) → crossed (command, nonce) pairs cannot deadlock (tested, 6 rounds, no 40P01). They are L1 in the Global Lock Order; ledger inserts are L6 (last) and take no other lock domain (no FK leaves the three ledger tables). The API does not trust that the lock was taken: if a caller forgot it, the unique constraints still give "one winner, loser 23505", never two effects. Proven with two independent psql backends: same command/same digest (winner CREATED, loser REPLAY, one effect); same command/different digest (loser 23505, no effect); different commands/same nonce (exactly one succeeds; 4 head-to-head repetitions); same command/different nonce (one nonce row, one effect); winner failure then waiter executes once; concurrent outcome writers (one row, original stands).

## Ownership / threat model
Lesson from the Stage 3 gate applied from the start: no role that can DML directly owns a table reachable by a LOGIN-capable or API-callable identity. Table/function owner `pinmarket_command_ledger` is NOLOGIN with no members; the verifier owns none of the ledger objects (its forged "matching unit" insert is denied 42501, tested); registry/key_admin/migrator/runtime/history-writer are denied every operation (tests enumerate `has_table_privilege`/`has_function_privilege` for all). Superuser is outside the threat model (can `SET ROLE` the ledger role or disable triggers — pinned by a test).
Residual: the schema owner `pinmarket_key_registry` can `DROP` objects in `catalog_security` (including ledger tables) — no unvetted code may ever run as that role; drift is detected by verify but not preventable by PostgreSQL ownership rules.

## Retention
No automatic cleanup in Phase 1: the ledgers grow monotonically; any future archival needs its own approved design (partitioning/export) and a manifest version. The installer never drops or recreates a ledger table and never rolls data back.

## Installer v3
`manifest_version 3`, `previous_manifest_sha256` = sha256 of the pinned `manifest_v2.json` (byte copy of the v2 manifest; `manifest_v1.json`/`manifest_v2.json` are never edited). `apply` runs v1+v2+v3 blocks (the v2 block is skipped on upgrade). `upgrade` requires the installed state to equal the pinned v2 (state row version/checksum), verifies it against `manifest_v2.json` **before any DDL** (tolerating only the role that is new in v3), then applies only the v3 delta and appends one `installer_state` row. Drifted v2 objects, wrong state checksum, tampered/missing `manifest_v2.json`, newer-than-package state, or a v1 estate (no jump) → refused, nothing changed. Same version → verify-only no-op. Operator flow: `install --phase all` (roles first creates `pinmarket_command_ledger`, then the verified upgrade). A frozen copy of the v2 package (`tests/fixtures/installer_v2/`) is used to test the real v2→v3 path, including equality of upgraded and fresh state and preservation of existing key-registry data.

## Tests (`tests/test_command_ledgers.py`, 65 tests)
Digest golden vectors + layout + exclusions + validation; constraint/FK contract via direct inserts as the ledger role; API semantics and metadata; privilege/ownership census and bypass attempts (verifier, registry, superuser guards); append-only/no-cleanup; atomicity probe (test-only SECURITY DEFINER function owned by a test role with failure injection after attempt/effect/outcome, replay, conflict, nonce reuse; scaffolding grants are in the test, never in the manifest); two-backend concurrency; installer idempotency, drift mutations, v2→v3 upgrade.

## Known limitations
- Verifier EXECUTE grant and the signed-envelope recovery path are Stage 5; nothing calls the API in production yet.
- `outcome_status` is only SUCCEEDED (failures are rollbacks); a durable FAILED outcome would need a separate autonomous-transaction design (not approved).
- The advisory lock is a convention enforced by Stage 5 code; the DB constraints are the backstop.
- Evidence is disposable-DB only (PG16 local, PG18 CI); no real-DB migration was performed.

## Relationship to Frozen / Amendment 001
Implements Frozen §9.2 exactly (digest) and the ledger split of §9; D-F1-6 respected (no outcome lookup by `command_id/actor_id/digest`); no deviation from Amendment 001. Nothing in Frozen or the Amendment was edited.

## New decisions (none conflicts with Frozen/Amendment 001)
- D-S4-1 Dedicated NOLOGIN owner/writer `pinmarket_command_ledger`; verifier and registry own no ledger object.
- D-S4-2 Digest is computed in the database and re-verified by a CHECK; callers never supply it.
- D-S4-3 One executed attempt (one nonce) per command: `UNIQUE(command_id)` on `nonce_ledger`.
- D-S4-4 Command + nonce + outcome atomicity by deferred constraint trigger.
- D-S4-5 A replay (same command_id, equal digest) writes nothing and consumes no nonce.
- D-S4-6 Only successful outcomes are ledgered (`SUCCEEDED`); failure ⇒ rollback ⇒ retry allowed.
- D-S4-7 Advisory locks (command, nonce) in ascending numeric order; READ COMMITTED required.
- D-S4-8 The package grants no EXECUTE on the ledger API; Stage 5 grants the minimum to the verifier.
- D-S4-9 Verify checks function volatility/strictness when the manifest declares them.
