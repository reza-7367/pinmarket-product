# F1 Stage 8 — B9 Final Execution Readiness and Acceptance Package

**Decision:** DM-116 — APPROVED ARCHITECTURE / ACCEPTANCE BASELINE  
**Date:** 2026-11-30  
**Status:** Architecture decisions DM-108 through DM-115 are approved. Implementation, infrastructure qualification, isolated security acceptance and recovery rehearsal are NOT complete. **B9 remains OPEN.**  
**Feature flag:** `CATALOG_SIGNED_PRODUCT_CREATE_ENABLED=0` — MUST remain OFF until a separate explicit rollout authorization.

## 1. Purpose and authority boundary

This package consolidates the approved B9 architecture into a traceable execution-readiness and acceptance contract. It defines sequencing, evidence, failure conditions and closure criteria so that implementation and verification can later be performed without reopening settled architecture choices.

DM-116 approves this documentation and acceptance baseline only. It does not authorize code changes, SQL/schema/migrations, role or grant changes, key generation or ceremony, secret handling, provider selection, infrastructure provisioning, Staging/Production access, restore, D4 privilege revocation, deployment, or Feature Flag changes. Each operational activity requires a separate explicit authorization and its own change controls.

## 2. Scope and non-scope

**In scope:** F1 Stage 8 B9 independent revocation authority, trust bootstrap, journal integrity/freshness, Registry disaster recovery, Registry/Witness protocol, Root/ERA governance, Witness independence, command-path integration, retention/capacity evidence, monitoring, platform preflight, isolated security tests and restore/recovery rehearsal.

**Out of scope:** product feature expansion, unrelated Catalog work, Logistics, Accounting, provider procurement, production rollout, and any assumption that passing CI or synthetic tests proves real Staging readiness.

## 3. Approved architecture baseline — traceability matrix

| Decision | Binding invariant | Required implementation/evidence | Mandatory acceptance evidence | Current state |
|---|---|---|---|---|
| DM-108 | Independent append-only revocation journal; signed snapshots; external recovery gate; quiesce/fence → durable external event → local one-way REVOKED projection | Journal, authority signer, gate, idempotent reconciliation, exact restore binding | Concurrency/fencing, local-DB failure after external commit, stale snapshot, post-marker revocation tests | Architecture approved; implementation/proof OPEN |
| DM-109 | Offline Root anchor, distinct online authority snapshot key, external monotonic trust state; no self-authorized key replacement | Trust manifest, pinned root trust, key-purpose/status validation, controlled bootstrap and rotation | Wrong root/purpose/key, stale/revoked key, manifest rollback, online-key compromise tests | Architecture approved; provider/ceremony/proof OPEN |
| DM-110 | Canonical append-only hash-linked journal; signed checkpoints; independent monotonic registry; latest head independently discovered | Event/checkpoint format, registry CAS, durable receipts, verifier and reconciliation | Tamper/reorder/delete/truncate/fork/gap/stale checkpoint/registry rollback and unavailable-registry tests | Architecture approved; implementation/proof OPEN |
| DM-111 | Registry backup is untrusted until reconciled with independent continuity evidence; no self-bootstrap | Independent continuity receipts, quarantine/rebuild workflow, generation handling | Old backup vs newer evidence, receipt tamper/loss, total evidence loss, no automatic re-genesis | Architecture approved; implementation/proof OPEN |
| DM-112 | Option C hybrid: Registry/Gate enforcement plus separately administered continuity evidence | Failure-domain topology and ownership model | Demonstrate independent administration, storage, backup and recovery boundaries | Architecture approved; infrastructure qualification OPEN |
| DM-113 | Two independent Witnesses, both required (2-of-2); PREPARED → Registry CAS → both COMMITTED; no degraded mode | Stable advancement_id, canonical bound receipts, linearizable CAS, durable lookup, restricted coordinator | Crash/retry/unknown outcome/concurrency/permanent-loss tests at every protocol boundary | Architecture approved; implementation/proof OPEN |
| DM-114 | Root 2-of-3 custodians + observer; separate ERA 2-of-3 trustees + observer; no personnel overlap; atomic re-anchor | Quorum enforcement, pinned ERA trust, trust-store atomic update, monotonic manifest | Single-person denial, quorum, observer, overlap, compromise/loss, anti-rollback and re-anchor tests | Architecture approved; ceremony/proof OPEN |
| DM-115 | Witness administrative/control-plane/storage/backup/key/audit/physical independence; third Registry/Gate domain; common-mode register | Failure-domain diagram, identity matrix, dependency register and independent evidence | Cross-domain compromise, shared dependency outage, backup rollback and no-common-admin tests | Architecture approved; provider qualification/proof OPEN |

