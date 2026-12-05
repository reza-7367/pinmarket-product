# F1 Stage 8 — B9 Phase B Root/ERA Bootstrap, Manifest and Trust-Transition Interfaces

**Status:** Phase B design supplement — proposed, provider-neutral, not independently approved.  
**Review finding:** PB-03.  
**Parents:** DM-109 approved trust bootstrap and authority key custody; DM-114 approved Root governance and Emergency Recovery Authority (ERA); DM-108/110/113/116.  
**Scope:** logical ceremony records, trust-manifest envelope, bootstrap verification, routine Root transition, emergency re-anchoring, atomic trust-store update and fail-closed outcomes.  
**Not authorized:** implementation, code, SQL/schema/migrations, roles/grants, algorithm or provider selection, credentials/keys/secrets, infrastructure, Staging/Production access, restore, D4, deployment or Feature Flag changes.  
**Feature flag:** CATALOG_SIGNED_PRODUCT_CREATE_ENABLED=0 — MUST remain OFF.

## 1. Governing invariants

This supplement decomposes DM-109 and DM-114; it does not replace or weaken either approved contract.

1. Root Trust Anchor, online Authority Snapshot-Signing Key and external Recovery-Gate Trust State are separate trust domains and purposes.
2. ERA is independent of Root and exists only to authorize emergency Root re-anchoring. ERA cannot sign routine manifests, snapshots, journal events or Product commands.
3. Root custody is 2-of-3 independent custodians plus an independent observer. ERA authorization is a separate 2-of-3 trustee quorum plus an independent observer. No person may satisfy both quorums.
4. Initial Root and ERA public fingerprints are independently confirmed through two separately controlled channels/records. A single delivery channel, Product database, Registry, journal, snapshot or restored backup is never a trust bootstrap source.
5. Trust epochs and manifest sequences are monotonic. Key IDs are immutable and never reused. ACTIVE may transition to RETIRED or REVOKED, never back to ACTIVE.
6. A verifier accepts either the previous complete trust state or the next complete verified state. It must never observe a partially applied trust bundle.
7. A valid signature does not prove freshness. The verifier must compare accepted trust state and authority head with independently maintained monotonic Recovery-Gate state.
8. Root loss/compromise requires ERA authorization. ERA loss/compromise cannot be self-repaired; the affected authority generation remains disabled unless a separately approved DM-111 re-genesis is performed.
9. Unknown, conflicting, stale, incomplete or unverifiable ceremony evidence fails closed. No timestamp, operator assertion or Product-DB row substitutes for quorum, independent fingerprint verification or durable trust-store evidence.

## 2. Logical record families

All records below are logical contracts. Field names do not prescribe wire encoding, signature algorithm, threshold technology, transport, storage product or deployment topology.

### 2.1 Bootstrap ceremony request

The bootstrap request is immutable before the first verification or trust-store operation. It contains:

- protocol version and immutable bootstrap_id;
- authority_id and initial authority_generation;
- intended initial trust_epoch and manifest_sequence, explicitly marked as genesis values;
- immutable root_key_id and Root public-key fingerprint;
- immutable era_key_id and ERA public-verification fingerprint;
- initial trust-manifest identity, digest and predecessor marker (genesis only);
- references to the Root-custody ceremony and ERA-trustee ceremony;
- two independent fingerprint-confirmation records for Root and two for ERA;
- intended external trust-store identity and bootstrap target;
- canonical request digest and authenticated initiator reference.

The caller cannot provide a private key, secret share, credential or unverified key material as a substitute for public-key identity and ceremony evidence.

### 2.2 Fingerprint confirmation record

Each confirmation binds:

- confirmation_id and bootstrap_id or transition_id;
- subject kind (ROOT or ERA), immutable key ID and exact fingerprint;
- independently controlled channel/record identifier;
- authenticated confirmer identity and role;
- evidence reference and evidence digest;
- confirmation result and protocol version.

