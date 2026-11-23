# PinMarket — PostgreSQL Runtime Privilege Proof Review v1

**Status:** Technical review only — no application, database, credential, migration, deployment, or merge authorization  
**Branch:** `architecture/reconciliation-v3.2`  
**Reviewed commit:** `ce3153e848f5f7ebea0050e1175e420c87b430b3`  
**Review date:** 2026-11-21  
**Related:** `POSTGRES_RUNTIME_PRIVILEGE_BOUNDARY_DESIGN_v1.md`, `POSTGRES_RUNTIME_PRIVILEGE_PROOF_PLAN_v1.md`, `POSTGRES_AUDIT_AND_GOVERNANCE_WRITE_BOUNDARY_OPTIONS_v1.md`

## 1. Executive result

The Disposable PostgreSQL Privilege Proof workflow completed successfully on PostgreSQL 18. The run applied the repository's real Django migrations through the migrator/owner boundary and passed the implemented database-level denial, signed-envelope, replay, atomicity, and cleanup checks.

**CI proof result: PASS.**  
**Production architecture acceptance: NOT COMPLETE.**  
**Django application integration: NOT IMPLEMENTED.**  
**Production privileges, credentials, settings, and databases: UNCHANGED.**

This is a successful proof of a candidate database mechanism, not evidence that the current application can safely use the mechanism in production.

## 2. Reproducible CI evidence

