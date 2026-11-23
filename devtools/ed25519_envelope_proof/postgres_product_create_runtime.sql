-- Execute as pinmarket_envelope_runtime after postgres_product_create_proof.sql.
-- The command, Product, INITIAL history, nonce, and typed outcome share one transaction.

CREATE TEMP TABLE product_create_vectors (
    label text PRIMARY KEY,
    envelope bytea NOT NULL,
    signature bytea NOT NULL
);
INSERT INTO product_create_vectors(label, envelope, signature) VALUES
    ('valid', decode(:'product_create_envelope_hex','hex'),
              decode(:'product_create_signature_hex','hex')),
    ('wrong_scope', decode(:'product_create_wrong_scope_envelope_hex','hex'),
                    decode(:'product_create_wrong_scope_signature_hex','hex')),
    ('inactive_actor', decode(:'product_create_inactive_actor_envelope_hex','hex'),
                       decode(:'product_create_inactive_actor_signature_hex','hex')),
    ('missing_category', decode(:'product_create_missing_category_envelope_hex','hex'),
                         decode(:'product_create_missing_category_signature_hex','hex')),
    ('unauthorized_actor', decode(:'product_create_unauthorized_actor_envelope_hex','hex'),
                           decode(:'product_create_unauthorized_actor_signature_hex','hex')),
    ('malformed_payload', decode(:'product_create_malformed_envelope_hex','hex'),
                          decode(:'product_create_malformed_signature_hex','hex')),
    ('outcome_failure', decode(:'product_create_failure_envelope_hex','hex'),
                        decode(:'product_create_failure_signature_hex','hex'));

DO $product_create_runtime$
DECLARE
    v_first record;
    v_retry record;
    v_category_id bigint;
    v_creator_id bigint;
    v_initial_count integer;
    v_authority_scope_type smallint;
    v_authority_scope_id bigint;
    v_command_id uuid;
    v_nonce bytea;
    v_advisory_lock_count integer;
    v_failed boolean;
    v_case record;
