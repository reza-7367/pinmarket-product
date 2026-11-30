# F1 Stage 8 — B9 Trust Bootstrap and Authority Key Custody Contract

**Status: OWNER-APPROVED ARCHITECTURE BASELINE (DM-109, 2026-11-30).**  
**Parent:** DM-108 independent revocation authority architecture.  
**Scope:** binding trust hierarchy and security invariants for verifying revocation-authority trust manifests and snapshots.  
**Not authorized:** provider selection, cryptographic algorithm selection, key generation, secret creation, infrastructure, code, schema, SQL, migration, role/grant changes, deployment, restore, D4 or Feature Flag changes.

## 1. Approved trust model

The Phase 1 trust architecture has three distinct components:

1. **Offline Root Trust Anchor:** the root of trust for authenticating authority trust manifests. Its private key is not available to online Product or authority runtime components.
2. **Online Authority Snapshot-Signing Key:** a dedicated key purpose used only to sign canonical revocation-authority snapshots. It is separate from Product command-signing keys and from the Root private key.
3. **External Recovery-Gate Trust State:** monotonic trust epoch, accepted manifest sequence and authority-head/freshness state held outside the Product database backup/restore domain. It prevents restored or cached state from authorizing rollback.

This hierarchy is approved. Concrete cryptographic and operational mechanisms listed in Section 10 remain deferred.

## 2. Root trust anchor invariants

- Root private-key material is offline or held in a separately controlled signing environment.
- It is never accessible to Django Web Workers, Product Runtime, Product signer, Runtime DB identity, CI, Product database, or the online snapshot-signing component.
- Root use is limited to bootstrap, controlled trust-manifest signing, emergency rotation and approved re-anchoring; it does not sign routine snapshots.
- Initial root public-key fingerprint is independently verified through two separately controlled channels/records. The trust manifest and fingerprint must not rely on the same untrusted delivery channel.
- Root generation, backup/recovery and use require two independent operators plus an observer, consistent with the approved B5 custody baseline.
- Root private material and backups are never stored in Git, Product DB, CI variables, application logs or ordinary operator shell history.
- Root loss or compromise cannot be repaired by a self-signed replacement or by trusting a key recovered from the Product DB.

## 3. Online snapshot-signing key invariants

- It signs only authority snapshots; it cannot sign Product commands, root trust manifests, revocation journal events or recovery-gate readiness authorizations.
- It is held by a dedicated non-human authority-signing identity/component.
- The Product signer, Django workers and Runtime DB identity cannot read or use it.
- Its authority is limited to reading committed journal state and signing canonical snapshots. It cannot rewrite/delete journal events, administer operator identities, alter trust manifests or grant itself privileges.
- Key storage must follow B5: approved Secret Manager, protected file/mount or controlled in-memory retrieval; no process environment variables as the private-seed store.
- Journal append, snapshot signing, root trust administration and recovery-gate administration are separate principals/permissions.
- KMS/HSM is not mandated as a Phase 1 prerequisite; no provider is selected.

## 4. Trust manifest invariants

A root-signed, versioned trust manifest must bind:
- immutable authority identity;
- explicit manifest format/version;
- monotonically increasing trust epoch and manifest sequence;
- predecessor manifest digest;
- root key identifier;
- each authorized online key's immutable key ID, public key, purpose, algorithm identifier, status and validity metadata;
- explicit retired/revoked key lifecycle state;
- canonical manifest digest and root signature.

Canonical encoding and concrete algorithms are deferred, but must be deterministic, versioned and security-reviewed before implementation.

Verifiers use strict authority-ID, key-purpose and algorithm allow-lists. Unknown version/authority/key, duplicate or reused key ID, malformed key, purpose mismatch, unsupported algorithm, invalid root signature, lower trust epoch/sequence or broken predecessor linkage is rejected fail-closed.

Key lifecycle is monotonic: ACTIVE may move to RETIRED or REVOKED; neither status may return to ACTIVE. A replacement uses a new immutable key ID.

## 5. Bootstrap invariants

- The initial root trust anchor is provisioned into the external recovery gate and verifier trust store through a controlled authenticated process.
- The root fingerprint is independently confirmed by two controlled channels/records and witnessed.
- The trust anchor is never learned solely from an authority endpoint, snapshot, Product DB or restored backup.
- The initial trust manifest is verified against the pinned root anchor and must bind the intended authority identity, trust epoch, manifest sequence and snapshot-signing purpose.
- Bootstrap includes negative verification of a wrong root key and wrong-purpose key before recovery readiness is possible.
- Public trust metadata may be distributed; its authenticity derives from the pinned root and root signature. Private key material is never distributed as metadata.

## 6. Snapshot verification and anti-rollback invariants

Before a snapshot can support restore readiness, the verifier must:
1. Load the root trust anchor from the separately controlled trust store.
2. Verify canonical trust manifest, root signature, authority identity, trust epoch and manifest sequence.
3. Confirm snapshot key ID, key purpose, algorithm allow-list, key lifecycle status and applicable validity metadata.
4. Verify the canonical snapshot signature with that exact authorized public key.
5. Independently discover the latest authority journal head and prove the snapshot corresponds to that head.
6. Compare trust epoch, manifest sequence and accepted authority head against monotonic state held by the external recovery gate.
7. Bind verification to the exact restore target, restore generation/marker and candidate release.

