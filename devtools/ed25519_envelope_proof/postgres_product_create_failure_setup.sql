-- Register one signed Product-create command for outcome-failure injection
-- and snapshot every affected durable table before the Runtime call.
CREATE TABLE proof_envelope_v1.product_create_failure_snapshot (
    command_id uuid PRIMARY KEY,
    products_before bigint NOT NULL,
    history_before bigint NOT NULL,
    commands_before bigint NOT NULL,
    nonces_before bigint NOT NULL,
    outcomes_before bigint NOT NULL
);
ALTER TABLE proof_envelope_v1.product_create_failure_snapshot
    OWNER TO pinmarket_envelope_verifier;

WITH selected AS (
    SELECT (proof_envelope_v1.parse(decode(:'product_create_failure_envelope_hex','hex'))).command_id
        AS command_id
)
INSERT INTO proof_envelope_v1.product_create_failure_commands(command_id)
SELECT command_id FROM selected;

INSERT INTO proof_envelope_v1.product_create_failure_snapshot(
    command_id, products_before, history_before, commands_before, nonces_before, outcomes_before
)
SELECT
    (proof_envelope_v1.parse(decode(:'product_create_failure_envelope_hex','hex'))).command_id,
    (SELECT count(*) FROM proof_envelope_v1.proof_catalog_products),
    (SELECT count(*) FROM proof_envelope_v1.proof_catalog_category_assignments),
    (SELECT count(*) FROM proof_envelope_v1.command_ledger),
    (SELECT count(*) FROM proof_envelope_v1.nonce_ledger),
    (SELECT count(*) FROM proof_envelope_v1.command_outcomes);
SELECT 'PASS: one Product-create command selected and durable-state baseline captured.' AS result;
