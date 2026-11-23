-- Disposable signed Product-create domain proof.
-- Run after Catalog authorization and Category Transfer fixture provisioning.
-- This file is restricted to the isolated PostgreSQL 18 CI database.

ALTER TABLE proof_envelope_v1.proof_catalog_products
    ADD COLUMN created_by_id bigint
    REFERENCES proof_envelope_v1.proof_catalog_users(id);

CREATE SEQUENCE proof_envelope_v1.proof_catalog_product_id_seq AS bigint;
ALTER SEQUENCE proof_envelope_v1.proof_catalog_product_id_seq
    OWNER TO pinmarket_envelope_verifier;
SELECT setval(
    'proof_envelope_v1.proof_catalog_product_id_seq',
    (SELECT max(id) FROM proof_envelope_v1.proof_catalog_products),
    TRUE
);
ALTER TABLE proof_envelope_v1.proof_catalog_products
    ALTER COLUMN id SET DEFAULT nextval('proof_envelope_v1.proof_catalog_product_id_seq');
ALTER SEQUENCE proof_envelope_v1.proof_catalog_product_id_seq
    OWNED BY proof_envelope_v1.proof_catalog_products.id;

-- INITIAL and TRANSFER are the only allowed history shapes. Existing transfer
-- evidence remains unchanged; INITIAL is inserted only by the Product trigger.
ALTER TABLE proof_envelope_v1.proof_catalog_category_assignments
    ALTER COLUMN previous_category_id DROP NOT NULL,
    ALTER COLUMN transfer_id DROP NOT NULL,
    DROP CONSTRAINT proof_catalog_category_assignments_assignment_type_check,
    ADD CONSTRAINT proof_catalog_category_assignment_shape CHECK (
        (assignment_type = 'INITIAL'
         AND previous_category_id IS NULL AND transfer_id IS NULL)
        OR
        (assignment_type = 'TRANSFER'
         AND previous_category_id IS NOT NULL AND transfer_id IS NOT NULL)
    );

CREATE UNIQUE INDEX proof_catalog_initial_assignment_once
    ON proof_envelope_v1.proof_catalog_category_assignments(product_id)
    WHERE assignment_type = 'INITIAL';

CREATE FUNCTION proof_envelope_v1.create_initial_product_category_assignment()
RETURNS trigger
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog, proof_envelope_v1, pg_temp
AS $fn$
BEGIN
    IF NEW.created_by_id IS NULL THEN
        RAISE EXCEPTION 'Product creator is required for INITIAL Category history'
            USING ERRCODE = '23502';
    END IF;

    INSERT INTO proof_envelope_v1.proof_catalog_category_assignments(
        product_id, category_id, previous_category_id, assignment_type,
        transfer_id, assigned_by_id, event_id
    )
    VALUES (
        NEW.id, NEW.category_id, NULL, 'INITIAL',
        NULL, NEW.created_by_id, gen_random_uuid()
    );
    RETURN NEW;
END
$fn$;
ALTER FUNCTION proof_envelope_v1.create_initial_product_category_assignment()
    OWNER TO pinmarket_envelope_verifier;
ALTER FUNCTION proof_envelope_v1.create_initial_product_category_assignment()
    SET search_path = pg_catalog, proof_envelope_v1, pg_temp;
REVOKE ALL ON FUNCTION proof_envelope_v1.create_initial_product_category_assignment()
    FROM PUBLIC, pinmarket_envelope_runtime;

CREATE TRIGGER proof_product_initial_category_assignment
AFTER INSERT ON proof_envelope_v1.proof_catalog_products
FOR EACH ROW
EXECUTE FUNCTION proof_envelope_v1.create_initial_product_category_assignment();

-- Adversarial multi-Scope fixture: lower-PK GLOBAL and CATEGORY
-- assignments coexist with a higher-PK ENTITY(Category) assignment.
-- The narrowest authority must win; PK is only the tie-breaker.
SET ROLE pinmarket_envelope_verifier;
INSERT INTO proof_envelope_v1.proof_catalog_assignments
    (id, user_id, role, scope_id, is_active, created_by_id)
VALUES
    (599, 201, 'CATALOG_EDITOR', 1, TRUE, 201),
    (605, 201, 'CATALOG_EDITOR', 13, TRUE, 201);
RESET ROLE;

