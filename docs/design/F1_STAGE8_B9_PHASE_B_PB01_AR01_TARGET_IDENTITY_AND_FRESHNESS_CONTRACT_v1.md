# F1 Stage 8 — B9 PB-01 AR-01 Target Identity and Restore-Safe Freshness Contract

**Status:** Phase B design supplement — proposed, provider-neutral, not independently approved.  
**Parent:** DM-108, DM-109, DM-110, DM-114, DM-115 and DM-116.  
**Review finding:** PB-01 / AR-01.  
**Scope:** exact execution-target identity, restore-domain separation, current Gate-generation proof and stale-lease rejection.  
**Not authorized:** implementation, code, SQL/schema/migrations, roles/grants, cryptographic/provider selection, credentials/keys/secrets, infrastructure, Staging/Production access, restore, D4, deployment or Feature Flag changes.  
**Feature flag:** `CATALOG_SIGNED_PRODUCT_CREATE_ENABLED=0` — MUST remain OFF.

## 1. Decision and security invariant

A Product-DB row, database name, caller-supplied target string, mutable session setting, HTTP header, backup metadata or previously valid bearer lease is not sufficient evidence of the current execution target or current Recovery Gate generation.

The verifier must establish both facts independently at the command-execution boundary:

1. **Target authenticity:** this invocation is executing against the exact database target authorized by the current Gate policy, not merely a database carrying copied identity rows.
2. **Freshness:** the Gate generation and admission policy are current now, not merely valid when a lease was issued.

At least one required input for each fact must originate outside the Product DB restore/rollback domain and be authenticated at the execution boundary. If either fact cannot be established, the invocation is rejected before any Stage 5 mutation.

This is a necessary logical requirement, not a claim that a generic PostgreSQL installation already provides such an identity or attestation facility.

## 2. Threat model and impossibility boundary

Assume an attacker or recovery operator can restore an older Product DB backup, including its local Gate projection, cached public verification material and any lease-verification rows. The attacker may also replay a lease that was correctly signed before the Gate closed.

If the execution verifier sees only those restored rows and that old lease, its input is indistinguishable from the earlier legitimate state. No SQL predicate, timestamp comparison, local sequence, copied target UUID or signature check can distinguish the two worlds.

Therefore:
- A static signed lease plus local projection is insufficient.
- A target identifier stored only in the Product DB is insufficient.
- A signature-valid lease is not proof that its generation remains current.
- A database restore must not recreate authority to admit commands.
- There is no safe fallback to cached state when the independent freshness source is unavailable.

## 3. Required logical trust inputs

The execution boundary must verify a fresh, authenticated admission context containing at least:

- protocol version;
- immutable Gate identity and Gate trust generation;
- immutable target identity and target incarnation;
- authority ID and authority generation;
- current gate/fencing generation;
- exact release identity;
- unique invocation/admission ID;
- exact Product command_id and semantic request digest;
- permitted command purpose/scope;
- freshness challenge or equivalent anti-replay value;
- issuance/expiry metadata as supplementary limits, never as the sole freshness proof;
- signer key identity and dedicated `GATE_ADMISSION_LEASE` purpose;
- authenticated proof that the Gate currently recognizes this target/release/generation as admitted.

The target identity must distinguish replacement instances and restored clones. A restored database must not be able to assert the identity of the original live target merely by restoring a row or configuration value.

The exact source and attestation mechanism for target identity remain a technology-selection gate. Candidate classes may include a non-restorable target-bound attestation, a trusted execution-side agent with protected identity, or an authenticated live Gate challenge bound to an independently controlled target registry. No candidate is selected here.

## 4. Per-invocation freshness protocol

A readiness authorization remains one-time and is not itself a reusable command lease.

For each signed-command invocation, the execution boundary must:

1. Establish the actual target identity using the trusted target-identity mechanism; do not accept the identity from the caller or Product DB.
2. Obtain a fresh challenge/admission context from the independently administered Gate freshness authority, bound to that target, release, authority generation and current gate generation.
3. Bind the context to one invocation/admission ID, one command_id and the canonical semantic request digest. A context for another command or digest is rejected.
4. Verify the dedicated Gate lease-signing identity, purpose, trust generation and lifecycle against independently protected current trust state.
5. Verify that the challenge/context has not been consumed, superseded or invalidated and that the Gate still reports the exact target/release/generation as admitted.
6. Enter the existing Stage 5 transaction only after these checks, acquiring L0 before L1–L6 and retaining the required admission fence through transaction completion.
7. Record the exact admission-context reference with the durable command outcome, without storing secrets or treating the local record as freshness authority.

