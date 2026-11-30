# F1 Stage 8 — B9 Restore, Revocation and Recovery Rehearsal Protocol

**Status: protocol drafted; operational rehearsal and one security design dependency remain OPEN.**
This is a readiness document only. It does not authorize a Staging/Production restore, key operation, role/grant change, deployment, D4, or Feature Flag change. Keep `CATALOG_SIGNED_PRODUCT_CREATE_ENABLED=0`.

## 1. Purpose and scope

B9 must demonstrate that the recovery path preserves the security boundary, not merely that a database archive can be loaded.

The rehearsal is performed only on an isolated, disposable, copy-shaped environment with synthetic data and throw-away keys. Never restore over the source/failing database. Preserve the source for forensics. Record the exact candidate commit, Installer manifest SHA-256, PostgreSQL/extension versions, backup/PITR marker, operator, timestamps and evidence locations.

B9 has two distinct restore cases; do not conflate them:

- **Pre-install recovery:** restore a marker taken before Installer objects were installed. The expected result is an uninstalled database; `installer verify` must report “not installed” (non-zero is expected for this state). Reinstallation is a separately approved R-4 action.
- **Installed-state recovery:** restore a backup/PITR point containing the Installer v5 objects and signed-command data. The expected result is `installer verify` exit 0, with only the documented five CHECK-expression forms accepted by the v5 restore allow-list. Verify all remaining invariants and data explicitly.

## 2. Mandatory safety controls

1. Keep the signed-create Feature Flag OFF and stop all writers before the restore point is taken.
2. Restore into a newly created isolated database/cluster target; never overwrite the source or a live target.
3. Use synthetic identities, Products, command IDs, nonces and throw-away signing keys. No production key or production customer data.
4. Do not put database dumps, role dumps, private seeds, passwords, connection strings or unredacted provider exports in GitHub or CI artifacts.
5. Database-level `pg_dump` does not include cluster-global roles/tablespaces. A DBA must separately inventory/reconcile target roles and grants through the approved provider/DBA process; do not blindly replay source role/password dumps into a target. PostgreSQL documents the distinction between `pg_dump` and `pg_dumpall` global objects.
6. Keep the original source database intact for forensic comparison. Any unexpected drift is a stop condition; do not hand-edit catalogs, ledgers, key rows or constraints to make verification pass.

## 3. Rehearsal sequence

### R-1 — Establish the controlled baseline

- Record source and target environment identity, PostgreSQL major/minor, pgsodium and PostGIS versions, Installer version and manifest SHA-256.
- Record the backup/PITR marker and the exact recovery objective (pre-install or installed-state).
- Capture read-only baseline outputs: Installer verification, strict privilege census, role/ownership inventory, key registry status, key audit rows, command/nonce/outcome counts, and a known synthetic replay result.
- Confirm the Feature Flag is OFF and no application writer is connected.

### R-2 — Rehearse revocation before restore

- Register and activate a throw-away public key through the approved key-operator process.
- Demonstrate a valid signed command with that key.
- Revoke the throw-away key using the supported one-way transition. Demonstrate that a newly submitted command signed by that key is rejected with the expected generic verification failure and writes no Product/history/ledger/nonce/outcome rows.
- Capture the key identifier, transition audit evidence and before/after row counts. Never capture or retain the private seed in the evidence bundle.

### R-3 — Restore to a new target

- Restore the selected marker into a fresh database/cluster target.
- For installed-state recovery, run Installer v5 `verify`, strict privilege census, ownership/grant checks, append-only negative checks and semantic replay checks.
- For pre-install recovery, confirm the expected “not installed” state; do not misclassify it as an Installer verification failure. R-4 is separate.
- Compare the restored state against the baseline and record every difference. For installed-state v5 restore, the verifier may emit its documented note for exactly five approved CHECK-expression renderings; any other drift fails the rehearsal.

### R-4 — Reconcile cluster-global and key-revocation state

This is a mandatory security gate, not an optional cleanup step.

- Reconcile database roles, memberships, ownership and grants using the approved target-specific DBA/provider process. Database-only dump success does not prove cluster-global state was restored.
- Compare every key's restored status and audit history with the authoritative revocation/retirement events that occurred after the selected recovery marker.
- Prove that a key revoked after the marker remains rejected after restore, including commands signed before revocation but not yet consumed.
- Verify that no revoked key is reactivated and that the corresponding private seed remains unavailable to the dedicated signer.
- Preserve the original revocation event evidence and record how it was reconciled into the restored target.

