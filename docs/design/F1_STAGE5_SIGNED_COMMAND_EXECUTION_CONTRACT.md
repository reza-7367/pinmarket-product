# F1 Stage 5 — Signed Command Execution Contract

Status: implemented on `feature/f1-provisioning-installer`. Feature Flag `CATALOG_SIGNED_PRODUCT_CREATE_ENABLED` remains **OFF**.
Frozen Design v4.1 and Amendment 001 are unchanged. Runtime INSERT revocation (D4) is **not** part of this stage.

## 1. Runtime execution path
Runtime role `pinmarket_runtime` has `USAGE` on schema `catalog_security` and `EXECUTE` on exactly one function:
`catalog_security.consume_signed_command(envelope bytea, signature bytea)`.
It returns `(result_entity_type text, result_entity_id bigint, result_history_id bigint, was_replay boolean)`.
It is `SECURITY DEFINER`, owned by NOLOGIN `pinmarket_verifier`, requires READ COMMITTED (else `25000`).

## 2. Objects (Installer v4, upgrade from v3 only when the installed manifest equals pinned `manifest_v3.json`)
| Object | Owner | Notes |
|---|---|---|
| `find_verification_key` | `pinmarket_key_registry` | read-only key lookup; optional `FOR SHARE` |
| `parse_envelope`, `ed25519_verify`, `key_is_eligible`, `verify_and_parse`, `lock_and_select_authority`, `consume_signed_command` | `pinmarket_verifier` | only the last is Runtime-executable |
Key registry and ledger tables stay owned by their NOLOGIN owners; ownership is never transferred. The verifier has no key-registry DML.
Verifier privileges: `EXECUTE` on `find_verification_key` and the six ledger API functions; column-level privileges on domain tables
(INSERT on `catalog_product(created_at, created_by_id, category_id, lifecycle_status)`; SELECT on the identity/authority columns; `UPDATE(id)` on category, user and role-assignment tables **only because PostgreSQL requires UPDATE for `FOR UPDATE`/row locks**).

## 3. Verification
`verify_and_parse` parses the fixed binary envelope in SQL, rejects non-canonical S (S ≥ L), wrong lengths, then calls `pgsodium.crypto_sign_verify_detached`.
Key eligibility: ACTIVE or RETIRING, not revoked, `issued_at ≥ not_before`, `issued_at ≤ now+30s`, `expires_at > now`, `not_after > now`; RETIRING keys require `issued_at ≤ retired_at`.
All signature/key/window failures return the same SQLSTATE `22000`, message "signed command verification failed".
Prerequisites (checked fail-closed by the Installer and `900_verify`): pgsodium installed and preloaded, `pgsodium.enable_event_trigger = off`, verifier can use it, RFC 8032 known-answer self-test passes. The pgsodium event trigger is allow-listed in the manifest. The Installer grants nothing on pgsodium.

## 4. Lock order (Global Lock Order preserved)
L1 advisory command + nonce locks → L2 key row `FOR SHARE` → L3 Category `FOR UPDATE` → L4 user `FOR SHARE` → L5 candidate assignments in ascending id `FOR UPDATE` → L6 inserts.
Deviation from §9.3 (recorded decision): the key is first read **without a lock** (phase 1), then re-read `FOR SHARE` and re-verified after L1 (phase 2). This avoids taking L2 before L1, and is proven with two real connections (key revocation races).

## 5. Replay (RP-2) and authorization
New command: nonce check → authority (narrowest ENTITY < CATEGORY < GLOBAL, id tie-break) → scope id/type must equal the signed claim (`PM001`) → ledger attempt → Product INSERT (all required fields explicit) → INITIAL history → outcome. All in one transaction.
Replay: identity (`42501`) → digest (`23505`) → nonce (`23505`) → outcome sanity → **current authorization re-evaluated** against the Category stored in the ledger, not the Product's current Category → scope claim → recorded result with `was_replay=true`. A revoked actor never receives the recorded result.
Error codes: input `22023`; signature/key/window `22000`; not authorized `42501`; conflict/nonce reuse `23505`; scope mismatch `PM001`; missing Category `23503`.

## 6. Django adapter
`create_product_signed(category_id, actor, command_id=None)` takes no locks and calls no function except `consume_signed_command`. The old `lock_product_create_authority` preflight is **removed** (it took locks before the database function and made lock ordering depend on two code paths).
A read-only, lock-free hint (`resolve_product_create_authority`) chooses the Scope claim; the database re-decides. `command_id` is caller-supplied and stable; nonce and payload correlation id are derived deterministically from it so a retry with the same `command_id` is a semantic replay. The adapter never retries by itself and adds no outcome-recovery API.

## 7. P3 / I-1
`revoke_catalog_role` now: lock Scope → lock authority candidates ∪ target assignment in one ascending-pk statement → re-select authority from locked rows. Self-revoke remains allowed (A-005). Proof: SQL two-connection test (old order deadlocks `40P01`, new order does not) and a Django `TransactionTestCase` (executes in an environment with Django only).

## 8. Known limitations
- pgsodium must be preloaded; hosts without it cannot install v4 (fails closed).
- Verifier column UPDATE grants exist solely for row locking.
- D4 (Runtime INSERT revocation), enabling the flag and any deployment are separate gates.
- Local proof runs on PG16 with a synthetic schema; real-schema proof exists only in the PG18 CI job.