## 4. Readiness dimensions — do not collapse these states

1. **Architecture approved:** DM-108…DM-115; completed by owner delegation and recorded.
2. **Detailed design complete:** contracts and protocol documents exist; remaining implementation-specific details must be reviewed without weakening approved invariants.
3. **Implementation complete:** not yet demonstrated for the independent authority, trust, journal, registry, witnesses and gate.
4. **Infrastructure qualified:** not proven. Provider, independent failure domains, key custody, supported versions, network and storage durability remain unqualified.
5. **Security acceptance passed:** not proven. Required negative, concurrency, compromise and common-mode tests remain outstanding.
6. **Recovery rehearsal passed:** not proven. B9 isolated restore/revocation rehearsal remains outstanding.
7. **Operational readiness:** not proven. Retention/capacity, monitoring, named owners, alert tests and platform preflight remain gates.
8. **Rollout authorized:** NOT AUTHORIZED. Feature Flag remains OFF.

A document, CI pass, provider marketing statement, account/region label, successful backup creation or valid signature alone cannot promote a later readiness dimension to PASS.

## 5. Mandatory dependency order

The following is the required order. A later phase cannot waive an earlier security dependency.

### Phase A — Freeze the candidate and evidence baseline
- Identify one exact candidate Git commit and clean source state.
- Record manifest digest, migration/Installer version, PostgreSQL major/minor and exact extension versions.
- Re-run the applicable full test suite on that exact candidate and preserve redacted logs and artifact hashes.
- Distinguish synthetic schema results from real Django-migrated schema results.

**Gate A:** immutable candidate identity and reproducible baseline evidence exist.

### Phase B — Complete implementation-level design without provider assumptions
- Specify versioned canonical event, checkpoint, manifest, advancement request and receipt formats.
- Define state machines, transaction boundaries, error semantics, durable lookup and idempotency.
- Threat-model trust bootstrap, Root/ERA, Registry, Witnesses, coordinator and Recovery Gate.
- Review cryptographic suite/library choices through security review; no bespoke cryptography.
- Specify command_id integration and B5 signer custody interfaces.
- Use `F1_STAGE8_B9_PHASE_B_IMPLEMENTATION_LEVEL_DESIGN.md` as the consolidated implementation-neutral field/API/state-machine/retry/error/test contract; reconcile it against the approved DM-108…DM-115 contracts before Phase B closure.
- The 2026-12-05 Phase B design review is recorded in `F1_STAGE8_B9_PHASE_B_DESIGN_REVIEW_FINDINGS_v1.md`; PB-01…PB-07 are blocking design-completeness items. Phase B remains OPEN until these are resolved and independently reviewed. This is documentation review only and does not authorize Phase C or D.
- PB-01 has a proposed logical interface supplement in `F1_STAGE8_B9_PHASE_B_RECOVERY_GATE_AND_FENCING_INTERFACE_v1.md`. It remains a draft pending reconciliation with the actual P3 admission/lock-order boundary and independent review; it does not close PB-01.
- PB-02 has a proposed logical interface supplement in `F1_STAGE8_B9_PHASE_B_JOURNAL_AND_CHECKPOINT_INTERFACES_v1.md`. It remains a draft pending reconciliation with the approved journal, trust and Registry/Witness contracts; it does not close PB-02.

**Gate B:** designs preserve every approved DM-108…115 invariant; unresolved ambiguity is documented and blocks implementation of the affected boundary.

### Phase C — Infrastructure/provider qualification (separate authorization required)
- Qualify three genuinely distinct administration/recovery domains: Registry/Gate, Witness 1 and Witness 2.
- Prove separate privileged identities, control planes, storage, backup/restore, cryptographic identities, audit and physical/region disaster domains.
- Produce and review the common-mode dependency register; shared dependencies must not allow one actor/control plane to alter both Witness histories.
- Obtain written support evidence for PostgreSQL, pgsodium, PostGIS, preload/configuration, key custody and observability.
- Do not select or provision a provider merely because it is available.