**OPEN SECURITY DEPENDENCY:** The current architecture does not yet define an independent, durable source of truth or a fully specified replay procedure for key revocations that occurred after the restored marker. Secret deletion alone is insufficient proof: it prevents new signatures but does not, by itself, prove that a restored ACTIVE public-key row cannot verify an already signed command. Do not invent or silently assume a mechanism. B9 cannot be closed until the owner approves a recovery-safe revocation source/reconciliation contract and a test proves it.

### R-5 — Post-restore acceptance

All applicable checks must pass:

- Installer v5 verification and strict privilege census.
- Exact role ownership and Runtime/Verifier/Signer privilege boundaries.
- Revoked-key fail-closed proof after restore; no reactivation path.
- Exact replay returns the original outcome where retained; conflicting command_id and nonce reuse remain rejected.
- Append-only protection remains active for key audit and security ledgers.
- Product/history/ledger/outcome relationships are internally consistent.
- Legacy Product creation remains functional with the Feature Flag OFF.
- Clock and version evidence remains valid for the target environment.
- No secrets appear in logs, shell history, artifacts or evidence.

### R-6 — Evidence and cleanup

Archive redacted command outputs, timestamps, operator/observer identities, marker ID, source/target identifiers, version tuple, manifest SHA, verification/census results, before/after counts, replay/revocation results, durations and deviations. Store sensitive backup artifacts only in the approved encrypted backup location. Destroy only the uniquely labelled disposable target and throw-away secret material under the approved cleanup procedure; never delete source evidence or production records.

## 4. Stop conditions

Stop immediately, keep the flag OFF and preserve evidence if:
- a key revoked after the recovery marker is accepted;
- a revoked key becomes ACTIVE or can be reactivated;
- a key's post-marker revocation history cannot be authoritatively reconstructed;
- Runtime gains any privilege beyond the approved census;
- Installer v5 reports any unapproved drift;
- ledger, nonce, outcome, Product or history consistency differs unexpectedly;
- any secret is exposed;
- recovery requires manual mutation of protected tables or undocumented workarounds.

## 5. Closure criteria

B9 is closed only when:
1. The owner-approved revocation reconciliation contract exists and is implemented/tested in an isolated rehearsal.
2. Both pre-install and installed-state restore expectations are unambiguous and proven.
3. Role/global-object reconciliation is documented and verified.
4. Installer v5, privilege census, replay, append-only, key-revocation and legacy-path proofs pass.
5. A complete evidence bundle and restore duration are reviewed by the owner and DBA/security operators.

Until then: **B9 OPEN — disposable mechanism tests are not Staging acceptance.**

## 6. References

- `docs/runbooks/F1_STAGE6_ROLLBACK_AND_RECOVERY.md`
- `docs/runbooks/F1_STAGE6_STAGING_PROOF_PLAN.md`
- `docs/runbooks/F1_STAGE6_STAGING_READINESS_CHECKLIST.md`
- PostgreSQL 18 `pg_dump` and `pg_dumpall` documentation: https://www.postgresql.org/docs/18/app-pgdump.html and https://www.postgresql.org/docs/18/app-pg-dumpall.html


## 7. Approved independent authority architecture (DM-108)

The owner has approved the provider-neutral Option A architecture: an independent append-only revocation journal, canonical authority-signed snapshots and an external recovery gate outside the product database's rollback domain. The binding contract is `docs/design/F1_STAGE8_B9_INDEPENDENT_REVOCATION_AUTHORITY_CONTRACT.md`; the option comparison is retained in `docs/design/F1_STAGE8_B9_INDEPENDENT_REVOCATION_AUTHORITY_PROPOSAL.md`.

The required event ordering is external durable revocation event first, local one-way database transition second. If the local transition fails after the external event commits, the operation remains pending and the signed-command path stays disabled until reconciliation. During restore, the recovery coordinator must obtain the latest authority head independently, verify the signed snapshot, reconcile every post-marker revocation and prove that pre-signed/unconsumed commands from revoked keys are rejected.

A readiness bit stored only in the restored database is not a sufficient gate. The external gate must be bound to the exact target, restore marker, release and authority head. The authority signing key must be separate from Product signing keys. Provider, trust bootstrap, storage schema, endpoint and implementation are intentionally not selected.