For each key, the two confirmations must come from distinct controlled channels/records and independently authorized confirmation paths. Two copies of the same message, two endpoints under one administrator, or two attestations derived from the same untrusted source do not count as independent confirmation.

### 2.3 Quorum and observer evidence

A ceremony evidence bundle binds:

- ceremony_id, ceremony kind and exact request digest;
- authority identity/generation and affected key IDs;
- each participant's immutable principal reference, assigned role and authenticated approval reference;
- quorum result and the exact set of approvals counted;
- independent observer identity and signed/otherwise authenticated observation reference;
- Root-custodian and ERA-trustee roster-version references used for the no-overlap check;
- ceremony start/completion audit references and evidence digest.

Root ceremonies require 2-of-3 Root custodians. ERA emergency authorization requires 2-of-3 ERA trustees. The observer is additional and cannot count toward either quorum. The verifier must check that no participant counted in the Root quorum is a participant counted in the ERA quorum under the currently approved roster records. A missing roster, ambiguous identity match, missing observer, duplicate approval, invalid role or overlapping personnel causes rejection.

Named people, physical locations and identity products remain later operational qualification inputs; they are not invented in this design.

### 2.4 Root-signed trust manifest

A manifest is an immutable, versioned public trust object containing:

- manifest format/protocol version;
- immutable authority_id and authority_generation;
- positive trust_epoch and manifest_sequence;
- predecessor manifest digest, absent only for the explicit genesis manifest;
- immutable root_key_id and root public-key fingerprint reference;
- an ordered, duplicate-free set of authorized key entries;
- canonical manifest digest and Root signature envelope.

Each authorized key entry contains immutable key_id, public key or authenticated public-key reference, purpose, algorithm identifier, lifecycle status and applicable validity metadata. The initial Phase 1 entry set must identify the online Authority Snapshot-Signing Key and its exclusive purpose. Product command-signing keys, Root keys and ERA keys must not be misclassified as snapshot-signing keys.

The signature envelope identifies signer key ID, algorithm identifier, signature purpose and signature bytes. It never contains private material. Canonical encoding and algorithm selection remain deferred to a separately reviewed gate.

### 2.5 Root/ERA transition record

Every trust transition has an immutable transition_id and binds:

- transition kind: ROUTINE_ROOT_ROTATION or EMERGENCY_ROOT_REANCHOR;
- authority_id and authority_generation;
- old and new root_key_id and public fingerprints;
- expected prior trust epoch, manifest sequence and accepted manifest digest;
- proposed next trust epoch, manifest sequence and new manifest digest;
- exact predecessor trust-state digest;
- reason classification and non-secret incident/change reference;
- quorum/observer evidence digest;
- two-channel fingerprint-confirmation evidence references;
- target external trust-store identity;
- canonical transition request digest.

An emergency transition additionally binds the ERA authorization record, incident scope, old-root trust disposition, intended recovery target and explicit statement that the compromised/lost Root is not relied upon to authorize its replacement.

### 2.6 ERA emergency authorization record

The ERA authorization record is distinct from the new Root manifest and from the Root transition record. It binds:

- immutable era_authorization_id and transition_id;
- authority_id and authority_generation;
- old/new root IDs and fingerprints;
- exact predecessor trust-state digest;
- trust-epoch and manifest-sequence transition;
- reason classification, incident reference and scope limitations;
- 2-of-3 ERA trustee approvals and independent observer evidence;
- validity/consumption state and anti-replay identity;
- canonical authorization digest and ERA authentication envelope.

It authorizes only the exact emergency Root re-anchor transition described. It cannot authorize general trust changes, routine manifests, journal mutation, Registry/Witness changes or Product commands. Reuse for another transition or authority generation is rejected.

### 2.7 Recovery Gate admission-lease signing identity

The GateAdmissionLease introduced by PB-01/PB-07 requires its own explicit trust purpose. It is not an Authority Snapshot-Signing Key, Root key, ERA key or Product command-signing key.