CREATE FUNCTION proof_envelope_v1.lock_product_create_assignment_candidates(
    p_actor_id bigint,
    p_category_id bigint
)
RETURNS TABLE(
    assignment_id bigint,
    authority_scope_id bigint,
    authority_scope_type text,
    authority_target_type text,
    authority_target_id bigint
)
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog, proof_envelope_v1, pg_temp
AS $fn$
DECLARE
    r record;
    v_rank smallint;
    v_best_rank smallint;
    v_best_assignment_id bigint;
    v_best_scope_id bigint;
    v_best_scope_type text;
    v_best_target_type text;
    v_best_target_id bigint;
BEGIN
    IF session_user <> 'pinmarket_envelope_runtime' THEN
        RAISE EXCEPTION 'Runtime login required' USING ERRCODE = '42501';
    END IF;

    -- Lock every potential candidate in PK order, including inactive rows,
    -- then resolve ENTITY -> CATEGORY -> GLOBAL; PK breaks equal-rank ties.
    FOR r IN
        SELECT a.id AS assignment_id, a.is_active,
               s.id AS scope_id, s.scope_type, s.target_type, s.target_id
        FROM proof_envelope_v1.proof_catalog_assignments AS a
        JOIN proof_envelope_v1.proof_catalog_scopes AS s ON s.id = a.scope_id
        JOIN proof_envelope_v1.proof_catalog_role_permissions AS rp
          ON rp.role = a.role
         AND rp.permission_code = 'catalog.edit_draft'
        WHERE a.user_id = p_actor_id
          AND (
              (s.scope_type = 'ENTITY'
               AND s.target_type = 'CATEGORY'
               AND s.target_id = p_category_id)
              OR
              (s.scope_type = 'CATEGORY'
               AND s.target_type = 'CATEGORY'
               AND s.target_id = p_category_id)
              OR s.scope_type = 'GLOBAL'
          )
        ORDER BY a.id
        FOR UPDATE OF a
    LOOP
        IF r.is_active THEN
            v_rank := CASE r.scope_type
                WHEN 'ENTITY' THEN 1
                WHEN 'CATEGORY' THEN 2
                WHEN 'GLOBAL' THEN 3
                ELSE NULL
            END;
            IF v_rank IS NOT NULL
               AND (v_best_rank IS NULL OR v_rank < v_best_rank) THEN
                v_best_rank := v_rank;
                v_best_assignment_id := r.assignment_id;
                v_best_scope_id := r.scope_id;
                v_best_scope_type := r.scope_type;
                v_best_target_type := r.target_type;
                v_best_target_id := r.target_id;
            END IF;
        END IF;
    END LOOP;

    IF v_best_assignment_id IS NOT NULL THEN
        RETURN QUERY SELECT v_best_assignment_id, v_best_scope_id,
            v_best_scope_type, v_best_target_type, v_best_target_id;
    END IF;
END
$fn$;
ALTER FUNCTION proof_envelope_v1.lock_product_create_assignment_candidates(bigint,bigint)
    OWNER TO pinmarket_envelope_verifier;
ALTER FUNCTION proof_envelope_v1.lock_product_create_assignment_candidates(bigint,bigint)
    SET search_path = pg_catalog, proof_envelope_v1, pg_temp;
REVOKE ALL ON FUNCTION proof_envelope_v1.lock_product_create_assignment_candidates(bigint,bigint)
    FROM PUBLIC, pinmarket_envelope_runtime;

-- Typed preflight lock coordinator for the Django service. It returns only the
-- narrowest currently qualifying authority Scope and retains locks until the
-- caller's outer transaction ends. The signed consume path repeats all checks.
CREATE FUNCTION proof_envelope_v1.lock_product_create_authority(
    p_actor_id bigint,
    p_category_id bigint,
    p_command_id uuid,
    p_nonce bytea
)
RETURNS TABLE(authority_scope_type smallint, authority_scope_id bigint)
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog, proof_envelope_v1, pg_temp
AS $fn$
DECLARE
    v_actor_active boolean;
    v_assignment_id bigint;
    v_authority_scope_id bigint;
    v_authority_scope_type text;
    v_authority_target_type text;
    v_authority_target_id bigint;
    v_expected_scope_type smallint;
