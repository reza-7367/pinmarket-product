# F1 Stage 8 — B9 Trust Bootstrap and Authority Signing-Key Custody Proposal

**Status: OWNER-APPROVED ARCHITECTURE BASELINE (DM-109); implementation and operational selections remain deferred.**  
**Parent architecture:** DM-108, approved Option A independent revocation authority.  
**Scope:** establish and maintain trust in the authority that signs revocation snapshots.  
**Not authorized:** provider selection, key generation, secret creation, credential issuance, infrastructure, code, schema, SQL, migration, role/grant changes, deployment, restore, D4 or Feature Flag changes.

## 1. Security objective

A recovery coordinator must not accept a snapshot merely because it has a syntactically valid signature. It must establish, without circular trust, that:
- the snapshot signer is an authority-approved key for the revocation-snapshot purpose;
- the key is bound to the intended Revocation Authority identity;
- the trust metadata has not been rolled back to an older state;
- the snapshot represents the latest independently authenticated authority head;
- a retired, revoked, compromised, unknown or wrong-purpose key cannot authorize recovery.

This proposal separates three trust objects:
1. **Root trust anchor:** long-lived public verification key(s) used only to authenticate authority trust manifests.
2. **Online authority snapshot-signing key:** signs canonical revocation snapshots; distinct from Product command-signing keys and from the root private key.
3. **Recovery-gate trust state:** externally maintained monotonic trust epoch and authority head/freshness state, outside the Product database restore domain.

## 2. Proposed trust hierarchy

### 2.1 Offline root trust anchor

- Root private-key material remains offline or in a separately controlled signing environment; it is never available to the Revocation Authority runtime, Product signer, Django workers, Runtime DB identity, CI, or the Product database.
- Root public key and fingerprint are public, but their integrity is security-critical.
- The root key signs versioned trust manifests that authorize, retire or revoke online snapshot-signing public keys.
- Root-key use is restricted to bootstrap, controlled key rotation/recovery and emergency re-anchoring—not routine snapshot signing.
- Root generation, backup/recovery and use require two independent operators plus an observer, consistent with the owner-approved B5 custody ceremony. Exact identities and cryptographic threshold mechanics remain undecided.
- Root-key backup material, if any, is held separately from the online authority and the Product DB restore domain, under dual control. A backup must be tested through a controlled recovery exercise before production reliance.

### 2.2 Online snapshot-signing key

- Dedicated only to signing Revocation Authority snapshots; it cannot sign Product commands, trust manifests, recovery-gate readiness authorizations, or revocation journal events.
- Private material is accessible only to a dedicated non-human authority-signing identity/component. It is not accessible to Product signer or Runtime.
- Phase 1 custody should follow the B5 baseline principles: approved Secret Manager or protected file/mount/in-memory retrieval; no private seed in environment variables, Git, DB, CI variables, shell history or logs.
- The authority snapshot signer receives only the minimum capability to read committed journal state and sign the canonical snapshot. It must not be able to rewrite/delete journal events or administer operator identities.
- Journal append authority, snapshot signing authority and recovery-gate administration are separate permissions/principals.
- KMS/HSM may be evaluated as later hardening; this proposal does not make it a Phase 1 prerequisite or select a provider.

## 3. Bootstrap without circular trust

Initial bootstrap is a controlled ceremony:

1. Generate the root key pair and initial online snapshot-signing key pair in their respective approved trust domains. Never generate or export private material through GitHub, CI, application workers or the Product DB.
2. Produce a versioned initial trust manifest containing the authority identity, trust epoch, key ID, public key, allowed purpose, algorithm identifier, status, validity metadata, manifest sequence and canonical digest.
3. Sign the manifest with the offline root key.
4. Independently verify the root public-key fingerprint through two separately controlled channels or records. The operators compare the full fingerprint; an observer records the ceremony. A value delivered through the same channel as the manifest is not independent confirmation.
5. Install the root public-key fingerprint/trust anchor into the external recovery gate and recovery coordinator through a controlled, authenticated deployment/configuration process. The first trust anchor must not be learned from the untrusted authority endpoint or from a restored Product database.
6. Verify the manifest's root signature, authority identity, purpose, epoch and key status. Record the exact trust-manifest digest and root fingerprint in the protected change/evidence record.
7. Perform a negative test using a deliberately wrong root key and wrong-purpose key; both must be rejected before any restore-readiness authorization can be issued.

