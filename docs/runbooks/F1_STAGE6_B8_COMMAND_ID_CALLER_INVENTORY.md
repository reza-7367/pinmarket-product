# F1 Stage 6 / B8 — Stable `command_id`: caller inventory and contract-gap report

Status: **INVENTORY ONLY. Nothing is implemented. The blocker stays open. Feature Flag stays OFF; production enablement is forbidden** until the
end-to-end proof below exists. HEAD at time of writing: see the Stage 6 report.

## 1. Contract (Stage 5)
`create_product(*, category_id, actor=None, command_id=None)` (`catalog/services/revisions.py`). With `CATALOG_SIGNED_PRODUCT_CREATE_ENABLED` ON it
calls `create_product_signed(...)`, which derives the nonce and the correlation id from `command_id` (RP-2). A retry with the **same** `command_id`
is a semantic replay: it returns the same Product and creates nothing new. This protection exists **only if the caller keeps and re-sends the id**.

## 2. Caller inventory (grep of `create_product(` over the whole repository)
| Kind | Location | Passes `command_id`? |
|---|---|---|
| Production code (views, API, admin, management commands, tasks) | **none found** — the service has no production caller in this repository | n/a |
| Tests (legacy path) | `catalog/test_service_authorization.py` (5 calls), `test_category_transfer.py` (4), `test_category_inventory_postgres.py` (3) | no (flag OFF, legacy path; not applicable) |
| Tests (signed adapter) | `catalog/test_signed_product_create_service.py:153` (no id: asserts a fresh id per call), `:162` (id supplied) | one of each, deliberately |
| Probes | `ops/.../tests/django_adapter_probe.py:137,139` (same id twice: proves replay), `real_product_probe.py:60` (no id) | mixed, deliberately |

Conclusion: **no real caller exists today**, so there is nothing to migrate — and nothing that proves a real client can retry safely.

## 3. Contract gaps
- **G1 — `command_id=None` is not retry-safe.** When omitted, the adapter generates a fresh id per call. A caller that times out and retries creates
  a second Product. This is by design for tests but is a trap for real callers.
- **G2 — Nothing forces the caller to persist the id before the first attempt.** If the id is generated inside the request handler and lost on crash,
  the retry gets a new id.
- **G3 — No HTTP/API contract exists** (no endpoint, no header such as `Idempotency-Key`, no validation, no documented error mapping for
  `SignedCommandRejected`).
- **G4 — No end-to-end test through a real entry point** (client → view → service → ledger) showing: same id twice → one Product; lost response →
  retry → same Product.
- **G5 — Id lifetime/format is undefined** (UUID? length? who may reuse? is an id scoped per actor?). The ledger keys on the id's derived nonce; an
  id reused by a *different* actor/category must be rejected, and that rejection must be defined as a caller-visible error.

## 4. Proposal (NOT implemented; needs an owner decision)
1. With the flag ON, `create_product` **requires** `command_id` (raise `ValueError` if `None`); `None` remains legal only with the flag OFF.
2. Define the entry-point contract: the client sends `Idempotency-Key: <UUIDv4>`; the server stores nothing before the call; the ledger is the memory.
3. Map `SignedCommandRejected` codes to stable client errors; document that the same key + different payload is an error.
4. Add the E2E proof (G4) against the real schema as Runtime, then re-run census.
Until 1–4 are accepted and proven: flag OFF, no production enablement.
