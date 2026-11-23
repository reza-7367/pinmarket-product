DROP TRIGGER proof_product_create_outcome_failure
    ON proof_envelope_v1.command_outcomes;
DROP FUNCTION proof_envelope_v1.fail_selected_product_create_outcome();
DROP TABLE proof_envelope_v1.product_create_failure_commands;
SELECT 'PASS: Product-create rollback injection removed.' AS result;

DROP TABLE proof_envelope_v1.product_create_failure_snapshot;
