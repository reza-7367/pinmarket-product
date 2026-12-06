# PinMarket Product Catalog — Development Guidelines

These guidelines apply to work in this repository. The root CHATGPT_WORKING_AGREEMENT.md defines the collaboration process; this file records project-specific engineering and verification rules.

## 1. Work in bounded stages

- Define scope, dependencies, and acceptance criteria before implementation.
- Inspect current source, migrations, tests, and authoritative documents before changing anything.
- Make the smallest coherent change; avoid broad refactors and unrelated cleanup.
- Preserve protected domain boundaries and do not expand scope silently.
- Do not repeat successful work unless a relevant code, schema, contract, or environment change justifies it.

## 2. Architecture and data integrity

- Follow owner-approved decisions and the latest approved scoped contracts.
- Treat proposals, audits, and synthetic proofs as evidence or design inputs, not automatic approval.
- Keep Catalog, Commerce, Measurement, and Inventory ownership boundaries explicit.
- Do not duplicate Stores, Cart, Orders, or Logistics models or modify their protected source as a shortcut.
- Design migrations for data preservation and reversible behavior where applicable. Never rewrite an already-applied migration to change history.
- Do not reset databases, delete data, reverse migrations, or perform irreversible data changes without the specific required approval.
- Do not introduce broad Runtime privileges to make a test harness pass; use the approved least-privilege design and prove both permitted and denied operations.

## 3. Testing policy

- Run tests at the narrowest scope that provides meaningful evidence for the changed files and affected behavior.
- Prefer targeted test modules, focused PostgreSQL concurrency schedules, migration checks, and relevant Django checks.
- Run a broader regression batch only when a coherent implementation batch affects shared behavior or when a specific acceptance gate requires it.
- Do not run the Full Suite or broad GitHub Actions workflows merely for reassurance, documentation refresh, or unrelated changes.
- Every reported test result must identify the exact command/workflow, commit, backend/database where relevant, test count, result, and important omissions.
- A focused passing test proves only its tested scope. Never describe it as full regression, production acceptance, or deployment proof.
- For documentation-only changes, do not run application test suites unless a concrete documentation validation need justifies one; validate links, paths, consistency, and GitHub contents instead.

## 4. Documentation and source-of-truth rules

- Keep the eight core documents at the top level of docs/ and specialist details in their relevant subfolders.
- Add each new document to DOCUMENT_INDEX.md in the same documentation batch.
- Keep one authoritative home for each decision, status, contract, evidence item, and procedure. Other files should link rather than duplicate.
- Update PRODUCT_ROADMAP.md and PROJECT_STATE.md after each completed or materially changed stage.
- Update OPEN_DECISIONS.md when a gate opens, changes, is blocked, or closes.
- Update PRODUCT_DECISIONS.md only when the approved decision index changes; link to the detailed owner-approved record.
- Preserve historical evidence. Mark superseded material explicitly instead of silently rewriting it.
- Keep repository-root README.md as the GitHub entry point and developer setup guide; project documentation belongs in docs/.

## 5. Security and operational boundaries

The following require their own approval gate and must never be inferred from routine stage approval:

- production or staging provisioning/deployment;
- production database migrations, role/grant changes, or verifier DDL;
- signing-key or secret generation, custody, or rotation;
- feature-flag activation or release rollout;
- restore, destructive data repair, irreversible migration, or database reset;
- changes to protected Stores, Cart, Orders, or Logistics source;
- starting deferred Inventory implementation.

## 6. Completion checklist

Before closing a stage:

1. Confirm the actual changed files and scope.
2. Run only the justified targeted checks/tests.
3. Record exact evidence and limitations.
4. Update the relevant specialist source, roadmap, and project state.
5. Update the document index if files or authority changed.
6. Update the handoff if the continuation checkpoint changed.
7. Commit/push only within the authorized repository and branch.
8. Verify the resulting branch ref and re-read the changed files.
9. Report completed work, tests run/not run, remaining blockers, and one next authorized action.
