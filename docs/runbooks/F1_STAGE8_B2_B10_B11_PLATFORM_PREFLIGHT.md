# F1 Stage 8 — B2 / B10 / B11 Platform Preflight Protocol

**Status:** Readiness protocol documented; real Staging evidence is NOT available.  
**Date:** 2026-11-30  
**Scope:** PostgreSQL platform compatibility, host/database clock health, and PostgreSQL-major-version compatibility for F1 signed Product-create.  
**Safety:** This is a read-only preflight protocol. It does not authorize Staging provisioning, extension installation, server configuration changes, restarts, key ceremonies, D4, or Feature Flag enablement.

## 1. Current evidence and remaining gap

| Gate | Existing repository mechanism / CI evidence | What remains unproven |
|---|---|---|
| B2 — pgsodium/platform compatibility | `ops/catalog_security_installer/staging/server_preflight.sql` is read-only and its mechanism is tested by `test_stage6_preflight.py`. The CI action starts PG18 with pgsodium 3.1.11 preloaded and `pgsodium.enable_event_trigger=off`. | The real Staging provider/cluster has not been inspected. Provider support for preload, event-trigger setting, extension packaging/version and required server-side key/getkey mechanism is unknown. |
| B10 — clock synchronization | `ops/catalog_security_installer/staging/clock_check.py` is read-only and its pass/fail mechanism is tested. The existing checklist target is absolute median skew < 1 second. | No evidence from real application, signer or database hosts. NTP synchronization status must also be positively confirmed; a passing skew sample alone is not proof that NTP is synchronized. |
| B11 — PostgreSQL major compatibility | Stage 7 Installer v5 synthetic and real Django-migrated CI evidence is on PostgreSQL 18. The installer supports PostgreSQL >=16. | The real Staging major/minor version and extension versions are unknown. If its major differs from the validated PG18 baseline, same-major real-schema validation is required before Staging can start. |

A test of a preflight script on a disposable CI server proves the script's mechanism only. It does not prove the external Staging platform satisfies the preconditions.

## 2. B2 — platform and pgsodium preflight

### 2.1 Provider confirmation required before any provisioning

Obtain written confirmation from the managed-PostgreSQL provider / DBA that the target service supports:
- PostgreSQL version and exact minor release selected for Staging;
- installation and use of the required `pgsodium` extension package for that PostgreSQL major;
- loading `pgsodium` through `shared_preload_libraries` at server start (including the required restart/change window);
- `pgsodium.enable_event_trigger = off` at the required server scope;
- the provider-supported pgsodium server-key / getkey configuration required by its package and security model;
- PostGIS package availability for the same PostgreSQL major;
- access to the read-only settings and catalog information required by the preflight.

If the provider cannot support the required preload or event-trigger configuration, mark B2 **FAILED / platform incompatible** and stop. Do not replace the required behavior with an unreviewed extension, privilege grant, session-only setting, or application-side workaround.

### 2.2 Read-only preflight on the target cluster

After explicit authorization to inspect the Staging environment, run from a controlled operator host using a least-privilege identity permitted to connect and inspect the required settings:

```bash
psql -X -v ON_ERROR_STOP=1 -d "$DB_NAME" \
  -f ops/catalog_security_installer/staging/server_preflight.sql
```

The script defaults to PostgreSQL >=16 and requires PostGIS package availability. It checks:
- PostgreSQL server version and version number;
- `pgsodium` and `postgis` availability;
- `shared_preload_libraries` includes `pgsodium`;
- `pgsodium.enable_event_trigger` is `off`.

Archive the complete stdout/stderr, command, UTC timestamp, operator identity, target identifier (non-secret), server version and provider ticket/change reference. Do not include connection strings, passwords or secret values.

### 2.3 Post-provisioning verification (only after separately approved provisioning)

The preflight above checks package availability, not that extensions are installed in the application database. After the separately approved provisioning sequence, verify:

```sql
SELECT extname, extversion
FROM pg_extension
WHERE extname IN ('pgsodium', 'postgis')
ORDER BY extname;

SELECT postgis_version();
SHOW shared_preload_libraries;
SHOW pgsodium.enable_event_trigger;
```

Then run the current Installer v5 `verify` and strict `staging/privilege_census.sql`. The Installer's pgsodium contract and RFC 8032 known-answer test must pass. Do not use the superseded Stage 6 hardening SQL as a substitute for Installer v5.

## 3. B10 — clock synchronization