The logical Gate lease trust record must bind:

- immutable gate_signer_key_id and dedicated purpose `GATE_ADMISSION_LEASE`;
- exact external Gate identity and Gate trust generation;
- public verification material/fingerprint and canonical key identity;
- validity, activation, retirement/revocation and predecessor/successor references;
- two independently controlled confirmation records for initial public-key pinning and any trust-anchor replacement;
- signer custody identity, independent verifier identity, ceremony/evidence digest and authenticated issuer;
- exact database target class/identity scope and permitted lease purpose.

The Gate lease-signing private capability must remain under an external Gate trust authority and be separate from the Gate ingress/controller process and from the Product DB execution identity. The controller must not be able to mint arbitrary leases merely because it can connect to PostgreSQL. The database execution boundary receives only authenticated public verification material and must reject caller-supplied mutable trust state.

The Gate lease trust anchor and its monotonic generation cannot be provisioned, replaced or rolled back by a Root-signed Product trust manifest, ERA authorization, Product DB backup, Registry, journal, Witness or Product Runtime. Its bootstrap, independent fingerprint confirmation, rotation/revocation, anti-rollback, restore recovery and failure behavior require a separate authenticated Gate-trust procedure. The Gate trust authority is not authorized to change Root, ERA, snapshot or Product command trust.

**Open dependency:** this logical record family does not yet solve how the DB execution boundary proves the current Gate trust generation and exact live target after Product DB restore/failover. PB-01 AR-01 and AR-03 remain blocking. No cryptographic algorithm, HSM, provider or infrastructure is selected.

## 3. Bootstrap verification and atomic activation

### 3.1 Required verification sequence

Before the external Recovery Gate may record initial trust as active, the verifier must:

1. Validate the immutable bootstrap request, authority identity and explicit genesis marker.
2. Verify Root 2-of-3 custody evidence and the independent observer record.
3. Verify ERA 2-of-3 trustee evidence and the independent observer record.
4. Verify that Root custodians and ERA trustees have no personnel overlap.
5. Independently verify two controlled fingerprint confirmations for the exact Root key ID/fingerprint.
6. Independently verify two controlled fingerprint confirmations for the exact ERA key ID/fingerprint.
7. Verify the initial manifest's deterministic canonical representation, authority identity, genesis epoch/sequence, root identity, key-purpose allow-list and Root signature.
8. Run negative checks proving that a wrong Root fingerprint, wrong ERA fingerprint, Product command key and wrong-purpose key cannot establish trust.
9. Prepare a complete trust-store candidate containing Root pin, ERA verification pin, accepted manifest, monotonic epoch/sequence and authority-generation binding.
10. Atomically activate that exact candidate using the trust-store transition contract below and obtain a durable authenticated receipt.

No signed-command ingress readiness is implied by successful bootstrap. Bootstrap establishes trust anchors only; Recovery Gate readiness remains a separate PB-01/PB-07 decision.

### 3.2 Bootstrap states

The logical ceremony state is one of:

- BOOTSTRAP_UNINITIALIZED;
- BOOTSTRAP_PENDING_EVIDENCE;
- BOOTSTRAP_VERIFIED;
- TRUST_ACTIVE;
- BLOCKED.

Only the external trust authority may record these states. Product DB state is diagnostic only. Missing or conflicting evidence moves the operation to BLOCKED; no manual deletion or reset of ceremony evidence may clear it.

### 3.3 Bootstrap idempotency

Same bootstrap_id and same canonical request digest returns the original durable result. Same ID with different content is a permanent conflict. A lost response is UNKNOWN_OUTCOME; the caller queries the exact bootstrap_id and must not create a replacement identity. Authenticated absence is meaningful only from the authoritative trust-store service and exact authority generation.

## 4. Manifest acceptance and routine key lifecycle

### 4.1 Verify candidate manifest

The verifier accepts a candidate only if all of the following hold:

- supported version and exact authority_id/authority_generation;
- canonical representation and digest are valid;
- signature verifies under the currently pinned Root key and permitted Root purpose;
- trust_epoch and manifest_sequence strictly advance according to policy;
- predecessor digest equals the currently accepted manifest digest;
- root_key_id is the currently trusted Root for routine transitions;
- every key ID is unique, immutable and not reused;
- key purpose and algorithm are on strict allow-lists;
- lifecycle transitions are monotonic and no RETIRED/REVOKED key is reactivated;
- the candidate does not authorize an unapproved key or purpose;
- independent Recovery-Gate monotonic state confirms no newer epoch, sequence or authority generation exists.

Duplicate sequence with different digest, fork, rollback, unknown key, wrong purpose, unsupported algorithm, stale state or uncertain head fails closed.

### 4.2 Routine online snapshot-key rotation

A routine online snapshot-key rotation is authorized by a new Root-signed manifest with a new immutable key ID and increased trust epoch/manifest sequence. The verifier and Recovery Gate must accept the replacement manifest before signer cutover. The old key is explicitly retired or revoked in the accepted lifecycle state. There must be no interval in which neither the old accepted state nor the new verified state is authoritative, and no interval in which both conflicting heads can authorize readiness.

The online snapshot signer cannot authorize its own replacement, alter the manifest or change Recovery-Gate monotonic state.

### 4.3 Routine Root rotation

Routine Root rotation requires the existing trusted Root and the approved 2-of-3 Root custody ceremony, plus an independent observer. The transition binds old/new Root IDs, fingerprints, prior trust-state digest and strictly increased trust epoch/manifest sequence. The new fingerprint is independently confirmed through two controlled channels before cutover. The verifier installs the new complete trust state atomically. No old Root is silently reactivated after retirement/revocation.

The precise dual-signature/proof-of-possession mechanics, cryptographic suite and cutover transport remain implementation-review items; this document does not invent them.

## 5. Emergency Root re-anchoring under ERA

### 5.1 Preconditions

Emergency re-anchoring is permitted only for the approved DM-114 conditions: Root loss, suspected compromise or loss of Root trust. It requires:

- Recovery Gate closed and signed-command ingress quiesced/fenced under PB-01;
- affected Root and manifests chaining to it suspended from readiness use;
- independently pinned ERA verification material still trusted;
- 2-of-3 independent ERA trustees plus an independent observer;
- no personnel overlap between ERA trustees and Root custodians;
- independently verified new Root fingerprint through two controlled channels;
- an exact, scoped emergency transition request and incident evidence.

If ERA trust cannot be proven, the transition is rejected and the authority generation remains disabled.

### 5.2 Emergency transition sequence

1. Close Recovery Gate and preserve the current trust/incident evidence.
2. Mark the affected Root trust state as suspended for readiness; do not accept a manifest signed solely by the affected Root as its own replacement.
3. Verify the ERA authorization against the independently pinned ERA trust material.
4. Verify the 2-of-3 trustee approvals, observer evidence, no-overlap proof, exact transition digest and anti-replay identity.
5. Verify the new Root fingerprint through two independent controlled channels.
6. Construct a complete candidate trust state with new Root pin, increased trust epoch/manifest sequence, explicit disposition of affected Root/online keys and a new Root-signed manifest.
7. Atomically compare-and-swap the external trust store from the exact prior trusted state to the exact candidate state.
8. Verify the durable transition receipt and independently read back the complete accepted state.
9. Rebuild/verify authority snapshots from the independently protected journal and reconcile Registry plus both Witnesses and latest head.
10. Keep ingress closed until separate PB-01/PB-07 readiness policy and all recovery acceptance gates authorize a new target-bound readiness authorization.

The emergency re-anchor record does not itself open the gate or prove journal/Registry/Witness continuity. If the predecessor trust state cannot be established, no predecessor is fabricated; the separate DM-111 new-generation/re-genesis process is required.