BEGIN
    IF session_user <> 'pinmarket_envelope_runtime' THEN
        RAISE EXCEPTION 'Runtime login required' USING ERRCODE = '42501';
    END IF;
    IF p_actor_id IS NULL OR p_actor_id <= 0
       OR p_category_id IS NULL OR p_category_id <= 0
       OR p_command_id IS NULL
       OR p_command_id = '00000000-0000-0000-0000-000000000000'::uuid
       OR p_nonce IS NULL OR octet_length(p_nonce) <> 16
       OR p_nonce = decode('00000000000000000000000000000000', 'hex') THEN
        RAISE EXCEPTION 'Actor and Category identities must be positive'
            USING ERRCODE = '22023';
    END IF;

    -- The same ordered command + nonce locks are acquired by consume_signed_command
    -- before replay-ledger reservation. Take both before every domain row lock.
    PERFORM proof_envelope_v1.lock_product_create_command(p_command_id, p_nonce);

    -- Global lock prefix: Category -> Actor -> first matching Assignment.
    PERFORM c.id
    FROM proof_envelope_v1.proof_catalog_categories AS c
    WHERE c.id = p_category_id
    FOR UPDATE;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'Product target Category does not exist'
            USING ERRCODE = '23503';
    END IF;

    SELECT u.is_active
      INTO v_actor_active
    FROM proof_envelope_v1.proof_catalog_users AS u
    WHERE u.id = p_actor_id
    FOR SHARE;
    IF NOT FOUND OR v_actor_active IS NOT TRUE THEN
        RAISE EXCEPTION 'Product creator is missing or inactive'
            USING ERRCODE = '42501';
    END IF;

    -- Qualified with the candidate alias: this function's own OUT columns are named
    -- authority_scope_type / authority_scope_id, so the bare names are ambiguous in PL/pgSQL.
    SELECT cand.assignment_id, cand.authority_scope_id, cand.authority_scope_type,
           cand.authority_target_type, cand.authority_target_id
      INTO v_assignment_id, v_authority_scope_id, v_authority_scope_type,
           v_authority_target_type, v_authority_target_id
    FROM proof_envelope_v1.lock_product_create_assignment_candidates(
        p_actor_id, p_category_id
    ) AS cand;

    IF NOT FOUND THEN
        RAISE EXCEPTION 'Actor lacks active catalog.edit_draft authority for Category'
            USING ERRCODE = '42501';
    END IF;

    v_expected_scope_type := CASE v_authority_scope_type
        WHEN 'GLOBAL' THEN 1
        WHEN 'CATEGORY' THEN 2
        WHEN 'ENTITY' THEN 3
        ELSE NULL
    END;
    IF v_expected_scope_type IS NULL
       OR NOT (
           v_authority_scope_type = 'GLOBAL'
           OR (v_authority_scope_type = 'CATEGORY'
               AND v_authority_target_type = 'CATEGORY'
               AND v_authority_target_id = p_category_id)
           OR (v_authority_scope_type = 'ENTITY'
               AND v_authority_target_type = 'CATEGORY'
               AND v_authority_target_id = p_category_id)
       ) THEN
        RAISE EXCEPTION 'Selected authority Scope does not cover the target Category'
            USING ERRCODE = '42501';
    END IF;

    RETURN QUERY SELECT v_expected_scope_type, v_authority_scope_id;
END
$fn$;
ALTER FUNCTION proof_envelope_v1.lock_product_create_authority(bigint,bigint,uuid,bytea)
    OWNER TO pinmarket_envelope_verifier;
ALTER FUNCTION proof_envelope_v1.lock_product_create_authority(bigint,bigint,uuid,bytea)
    SET search_path = pg_catalog, proof_envelope_v1, pg_temp;
REVOKE ALL ON FUNCTION proof_envelope_v1.lock_product_create_authority(bigint,bigint,uuid,bytea)
    FROM PUBLIC;
GRANT EXECUTE ON FUNCTION proof_envelope_v1.lock_product_create_authority(bigint,bigint,uuid,bytea)
    TO pinmarket_envelope_runtime;

CREATE FUNCTION proof_envelope_v1.apply_signed_product_create_command(
    p_envelope bytea,
    p_signature bytea,
    p_outcome_ref uuid,
    p_envelope_digest bytea
)
RETURNS TABLE(result_product_id bigint, result_history_id bigint)
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog, proof_envelope_v1, pg_temp
AS $fn$
DECLARE
    v proof_envelope_v1.parsed_envelope;
    p proof_envelope_v1.product_create_payload_v1;
    v_category_id bigint;
    v_actor_active boolean;
    v_assignment_id bigint;
    v_authority_scope_id bigint;
    v_authority_scope_type text;
    v_authority_target_type text;
    v_authority_target_id bigint;
    v_product_id bigint;
    v_history_id bigint;
    v_expected_scope_type smallint;