Workflow run: [Disposable PostgreSQL Privilege Proof #11](https://github.com/reza-bagheri66/PM/actions/runs/44843984007)  
Commit: `ce3153e848f5f7ebea0050e1175e420c87b430b3`  
Conclusion: `success`

Verified in the job log:

- PostgreSQL 18 started with a loopback-only random host port and tmpfs-backed data directory.
- Migration connection identity was exactly `session_user=pinmarket_migrator`, `current_user=pinmarket_owner`, database `pinmarket_proof`.
- All migrations for accounts, admin, auth, cart, catalog, contenttypes, measurement, media_assets, orders, sessions, and stores completed. This includes `catalog.0034` and `stores.0014`.
- Django ORM `bulk_create` and QuerySet `update` were denied under Runtime.
- Runtime had no administrative role attributes, could not assume owner/migrator/verifier roles, could not perform DDL, could not read the verifier key, and had no direct protected-table DML privileges.
- Direct assignment, Audit, and Outbox writes were denied, including after both `set_config` and `SET LOCAL` GUC spoofing attempts.
- Forged, altered, expired, unsupported-role, and replayed signed envelopes were rejected.
- Signed grant, domain-event append, and revocation wrote their Audit/Outbox pairs atomically; rollback testing passed.
- The migrator could assume the owner role and perform DDL while Runtime could not.
- The proof container was removed by the harness cleanup.

The run does not prove ordinary Runtime has the complete set of grants required by every application workflow; the harness intentionally focuses on the protected write boundary.

## 3. Import-path observation

The reviewed commit contains the `FreshMarket/` Python package, including `FreshMarket/__init__.py`, `settings.py`, `wsgi.py`, and `asgi.py`. The harness inserts the repository root into `sys.path` before setting `DJANGO_SETTINGS_MODULE=FreshMarket.settings`.

The successful CI run imported Django settings and applied the real migrations using this configuration. Therefore, the reported `ModuleNotFoundError: No module named 'FreshMarket'` is not reproducible against the reviewed commit. No package rename or settings-path change is justified by the current evidence. If the error recurs, capture the exact commit SHA, working directory, Python executable, and full traceback before changing import configuration.

## 4. Findings requiring design reconciliation

### F-01 — Runtime routine-execution policy is contradictory across documents

The documents currently describe two different trust boundaries:

- `POSTGRES_RUNTIME_PRIVILEGE_BOUNDARY_DESIGN_v1.md` §5 rejects granting the web Runtime EXECUTE on a privileged assignment function.
- `POSTGRES_RUNTIME_PRIVILEGE_PROOF_PLAN_v1.md` §4 P3 says Runtime must not execute a privileged governance routine, while P4 describes a separate Governance login.
- `POSTGRES_AUDIT_AND_GOVERNANCE_WRITE_BOUNDARY_OPTIONS_v1.md` §4 Option A instead proposes that Runtime may invoke a constrained SECURITY DEFINER routine with a valid signed envelope.
- The current disposable harness follows Option A: it grants EXECUTE on the proof routine to `pinmarket_runtime`, and the verifier explicitly asserts that this privilege is present.

These are not equivalent architectures. A signed API callable by Runtime can be a viable candidate against a database-only SQL compromise only if the signing key and signing authority are outside the SQL/runtime database trust boundary. A separate Governance executor with its own database login is a different option with different transaction and atomicity implications.

**Required before implementation:** choose one trust-boundary model and reconcile all design/plan/acceptance documents. Do not describe the current proof as demonstrating that Runtime cannot execute a privileged routine; it can execute the narrowly scoped signed routine by design.

### F-02 — The proof routine does not perform domain-level authorization

The proof SQL routine verifies the HMAC, envelope structure, expiry, replay ID, active actor/target, role allowlist, scope existence, and last-global-admin protection. It does not itself check whether the actor has `catalog.permission_manage` in the exact target scope.

The current Django `grant_catalog_role()` and `revoke_catalog_role()` services do perform scope-aware authorization and locking. However, the proof routine bypasses those services and accepts an authenticated envelope containing actor/target/role/scope values.

This is acceptable only as a **mechanism experiment** if the eventual trusted signer is responsible for running the complete Django authorization path before signing. It is not acceptable as a production authorization implementation by itself.

**Required before implementation:** define exactly which trusted component performs actor authentication, active-state checks, scope authorization, anti-self-escalation policy, target validation, role validation, and concurrency/locking checks. Add positive and negative integration tests proving unauthorized actors cannot obtain a valid signed command.

### F-03 — Signer isolation is not proven end to end

The harness creates an ephemeral signing key in `run.sh`, supplies it to the test verifier process, and that process both constructs signed envelopes and opens a database connection as Runtime. This demonstrates that PostgreSQL rejects forged or altered payloads when the caller lacks the key, and that the Runtime database role cannot read the verifier's stored key.

It does **not** demonstrate that a production Django web process cannot access the signing key, that a separate signer/service has a safe authenticated interface, or that key custody, rotation, compromise response, and signer authorization are correct. The harness README correctly identifies this limitation.

**Required before implementation:** document the process boundary and secret-delivery model, then test the real signer component and its authorization inputs. Never place the signing key in the ordinary Runtime database, a caller-settable GUC, or a shared environment available to untrusted components.

### F-04 — Generic domain-event signing and privileged role changes need distinct authorization contracts

The proof routine currently accepts both `DOMAIN_EVENT` and `GRANT_ROLE`/`REVOKE_ROLE` operations. These have different risk profiles. A general event append must be bound to a real domain mutation and trustworthy before/after state; role grant/revoke additionally requires a strong authorization decision over an exact scope and target.

**Required before implementation:** define separate operation schemas and signer policies, even if the final database implementation reuses a carefully constrained internal primitive. The signer must not become a general-purpose event or assignment forgery service.

### F-05 — Operational lifecycle remains unspecified

The disposable proof uses a single ephemeral HMAC key and a replay table. It does not settle production key rotation/version overlap, consumed-command retention/cleanup, verifier key rollover, disaster recovery, monitoring, break-glass/bootstrap, or incident response.

**Required before implementation:** add an operational lifecycle and failure/recovery design, including bounded replay retention without reopening replay windows and a tested key-rotation procedure.

## 5. What is proven versus what remains open

| Area | Current evidence | Disposition |
|---|---|---|
| Real migrations under migrator -> owner | PostgreSQL 18 CI PASS | Proven in disposable environment |
| Runtime direct protected-table DML denial | ORM and raw SQL CI PASS | Proven for tested grants |
| GUC spoofing resistance | `set_config` and `SET LOCAL` CI PASS | Proven for tested grants |
| HMAC tamper/expiry/replay rejection | CI PASS | Candidate cryptographic mechanism proven |
| Assignment + Audit + Outbox transaction atomicity | Rollback and success checks PASS | Proven for the proof routine |
| Full application runtime privilege compatibility | Not tested | Open |
| Actor's real Catalog permission before signing | Not tested by harness | Open / critical |
| Production signer process and key custody | Not implemented or tested | Open / critical |
| Runtime EXECUTE versus separate Governance trust boundary | Conflicting documents | Open / critical |
| Production key/replay lifecycle and operations | Not designed | Open |
| Production role/grant/configuration rollout | Not authorized or performed | Not started |

## 6. Recommended next sequence

1. Record the current disposable proof as **Phase B candidate-mechanism PASS**, not production acceptance.
2. Resolve F-01 by selecting either the signed Runtime-callable API or a separate Governance executor. Update the design, plan, and acceptance criteria consistently.
3. Specify the signer contract and prove F-02/F-03 with integration tests around the actual Django authorization services; include unauthorized actor, out-of-scope target, self-escalation, inactive actor/target, duplicate grant, concurrent grant/revoke, and forged/replayed command cases.
4. Separate domain-event append policy from role-governance policy.
5. Complete key rotation, replay retention, bootstrap/break-glass, monitoring, and rollback design.
6. Only after independent review and a separate explicit approval, prepare an isolated implementation PR. No production role/grant/credential/migration change follows automatically from this proof.

## 7. Safety statement

This review changes no application source, model, migration, database, database role, grant, credential, deployment setting, or production data. It does not authorize merging or marking any PR ready.