**Gate C:** evidence proves independence and supported configuration; labels, separate accounts or regions alone fail.

### Phase D — Implement trust, journal, Registry, Witnesses and gate
- Implement offline Root trust and separate ERA controls, online authority snapshot signer, monotonic trust state, immutable journal, signed checkpoints, independent registry and 2-of-2 Witness protocol.
- Implement the restricted reconciliation coordinator and exact-target restore gate.
- Enforce ingress quiescence and transaction drain/fencing before effective revocation.
- Implement idempotent recovery after every ambiguous cross-system outcome.

**Gate D:** implementation review confirms no Product Runtime, Product signer or journal writer can administer independent trust/evidence domains or lower monotonic state.

### Phase E — Integrate Product command path and key custody
- Wire stable caller-generated UUIDv4 command_id through the actual Django form/application service and durable retry state.
- Prove same ID/same semantics replay, same ID/different semantics rejection, concurrency single-effect, actor/operation scoping and authorization re-evaluation.
- Implement B5 dedicated signer identity and private-key retrieval without exposing private seed to Django Web Workers or environment variables.
- Verify key audit append-only handling and separation of Product command keys from authority/Root/ERA keys.

**Gate E:** real Django/real-schema end-to-end evidence passes; synthetic adapter tests alone are insufficient.

### Phase F — Retention and capacity (B6)
- Preserve no-automatic-deletion policy for Ledger, Nonce, Outcome and key audit records; retain permanent command_id uniqueness.
- Measure actual row counts, growth/day, peak rate, table/index/total bytes, bytes/row, index ratio, bloat, WAL, backup/restore size and duration, PITR and free capacity.
- Derive capacity thresholds and response plans from measured usage and risk; do not invent TTLs, caps or deletion schedules.
- Storage pressure response is capacity expansion/incident handling, never silent deletion or weakening append-only guarantees.

**Gate F:** measured capacity and backup/PITR evidence support the intended operating horizon.

### Phase G — Monitoring and platform preflight (B7, B2, B10, B11)
- Implement read-only security, reliability and capacity observability without expanding Runtime DB privileges.
- Validate alert routing, ownership, redaction and secret-leakage controls; derive alert thresholds from measured baselines.
- Run read-only server preflight and host/database clock checks on every relevant application and dedicated signer host.
- Obtain written provider/DBA evidence for exact PostgreSQL/extension versions and required configuration.
- Run full synthetic and real Django-migrated schema suites on the exact intended PostgreSQL major and extension tuple.

**Gate G:** monitoring/alert tests, version tuple, preload/configuration and clock evidence all pass for the intended environment.

### Phase H — Isolated adversarial acceptance
- Run all test families in section 6 in disposable isolated environments with synthetic identities/data and throw-away keys.
- Inject crash, timeout, partition, replay, tamper, rollback, loss, concurrency and common-mode failures.
- Retain raw redacted outputs, environment identity, commit SHA, timestamps, test runner/version and artifact digests.

**Gate H:** every mandatory test passes; no Critical/High finding remains open.

### Phase I — Isolated restore and recovery rehearsal
- Exercise both pre-install and installed-state restore cases into a new disposable target.
- Verify latest authority head from independent sources and reconcile every post-marker revocation.
- Prove revoked keys and pre-signed/unconsumed commands remain rejected after restore.
- Verify Registry continuity and exact history of both Witnesses; no self-bootstrap or synthetic evidence.
- Reconcile cluster-global roles/grants through a controlled target-specific process.

**Gate I:** full B9 runbook closure criteria pass with complete evidence reviewed.

### Phase J — Independent security sign-off and separate rollout decision
- Review traceability matrix, failure-domain evidence, test results, restore evidence, capacity, monitoring, operational ownership and residual risks.
- Resolve findings and document explicit owner/security/DBA acceptance.
- Any D4, deployment, production restore or feature enablement requires its own explicit authorization and change procedure.

**Gate J:** written approval for the exact release and environment. Until then the feature flag remains OFF.

## 6. Mandatory acceptance test catalogue