A valid signature or timestamp alone does not establish freshness. A stale snapshot, lower trust epoch/sequence/head, cached-only state, broken chain, retired/revoked key, unavailable authority or uncertain external trust state fails closed. A restored Product DB cannot roll back the root pin, trust epoch, accepted manifest sequence or authority head.

## 7. Rotation and compromise invariants

### Routine online-key rotation
- Replacement receives a new immutable key ID and is authorized by a new root-signed manifest with incremented trust epoch/sequence.
- Verifiers and the external recovery gate accept the new manifest before signer cutover.
- The cutover must prevent conflicting heads or any interval in which an untrusted key can authorize readiness.
- The old key is explicitly retired in a root-signed manifest. Retired-key snapshots cannot authorize new readiness.
- Historical snapshots may remain as audit evidence but cannot establish current freshness.

### Online snapshot-key compromise
- Close the external recovery gate and suspend trust in snapshots signed by the affected key.
- The compromised online key cannot authorize its own replacement.
- Root-controlled ceremony issues a new manifest with a new key ID and explicit revocation of the compromised key.
- Reconstruct and verify a fresh snapshot from the independently protected append-only journal and independently verified head.
- Keep signed-command ingress closed until trust and authority state are re-established.

### Root-key loss or compromise
- Root cannot self-authorize its replacement.
- A separately controlled emergency recovery trust procedure and independently confirmed replacement anchor are mandatory.
- The exact recovery-anchor/quorum mechanism is deferred and must be approved before production use.
- Any uncertainty about root trust, journal integrity or head freshness keeps recovery blocked.

## 8. Separation of duties and audit

- Root custodians cannot unilaterally append revocation events or administer Product signing keys.
- Journal writers cannot change root trust or snapshot-signing keys.
- Snapshot signers cannot mutate the journal or trust manifests.
- Recovery-gate administrators cannot change the root anchor outside the controlled ceremony.
- Product Runtime and Product signer have no access to root/authority private keys, trust-manifest administration, journal administration or recovery-gate control.
- Every ceremony records authenticated participants, independent approvals, observer, key IDs/fingerprints, manifest digest, trust epoch/sequence, timestamps and verification outcomes.
- Audit and logs never contain private keys, seeds, credentials or sensitive command payloads.

## 9. Mandatory acceptance tests

Before B9 closure, isolated tests must prove:
1. Wrong root key, altered manifest, invalid root signature and unknown root key fail closed.
2. Product command key, root key, unknown key and wrong-purpose key cannot sign an accepted authority snapshot.
3. Unknown/weak/disallowed algorithm and downgrade attempts are rejected.
4. Lower trust epoch, lower manifest sequence, broken predecessor link and stale trust bundle are rejected.
5. Validly signed but stale-head snapshot is rejected.
6. Retired/revoked online key cannot authorize new readiness.
7. Exact manifest retry is idempotent; same sequence with different content is rejected.
8. Rotation does not create an untrusted/conflicting cutover interval.
9. Online-key compromise suspends trust and requires root-authorized re-anchoring.
10. Root loss/compromise cannot be repaired with self-signed or Product-DB-restored trust.
11. Product DB restore cannot roll back root pin, trust epoch, accepted head or external gate state.
12. Authority/trust/gate unavailability prevents readiness.
13. Operator separation, two-person controls, observer evidence, audit completeness and secret redaction are verified.

These tests complement, and do not replace, the DM-108 restore, revocation reconciliation, quiescence/fencing and pre-signed-command rejection tests.

## 10. Decisions resolved by DM-114 and remaining implementation gates

DM-114 resolves the architecture-level Root and emergency-recovery choices: Root custody is 2-of-3; a separate Emergency Recovery Authority (ERA) has a 2-of-3 quorum with no personnel overlap; both require an independent observer; ERA can authorize only Root re-anchoring; dual-channel fingerprint verification and atomic verifier trust-store updates are mandatory. Permanent loss of ERA trust disables the affected authority generation; no self-replacement is permitted.

Remaining implementation/operational gates are concrete vetted threshold/secret-sharing mechanisms, algorithms/serialization, offline signing hardware/process, trust-store and transport technology, provider/failure-domain topology, named custodians/trustees/observer, physical custody locations, rotation cutover mechanics, time policy, SLO/RTO/RPO and isolated acceptance evidence. These must satisfy the binding DM-114 contract. Any weakening of root separation, purpose binding, monotonic anti-rollback, independent freshness, separation of duties or fail-closed behavior requires explicit owner re-approval.

## 11. Current status

**Trust hierarchy and security invariants: APPROVED (DM-109). Implementation: NOT AUTHORIZED. Provider/algorithm/ceremony selections: DEFERRED. B9: OPEN.**

No key or secret was generated/provisioned. No code, schema, SQL, migration, role/grant, deployment, restore, D4 or Feature Flag action was performed or authorized. Keep `CATALOG_SIGNED_PRODUCT_CREATE_ENABLED=0`.
