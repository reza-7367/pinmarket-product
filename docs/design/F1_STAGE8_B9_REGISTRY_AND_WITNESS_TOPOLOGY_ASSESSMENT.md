# F1 Stage 8 — DM-112: Checkpoint Registry and Witness Topology Assessment

**Date:** 2026-11-30  
**Status:** OPTION C DIRECTION APPROVED BY OWNER — detailed architecture direction only; implementation and provider selection remain unauthorized.  
**Depends on:** approved DM-108, DM-109, DM-110; proposed, not-yet-approved DM-111.  
**Scope:** compare architectural placement and acknowledgement patterns for the monotonic checkpoint registry and independent continuity witnesses.

## 1. Decision boundary

DM-110 requires a monotonic checkpoint registry independent of the Product DB restore domain and journal-writer administrative domain. DM-111 proposes that recovery of this registry must itself be anchored by independent continuity evidence.

This document compares topology choices and recommends a direction for owner consideration. It does not approve DM-111, select a provider, establish a witness count/quorum, select algorithms or authorize implementation.

## 2. Topology options

### Option A — Registry as a protected component of the external Recovery Gate

The monotonic registry is implemented inside the Recovery Gate's separately protected trust boundary.

**Advantages**
- Fewer independently operated services and simpler operational model.
- Registry decisions and readiness gating can share a tightly controlled interface.
- Lower integration and availability complexity than a multi-service design.

**Risks**
- Registry and gate may share deployment, administrative, backup or failure domains unless deliberately separated.
- A gate compromise or restore mistake could affect both freshness state and the ability to enforce closed readiness.
- Independent continuity evidence remains necessary under DM-111; embedding the registry does not solve its own recovery problem.

**Minimum safeguards**
- Distinct service identities and permissions for registry mutation and gate authorization.
- Separate storage/backup/administrative boundary for monotonic registry state.
- Independent continuity receipts and recovery approval path.
- Product Runtime, journal writer and snapshot signer cannot administer either boundary.

### Option B — Standalone independent Witness service

A separate Witness service stores and attests monotonic checkpoint commitments; the Recovery Gate queries it before readiness.

**Advantages**
- Clearer administrative and failure-domain separation.
- Witness can independently retain continuity evidence and detect registry rollback.
- Recovery Gate can remain a policy enforcement component rather than the only source of freshness truth.

**Risks**
- Additional service, network and operational dependencies.
- Witness availability becomes a direct readiness dependency.
- A single witness is still a single point of trust unless independently replicated/governed.
- Requires a precise protocol for partial commits, retries, witness loss and conflicting attestations.

**Minimum safeguards**
- Witness cannot rewrite the authority journal, alter trust manifests or administer Product keys.
- Journal writer and registry operator cannot alter witness evidence.
- Witness trust and recovery are independently protected.
- Any unavailable or uncertain witness state fails closed.

### Option C — Hybrid registry + independent witness evidence (recommended direction for evaluation)

The Recovery Gate contains or fronts the monotonic registry, while one or more separately administered witness/evidence domains retain append-only continuity receipts. The Gate is the enforcement point; witnesses provide independent anti-rollback evidence.

**Advantages**
- Separates online readiness enforcement from independent continuity evidence.
- Supports recovery of the registry without treating the registry's own backup as authoritative.
- Allows independent evidence custody and later expansion without changing Product Runtime.
- Aligns most directly with DM-108/109/110/111 separation-of-duties goals.

**Risks**
- Highest protocol and operational complexity.
- Requires clear treatment of partial success between registry and witness.
- The independence claim is false if all components share the same cloud account, administrators, credentials, backup policy or failure domain.

**Minimum safeguards**
- At least one evidence domain is outside the registry's administrative and restore failure domain; stronger multi-witness arrangements may be selected after threat modelling.
- Distinct identities and administrative control for Gate, registry, witnesses, journal writer, snapshot signer and Root custodians.
- Witnesses independently retain authenticated monotonic receipts.
- Recovery Gate authorizes readiness only after checking current registry state and required witness evidence.

## 3. Comparative summary

| Criterion | Option A: embedded registry | Option B: standalone witness | Option C: hybrid |
|---|---|---|---|
| Operational simplicity | Highest | Medium | Lowest |
| Separation from gate failure | Weakest unless separately isolated | Strong | Strong |
| Independent registry recovery evidence | Additional mechanism required | Natural fit | Natural fit |
| Readiness enforcement | Direct | Gate queries witness | Gate checks registry + witness |
| Partial-commit complexity | Medium | High | Highest |
| Fit with DM-111 recovery proposal | Possible, with external evidence | Strong | Strongest |
| Recommended status | Viable only with strong isolation | Viable alternative | Preferred direction for detailed design |

## 4. Recommended acknowledgement protocol to investigate

A cross-system transaction cannot be assumed atomic. Do not claim a revocation is complete merely because the registry accepted a write if independent continuity evidence is still missing.

A safe candidate protocol is:

1. **Prepare:** registry proposes a monotonic checkpoint update; the independent witness durably records a PREPARED receipt binding authority ID, journal generation, proposed sequence/digest, predecessor head, trust epoch, manifest sequence and registry generation.
2. **Compare-and-set:** registry validates the checkpoint and atomically advances its own monotonic head only if the expected predecessor is still current. It emits an authenticated commit receipt.
3. **Witness commit:** witness verifies the registry commit receipt and durably changes the prepared record to COMMITTED, preserving both prepare and commit evidence.
4. **Final acknowledgement:** only after the committed witness receipt is durably available may the authority report checkpoint publication success. DM-110 revocation completion remains blocked until this point.
5. **Recovery/retry:** if a timeout occurs at any boundary, keep signed-command ingress quiesced. Reconcile by immutable IDs and exact digests. Same operation/same semantics is idempotent; same ID/different semantics fails closed.
6. **Unresolved partial state:** a PREPARED-only record is not proof of committed registry advancement. A registry commit without witness COMMITTED evidence is not a successful externally acknowledged checkpoint. Reconcile from authenticated evidence; never guess, lower a head or create a competing sequence.

This protocol is a design candidate, not a proven atomicity guarantee. It requires crash-point, concurrency, timeout, replay, registry-loss and witness-loss testing before approval or implementation.

## 5. Threat and failure-domain checklist

A topology is not independent merely because it uses separate services. Before provider selection, document:
- cloud account/tenant and organization ownership;
- administrators and break-glass identities;
- credentials, key custody and service identities;
- network and control-plane dependencies;
- storage, replication, backup and restore domains;
- logging/audit export and retention administration;
- geographic/region dependencies and correlated outage modes;
- who can approve recovery and who can execute it.

At least one continuity evidence path must remain trustworthy if the registry's ordinary administrators, storage or backup are compromised. A single shared administrator or credential that can rewrite registry and witness state defeats the intended separation.

## 6. Required tests before topology approval

1. Registry rollback while witness state remains newer.
2. Witness rollback or loss while registry remains newer.
3. PREPARED receipt without registry commit.
4. Registry commit with lost response before witness finalization.
5. Witness finalization succeeds but client response is lost.
6. Concurrent checkpoint proposals against the same predecessor.
7. Same sequence with conflicting digest.
8. Registry and witness disagree on authority generation or trust epoch.
9. Shared administrator/credential compromise across supposed failure domains.
10. Registry or witness unavailable during revocation; no completion acknowledgement and ingress remains quiesced.
11. Recovery from registry backup using independent evidence only.
12. Complete witness-evidence loss; no silent rollback or self-bootstrap.
13. DM-108 revocation ordering, DM-109 trust checks and DM-110 full journal verification integrated end-to-end.

## 7. Recommendation

**Recommend Option C (hybrid) as the preferred direction for the next detailed design review**, because it cleanly separates the readiness enforcement point from the continuity evidence used to recover that enforcement point. This is a recommendation only. Option B remains a credible alternative if it can provide equally strong enforcement isolation with lower operational risk. Option A should be accepted only if the supposed embedded component has demonstrably separate administrative, storage, backup and recovery boundaries plus independent witnesses.

Do not choose a numeric witness count, quorum threshold, provider, cloud account, storage technology, region, cryptographic primitive, RTO/RPO or named operator in this stage. Those require threat modelling and operational evidence.

## 8. Status and authorization

**DM-112 — OPTION C APPROVED BY OWNER as the architectural direction for detailed design.** The hybrid registry/enforcement point plus independently administered witness evidence is the selected direction. DM-111 is approved as a binding architecture baseline. DM-113 subsequently resolves the Phase 1 witness count/acceptance rule as two independently administered Witnesses with both required (2-of-2). Provider, cloud account, storage technology, region, algorithm, RTO/RPO and named operators remain unselected; implementation is not authorized. DM-108/109/110 remain in force. B9 remains OPEN.

No code, schema, SQL, migration, key/secret, role/grant, provider provisioning, restore, deployment, D4 or Feature Flag action is authorized. Keep `CATALOG_SIGNED_PRODUCT_CREATE_ENABLED=0`.


## 9. DM-113 approved topology refinement

The approved Phase 1 Option C design requires **two independently administered Witness domains, with both required (2-of-2)** for each accepted Registry advancement. Each Witness durably records PREPARED before Registry CAS and COMMITTED after independently verifying the exact Registry receipt. No degraded 1-of-2 acceptance, majority fallback or automatic replacement is permitted. Loss/unavailability of either Witness leaves the advancement unresolved and the Recovery Gate closed until the same Witness is restored from independently verified evidence. This is a conservative crash/failure-domain design, not a Byzantine consensus protocol. See the binding DM-113 contract for full rules.

Provider, account, geography, storage, concrete cryptographic suite and operational targets remain implementation qualification gates. DM-112 Option C remains approved; B9 remains open pending implementation and isolated proof.