The following are minimum test families. Each must have a named test case, reproducible fixture, expected result, redacted evidence and traceability to its requirement.

| ID | Test family | Required cases | PASS condition |
|---|---|---|---|
| AT-01 | Revocation ordering | ingress quiesce, in-flight drain/fence, external append, local projection | No command crosses revocation boundary; local failure keeps ingress closed |
| AT-02 | Journal integrity | event tamper, reorder, deletion, truncation, predecessor mismatch, fork, gap, duplicate sequence | Every altered/incomplete history is detected and rejected |
| AT-03 | Freshness/registry | stale signed checkpoint, lower sequence/epoch, same sequence different digest, registry rollback | Only independently verified latest monotonic head can authorize readiness |
| AT-04 | Trust bootstrap | wrong Root, wrong authority, wrong purpose, revoked/retired key, invalid algorithm, malformed manifest | All invalid trust paths fail closed |
| AT-05 | Root/ERA governance | one custodian/trustee, quorum failure, observer missing, personnel overlap, ERA loss/compromise | Quorum/observer/isolation enforced; no self-replacement |
| AT-06 | Emergency re-anchor | forged/replayed ERA authorization, fingerprint mismatch, partial trust-store write, manifest rollback | Atomic anti-rollback update or closed gate; no fabricated continuity |
| AT-07 | Registry continuity DR | old backup, altered/missing/conflicting continuity receipt, total evidence loss | Quarantine; no self-bootstrap; no readiness without exact independent evidence |
| AT-08 | Witness 2-of-2 protocol | PREPARED/Registry CAS/COMMITTED crash points, timeout, lost response, exact retry, changed payload | Final acknowledgement only with both PREPARED and both COMMITTED receipts for exact advancement |
| AT-09 | Witness concurrency | simultaneous candidates, stale receipt, duplicate advancement_id, coordinator restart | Linearizable single advancement; idempotent exact retry; conflict fails closed |
| AT-10 | Witness permanent loss | loss, backup rollback, restore attempt, history inconsistency | Exact history independently restored or authority generation remains disabled |
| AT-11 | Independence/common mode | cross-admin access, shared IdP/DNS/CA/time/network/monitoring/control plane failures | No single actor/control plane can alter both Witness histories; shared dependency failure closes gate where required |
| AT-12 | Command idempotency | same ID/same request, same ID/different request, concurrent duplicates, cross-actor/operation reuse | Original result replayed; conflicts rejected; at most one business effect |
| AT-13 | Authorization | caller revoked between initial request and replay | Replay authorization re-evaluated; revoked caller cannot retrieve protected result |
| AT-14 | Signer custody | Web Worker access attempt, Runtime access attempt, env-var exposure, key separation | Unauthorized access denied; private seed absent from app workers/logs/env |
| AT-15 | Restore/revocation | restore marker predates revocation; pre-signed command; revoked public-key row | Post-marker revocation remains effective; no key reactivation or accepted pre-signed command |
| AT-16 | Append-only/retention | update/delete/truncate attempts, command_id uniqueness, capacity pressure | Mutations denied; no automatic deletion; capacity response preserves history |
| AT-17 | Runtime privilege | Runtime/Verifier/Signer/Coordinator privilege census and negative operations | Exact least-privilege boundary; no unauthorized administration |
| AT-18 | Monitoring/redaction | security event, reliability fault, capacity warning, secret-shaped input | Correct owner/routing and audit; no private key, seed, password or sensitive payload leakage |
| AT-19 | Platform compatibility | exact PostgreSQL/extension tuple, preload/config, PostGIS, clock/NTP | Intended environment matches qualified tuple and all preflight checks pass |
| AT-20 | Regression | legacy Product create with flag OFF; signed path remains disabled | Existing legacy path works; signed create is not accidentally enabled |

**Failure rule:** any mandatory test missing, flaky without explanation, skipped without an explicitly approved applicability rationale, or failing is NOT PASS. Tests cannot be waived by a passing aggregate count.

## 7. Evidence register and provenance

