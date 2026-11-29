# F1 Stage 7 — F-B report: CHECK verification after pg_restore

Status: **Implemented and tested on PostgreSQL 16 (synthetic) with a real `pg_dump -Fc` / `pg_restore`.** Not run on PG18 / CI.

## Decision (owner, F-B)
Remove the harmless syntactic difference caused by dump/restore without accepting any semantic change: only the identified constraints; no paren stripping, no generic regex, no loose text comparison; a versioned, exact allow-list if PostgreSQL offers no reliable canonicalisation; anything else remains drift; negative tests must catch real logic changes even if tiny.

## Investigation (before/after a real round trip, PG16)
Exactly **five** CHECK constraints in **four** tables change text (the Stage 6 report's "four" counted tables): `command_ledger_payload_check`, `command_ledger_target_check` (both `command_ledger`), `command_outcomes_result_check`, `key_audit_log_reason_check`, `nonce_ledger_scope_check`. In each, a nested `(A AND B) AND C` is flattened to `A AND B AND C` by the parser (AND associativity). All other constraints of the schema are byte-identical after restore. PostgreSQL offers no supported API to canonicalise a CHECK expression, so the allow-list option was used.

## Implementation
Manifest v5 `restore_equivalent_constraints` (literals reviewed from the real round trip; the builder asserts each entry's canonical `def` equals the manifest's constraint). `sql/900_verify.sql` substitutes the canonical text for an actual definition **only** when the (table, name) entry lists that exact string and the entry's canonical text equals the expected one; each use is reported as `VERIFY NOTE`. Details: contract §5.

## Proof (`test_installer_v5.py`: `V5StaticTests`, `MiniParserSanity`, `RestoreV5Tests`)
* A real restore changes exactly those five definitions on this server, and each restored text is in the allow-list.
* The restored v5 estate verifies and reports the five accepted forms; a pristine estate reports none. Row counts survive; the hardened pgsodium ACL survives dump/restore.
* The frozen v4 package still rejects the restored form (v4 immutable); a *restored v4* estate can be upgraded to v5.
* Static proof that every pair differs only by AND associativity and has the same leaf comparisons; the test parser itself is tested to expose operand reordering, changed constants, AND->OR and mixed operators.
* Negative, on all five constraints × four mutations (constant `>= 1`->`>= 2`, `<=`->`<`, first `AND`->`OR`, extra leading `true AND`): each is drift, verify stays read-only, and putting the approved form back verifies again.
* An equivalent but unlisted operand order is rejected (the allow-list is exact); a non-listed constraint with an extra wrapper is rejected; an approved restored form attached to the wrong constraint name is rejected.

## Residual risk
The restored texts were extracted on PG16. The mechanism (parser flattening) is not version-dependent, but PG18 must confirm: the restore test compares the real restored text with the allow-list and fails loudly otherwise. Not yet run on PG18.