If the Gate cannot be reached, its state is uncertain, the target attestation is unavailable, or the context cannot be proven current, reject before mutation. Do not use a previously cached successful response as a substitute.

The exact transport and whether the freshness exchange is implemented by a database extension, trusted local agent, execution proxy plus independently enforced network isolation, or another reviewed mechanism are intentionally undecided. Any proposed mechanism must prove that no alternate database path or stolen/misrouted credential can bypass the check.

## 5. Restore, failover and target-replacement behavior

| Event | Required behavior |
|---|---|
| Product DB restored to an earlier snapshot | Restored local Gate state is diagnostic only; no command admitted until fresh target identity and current Gate generation are independently re-established |
| Restored clone starts beside original target | Clone has a distinct target incarnation and is denied unless separately registered and authorized |
| Original target is replaced | New target identity requires a new readiness/activation cycle; old target lease/context is invalid |
| PostgreSQL failover to a replica/new primary | Admission remains denied until the actual execution target/incarnation and current Gate generation are re-attested |
| Gate closes or advances generation | All contexts from prior generation are rejected, including contexts whose signatures and expiry remain valid |
| Gate signer rotates/revokes | Old signer trust is rejected according to independently current Gate trust state; Product DB restore cannot reinstate it |
| Freshness service unavailable or inconsistent | Fail closed before Stage 5 writes; retain auditable unknown outcome only if a durable invocation had already begun |
| Target identity cannot be distinguished from a restored clone | The design is not acceptable for Phase B closure; ingress remains disabled |

A restore rehearsal must include both same-target restore and replacement-target/clone scenarios. Testing only a normal process restart is insufficient.

## 6. Separation from the existing Stage 5 lock protocol

This contract does not authorize a change to Stage 5 SQL, function signature, grants or Installer manifest.

The existing lock order remains authoritative. The eventual implementation design must prove:
- admission verification occurs before any Stage 5 domain mutation;
- L0 is acquired before L1–L6 and held through COMMIT/ROLLBACK;
- Gate close prevents new admissions before waiting for existing L0 holders to drain;
- no P3 path acquires L0 after Scope/Assignment locks;
- the target/freshness check cannot be bypassed by direct function invocation, alternate credentials, connection pooling or a privileged Runtime path.

The existing two-argument `consume_signed_command(envelope, signature)` contract and current `pinmarket_runtime` EXECUTE grant are not silently amended by this proposal. Any eventual function/privilege change requires a separate explicit authorization and Installer compatibility review.

## 7. Minimum adversarial acceptance evidence

Use disposable isolated environments and synthetic identities only.

1. Restore a pre-close backup containing an old OPEN projection and replay a previously valid lease: reject before mutation.
2. Restore the same backup while the original target remains active: prove the restored clone cannot impersonate the original target.
3. Replace the target while retaining the Product DB contents: reject old target identity and old admission context.
4. Advance Gate generation while an old signed context remains unexpired: reject it.
5. Replay one invocation context with a different command_id or semantic digest: reject.
6. Replay the same invocation context concurrently: at most one transaction may be admitted.
7. Disable or make the independent freshness authority unavailable: reject before Stage 5 mutation.
8. Present stale cached trust material after Gate signer rotation/revocation: reject.
9. Attempt direct database-function invocation with the application Runtime identity and with a misrouted/stolen execution credential: prove the alternate path is denied.
10. Exercise PostgreSQL failover, transaction pooling, cancellation and backend loss while proving no stale admission or lock-order violation.
11. Verify rejected requests produce zero writes to Product, ledger, command outcome, key state and history tables.
12. Verify all accepted admission evidence is bound to the exact target incarnation, release, Gate generation, command_id and semantic digest.

A test pass is meaningful only when the test harness itself cannot supply the trusted target identity or freshness answer on behalf of the component being tested.

## 8. Phase B disposition

This contract makes the required security property and failure behavior explicit, but it does not select or prove a concrete target-attestation/freshness mechanism. AR-01 therefore remains OPEN until an implementation-neutral independent review accepts a realizable execution-boundary mechanism and later isolated adversarial tests prove it.

PB-01 remains OPEN. PB-03 remains OPEN for Gate lease trust bootstrap/lifecycle. PB-07 remains OPEN for cross-domain activation and ingress receipts. Phase B is not closed.

## 9. Explicit non-authorization

Documentation-only proposal. No implementation, provider, cryptographic suite, credential, key/secret, infrastructure, code, SQL, schema, migration, role/grant, Staging/Production, restore, D4, deployment or Feature Flag change is authorized.

`CATALOG_SIGNED_PRODUCT_CREATE_ENABLED=0` MUST remain OFF.
