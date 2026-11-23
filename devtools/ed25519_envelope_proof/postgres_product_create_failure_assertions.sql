DO $product_create_rollback_assertions$
DECLARE
    s proof_envelope_v1.product_create_failure_snapshot%ROWTYPE;
    v_command_count bigint;
    v_nonce_count bigint;
    v_outcome_count bigint;
    v_products_after bigint;
    v_history_after bigint;
    v_commands_after bigint;
    v_nonces_after bigint;
    v_outcomes_after bigint;
BEGIN
    SELECT * INTO STRICT s
    FROM proof_envelope_v1.product_create_failure_snapshot;

    SELECT count(*) INTO v_command_count
    FROM proof_envelope_v1.command_ledger WHERE command_id = s.command_id;
    SELECT count(*) INTO v_nonce_count
    FROM proof_envelope_v1.nonce_ledger
    WHERE command_id = s.command_id;
    SELECT count(*) INTO v_outcome_count
    FROM proof_envelope_v1.command_outcomes WHERE command_id = s.command_id;

    SELECT count(*) INTO v_products_after FROM proof_envelope_v1.proof_catalog_products;
    SELECT count(*) INTO v_history_after FROM proof_envelope_v1.proof_catalog_category_assignments;
    SELECT count(*) INTO v_commands_after FROM proof_envelope_v1.command_ledger;
    SELECT count(*) INTO v_nonces_after FROM proof_envelope_v1.nonce_ledger;
    SELECT count(*) INTO v_outcomes_after FROM proof_envelope_v1.command_outcomes;

    IF v_products_after <> s.products_before + 1
       OR v_history_after <> s.history_before + 1
       OR v_commands_after <> s.commands_before + 1
       OR v_nonces_after <> s.nonces_before + 1
       OR v_outcomes_after <> s.outcomes_before + 1
       OR v_command_count <> 0 OR v_nonce_count <> 0 OR v_outcome_count <> 0 THEN
        RAISE EXCEPTION
            'Product-create rollback mismatch: products %/% history %/% commands %/% nonces %/% outcomes %/% failed-command rows %/%/%',
            v_products_after, s.products_before + 1,
            v_history_after, s.history_before + 1,
            v_commands_after, s.commands_before + 1,
            v_nonces_after, s.nonces_before + 1,
            v_outcomes_after, s.outcomes_before + 1,
            v_command_count, v_nonce_count, v_outcome_count;
    END IF;
END
$product_create_rollback_assertions$;
SELECT 'PASS: Product-create outcome failure rolled back Product, INITIAL history, command, nonce, and outcome.' AS result;