Every acceptance artifact must record:
- Requirement/test ID and linked DM contract.
- Exact Git commit SHA and relevant file/Installer manifest digests.
- Environment identity and isolation classification (synthetic, disposable, staging); never conflate them.
- PostgreSQL and extension versions, operating system/runtime and test runner versions.
- Start/end timestamps and trusted time source; operator and independent reviewer/observer.
- Exact command/test invocation, exit status, redacted raw output, artifact SHA-256 and evidence storage reference.
- Expected vs actual result, deviations, issue/finding ID and disposition.

Evidence must contain no private seeds, credentials, passwords, connection strings, customer PII or unredacted provider exports. Screenshots without machine-verifiable logs are supplementary only. CI green status does not replace the exact evidence bundle.

## 8. Severity and exception policy

- **Critical or High:** blocks acceptance and B9 closure. No temporary waiver.
- **Medium:** may be accepted only with a written risk statement, bounded mitigation, accountable owner, expiry/review date and explicit owner/security approval; it cannot weaken any DM-108…115 invariant.
- **Low:** tracked with owner and target date; must not conceal a systemic control failure.
- No exception may permit 1-of-2 Witness success, self-bootstrap, stale-head acceptance, revocation rollback, shared privileged control of both Witnesses, or feature enablement without separate approval.

## 9. B9 exit criteria — all mandatory

B9 may be marked CLOSED only when all of the following are evidenced:
1. Exact candidate commit and full applicable test baseline are recorded.
2. DM-108…115 implementation conforms to binding contracts.
3. Independent Registry/Gate and two Witness failure domains are qualified; common-mode register reviewed.
4. Root 2-of-3 and ERA 2-of-3 quorum controls, observer evidence, no-overlap and emergency re-anchor are proven in isolation.
5. Journal integrity, independent freshness, Registry continuity and 2-of-2 Witness protocol pass all negative/concurrency/recovery tests.
6. Revocation quiescence/fencing and external durable authority ordering are proven under concurrency and partial failure.
7. Actual Django command_id wiring, replay, authorization and dedicated signer custody pass real-schema tests.
8. B6 retention/capacity evidence supports append-only operation and recovery horizon.
9. B7 monitoring, alert routing, ownership, thresholds and redaction tests pass.
10. B2/B10/B11 provider/DBA, extension, clock and exact-version preflight evidence passes.
11. Both restore cases and post-marker revocation reconciliation pass in isolated rehearsal; cluster-global role/grant reconciliation is verified.
12. No Critical/High findings remain; Medium exceptions, if any, meet section 8.
13. Complete evidence package is reviewed and accepted by the owner and required security/DBA operators.
14. B9 closure is recorded as a distinct decision. Closure does not itself authorize production rollout.

If any criterion is unknown, untested, unavailable or contradictory, status remains **B9 OPEN**.

## 10. Explicitly deferred / separately authorized items

The following are not decided by DM-116 and must not be inferred:
- Provider, cloud products, accounts, regions, storage, network, key manager or hardware.
- Concrete cryptographic suite/library and threshold-signature implementation details.
- Quantitative RTO/RPO/SLO, capacity limits and alert thresholds; derive them from measured needs and threat analysis.
- Named custodians, trustees, operators, reviewers and service ownership.
- Actual code/schema/SQL/migration, role/grant changes, key/secret generation or ceremonies.
- Staging/Production provisioning, access, restore, D4, deployment or Feature Flag change.
- Rollout, rollback and production operational approval.

## 11. Binding references

- DM-108 independent revocation authority contract.
- DM-109 trust bootstrap and authority key custody contract.
- DM-110 journal integrity and freshness contract.
- DM-111 Registry disaster recovery contract/history.
- DM-112 Registry/Witness topology assessment.
- DM-113 Registry/Witness commit and reconciliation protocol.
- DM-114 Root trust governance and emergency re-anchoring contract.
- DM-115 Witness independence and common-mode failure contract.
- `docs/runbooks/F1_STAGE8_B9_RESTORE_REVOCATION_REHEARSAL.md`
- B5 key custody, B6 retention/capacity, B7 monitoring, B2/B10/B11 platform preflight and B8 command_id contracts/runbooks.

---

**DM-116 APPROVED:** this is the binding architecture-to-acceptance readiness baseline. It closes the documentation/acceptance-package decision only. It does not close B9 or authorize implementation/operations. `CATALOG_SIGNED_PRODUCT_CREATE_ENABLED=0`.
