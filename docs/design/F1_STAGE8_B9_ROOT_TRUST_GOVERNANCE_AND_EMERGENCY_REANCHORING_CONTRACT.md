# F1 Stage 8 — DM-114 Approved Contract: Root Trust Governance and Emergency Re-anchoring

**Status:** APPROVED ARCHITECTURE CONTRACT — owner approval recorded 2026-11-30 by explicit delegation to the architecture lead.  
**Parent:** DM-109 trust hierarchy; DM-108/110/111/112/113 remain in force.  
**Scope:** root-key custody, emergency recovery authority, manifest distribution, rotation and loss/compromise rules.  
**Not authorized:** provider/algorithm selection, key generation, secret creation, infrastructure, code, schema, SQL, migration, role/grant changes, deployment, restore, D4 or Feature Flag changes.

## 1. Governing principles

The root of trust must not be controlled by one person, one credential, one online service, one backup, or one failure domain. Root recovery must not depend on the compromised root key. Recovery must not bootstrap trust from Product DB, Registry, journal, snapshots or backups being examined. Any uncertainty disables signed-command readiness.

DM-109's three-layer hierarchy remains binding:
1. Offline Root Trust Anchor signs trust manifests.
2. Online Authority Snapshot-Signing Key signs only authority snapshots.
3. External Recovery-Gate Trust State maintains monotonic trust epoch, manifest sequence and accepted authority head.

## 2. Root custody — approved 2-of-3 control

- Root private-key use is governed by **2-of-3 independent custodians**. No single custodian can authorize, reconstruct, export or use the root signing capability.
- Custodians are individually authenticated and separately administered. At least two must participate in every root-signing ceremony; a separate independent observer records the ceremony and is not counted toward the two.
- Root material remains offline or in a dedicated offline signing environment. It is never accessible to Product/authority runtime, Django, CI, Product DB, online snapshot signer, Runtime DB identity or Recovery Gate runtime.
- Root generation, signing, rotation, backup and recovery ceremonies require dual control, observer evidence, inventory and post-ceremony verification.
- Root backup uses a controlled 2-of-3 recovery arrangement across separately secured custody locations. No single backup medium, person or site is sufficient. Concrete secret-sharing/custody technology is an implementation security-review gate; no custom cryptographic construction.
- Custodians, observer, locations and access procedures must be named and independently vetted before production use. Names and sites are not embedded in this architecture contract.

## 3. Independent Emergency Recovery Authority (ERA)

A separate **Emergency Recovery Authority** is established solely to authorize replacement of the Root Trust Anchor when the root key is lost, suspected compromised or no longer trustworthy.

- ERA is independent of the Root key, online snapshot-signing key, journal, Registry, Witnesses, Product DB, CI and Recovery Gate runtime.
- ERA authorization requires **2-of-3 independent recovery trustees**, with an independent observer. Recovery trustees are not the same three individuals as Root custodians; no individual may satisfy both quorums.
- ERA cannot sign routine trust manifests, authority snapshots, revocation events or Product commands. Its only authority is to authorize a new Root Trust Anchor and a strictly scoped emergency trust transition.
- ERA public verification material and fingerprint are pinned at initial bootstrap in the independently controlled Recovery Gate trust store and in a separately held offline recovery record. Both are verified through two separately controlled channels/records.
- ERA private authorization capability remains offline, with controlled 2-of-3 backup/recovery. It is never stored in Product systems or online runtime.
- The ERA key/threshold technology is not selected here; it must be reviewed and tested before any production bootstrap.

If both ERA quorum and its independently pinned verification material are lost or cannot be trusted, there is no self-service root replacement. The affected authority generation remains disabled. Any new authority generation requires a separate explicit owner-approved re-genesis plan under DM-111 and invalidation of all prior-generation keys/commands.

## 4. Emergency re-anchoring procedure

1. Immediately close Recovery Gate and quiesce signed-command ingress; fence in-flight operations.
2. Declare root trust unavailable/compromised; preserve evidence and suspend all manifests chaining to the affected root.
3. Verify ERA authorization using the pre-pinned ERA trust material, independent of the affected root and Product systems.
4. Convene 2-of-3 recovery trustees plus independent observer; record identities, approvals, evidence, incident scope and target authority generation.
5. Generate a new root key under the approved offline 2-of-3 custody ceremony, with a new immutable root_key_id and fingerprint.
6. ERA-authorize a narrowly scoped emergency re-anchor record binding old/new root IDs, authority ID/generation, trust epoch transition, reason, incident reference, predecessor trust state and intended recovery target.
7. Verify the new root fingerprint through two independent controlled channels/records; install the new public root pin into the external Recovery Gate trust store through a controlled authenticated procedure.
8. Publish a new root-signed trust manifest with strictly increased trust epoch and manifest sequence, explicit retirement/revocation of affected old root/online keys, and predecessor linkage to the last independently trusted state where available.
9. Rebuild authority snapshots from the independently protected journal and verify the latest head against both Witnesses and Registry (DM-110/111/113).
10. Reconcile all post-marker revocations, restore target and candidate release; run the full isolated acceptance suite.
11. Keep gate closed until all evidence and approvals are complete. Reopening is a separately authorized operational action, not automatic completion of this ceremony.

