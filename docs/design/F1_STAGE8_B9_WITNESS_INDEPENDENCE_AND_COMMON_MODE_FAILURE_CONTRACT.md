# F1 Stage 8 — DM-115 Approved Contract: Witness Independence and Common-Mode Failure Controls

**Status:** APPROVED ARCHITECTURE CONTRACT — owner approval recorded 2026-11-30 by explicit delegation to the architecture lead.  
**Parent:** DM-111/112/113 hybrid Registry and 2-of-2 Witness architecture.  
**Scope:** objective independence requirements for the two Witness domains and Recovery Gate/Registry.  
**Not authorized:** provider selection, infrastructure provisioning, credentials, keys/secrets, code, schema, SQL, migration, roles/grants, deployment, restore, D4 or Feature Flag changes.

## 1. Purpose

The DM-113 2-of-2 rule provides meaningful protection only if the two Witnesses do not share a practical administrative or infrastructure failure domain. Two logical services, accounts or regions under one privileged control plane do not qualify as independent Witnesses.

The design must resist:
- compromise or malicious action by one Witness administrator;
- loss, rollback or corruption of one Witness storage/backup domain;
- compromise of one infrastructure provider/operator control plane;
- common identity, credential, network, DNS, backup, monitoring or recovery dependencies;
- correlated regional or facility outage;
- an operator attempting to replace, reset or silently re-pair a Witness.

## 2. Required independence boundaries

Each Phase 1 Witness MUST be independent of the other Witness and of the Registry/Recovery Gate across these dimensions:

1. **Administrative ownership:** distinct operational owner/team and separately controlled privileged personnel. No shared human may hold unilateral administrative authority over both Witnesses or both evidence domains.
2. **Identity and access control:** separate identity/security administration, separate privileged groups, separate break-glass process, separate credentials and separate MFA/recovery control. A shared identity provider is disallowed if one identity-provider administrator can grant themselves privileged access to both Witnesses.
3. **Infrastructure operator/control plane:** each Witness must be operated on a distinct infrastructure control plane. This may be a different cloud provider or independently operated infrastructure; merely using two accounts/projects/regions under the same provider-wide super-admin is insufficient.
4. **Storage and durability:** separate storage accounts/services and independent append-only retention controls. No shared storage administrator, replication administrator or backup administrator may rewrite both Witness histories.
5. **Backup and restore:** independent backup destinations, encryption/key custody, restore administrators and recovery procedures. One backup credential or control plane cannot delete/replace both histories.
6. **Cryptographic identity:** distinct immutable Witness identity and signing key per Witness. Keys are separately controlled; no shared private key or signing principal.
7. **Network and name resolution:** separate administrative control for private connectivity, routing and DNS where feasible. Any shared critical dependency must be documented with an independent alternative or a fail-closed outage response.
8. **Monitoring and audit:** separate protected audit evidence for each Witness, with independent export/retention. A shared monitoring dashboard may aggregate read-only signals but cannot be the sole audit source or control plane.
9. **Geography and facilities:** Witnesses must not share the same physical facility or single regional disaster domain. Exact locations and distances are operational design inputs, not selected here.
10. **Recovery Gate separation:** Registry/Recovery Gate administration, credentials, backup and recovery must be independent from both Witness domains. No Witness admin can change gate policy or Registry monotonic state; no Registry/Gate admin can rewrite Witness evidence.

## 3. Common-mode dependency register

Before provider/infrastructure approval, maintain a reviewed dependency register covering at least:
- provider-wide control planes and organization/root administrators;
- identity provider, MFA, recovery email/phone and privileged group management;
- DNS, certificate authority, time synchronization and network transit;
- storage, replication, backup, encryption-key and restore administration;
- monitoring, alert delivery, logging and audit retention;
- physical facility, region, power and telecommunications;
- software supply chain, deployment pipeline and configuration management;
- human custodians, on-call access and emergency escalation.

For each shared dependency record its owner, privilege boundary, failure/compromise impact, detection path, independent alternative and expected fail-closed behavior. A dependency that can let one actor alter both Witness histories is disqualifying. A dependency whose outage can prevent acknowledgement is acceptable only if the system remains closed and does not accept degraded 1-of-2 success.