Public trust metadata may be distributed to verifiers. Its authenticity comes from the pinned root trust anchor and manifest signature, not secrecy. Private key material must never be placed in the repository.

## 4. Trust manifest contract

A trust manifest should carry, at minimum:

| Field | Requirement |
|---|---|
| manifest_format_version | Explicit canonical format/version. |
| authority_id | Immutable identity of the Revocation Authority. |
| trust_epoch | Monotonically increasing trust generation; rollback is rejected. |
| manifest_sequence | Monotonic sequence within the authority trust history. |
| previous_manifest_digest | Links the manifest to its predecessor. |
| issued_at | Recorded timestamp; not the sole rollback/freshness control. |
| root_key_id | Identifies the configured root verification key. |
| authorized_keys | Key ID, public key, purpose, algorithm, status and validity metadata for each online key. |
| revoked_or_retired_keys | Explicit key lifecycle status; no implicit reactivation. |
| manifest_digest | Digest of canonical manifest bytes. |
| root_signature | Root signature over the canonical manifest. |

The verifier uses a strict algorithm and purpose allow-list. Unknown versions, unknown authority IDs, duplicate key IDs, malformed public keys, unsupported algorithms, purpose mismatch, invalid root signature, sequence gaps, predecessor mismatch or lower trust epoch fail closed.

A key ID is immutable and never reused. Status is monotonic: ACTIVE may move to RETIRED or REVOKED; RETIRED/REVOKED cannot return to ACTIVE. Any reintroduction requires a new key ID and a newly authorized manifest.

## 5. Snapshot verification and anti-rollback

Before accepting a snapshot for recovery, the coordinator must:

1. Load the root trust anchor from the separately provisioned trust store, not from the Product DB or snapshot.
2. Verify the root signature and canonical form of the latest trust manifest.
3. Confirm authority identity, trust epoch, manifest sequence, key ID, key purpose, algorithm allow-list, key status and validity metadata.
4. Verify the snapshot signature using the exact public key authorized for the snapshot purpose.
5. Independently discover the latest authority journal head through an authenticated channel and prove the snapshot is at that head. Signature validity alone is not freshness.
6. Compare trust epoch and accepted authority head against monotonic state held by the external recovery gate. Reject rollback, stale cache, lower epoch, lower head or replayed readiness evidence.
7. Bind the verification result to the exact restore target, restore generation/marker and candidate release before requesting readiness.

Wall-clock timestamps and certificate expiry alone are insufficient anti-rollback controls. Sequence, predecessor linkage and externally held monotonic state are mandatory. If external trust state or the current authority head cannot be established, recovery stays blocked.

## 6. Routine online-key rotation proposal

1. Generate a new online snapshot key under the approved custody ceremony, with a new immutable key ID.
2. Prepare a new trust manifest with an incremented trust epoch/manifest sequence, retaining the old key as ACTIVE only for the explicitly bounded transition window.
3. Obtain the offline root signature and distribute the manifest to the external recovery gate and all verifiers.
4. Verify the new key and manifest through independent checks; perform a test snapshot and negative tests for unknown/wrong-purpose keys.
5. Switch the authority snapshot signer to the new key and confirm the external gate has accepted the new trust epoch.
6. Mark the old key RETIRED in a subsequent root-signed manifest. Thereafter, old-key snapshots cannot authorize new recovery readiness. Historical snapshots may be retained for audit but do not establish current freshness.
7. Record operator/approver/observer evidence, key fingerprints, manifest digests, activation/retirement sequence and rollback/stop results.

No overlapping period may allow two keys to authorize conflicting authority heads. The exact cutover/fencing mechanism must be specified by the chosen provider and recovery-gate implementation before operational use.

## 7. Compromise, loss and emergency re-anchoring

### Online snapshot-signing key compromise