The architecture is approved, but provider selection, implementation, operational controls and isolated rehearsal remain open. B9 remains OPEN until implementation gates are met and the isolated restore/concurrency rehearsal passes.


**Concurrency control for any future revocation workflow:** before the independent authority records a revocation as effective, signed-command ingress must be quiesced and in-flight signed-command transactions drained or conclusively fenced. Otherwise a command could be accepted in the interval between external event commit and the local database REVOKED transition. This gate must be outside the database restore domain. The concurrency test is mandatory before B9 closure.


## 8. Trust bootstrap and snapshot signer verification (DM-109 — approved architecture)

Before any future restore rehearsal can accept an authority snapshot, the verifier must obtain its root trust anchor from a separately controlled trust store, not from the Product DB, restored backup, snapshot itself or an untrusted authority endpoint. It must validate the signed trust manifest, authority identity, trust epoch, manifest sequence, key ID, snapshot-signing purpose, algorithm allow-list and key status. It must then verify the snapshot signature and independently discover the latest authority journal head. Signature validity alone is not freshness.

The proposed design uses an offline root trust anchor, a separate online authority snapshot-signing key and monotonic trust epoch/head state held by the external recovery gate. Online-key rotation and compromise recovery must fail closed; a compromised online key cannot authorize its own replacement. Root-key loss/compromise requires a separately approved recovery trust ceremony. See `docs/design/F1_STAGE8_B9_TRUST_BOOTSTRAP_AND_AUTHORITY_KEY_CUSTODY_PROPOSAL.md`.

The trust hierarchy and security invariants are owner-approved. Concrete algorithms, provider, trust-store transport, quorum/recovery-anchor model, named custodians and ceremony details remain deferred. Do not generate keys, create secrets, provision a provider, change trust configuration or conduct a real key ceremony under this architecture approval. The negative trust tests are mandatory for the future isolated acceptance plan. B9 remains OPEN.


## 9. Approved journal integrity and freshness acceptance extension (DM-110)

The following checks are mandatory additions to the isolated B9 acceptance suite under approved DM-110 architecture. They are test requirements, not authorization to perform production operations:
- tamper, reorder, delete or fork journal events and verify predecessor-chain detection;
- truncate the journal suffix and verify detection against an independently retained latest head;
- replay an older but validly signed checkpoint and verify readiness denial;
- reject same-sequence/different-digest, sequence gaps, predecessor mismatch and journal-generation rollback;
- prove journal-writer and Product Runtime cannot reset or lower checkpoint-registry state;
- make the registry unavailable during revocation and verify ingress remains quiesced;
- fail checkpoint publication after journal append and verify idempotent reconciliation without declaring revocation complete;
- restore older Product DB/journal copies against a newer registry head and prove post-checkpoint revocations remain effective;
- prove registry recovery cannot bootstrap itself from the journal under examination.

Design history: `docs/design/F1_STAGE8_B9_JOURNAL_INTEGRITY_AND_FRESHNESS_PROPOSAL.md`. Binding approved contract: `docs/design/F1_STAGE8_B9_JOURNAL_INTEGRITY_AND_FRESHNESS_CONTRACT.md`. DM-110 architecture is approved; implementation and isolated proof remain outstanding. B9 remains OPEN.

## 10. Registry continuity and disaster-recovery rehearsal (DM-111 proposal)

**This section records a proposed control only. It is not an approved operational procedure until DM-111 is approved and implementation/evidence exist.**

The registry itself must not be treated as its own freshness authority. Any registry backup is an untrusted candidate until reconciled against append-only continuity receipts held outside the registry's storage, backup, administrative and restore failure domains.

Proposed rehearsal cases:
- Restore a backup older than the latest independent continuity receipt; detect staleness and advance only from authenticated contiguous evidence.
- Alter, delete, duplicate or fork a receipt; require rejection and preserve evidence.
- Make witnesses unavailable or inconsistent; prove that recovery gate and signed-command ingress remain closed.
- Attempt registry rollback or continuity-evidence deletion using registry-administrator, journal-writer, Runtime and Product-signer identities; prove denial and audit.
- Simulate registry loss and rebuild in quarantine; prove all committed revocations and pre-signed/unconsumed command rejections survive.
- Simulate total continuity-evidence loss; prove no automatic fallback to the journal or old registry backup and no re-genesis without new authority generation, prior-key/command invalidation and separate approval.
- Verify recovery attestation binds exact target, registry generation, release, trust epoch, manifest sequence, journal head and independent receipts.

