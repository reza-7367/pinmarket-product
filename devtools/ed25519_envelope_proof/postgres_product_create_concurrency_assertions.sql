DO $product_create_concurrency_assertions$
DECLARE
    v_products bigint;
    v_initial_rows bigint;
    v_product_outcomes bigint;
    v_bad_outcomes bigint;
BEGIN
    SELECT count(*) INTO v_products
    FROM proof_envelope_v1.proof_catalog_products
    WHERE created_by_id = 201 AND category_id = 10;

    SELECT count(*) INTO v_initial_rows
    FROM proof_envelope_v1.proof_catalog_category_assignments
    WHERE assignment_type = 'INITIAL'
      AND assigned_by_id = 201
      AND category_id = 10;

    SELECT count(*) INTO v_product_outcomes
    FROM proof_envelope_v1.command_outcomes
    WHERE operation_code = 9
      AND result_entity_type = 'PRODUCT'
      AND result_entity_id IS NOT NULL
      AND result_history_id IS NOT NULL;

    SELECT count(*) INTO v_bad_outcomes
    FROM proof_envelope_v1.command_outcomes AS o
    LEFT JOIN proof_envelope_v1.proof_catalog_products AS p
      ON p.id = o.result_entity_id
    LEFT JOIN proof_envelope_v1.proof_catalog_category_assignments AS h
      ON h.id = o.result_history_id
     AND h.product_id = o.result_entity_id
     AND h.assignment_type = 'INITIAL'
    WHERE o.operation_code = 9
      AND (o.result_entity_type IS DISTINCT FROM 'PRODUCT'
           OR p.id IS NULL OR h.id IS NULL);

    IF v_products <> 5
       OR v_initial_rows <> 5
       OR v_product_outcomes <> 5
       OR v_bad_outcomes <> 0 THEN
        RAISE EXCEPTION
            'Product-create concurrency invariants failed: products %, initial %, outcomes %, bad %',
            v_products, v_initial_rows, v_product_outcomes, v_bad_outcomes;
    END IF;
END
$product_create_concurrency_assertions$;
SELECT 'PASS: duplicate-command and duplicate-nonce Product-create races produced exactly five Products, five INITIAL rows, and five typed outcomes.' AS result;