BEGIN
    IF session_user <> 'pinmarket_envelope_runtime' THEN
        RAISE EXCEPTION 'Runtime login required' USING ERRCODE = '42501';
    END IF;
    IF p_outcome_ref IS NULL
       OR p_envelope_digest IS DISTINCT FROM sha256(p_envelope) THEN
        RAISE EXCEPTION 'invalid signed Product-create transaction context'
            USING ERRCODE = '22023';
    END IF;

    v := proof_envelope_v1.verify_and_parse(p_envelope, p_signature);
    p := proof_envelope_v1.parse_product_create_payload_v1(v.payload);

    IF v.operation_code <> 9
       OR v.actor_type <> 1
       OR NOT v.target_present
       OR v.target_type <> 2
       OR v.scope_type NOT IN (1, 2, 3)
       OR v.payload_schema_version <> 1 THEN
        RAISE EXCEPTION 'unsupported signed Product-create command shape'
            USING ERRCODE = '22023';
    END IF;

    -- Lock the target identity first, preserving the Django service lock prefix.
    SELECT c.id
      INTO v_category_id
    FROM proof_envelope_v1.proof_catalog_categories AS c
    WHERE c.id = v.target_id
    FOR UPDATE;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'Product target Category does not exist'
            USING ERRCODE = '23503';
    END IF;

    SELECT u.is_active
      INTO v_actor_active
    FROM proof_envelope_v1.proof_catalog_users AS u
    WHERE u.id = v.actor_id
    FOR SHARE;
    IF NOT FOUND OR v_actor_active IS NOT TRUE THEN
        RAISE EXCEPTION 'Product creator is missing or inactive'
            USING ERRCODE = '42501';
    END IF;

    -- Lock every candidate Assignment in PK order, then choose the narrowest
    -- active authority: ENTITY, CATEGORY, GLOBAL; PK breaks equal-rank ties.
    SELECT assignment_id, authority_scope_id, authority_scope_type,
           authority_target_type, authority_target_id
      INTO v_assignment_id, v_authority_scope_id, v_authority_scope_type,
           v_authority_target_type, v_authority_target_id
    FROM proof_envelope_v1.lock_product_create_assignment_candidates(
        v.actor_id, v_category_id
    );

    IF NOT FOUND THEN
        RAISE EXCEPTION 'Actor lacks active catalog.edit_draft authority for Category'
            USING ERRCODE = '42501';
    END IF;

    v_expected_scope_type := CASE v_authority_scope_type
        WHEN 'GLOBAL' THEN 1
        WHEN 'CATEGORY' THEN 2
        WHEN 'ENTITY' THEN 3
        ELSE NULL
    END;

    IF v_authority_scope_id IS DISTINCT FROM v.scope_id
       OR v_expected_scope_type IS DISTINCT FROM v.scope_type
       OR NOT (
           v_authority_scope_type = 'GLOBAL'
           OR (v_authority_scope_type = 'CATEGORY'
               AND v_authority_target_type = 'CATEGORY'
               AND v_authority_target_id = v_category_id)
           OR (v_authority_scope_type = 'ENTITY'
               AND v_authority_target_type = 'CATEGORY'
               AND v_authority_target_id = v_category_id)
       ) THEN
        RAISE EXCEPTION 'Signed Scope is not the narrowest current qualifying authority Scope'
            USING ERRCODE = '42501';
    END IF;

    -- Category eligibility is intentionally identity existence only (D-PRC-001).
    -- The caller cannot choose Product ID, creator ID, or history ID.
    INSERT INTO proof_envelope_v1.proof_catalog_products(category_id, created_by_id)
    VALUES (v_category_id, v.actor_id)
    RETURNING id INTO v_product_id;

    -- The SECURITY DEFINER AFTER INSERT trigger creates exactly one INITIAL row.
    SELECT h.id
      INTO v_history_id
    FROM proof_envelope_v1.proof_catalog_category_assignments AS h
    WHERE h.product_id = v_product_id
      AND h.assignment_type = 'INITIAL';

    IF NOT FOUND OR v_history_id IS NULL THEN
        RAISE EXCEPTION 'Product INITIAL Category history was not created'
            USING ERRCODE = '23514';
    END IF;

    RETURN QUERY SELECT v_product_id, v_history_id;