BEGIN
    -- Use the same command identity as the signed vector. The coordinator
    -- acquires its advisory lock before Category -> Actor -> Assignment.
    v_command_id := 'bbbbbbbb-cccc-4ddd-8eee-ffffffffffff'::uuid;
    v_nonce := decode('0102030405060708090a0b0c0d0e0f10', 'hex');
    SELECT authority_scope_type, authority_scope_id
      INTO v_authority_scope_type, v_authority_scope_id
    FROM proof_envelope_v1.lock_product_create_authority(201, 10, v_command_id, v_nonce);
    IF v_authority_scope_type <> 3 OR v_authority_scope_id <> 13 THEN
        RAISE EXCEPTION 'Product-create lock coordinator did not prefer the narrowest ENTITY(Category) authority';
    END IF;
    SELECT count(*) INTO v_advisory_lock_count
    FROM pg_locks
    WHERE locktype = 'advisory' AND pid = pg_backend_pid() AND granted;
    IF v_advisory_lock_count < 2 THEN
        RAISE EXCEPTION 'Product-create coordinator did not retain both command and nonce advisory locks';
    END IF;

    SELECT * INTO v_first
    FROM proof_envelope_v1.consume_signed_command(
        (SELECT envelope FROM pg_temp.product_create_vectors WHERE label='valid'),
        (SELECT signature FROM pg_temp.product_create_vectors WHERE label='valid')
    );

    IF v_first.was_replay IS DISTINCT FROM FALSE
       OR v_first.result_entity_type IS DISTINCT FROM 'PRODUCT'
       OR v_first.result_entity_id IS NULL
       OR v_first.result_history_id IS NULL THEN
        RAISE EXCEPTION 'first Product-create call did not return typed Product/history identities';
    END IF;

    SELECT category_id, created_by_id
      INTO v_category_id, v_creator_id
    FROM proof_envelope_v1.proof_catalog_products
    WHERE id = v_first.result_entity_id;
    IF NOT FOUND OR v_category_id <> 10 OR v_creator_id <> 201 THEN
        RAISE EXCEPTION 'Product was not created with the signed Category and Actor';
    END IF;

    SELECT count(*) INTO v_initial_count
    FROM proof_envelope_v1.proof_catalog_category_assignments
    WHERE id = v_first.result_history_id
      AND product_id = v_first.result_entity_id
      AND category_id = 10
      AND previous_category_id IS NULL
      AND assignment_type = 'INITIAL'
      AND transfer_id IS NULL
      AND assigned_by_id = 201;
    IF v_initial_count <> 1 THEN
        RAISE EXCEPTION 'Product-create did not create exactly one matching INITIAL history row';
    END IF;

    SELECT * INTO v_retry
    FROM proof_envelope_v1.consume_signed_command(
        (SELECT envelope FROM pg_temp.product_create_vectors WHERE label='valid'),
        (SELECT signature FROM pg_temp.product_create_vectors WHERE label='valid')
    );
    IF v_retry.was_replay IS DISTINCT FROM TRUE
       OR v_retry.result_command_id <> v_first.result_command_id
       OR v_retry.result_outcome_ref <> v_first.result_outcome_ref
       OR v_retry.result_entity_type <> v_first.result_entity_type
       OR v_retry.result_entity_id <> v_first.result_entity_id
       OR v_retry.result_history_id <> v_first.result_history_id THEN
        RAISE EXCEPTION 'exact Product-create retry did not return the original typed outcome';
    END IF;

    -- The lock coordinator itself fails closed for an actor without edit authority.
    v_failed := FALSE;
    BEGIN
        PERFORM *
        FROM proof_envelope_v1.lock_product_create_authority(400, 10, gen_random_uuid(), decode('0102030405060708090a0b0c0d0e0f10','hex'));
    EXCEPTION WHEN OTHERS THEN
        v_failed := TRUE;
    END;
    IF NOT v_failed THEN
        RAISE EXCEPTION 'lock coordinator accepted an actor without edit authority';
    END IF;

    SELECT count(*) INTO v_initial_count
    FROM proof_envelope_v1.proof_catalog_category_assignments
    WHERE product_id = v_first.result_entity_id AND assignment_type='INITIAL';
    IF v_initial_count <> 1 THEN
        RAISE EXCEPTION 'exact replay created a duplicate INITIAL history row';
    END IF;

    FOR v_case IN
        SELECT label, envelope, signature
        FROM pg_temp.product_create_vectors
        WHERE label NOT IN ('valid', 'outcome_failure')
    LOOP
        v_failed := FALSE;
        BEGIN
            PERFORM *
            FROM proof_envelope_v1.consume_signed_command(v_case.envelope, v_case.signature);
        EXCEPTION WHEN OTHERS THEN
            v_failed := TRUE;
        END;
        IF NOT v_failed THEN
            RAISE EXCEPTION 'Product-create verifier accepted negative vector: %', v_case.label;
        END IF;
    END LOOP;

    -- Failure after Product + INITIAL history creation but before durable outcome
    -- must roll the entire command transaction back.
    v_failed := FALSE;
    BEGIN
        PERFORM *
        FROM proof_envelope_v1.consume_signed_command(
            (SELECT envelope FROM pg_temp.product_create_vectors WHERE label='outcome_failure'),
            (SELECT signature FROM pg_temp.product_create_vectors WHERE label='outcome_failure')
        );
    EXCEPTION WHEN OTHERS THEN
        v_failed := TRUE;
    END;
    IF NOT v_failed THEN
        RAISE EXCEPTION 'injected Product-create outcome failure did not abort the command';
    END IF;

    -- Runtime cannot bypass the fixed signed operation with direct DML or sequence use.
    v_failed := FALSE;
    BEGIN
        INSERT INTO proof_envelope_v1.proof_catalog_products(category_id, created_by_id)
        VALUES (10, 201);
    EXCEPTION WHEN insufficient_privilege THEN
        v_failed := TRUE;
    END;
    IF NOT v_failed THEN
        RAISE EXCEPTION 'Runtime directly inserted a Product';
    END IF;

    v_failed := FALSE;
    BEGIN
        INSERT INTO proof_envelope_v1.proof_catalog_category_assignments(
            product_id, category_id, previous_category_id, assignment_type,
            transfer_id, assigned_by_id, event_id
        ) VALUES (
            v_first.result_entity_id, 10, NULL, 'INITIAL',
            NULL, 201, gen_random_uuid()
        );
    EXCEPTION WHEN insufficient_privilege THEN
        v_failed := TRUE;
    END;
    IF NOT v_failed THEN
        RAISE EXCEPTION 'Runtime directly inserted INITIAL Category history';
    END IF;

    v_failed := FALSE;
    BEGIN
        PERFORM nextval('proof_envelope_v1.proof_catalog_product_id_seq');
    EXCEPTION WHEN insufficient_privilege THEN
        v_failed := TRUE;
    END;
    IF NOT v_failed THEN
        RAISE EXCEPTION 'Runtime directly reserved a Product ID';
    END IF;
END
$product_create_runtime$;

SELECT 'PASS: signed Product creation, exact typed replay, Category/Actor/scope authorization, INITIAL history atomicity, and Runtime direct-write denial.' AS result;