**Stop conditions:** no unique latest head; missing or conflicting receipts; witness disagreement; invalid trust manifest/signature; journal/registry mismatch; incomplete revocation reconciliation; inability to prove prior-generation key/command invalidation. In any such case, preserve evidence, keep the gate closed and do not re-enable signed-command ingress.

DM-113 subsequently approved the two-Witness 2-of-2 protocol and its receipt/reconciliation rules. Emergency re-genesis ceremony, provider and operational execution remain separately gated. Do not run this rehearsal against Staging or Production without separate authorization.

## 11. DM-113 protocol rehearsal additions (design-only)

Before any implementation approval, add isolated fault-injection coverage for:
- crash/lost response at Witness PREPARED, Registry CAS commit and Witness COMMITTED boundaries;
- same `advancement_id` retry and changed-payload conflict;
- Registry commit with unavailable Witness and unknown Registry outcome;
- single-flight enforcement while an advancement remains unresolved;
- coordinator restart and exact-request reconciliation;
- concurrent competing candidates and stale/forked receipt rejection;
- permanent loss/restore of either side without self-bootstrap;
- final revocation acknowledgement only after durable journal, Registry and Witness evidence.

For every ambiguous state, the expected outcome is quarantine/closed gate, preserved evidence and no manual sequence reset. These are acceptance criteria under the approved DM-113 architecture, not permission to run a rehearsal against Staging or Production.

## 12. DM-113 approved two-Witness protocol rehearsal

Phase 1 acceptance requires two independently administered Witness domains (2-of-2): both durable PREPARED receipts before Registry CAS and both durable COMMITTED receipts after verification of the same Registry receipt. Inject loss/unavailability at each boundary. No 1-of-2 fallback, synthetic receipt, timeout abort, silent replacement or Registry-only success is permitted.

Test stable advancement_id retry, conflicting payload rejection, Registry linearizability, durable lookup/read-after-write, coordinator restart, exact-history restoration of a failed Witness, and permanent Witness loss. If exact witness history cannot be independently restored, the authority generation remains disabled. Verify separate administration/credentials and restricted coordinator permissions. These remain isolated pre-implementation acceptance criteria; this runbook does not authorize Staging or Production execution.

## 13. DM-114 Root/ERA custody and emergency re-anchoring acceptance

Before B9 closure, isolated tests must verify Root 2-of-3 and ERA 2-of-3 quorum enforcement, independent observer evidence and zero personnel overlap; single-custodian/trustee denial; Root/ERA isolation from Product and online authority systems; loss/compromise fail-closed behavior; dual-channel fingerprint verification; tampered/replayed emergency authorization rejection; atomic verifier trust-store update; monotonic manifest anti-rollback; no fabricated predecessor continuity; and full DM-110/111/113 authority-head reconciliation before any separately authorized reopening.

These are design acceptance criteria. This runbook does not authorize key ceremonies, provider provisioning or Staging/Production execution.

## 14. DM-115 Witness independence and common-mode fault-injection evidence

Before infrastructure qualification, produce the failure-domain diagram, identity/admin matrix, storage/backup/restore evidence, region/facility evidence and common-mode dependency register. In isolated testing, compromise each Witness admin/control plane separately; attempt cross-domain privilege escalation; lose/rollback one Witness backup; interrupt shared DNS/network/time/monitoring dependencies; and prove no single actor can alter both histories. Verify third-domain Registry/Gate separation, 2-of-2 receipts and fail-closed behavior. Do not accept account/region labels as proof of independence.

These are acceptance requirements, not permission to provision infrastructure or run Staging/Production exercises.


## 15. DM-116 final readiness and acceptance gate

The binding cross-DM execution-readiness matrix, dependency order, 20 acceptance test families, evidence provenance, severity policy and B9 exit criteria are maintained in `docs/design/F1_STAGE8_B9_FINAL_EXECUTION_READINESS_AND_ACCEPTANCE_PACKAGE.md`. Use that package as the acceptance index; this runbook remains the operational rehearsal procedure.

B9 remains OPEN until every mandatory exit criterion is evidenced, reviewed and separately recorded. Architecture approval does not authorize execution. No Staging/Production restore, provider provisioning, key/secret ceremony, code/schema/SQL/migration, role/grant change, D4, deployment or Feature Flag change is authorized by DM-116. Keep `CATALOG_SIGNED_PRODUCT_CREATE_ENABLED=0`.