If the prior root state cannot be established, do not fabricate predecessor continuity. Use a new authority generation only through the separate DM-111 re-genesis path; all prior-generation Product signing keys and commands are invalidated.

## 5. Manifest distribution and verifier trust-store update

- Trust manifests are public signed metadata; private key material is never distributed with them.
- Distribution may use multiple channels, including an authenticated control plane and a separately controlled offline artifact channel. No single transport channel is trusted as the root of authenticity.
- Every verifier validates the pinned root/ERA trust material, signature, authority ID, version, epoch, sequence, predecessor digest, key purpose/status and monotonic external gate state.
- Verifiers reject rollback, fork, duplicate sequence with different content, unknown key/purpose/algorithm, malformed or non-canonical encoding, stale manifest and trust-store downgrade.
- Trust-store changes are atomic at the verifier boundary: a verifier must hold either the previously accepted complete trust state or the newly verified complete state; it must never observe a partially installed trust bundle.
- A verifier may cache public metadata, but cached state cannot override the independently discovered latest epoch/manifest sequence/head.
- Loss of all distribution channels is an availability incident, not permission to accept an unverified manifest.

## 6. Rotation and compromise policy

- Routine Root rotation is authorized by the existing trusted Root under 2-of-3 custody and creates a new immutable root_key_id, increased trust epoch and manifest sequence. New root pin is verified out-of-band before cutover.
- Routine online snapshot-key rotation remains governed by DM-109 and must not create a conflicting or untrusted cutover interval.
- Suspected Root compromise closes the gate immediately; no manifest signed solely by the affected Root can restore trust. ERA procedure is mandatory.
- Suspected ERA compromise/loss closes the gate. ERA cannot replace itself. If independent ERA trust cannot be proven, authority generation remains disabled and any re-genesis requires separate owner approval.
- No emergency path may weaken DM-108/109/110/111/112/113 or revive retired/revoked keys.

## 7. Audit, separation and tests

Every ceremony records authenticated participants, quorum approvals, independent observer, key IDs/fingerprints, authority generation, trust epoch/manifest sequence, predecessor digest, incident/change reference, timestamps, verification results and final gate state. Never log private key material, secret shares, credentials or sensitive command payloads.

Mandatory tests before B9 closure:
1. One Root custodian alone cannot sign/use/recover Root.
2. One ERA trustee alone cannot authorize re-anchoring.
3. Root and ERA quorums cannot be satisfied by overlapping individuals.
4. Product/Runtime/CI/online signer cannot access Root or ERA private material.
5. Root compromise cannot be repaired by a manifest signed only by the compromised Root.
6. ERA-authorized re-anchor succeeds only with 2-of-3 trustees and independent observer evidence.
7. Lost/compromised ERA fails closed; no self-replacement.
8. Wrong ERA fingerprint/channel, altered emergency record and replayed authorization fail closed.
9. New root fingerprint verified through two independent channels before trust-store update.
10. Manifest distribution tamper, rollback, fork and partial trust-store update fail closed.
11. Product DB/Registry/journal backup cannot roll back Root/ERA pins or monotonic gate state.
12. Recovery with missing predecessor continuity requires new authority generation; no fabricated continuity.
13. All ceremonies preserve separation, audit completeness and secret redaction.

## 8. Decisions closed and implementation gates

**Closed by DM-114:** Root custody quorum 2-of-3; separate ERA quorum 2-of-3; no overlap between Root custodians and ERA trustees; independent observer; ERA scope limited to root re-anchoring; fail-closed permanent-loss rule; dual-channel fingerprint verification; atomic verifier trust-store update; emergency procedure and mandatory tests.

**Still implementation/operational gates:** vetted threshold/secret-sharing mechanism, algorithms and serialization, offline signing hardware/process, trust-store technology, transport implementation, provider/failure-domain choice, named custodians/trustees/observer, physical custody locations, ceremony evidence, RTO/RPO/SLO, operational alert thresholds and isolated acceptance evidence. These cannot weaken the closed invariants.

## 9. Status and authorization

DM-114 is an approved architecture contract. DM-109 is refined by this contract; all its core trust separation invariants remain in force. B9 remains OPEN pending implementation and isolated proof.

No implementation, provider selection, key/secret generation or provisioning, infrastructure, code, schema, SQL, migration, role/grant, deployment, restore, D4 or Feature Flag action is authorized. Keep `CATALOG_SIGNED_PRODUCT_CREATE_ENABLED=0`.