## 6. Atomic trust-store transition contract

The external trust store exposes provider-neutral logical operations. For first bootstrap, the expected prior state is the explicit UNINITIALIZED sentinel for the exact trust-store identity; it is not an absent/unknown response. Any pre-existing or ambiguous state blocks bootstrap. Subsequent transitions must compare against the exact digest of the currently accepted complete state.

### 6.1 prepare_trust_transition

**Input:** stable transition_id, exact expected prior trust-state digest, complete candidate trust-state digest, transition kind, authority identity/generation, request digest and verified evidence references.

**Effect:** validates that the candidate is complete and authorized but does not expose a partial state. Exact retry returns the same prepared operation. Same ID with different digest is a permanent conflict.

**Result:** durable PREPARED receipt binding prior and candidate digests, transition ID, authority generation and verifier identity.

### 6.2 commit_trust_transition

**Input:** exact prepared receipt identity/digest and the same immutable transition request.

**Effect:** atomically compare-and-swaps the whole trust state. It must be impossible to expose a mix of old Root pin/new manifest, new Root pin/old manifest, or partially updated ERA/Root state.

**Result:** durable COMMITTED receipt binding prior digest, candidate digest, resulting monotonic epoch/sequence, transition ID and commit reference.

If the expected prior digest no longer matches, return a conflict without mutation. If the write outcome is unknown, query by the original transition_id; do not submit a new transition. No timeout-based abort or rollback to a lower epoch is permitted.

### 6.3 get_trust_transition and get_accepted_trust_state

Authenticated lookup returns the immutable request digest, state, receipts and exact current accepted trust-state digest. An unauthenticated 404, stale cache or Product DB copy is not proof of absence/current state. Conflicting or incomplete lookup results block readiness.

### 6.4 Atomicity and recovery

A verifier observes either the complete old accepted state or the complete new accepted state. Crash before commit leaves old state authoritative; crash after commit leaves new state authoritative even if the caller lost the response. Recovery reconciles by transition_id and exact digests. There is no partial repair path and no operator override that decrements epoch/sequence.

## 7. ERA loss, compromise and disabled-generation behavior

If the ERA signing/authorization capability is compromised, the independently pinned ERA verification material is lost or untrusted, or fewer than two trustworthy independent trustees remain available to form the required quorum:

- close Recovery Gate and keep signed-command ingress denied;
- mark ERA trust unavailable/compromised in the external gate's monotonic state;
- reject emergency Root replacement because no independently trusted authorization path remains;
- preserve existing Root/ERA evidence for audit; do not delete or overwrite it;
- keep the affected authority generation disabled;
- do not self-replace ERA, accept a new ERA key from Product DB/Registry/journal/backup, or infer trust from a restored state;
- permit a new authority generation only through a separate explicit owner-approved DM-111 re-genesis plan, with invalidation of all prior-generation Product signing keys and commands.

Permanent ERA loss is not a routine Root rotation and cannot be solved by the Root key alone if Root trust is itself unavailable.

## 8. Error and reconciliation semantics

| Condition | Required result |
|---|---|
| Same identity, same digest | Return original durable result |
| Same identity, different digest | Permanent conflict; audit; no mutation |
| Missing/invalid quorum or observer | Reject; remain closed |
| Root/ERA personnel overlap | Reject; remain closed |
| One or both fingerprint channels unavailable | Pending or blocked; no trust activation |
| Wrong fingerprint or key purpose | Reject fail-closed |
| Manifest rollback, fork or duplicate sequence with different digest | Reject; preserve prior accepted state |
| Unknown algorithm/version/key | Reject; no downgrade |
| Trust-store prior digest mismatch | CAS conflict; no mutation |
| Lost response after commit | Query original transition ID and reconcile exact receipts |
| Partial/ambiguous trust-store read | BLOCKED; no readiness |
| ERA unavailable or compromised | Disable affected authority generation; no self-replacement |
| Predecessor continuity cannot be proven | No fabricated chain; separate DM-111 re-genesis only |