END
$fn$;
ALTER FUNCTION proof_envelope_v1.apply_signed_product_create_command(bytea,bytea,uuid,bytea)
    OWNER TO pinmarket_envelope_verifier;
ALTER FUNCTION proof_envelope_v1.apply_signed_product_create_command(bytea,bytea,uuid,bytea)
    SET search_path = pg_catalog, proof_envelope_v1, pg_temp;
REVOKE ALL ON FUNCTION proof_envelope_v1.apply_signed_product_create_command(bytea,bytea,uuid,bytea)
    FROM PUBLIC, pinmarket_envelope_runtime;

-- Runtime can read the resulting Catalog rows for normal application use,
-- but cannot create Products/history directly or reserve Product IDs.
REVOKE INSERT, UPDATE, DELETE, TRUNCATE, REFERENCES, TRIGGER
    ON proof_envelope_v1.proof_catalog_products,
       proof_envelope_v1.proof_catalog_category_assignments
    FROM PUBLIC, pinmarket_envelope_runtime;
REVOKE ALL ON SEQUENCE proof_envelope_v1.proof_catalog_product_id_seq
    FROM PUBLIC, pinmarket_envelope_runtime;

DO $proof$
BEGIN
    IF has_table_privilege('pinmarket_envelope_runtime',
          'proof_envelope_v1.proof_catalog_products', 'INSERT')
       OR has_table_privilege('pinmarket_envelope_runtime',
          'proof_envelope_v1.proof_catalog_category_assignments', 'INSERT')
       OR has_sequence_privilege('pinmarket_envelope_runtime',
          'proof_envelope_v1.proof_catalog_product_id_seq', 'USAGE')
       OR has_function_privilege('pinmarket_envelope_runtime',
          'proof_envelope_v1.apply_signed_product_create_command(bytea,bytea,uuid,bytea)', 'EXECUTE')
       OR NOT has_function_privilege('pinmarket_envelope_runtime',
          'proof_envelope_v1.lock_product_create_authority(bigint,bigint,uuid,bytea)', 'EXECUTE')
       OR has_function_privilege('pinmarket_envelope_runtime',
          'proof_envelope_v1.lock_product_create_assignment_candidates(bigint,bigint)', 'EXECUTE')
       OR NOT has_function_privilege('pinmarket_envelope_verifier',
          'proof_envelope_v1.apply_signed_product_create_command(bytea,bytea,uuid,bytea)', 'EXECUTE') THEN
        RAISE EXCEPTION 'Product-create Runtime privilege boundary is incorrect';
    END IF;
END
$proof$;

SELECT 'PASS: signed Product-create verifier, Category lock/authority checks, INITIAL history trigger, and Runtime DML denial provisioned.' AS result;


-- One-command failure injection proves that Product, INITIAL history, nonce,
-- command ledger, and outcome all roll back together when outcome persistence fails.
CREATE TABLE proof_envelope_v1.product_create_failure_commands (
    command_id uuid PRIMARY KEY
);
ALTER TABLE proof_envelope_v1.product_create_failure_commands
    OWNER TO pinmarket_envelope_verifier;

CREATE FUNCTION proof_envelope_v1.fail_selected_product_create_outcome()
RETURNS trigger
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog, proof_envelope_v1, pg_temp
AS $fn$
BEGIN
    IF NEW.operation_code = 9
       AND EXISTS (
           SELECT 1
           FROM proof_envelope_v1.product_create_failure_commands AS f
           WHERE f.command_id = NEW.command_id
       ) THEN
        RAISE EXCEPTION 'injected Product-create outcome persistence failure'
            USING ERRCODE = 'P0001';
    END IF;
    RETURN NEW;
END
$fn$;
ALTER FUNCTION proof_envelope_v1.fail_selected_product_create_outcome()
    OWNER TO pinmarket_envelope_verifier;
REVOKE ALL ON FUNCTION proof_envelope_v1.fail_selected_product_create_outcome()
    FROM PUBLIC, pinmarket_envelope_runtime;

CREATE TRIGGER proof_product_create_outcome_failure
BEFORE INSERT ON proof_envelope_v1.command_outcomes
FOR EACH ROW
EXECUTE FUNCTION proof_envelope_v1.fail_selected_product_create_outcome();