- Immediately close the external recovery gate for signed-command traffic and suspend trust in snapshots signed by the affected key.
- Do not rely on the compromised online key to authorize its own replacement.
- Use the offline root ceremony to issue a new trust manifest with a new key ID and incremented trust epoch, explicitly revoking the compromised key.
- Reconstruct a fresh snapshot from the independently protected append-only journal; verify the journal head and event chain independently.
- Re-distribute and verify the new trust manifest; only then may the recovery gate consider a new readiness authorization.
- Any uncertainty about journal integrity, head freshness or root trust keeps recovery blocked and triggers owner/security review.

### Root key compromise or loss

The root key cannot safely self-authorize its replacement. A separately controlled recovery trust procedure is required, based on pre-established recovery trust material or a newly verified out-of-band trust ceremony. The replacement trust anchor must be independently confirmed and installed into the external recovery gate. This mechanism, including number/location of recovery anchors and quorum, is deliberately not selected here and requires a separate owner decision before production use.

### Authority unavailability

No cached snapshot, restored trust manifest or Product DB copy may be treated as a substitute for current authority freshness. If the authority, trust service or recovery gate is unavailable or ambiguous, signed-command ingress remains closed.

## 8. Separation of duties and audit

- Root-key custodians cannot unilaterally append revocation events or administer Product signing keys.
- Journal writers cannot alter trust manifests or snapshot-signing keys.
- Snapshot signers cannot mutate the journal or grant themselves new privileges.
- Recovery-gate administrators cannot change the root trust anchor without the controlled trust ceremony.
- Product Runtime and Product signer have no access to root or authority private keys, trust-manifest administration, revocation-journal administration or recovery-gate control.
- Every ceremony records authenticated participants, approvals, observer, timestamps, key IDs/fingerprints, manifest digest, trust epoch, reason code and verification outcomes.
- Audit records contain no private key material, seed, credentials, or sensitive command payloads. Logs redact secrets and record access to key material and trust changes.

## 9. Required negative and recovery tests

1. Wrong root key, altered manifest, invalid root signature and unknown root key all fail closed.
2. Snapshot signed by Product command key, root key, unknown key or wrong-purpose key is rejected.
3. Unknown/weak/disallowed algorithm and downgrade attempts are rejected.
4. Lower trust epoch, lower manifest sequence, broken predecessor link and stale trust bundle are rejected.
5. Snapshot with valid signature but stale authority head is rejected.
6. Snapshot signed by retired/revoked online key cannot authorize new readiness.
7. Repeated exact manifest delivery is idempotent; same sequence with different content is rejected.
8. Online key rotation works with no interval in which untrusted or conflicting heads are accepted.
9. Online key compromise causes fail-closed suspension and root-authorized re-anchoring.
10. Root-key loss/compromise cannot be repaired by a self-signed or Product-DB-restored key.
11. Restoring the Product DB cannot roll back trust epoch, root pin, latest authority head or external gate state.
12. Loss/unavailability of authority, trust metadata or recovery gate prevents readiness.
13. Test operator separation, two-person controls, observer evidence, audit completeness and secret redaction.

## 10. Decisions requiring owner approval before implementation

This proposal intentionally does not select:
- whether the root trust anchor is one offline key or a quorum/threshold arrangement;
- the number and custody model of emergency recovery anchors;
- concrete signature/hash algorithms and canonical serialization;
- the exact trust-manifest transport and protected verifier trust-store implementation;
- the authority provider, Secret Manager/KMS/HSM and failure-domain topology;
- the named custodians, operators, approvers and observer;
- the rotation overlap/cutover procedure and any time-based validity policy;
- whether a separate independent witness/checkpoint service is required for journal-head assurance.

The owner approved the trust hierarchy and safety invariants on 2026-11-30. Provider and cryptographic mechanism selection follows only after requirements and operational evidence are reviewed.

## 11. Current status

**DM-108 Option A and the DM-109 trust hierarchy/security invariants are approved. Provider/algorithm/ceremony selections and implementation remain deferred. B9 remains OPEN.**

No key was generated, no secret/provider/service was provisioned, and no code, schema, SQL, migration, role/grant, deployment, restore, D4 or Feature Flag action was performed or authorized. Keep `CATALOG_SIGNED_PRODUCT_CREATE_ENABLED=0`.