All retries reuse the original bootstrap_id, transition_id or era_authorization_id. Timestamps are audit metadata, never ordering or freshness evidence.

## 9. Mandatory isolated acceptance tests

Before B9 closure, tests must prove:

1. Bootstrap rejects wrong Root fingerprint and wrong ERA fingerprint independently.
2. Root bootstrap requires 2-of-3 custodians plus observer; ERA bootstrap/authorization requires 2-of-3 trustees plus observer.
3. Root/ERA quorum personnel overlap is rejected, including aliases or ambiguous principal identity.
4. One custodian/trustee, missing observer, duplicate approval or stale roster cannot satisfy quorum.
5. Root and ERA fingerprints each require two independently controlled confirmation channels.
6. Product command key, online snapshot key, wrong-purpose key and unknown key cannot establish Root/ERA trust.
7. Altered manifest, invalid Root signature, unsupported version/algorithm, duplicate key ID and purpose mismatch fail closed.
8. Lower trust epoch/manifest sequence, broken predecessor, fork and duplicate sequence with different digest fail closed.
9. Routine online-key rotation uses a new key ID, advances trust state and prevents conflicting cutover.
10. Routine Root rotation requires current Root authorization, 2-of-3 custody, observer and dual-channel fingerprint confirmation.
11. Emergency re-anchor succeeds only with valid independent ERA authorization and exact transition binding; it does not require or accept authorization from the compromised Root.
12. ERA loss/compromise prevents self-replacement and disables the affected authority generation.
13. Trust-store crash before commit exposes only old complete state; crash after commit exposes only new complete state.
14. Lost commit response is reconciled by the same transition_id; duplicate/different request is rejected.
15. Product DB restore, Registry/journal backup or cached manifest cannot roll back Root/ERA pins, trust epoch or accepted manifest sequence.
16. Emergency re-anchor never opens signed-command ingress; a separate target-bound Recovery Gate readiness authorization remains required.
17. Audit records contain quorum, observer, fingerprints, predecessor/candidate digests and gate state without private material or secret shares.

## 10. PB-03 closure criteria and traceability

PB-03 can be considered design-complete only after independent review confirms:

- bootstrap, fingerprint, quorum, manifest, Root transition, ERA authorization and atomic trust-store records have complete immutable identities and field contracts;
- every operation has authenticated input/output, stable idempotency identity, durable lookup and unknown-outcome semantics;
- bootstrap and transition state machines are complete, including crash/retry paths;
- Root/ERA separation, 2-of-3 quorums, observer evidence, no-personnel-overlap and dual-channel fingerprints match DM-109/114;
- routine and emergency transitions preserve monotonic trust state and atomic old-or-new visibility;
- ERA loss disables the affected generation and cannot be self-repaired;
- PB-01/PB-02/PB-04/PB-07 dependencies are explicit and no transition implies ingress readiness;
- GateAdmissionLease has a distinct purpose and independently bootstrapped trust identity, with restore-safe pinning and current-generation verification resolved;
- no provider, algorithm, threshold technology, person, infrastructure or runtime implementation has been selected;
- isolated acceptance tests map to each invariant and an independent reviewer records disposition.

**Current disposition:** this supplement is a proposed design draft. It records the logical decomposition for PB-03 and now identifies the separate Gate lease-signing trust family, but does not close PB-03, Phase B or B9 until the Gate trust bootstrap/anti-rollback dependencies are resolved and independently reconciled. It does not authorize Phase C/D or any operational action.

## 11. Explicit non-authorization

No code, schema, SQL, migration, role/grant, provider, algorithm, credential, key/secret, infrastructure, Staging/Production access, restore, D4, deployment or Feature Flag action is authorized by this document.

CATALOG_SIGNED_PRODUCT_CREATE_ENABLED=0 MUST remain OFF. B9 remains OPEN.
