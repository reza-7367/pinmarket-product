# F1 Stage 6 / B8 — Stable command_id: caller inventory and approved contract

Status: **CONTRACT APPROVED / IMPLEMENTATION OPEN.** The repository inventory recorded no production caller at the time of review. The first production caller is now selected as the Django product-management form. No endpoint or UI implementation is claimed to exist. Feature Flag CATALOG_SIGNED_PRODUCT_CREATE_ENABLED remains **OFF**.

## 1. Existing service contract and evidence

The create_product service accepts command_id. With the signed-create flag ON, the signed adapter derives nonce and correlation identity from command_id. Exact replay with the same ID is intended to return the same Product without a second business effect. This protection works only when the caller persists and resends the same ID.

The earlier caller census found no production caller in views, API, admin, management commands or tasks. Test/probe callers are not evidence of a real user-facing retry contract.

## 2. Owner-approved caller and contract (2026-11-30)

### First caller

The first real caller will be the **Django product-management form**. Future API/mobile entry points must call the same application service and obey the same transport-independent contract. This decision does not claim that the form is already wired to the service; the actual view/form path must be located and integrated during implementation.

### Stable identifier

1. The caller creates a UUIDv4 command_id before the first signed-create attempt.
2. The caller durably retains that ID across timeout, lost response, refresh/retry and resubmission. A newly generated ID on retry is forbidden.
3. The same ID is passed unchanged through the Django entry point and service to the signed adapter/ledger.
4. Same ID + same canonical semantic request = replay of the original result; no second Product or other business effect.
5. Same ID + different semantic request = deterministic rejection; the ID must not be repurposed.
6. Missing command_id is rejected when the signed-create feature flag is ON. Legacy flag-OFF behavior is unchanged.
7. Authorization is re-evaluated on replay. A caller whose current permission has been revoked must not receive a protected prior result merely because it knows the ID.
8. Concurrent submissions with the same ID must produce at most one business effect.
9. The identifier is scoped to the signed Product-create operation and its authenticated actor context; cross-actor or cross-operation reuse must fail closed.

### Transport boundary

This is deliberately **not** an HTTP-specific decision. No endpoint, REST route, header name, or API error schema is approved by this record. If/when an HTTP API is introduced, an Idempotency-Key: <UUIDv4> header is a compatible candidate, but it must map unchanged to the same service contract and receive a separate API design review.

## 3. Implementation requirements still open

- Locate the actual product-management view/form and confirm its create flow, validation, CSRF and transaction boundaries.
- Design durable browser retry state. A hidden field alone is not sufficient evidence that an ID survives a lost response, refresh or reopened form. Choose and test an appropriate server-side intent/session-backed mechanism; do not assume browser storage without a security and lifecycle review.
- Pass the stable ID unchanged to create_product(); do not generate it inside the service for a real signed caller.
- Define stable user-visible error mapping for SignedCommandRejected without leaking sensitive ledger or authorization details.
- Add entry-point E2E proof against the real Django-migrated PostgreSQL schema under the candidate Runtime identity: first request, response loss, same-ID retry, same-ID/different-payload rejection, permission revocation before replay, and concurrent duplicate submissions.
- Re-run caller census after implementation and update this document with exact source paths and CI evidence.

## 4. Acceptance gate

B8 closes only when the real Django form is the verified production caller, the ID survives the complete retry lifecycle, the end-to-end proof passes against the real schema and Runtime identity, and the feature remains disabled until the separate Staging/rollout approvals.

No implementation, migration, database, credential, role/grant, deployment or feature-flag change is authorized by this contract approval.


## 5. Source-level readiness audit (2026-11-30)

Read-only inspection confirms that `catalog/services/signed_product_create.py` accepts a caller-provided command_id and derives nonce/correlation from it, but still generates a new UUID when command_id is omitted. This fallback is not evidence of a durable caller retry contract. The actual production Django form/view caller and durable retry intent remain unproven; no signed Product-management form integration is claimed. Before B8 closure, the signed entry boundary must require the caller-owned stable ID and pass the same ID through refresh, timeout, response-loss and resubmission paths. See `docs/runbooks/F1_REPOSITORY_ARCHITECTURE_AND_IMPLEMENTATION_READINESS_AUDIT_2026-11-30.md`.


## 6. F1-P1 implementation update (2026-11-30)

A separate Catalog identity form has been implemented at `/catalog/products/create/` using `catalog.Product`; it is not the store inventory form `stores.add_product`. The form creates a UUIDv4 command identity before submission and stores actor/category-bound retry intent in the server-side DB-backed Django session. Refresh and repeated submission retain the same ID; multiple form intents can coexist; reusing an ID with a different Category is rejected. The signed adapter now requires the caller-supplied ID when the signed path is enabled.

The route remains unavailable while the Feature Flag is OFF. The real-schema Runtime probe has been extended to exercise the form/session/replay path under `pinmarket_runtime`; this is a required acceptance gate because the session backend must have its existing minimum table privileges. No new role/grant has been made. CI verification is pending. B8 remains OPEN until the actual Runtime test and full acceptance suite pass. See `docs/design/F1_P1_SIGNER_AND_PRODUCT_CREATE_IMPLEMENTATION.md`.
