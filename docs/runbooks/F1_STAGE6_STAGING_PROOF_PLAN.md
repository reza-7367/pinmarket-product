# F1 Stage 6 — Staging Proof Plan and Immediate-Stop Criteria

> Readiness document; nothing here has been run on Staging. **Feature Flag OFF; D4 not performed.** Proofs run against the Staging
> database with disposable test data in clearly named test categories; they never use production data or keys. Reuse the repository's tests
> wherever possible: `ops/catalog_security_installer/tests/test_real_schema_signed_command.py` (SQL level) and
> `test_real_schema_django_adapter.py` + `django_adapter_probe.py` (Django adapter as Runtime).

## 1. Proofs (all required)
| ID | Proof | Method | Pass criterion |
|---|---|---|---|
| S-1 | Legacy ORM Product create works (flag OFF) before **and** after Installer v5 | Application smoke as the Runtime login | Product + INITIAL history row created; same result before/after |
| S-2 | `installer verify` clean | CLI | Exit 0 |
| S-3 | Privilege census | `privilege_census.sql` | `PRIVILEGE CENSUS PASSED`; Runtime: EXECUTE on `consume_signed_command` only |
| S-4 | Runtime cannot touch internals | As Runtime: `SELECT/INSERT` on each `catalog_security` table, call each internal function, `CREATE` in `catalog_security` | Every attempt `42501`/permission denied |
| S-5 | pgsodium + Ed25519 self-test on the Staging server | Installer precondition KAT (RFC 8032) inside `install`/`verify` | Passes; reports the pgsodium version |
| S-6 | Signed create end-to-end as Runtime | Adapter probe/management command, **flag still OFF** (adapter called directly) | Product + exactly one INITIAL history + ledger/nonce/outcome rows; returned Product id equals ledger result |
| S-7 | Replay with the same `command_id` | Same call twice | Same Product id, no second Product, `was_replay` true |
| S-8 | Replay after authority revocation | Revoke the actor's assignment, replay | `42501` (not authorized); recorded result not returned |
| S-9 | Negative verification | Bit-flipped envelope/signature, unknown key, revoked key, expired window, wrong actor/scope | All rejected with the generic `22000` (or `42501`/`PM001` where specified); no rows written |
| S-10 | Atomicity | Fault injection already proven in the installer suite; on Staging: a deliberately failing category (missing, `23503`) leaves **no** Product, history, ledger or nonce row | Row counts unchanged |
| S-11 | Concurrency with two independent connections | Same `command_id` from two sessions at once; revoke-versus-consume race; `revoke_catalog_role` deadlock case (P3/I-1) | One effect only; no `40P01`; re-authorisation after lock wait |
| S-12 | Rollback drill | `F1_STAGE6_ROLLBACK_AND_RECOVERY.md` R-1, R-2, R-3 plus the B9 protocol `F1_STAGE8_B9_RESTORE_REVOCATION_REHEARSAL.md` | Each completes as described; R-3 distinguishes the expected pre-install state from installed-state v5 verification; post-marker key revocation remains rejected after restore |

| S-13 | Revocation survives restore | Revoke a throw-away key after the selected backup marker, restore to a new target, reconcile the post-marker revocation through the owner-approved independent source, then submit a pre-signed but unconsumed command | Key remains rejected; no Product/history/ledger/nonce/outcome write; no reactivation path |

**S-13 is blocked** until the owner approves an independent revocation source/reconciliation contract. Do not simulate success by deleting a seed alone.

## 2. Evidence to archive
Command lines, full outputs, timestamps, operator, commit SHA, manifest SHA-256, backup marker id, census output, row counts before/after each proof.

## 3. Immediate-stop criteria (stop the whole Staging run, flag stays OFF, go to the rollback doc)
1. `installer verify` exits non-zero at any time, or the census reports any violation.
2. Runtime obtains **any** privilege beyond the census (a table, an internal function, CREATE, pgsodium).
3. Any signed command succeeds that should be rejected (bad signature, revoked/expired/unknown key, wrong scope, replay after revocation, non-canonical S).
4. A Product exists without its INITIAL history, or a ledger/nonce/outcome row exists without its Product (or vice versa).
5. Duplicate Product for one `command_id`, or one nonce accepted twice.
6. Any deadlock (`40P01`), unexplained `XX000`, or serialization/lock timeout in S-11.
7. Legacy Product create regresses (S-1 fails after the Installer).
8. A secret (signing seed, DB password) appears in any log, output or artifact.
9. Clock skew > 1 s between application and database hosts, or pgsodium self-test failure.
10. Any step requires a manual workaround that the checklist does not contain (never repair by hand; stop and report).
On any stop: do not retry blindly, do not edit ledgers/keys, capture evidence, set/keep flag OFF, notify the owner.

## 4. What these proofs do NOT cover
Production data volumes, ledger growth, provider-specific pgsodium behaviour beyond the server tested, user-facing traffic with the flag ON, and D4. Each needs its own gate.


## 5. Stage 8 B9 — independent authority acceptance evidence (proposal only)

The following evidence is required if DM-108 Option A is approved and implemented. It is not evidence that the mechanism exists today.

| ID | Proof | Procedure | Acceptance |
|---|---|---|---|
| S-14 | External event-first revocation | Commit a synthetic key-revocation event to the independent authority, then simulate local database transition failure | External event remains authoritative; signed-command path stays disabled; retry/reconciliation is idempotent |
| S-15 | Snapshot anti-rollback | Test invalid signature, altered payload, stale snapshot, lower sequence, conflicting event ID and unavailable authority | Every case fails closed; restored local head is never treated as authoritative |
| S-16 | Restore gate binding | Attempt to reuse a readiness authorization against another target, restore marker, release or authority head | Authorization is rejected; only the exact reconciled target can be marked ready |
| S-17 | Post-marker revocation | Revoke after backup marker, restore older marker, reconcile latest external snapshot, submit pre-signed/unconsumed command | Key remains REVOKED; command rejected; no Product/history/ledger/nonce/outcome side effect |

All evidence must be produced on an isolated disposable target with throw-away keys. No real Staging rehearsal is authorized by this proof plan. B9 remains OPEN until the owner approves the architecture and all applicable evidence passes.


| S-18 | Revocation concurrency fence | Attempt signed-command execution while a synthetic key revocation is being committed to the independent authority and local database | Ingress is quiesced and in-flight transactions are drained/fenced before the authority event is effective; no command slips through the external/local transition interval |
