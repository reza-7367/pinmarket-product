# F1 Stage 7 — Final verification addendum

Date: 2026-11-29  
Commit under verification: `0c14fe614c52fb710a7779d420919c4952c088f7`

## Status

**FUNCTIONALLY VERIFIED / ACCEPTANCE READY.**

The Installer v5 implementation was exercised on PostgreSQL 18 in both the synthetic and real Django-migrated schema CI jobs, and the critical Django/adapter path was independently reproduced on the local PostgreSQL 18 cluster.

## Evidence

| Scope | Result |
|---|---|
| Synthetic Installer suite | **349 tests: 347 passed, 2 skipped, 0 failures/errors** |
| Real Django-migrated schema suite | **299 tests: 283 passed, 16 skipped, 0 failures/errors** |
| Local Django system check | **PASS** |
| Local targeted Django tests | **14/14 PASS** |
| Local independent Ed25519 signer cross-check | **PASS** |
| Local real Django migrations | **PASS**; identity verified as `pinmarket_migrator` session user with `pinmarket_owner` current role |
| Local real-schema Django adapter | **2/2 PASS** |
| Local PostgreSQL | **18.6** |
| Local PostGIS | **3.6.2** |
| Local pgsodium | **3.1.11** |

## CI interpretation

The GitHub `django-tests` job is **not a product-test failure**. It stopped during environment setup while obtaining/building PostGIS, before its Django test commands ran. The same required Django/adapter paths were executed locally on PostgreSQL 18 and passed.

The 16 skips in the real-schema harness are intentional fixture/scope separation and are not failures. They must not be reported as passed tests, but they also do not invalidate the real-schema result.

## Security cleanup

The temporary PostgreSQL passwords used for local verification were cleared:

- `postgres`: password NULL
- `pinmarket_migrator`: password NULL
- `pinmarket_runtime`: password NULL

Protected databases were preserved with their original ownership:

- `f1stage7_preflight_preserved` → postgres
- `f1stage7_synthetic_template_backup` → pinmarket_owner
- `pm_f1_template` → pinmarket_owner

The disposable verification databases `pinmarket_django_ci` and `pm_real_src` were retained for traceability and were not used as production/staging databases.

## Git state

No source-code or migration change was made during verification. The tested commit remained:

`0c14fe614c52fb710a7779d420919c4952c088f7`

Working tree was clean during the verification run.

## Acceptance boundary

Stage 7 v5 is functionally verified and ready for acceptance. This does **not** mean:

- Feature Flag `CATALOG_SIGNED_PRODUCT_CREATE_ENABLED` is enabled.
- D4 Runtime INSERT revocation has been executed.
- Staging or Production has been changed.
- The GitHub `django-tests` environment/setup issue has been fixed.

Those remain separate gates.

## Next gate

Before any production/staging rollout or Feature Flag activation, retain the existing review gates for staging rehearsal, key custody, stable `command_id`, retention/alerting, clock synchronization, D4, and deployment/merge approval.


## Latest CI confirmation — 2026-11-30

The subsequent GitHub Actions run [46354693217](https://github.com/reza-7367/pinmarket-product/actions/runs/46354693217) completed successfully at tested commit `3893ae56e70d3b33de79ca3e76d6269010bf9ad1`. All three jobs passed:
- Installer against the real Django-migrated PostgreSQL 18 schema;
- Installer tests on the synthetic PostgreSQL 18 schema;
- Django tests, including the signed Product-create adapter against the real installed schema under the Runtime role and the independent signer cross-check.

The current branch HEAD `b821c33a71f1562acad1b53fafd652930a6bba02` is a documentation-only descendant of the tested commit; GitHub comparison shows no application code, migration or Installer changes after the successful run. The workflow confirms the tested CI scope only; it does not close B5, B8, B9, B6, B7, real-Staging B2/B10/B11, D4 or rollout gates.