The existing `clock_check.py` compares the local host clock with PostgreSQL's `clock_timestamp()`, using multiple round-trip-compensated samples and median skew. Its default limit is 1.0 second and its non-zero exit code must be treated as failure.

Run the check separately from **every application host and every dedicated signing-component host** that will participate in signed Product-create. Each host must use the intended Staging database endpoint and its own actual runtime time source:

```bash
python ops/catalog_security_installer/staging/clock_check.py \
  --samples 7 --max-skew 1.0
```

Acceptance requires all of the following:
- script exit code 0 and `CLOCK CHECK PASSED`;
- absolute median host-to-database skew below 1.0 second;
- positive NTP/time-synchronization confirmation from `chronyc tracking`, `timedatectl`, or the provider's authoritative equivalent;
- no unresolved warning indicating unsynchronized time, leap/slew fault, or unstable clock;
- evidence recorded per host (host alias, role, UTC timestamp, median skew, median RTT, synchronization state and operator).

The script prints synchronization status but its exit status is based on skew only. Therefore operators must inspect and record the NTP/provider status separately. If a host has neither `chronyc` nor `timedatectl`, obtain provider evidence; absence of the local utility is not a pass.

The 1-second threshold is inherited from the existing Staging checklist and script default. Do not loosen it locally. Any change requires a separate owner/security review tied to the signed-command validity-window contract.

## 4. B11 — PostgreSQL and extension version compatibility

Record the exact environment tuple:
- PostgreSQL full version string and `server_version_num`;
- pgsodium extension/package version and preload configuration;
- PostGIS extension version;
- operating-system / managed-service engine identifier where available;
- Installer manifest SHA-256 and exact Git commit SHA;
- Python and Django versions used by the real-schema test job.

Current committed CI baseline:
- PostgreSQL 18;
- pgsodium v3.1.11 (built against libsodium 1.0.22 in the CI action);
- PostGIS 3.6.x (the action installs the available 3.6.x package or builds a 3.6.x release);
- real Django-migrated schema and Installer v5 tests.

Rules:
1. If Staging is PostgreSQL 18, compare the recorded server/extension tuple with the CI baseline and provider package support. The final deployable commit still needs the B1 full-suite evidence; a historical Stage 7 green run is not a substitute.
2. If Staging is PostgreSQL 16 or 17, or any other major different from 18, run the relevant full Installer synthetic and real-Django-migrated schema suites against that same major and the intended extension versions on the exact candidate commit. Capture all test and environment evidence. A minimum-version preflight pass alone is not compatibility proof.
3. If the provider's pgsodium or PostGIS version differs from CI, prove the exact tuple on a disposable environment first and review any behavior/ACL/restore differences. Do not assume extension compatibility solely because the PostgreSQL major matches.
4. If same-major / same-extension evidence cannot be produced, B11 remains open and Staging must not start.

The existing `server_preflight.sql` accepts PostgreSQL >=16; that is a minimum compatibility guard, not a declaration that every supported major has passed the complete F1 test suite.

## 5. Evidence bundle and gate closure

For each gate attach:
- exact commit SHA and Installer manifest SHA-256;
- environment tuple and non-secret target identifier;
- raw command, UTC timestamp, exit code and complete output;
- provider/DBA confirmation and change/ticket reference;
- reviewer and disposition (PASS / FAIL / BLOCKED).

B2 closes only after provider confirmation, read-only server preflight, post-provisioning extension verification, Installer v5 verification and strict privilege census are complete.

B10 closes only after every application and signer host passes both the skew check and independent synchronization-status review.

B11 closes only after the exact target PostgreSQL/extension tuple has the required real-schema test evidence. If the major differs from PG18, same-major test evidence is mandatory.

## 6. Stop conditions and safety

Stop immediately on any of:
- pgsodium cannot be preloaded or event-trigger setting cannot be held at `off`;
- required PostGIS/pgsodium package or extension version is unavailable;
- clock skew >=1 second, unsynchronized clock, or missing authoritative time-sync evidence;
- target PostgreSQL major differs from tested baseline without same-major real-schema evidence;
- Installer v5 verification or strict privilege census fails;
- target identity, provider configuration or reviewed commit cannot be established.

No workaround by relaxing the threshold, granting Runtime privileges, changing the Installer manifest, applying superseded hardening SQL, editing migrations, or using production keys is allowed.

**Current disposition:** B2, B10 and B11 remain **OPEN / NOT PROVEN ON REAL STAGING**. This protocol does not start Staging, perform provisioning, authorize key ceremony, execute D4, or enable the Feature Flag. The flag remains OFF.