## 4. Acceptance rule and loss behavior

- DM-113 remains 2-of-2: both independently administered Witnesses must record PREPARED and COMMITTED for every advancement.
- Independence is not inferred from labels, separate accounts or marketing claims; it must be demonstrated by architecture evidence, access-control tests and recovery exercises.
- If a common-mode dependency is discovered that permits one actor or one control plane to alter both Witnesses, the pair is not qualified. Do not enable signed-command readiness until the dependency is removed or an independently controlled design is approved.
- If one Witness is unavailable, the protocol remains pending; no 1-of-2 fallback.
- If one Witness is compromised, quarantine it and close the gate. Do not accept the other Witness alone as proof.
- If a Witness is permanently lost, restore that exact history only from independently verified evidence. No silent replacement or synthetic receipts.
- If either history cannot be verified, the authority generation remains disabled. Any replacement/new generation follows DM-109/111/114 and requires separate approval.

## 5. Mandatory evidence before infrastructure qualification

The architecture review package must contain:
- a failure-domain diagram showing Registry/Gate and both Witnesses;
- named infrastructure operators and legal/admin ownership boundaries;
- identity and privileged-access matrix, including break-glass paths;
- storage, backup, encryption-key and restore independence evidence;
- geographic/facility failure-domain evidence;
- common-mode dependency register and mitigations;
- proof that compromise of one admin/control plane cannot modify both Witness histories;
- proof that neither Witness admin can change Registry/Gate policy and vice versa;
- tested loss of either Witness, shared dependency outage and recovery from independent evidence;
- evidence of 2-of-2 enforcement and fail-closed behavior.

Provider names, accounts, regions, facilities, named operators and quantitative availability targets remain unselected until this evidence is reviewed.

## 6. Mandatory isolated acceptance tests

1. Compromise one Witness administrator; prove the other Witness history and Registry/Gate state cannot be modified.
2. Compromise one infrastructure control plane; prove no path to modify both Witness histories.
3. Compromise one identity administrator; prove no privilege escalation across both Witnesses.
4. Delete/rollback one Witness backup; prove the second history and Registry/Gate remain independently verifiable and the gate does not accept 1-of-2.
5. Simulate shared DNS/network/time/monitoring outage; prove fail-closed behavior and no false success.
6. Attempt shared break-glass credential use across domains; reject it.
7. Attempt Witness admin changes to Registry/Gate and Registry/Gate admin changes to Witness history; reject and audit.
8. Verify separate key custody, backup/restore, append-only retention and audit exports.
9. Demonstrate no single human or credential can administer both Witnesses or satisfy both DM-114 Root/ERA quorums.
10. Restore each Witness independently and prove exact sequence/head continuity; otherwise authority generation remains disabled.
11. Verify 2-of-2 PREPARED and COMMITTED receipts under crash/retry/concurrency.
12. Verify common-mode dependency inventory is complete, reviewed and updated after architecture/provider changes.

## 7. Decisions closed and implementation gates

**Closed by DM-115:** two Witnesses must occupy distinct administrative and infrastructure control planes; no common privileged identity/admin; separate identity, storage, backup/restore, cryptographic identity and audit control; distinct physical/region disaster domains; Registry/Recovery Gate is a third independent administration/recovery domain; common dependencies must be inventoried and cannot permit one actor/control plane to alter both Witnesses; no degraded 1-of-2 acceptance.

**Still implementation/operational gates:** provider/operator selection, actual accounts/tenants, regions/facilities, identity products, network topology, named operators, exact backup/retention mechanisms, monitoring tooling, quantitative SLO/RTO/RPO, and independent audit evidence. These must prove the approved boundaries and do not reopen them.

## 8. Status and authorization

DM-115 is an approved architecture contract refining DM-111/112/113. B9 remains OPEN pending infrastructure qualification, implementation and isolated proof.

No provider or infrastructure is selected or provisioned. No credentials, keys or secrets are created. No code, schema, SQL, migration, role/grant, deployment, restore, D4 or Feature Flag action is authorized. Keep `CATALOG_SIGNED_PRODUCT_CREATE_ENABLED=0`.
