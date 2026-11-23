-- Disposable PostgreSQL replay/idempotency proof.
-- Run only in the isolated PostgreSQL 18 CI database after the verifier
-- provisioning and key-lifecycle scripts. Never run against a user database.

CREATE TABLE proof_envelope_v1.command_outcomes (
    command_id uuid PRIMARY KEY,
    outcome_ref uuid NOT NULL UNIQUE,
    envelope_digest bytea NOT NULL CHECK (octet_length(envelope_digest) = 32),
    operation_code smallint NOT NULL,
    result_entity_type text,
    result_entity_id bigint,
    result_history_id bigint,
    created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    CHECK (
        (result_entity_type IS NULL AND result_entity_id IS NULL AND result_history_id IS NULL)
        OR (result_entity_type = 'PRODUCT' AND result_entity_id > 0 AND result_history_id > 0)
    )
);
ALTER TABLE proof_envelope_v1.command_outcomes OWNER TO pinmarket_envelope_verifier;

CREATE TABLE proof_envelope_v1.command_ledger (
    command_id uuid PRIMARY KEY,
    envelope_digest bytea NOT NULL CHECK (octet_length(envelope_digest) = 32),
    nonce bytea NOT NULL UNIQUE CHECK (octet_length(nonce) = 16),
    key_id text NOT NULL,
    operation_code smallint NOT NULL,
    outcome_ref uuid NOT NULL UNIQUE,
    created_at timestamptz NOT NULL DEFAULT clock_timestamp()
);
ALTER TABLE proof_envelope_v1.command_ledger OWNER TO pinmarket_envelope_verifier;
ALTER TABLE proof_envelope_v1.command_ledger
    ADD CONSTRAINT command_ledger_key_fk
    FOREIGN KEY (key_id) REFERENCES proof_envelope_v1.public_keys(key_id)
    ON DELETE RESTRICT;
ALTER TABLE proof_envelope_v1.command_outcomes
    ADD CONSTRAINT command_outcomes_command_fk
    FOREIGN KEY (command_id) REFERENCES proof_envelope_v1.command_ledger(command_id)
    ON DELETE RESTRICT;

CREATE TABLE proof_envelope_v1.nonce_ledger (
    nonce bytea PRIMARY KEY CHECK (octet_length(nonce) = 16),
    command_id uuid NOT NULL UNIQUE,
    reserved_at timestamptz NOT NULL DEFAULT clock_timestamp()
);
ALTER TABLE proof_envelope_v1.nonce_ledger OWNER TO pinmarket_envelope_verifier;
ALTER TABLE proof_envelope_v1.nonce_ledger
    ADD CONSTRAINT nonce_ledger_command_fk
    FOREIGN KEY (command_id) REFERENCES proof_envelope_v1.command_ledger(command_id)
    ON DELETE RESTRICT;

CREATE FUNCTION proof_envelope_v1.lock_product_create_command(
    p_command_id uuid,
    p_nonce bytea
)
RETURNS void
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog, proof_envelope_v1, pg_temp
AS $fn$
DECLARE
    v_command_lock bigint;
    v_nonce_lock bigint;
BEGIN
    IF session_user <> 'pinmarket_envelope_runtime' THEN
        RAISE EXCEPTION 'Runtime login required' USING ERRCODE = '42501';
    END IF;
    IF p_command_id IS NULL
       OR p_command_id = '00000000-0000-0000-0000-000000000000'::uuid
       OR p_nonce IS NULL OR octet_length(p_nonce) <> 16
       OR p_nonce = decode('00000000000000000000000000000000', 'hex') THEN
        RAISE EXCEPTION 'invalid Product-create command/nonce lock identity'
            USING ERRCODE = '22023';
    END IF;

    v_command_lock := hashtextextended(
        'pinmarket:product-create:command:' || p_command_id::text, 0
    );
    v_nonce_lock := hashtextextended(
        'pinmarket:product-create:nonce:' || encode(p_nonce, 'hex'), 0
    );

    -- Acquire both keys in numeric order. This prevents cycles when either
    -- command_id or nonce is shared by otherwise distinct signed envelopes.
    IF v_command_lock < v_nonce_lock THEN
        PERFORM pg_advisory_xact_lock(v_command_lock);
        PERFORM pg_advisory_xact_lock(v_nonce_lock);
    ELSE
        PERFORM pg_advisory_xact_lock(v_nonce_lock);
        PERFORM pg_advisory_xact_lock(v_command_lock);
    END IF;
END
$fn$;
ALTER FUNCTION proof_envelope_v1.lock_product_create_command(uuid,bytea)
    OWNER TO pinmarket_envelope_verifier;
ALTER FUNCTION proof_envelope_v1.lock_product_create_command(uuid,bytea)
    SET search_path = pg_catalog, proof_envelope_v1, pg_temp;
REVOKE ALL ON FUNCTION proof_envelope_v1.lock_product_create_command(uuid,bytea)
    FROM PUBLIC, pinmarket_envelope_runtime;

CREATE FUNCTION proof_envelope_v1.reject_replay_ledger_mutation()
RETURNS trigger
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog, proof_envelope_v1, pg_temp
AS $fn$
BEGIN
    RAISE EXCEPTION 'replay and outcome ledgers are append-only';
END
$fn$;
ALTER FUNCTION proof_envelope_v1.reject_replay_ledger_mutation()
    OWNER TO pinmarket_envelope_verifier;
REVOKE ALL ON FUNCTION proof_envelope_v1.reject_replay_ledger_mutation() FROM PUBLIC;

CREATE TRIGGER command_outcomes_append_only
BEFORE UPDATE OR DELETE ON proof_envelope_v1.command_outcomes
FOR EACH ROW EXECUTE FUNCTION proof_envelope_v1.reject_replay_ledger_mutation();
CREATE TRIGGER command_ledger_append_only
BEFORE UPDATE OR DELETE ON proof_envelope_v1.command_ledger
FOR EACH ROW EXECUTE FUNCTION proof_envelope_v1.reject_replay_ledger_mutation();
CREATE TRIGGER nonce_ledger_append_only
BEFORE UPDATE OR DELETE ON proof_envelope_v1.nonce_ledger
FOR EACH ROW EXECUTE FUNCTION proof_envelope_v1.reject_replay_ledger_mutation();

CREATE FUNCTION proof_envelope_v1.consume_signed_command(
    p_envelope bytea,
    p_signature bytea
)
RETURNS TABLE(
    result_command_id uuid,
    result_outcome_ref uuid,
    was_replay boolean,
    result_entity_type text,
    result_entity_id bigint,
    result_history_id bigint
)
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog, proof_envelope_v1, pg_temp
AS $fn$
DECLARE
    v proof_envelope_v1.parsed_envelope;
    v_digest bytea;
    v_outcome uuid;
    v_inserted uuid;
    v_nonce_inserted bytea;
    v_result_entity_type text;
    v_result_entity_id bigint;
    v_result_history_id bigint;
BEGIN
    IF session_user <> 'pinmarket_envelope_runtime' THEN
        RAISE EXCEPTION 'Runtime login required' USING ERRCODE = '42501';
    END IF;

    -- Cryptographic, key-state, and time verification is repeated for retries.
    -- Expired or revoked-key envelopes cannot use idempotency as a bypass.
    v := proof_envelope_v1.verify_and_parse(p_envelope, p_signature);
    v_digest := sha256(p_envelope);

    -- Product-create preflight and direct consume share both command and
    -- nonce locks. Acquire them before replay-ledger and domain locks.
    IF v.operation_code = 9 THEN
        PERFORM proof_envelope_v1.lock_product_create_command(v.command_id, v.nonce);
    END IF;

    INSERT INTO proof_envelope_v1.command_ledger(
        command_id, envelope_digest, nonce, key_id, operation_code, outcome_ref
    )
    VALUES (
        v.command_id, v_digest, v.nonce, v.key_id, v.operation_code,
        CASE WHEN v.operation_code IN (6,7,8) THEN v.command_id ELSE gen_random_uuid() END
    )
    ON CONFLICT DO NOTHING
    RETURNING outcome_ref INTO v_inserted;

    IF v_inserted IS NULL THEN
        SELECT l.outcome_ref, o.result_entity_type, o.result_entity_id, o.result_history_id
          INTO v_outcome, v_result_entity_type, v_result_entity_id, v_result_history_id
        FROM proof_envelope_v1.command_ledger AS l
        JOIN proof_envelope_v1.command_outcomes AS o
          ON o.command_id = l.command_id
         AND o.outcome_ref = l.outcome_ref
         AND o.envelope_digest = l.envelope_digest
         AND o.operation_code = l.operation_code
        WHERE l.command_id = v.command_id
          AND l.envelope_digest = v_digest
          AND l.nonce = v.nonce
          AND l.key_id = v.key_id
          AND l.operation_code = v.operation_code
        FOR UPDATE OF l, o;

        IF NOT FOUND THEN
            RAISE EXCEPTION 'command ID already exists with different signed bytes or metadata'
                USING ERRCODE = '23505';
        END IF;

        RETURN QUERY SELECT
            v.command_id, v_outcome, TRUE,
            v_result_entity_type, v_result_entity_id, v_result_history_id;
        RETURN;
    END IF;

    INSERT INTO proof_envelope_v1.nonce_ledger(nonce, command_id)
    VALUES (v.nonce, v.command_id)
    ON CONFLICT (nonce) DO NOTHING
    RETURNING nonce INTO v_nonce_inserted;

    IF v_nonce_inserted IS NULL THEN
        RAISE EXCEPTION 'nonce has already been consumed by another command'
            USING ERRCODE = '23505';
    END IF;

    IF v.operation_code IN (2, 3) THEN
        PERFORM proof_envelope_v1.apply_signed_role_command(
            p_envelope, p_signature, v_inserted, v_digest
        );
    ELSIF v.operation_code = 6 THEN
        PERFORM proof_envelope_v1.apply_signed_category_transfer_command(
            p_envelope, p_signature, v_inserted, v_digest
        );
    ELSIF v.operation_code = 7 THEN
        PERFORM proof_envelope_v1.apply_signed_category_transfer_submit_command(
            p_envelope, p_signature, v_inserted, v_digest
        );
    ELSIF v.operation_code = 8 THEN
        PERFORM proof_envelope_v1.apply_signed_category_transfer_decision_command(
            p_envelope, p_signature, v_inserted, v_digest
        );
    ELSIF v.operation_code = 9 THEN
        SELECT p.result_product_id, p.result_history_id
          INTO v_result_entity_id, v_result_history_id
        FROM proof_envelope_v1.apply_signed_product_create_command(
            p_envelope, p_signature, v_inserted, v_digest
        ) AS p;
        v_result_entity_type := 'PRODUCT';
    ELSIF v.operation_code = 1 AND v.payload = decode('ff', 'hex') THEN
        RAISE EXCEPTION 'synthetic domain operation failure'
            USING ERRCODE = 'P0001';
    ELSIF v.operation_code = 1 AND v.payload = decode('0100020003', 'hex') THEN
        NULL;
    ELSE
        RAISE EXCEPTION 'operation/payload pair has no protected implementation'
            USING ERRCODE = '0A000';
    END IF;

    v_outcome := v_inserted;
    INSERT INTO proof_envelope_v1.command_outcomes(
        command_id, outcome_ref, envelope_digest, operation_code,
        result_entity_type, result_entity_id, result_history_id
    )
    VALUES (
        v.command_id, v_outcome, v_digest, v.operation_code,
        v_result_entity_type, v_result_entity_id, v_result_history_id
    );

    RETURN QUERY SELECT
        v.command_id, v_outcome, FALSE,
        v_result_entity_type, v_result_entity_id, v_result_history_id;
END
$fn$;
ALTER FUNCTION proof_envelope_v1.consume_signed_command(bytea, bytea)
    OWNER TO pinmarket_envelope_verifier;
ALTER FUNCTION proof_envelope_v1.consume_signed_command(bytea, bytea)
    SET search_path = pg_catalog, proof_envelope_v1, pg_temp;

REVOKE ALL ON ALL TABLES IN SCHEMA proof_envelope_v1
    FROM PUBLIC, pinmarket_envelope_runtime;
REVOKE ALL ON FUNCTION proof_envelope_v1.consume_signed_command(bytea, bytea)
    FROM PUBLIC;
REVOKE ALL ON FUNCTION proof_envelope_v1.verify_and_parse(bytea, bytea)
    FROM pinmarket_envelope_runtime;
GRANT EXECUTE ON FUNCTION proof_envelope_v1.consume_signed_command(bytea, bytea)
    TO pinmarket_envelope_runtime;

-- Runtime must not inspect or mutate replay state, or call the helper ledgers.
DO $proof$
BEGIN
    IF has_table_privilege('pinmarket_envelope_runtime',
          'proof_envelope_v1.command_ledger', 'SELECT')
       OR has_table_privilege('pinmarket_envelope_runtime',
          'proof_envelope_v1.command_ledger', 'INSERT')
       OR has_table_privilege('pinmarket_envelope_runtime',
          'proof_envelope_v1.command_ledger', 'UPDATE')
       OR has_table_privilege('pinmarket_envelope_runtime',
          'proof_envelope_v1.command_ledger', 'DELETE')
       OR has_table_privilege('pinmarket_envelope_runtime',
          'proof_envelope_v1.nonce_ledger', 'SELECT')
       OR has_table_privilege('pinmarket_envelope_runtime',
          'proof_envelope_v1.nonce_ledger', 'INSERT')
       OR has_table_privilege('pinmarket_envelope_runtime',
          'proof_envelope_v1.nonce_ledger', 'UPDATE')
       OR has_table_privilege('pinmarket_envelope_runtime',
          'proof_envelope_v1.nonce_ledger', 'DELETE')
       OR has_table_privilege('pinmarket_envelope_runtime',
          'proof_envelope_v1.command_outcomes', 'SELECT')
       OR has_table_privilege('pinmarket_envelope_runtime',
          'proof_envelope_v1.command_outcomes', 'INSERT')
       OR has_table_privilege('pinmarket_envelope_runtime',
          'proof_envelope_v1.command_outcomes', 'UPDATE')
       OR has_table_privilege('pinmarket_envelope_runtime',
          'proof_envelope_v1.command_outcomes', 'DELETE')
       OR has_function_privilege('pinmarket_envelope_runtime',
          'proof_envelope_v1.verify_and_parse(bytea,bytea)', 'EXECUTE')
       OR has_function_privilege('pinmarket_envelope_runtime',
          'proof_envelope_v1.reject_replay_ledger_mutation()', 'EXECUTE')
       OR has_function_privilege('pinmarket_envelope_runtime',
          'proof_envelope_v1.lock_product_create_command(uuid,bytea)', 'EXECUTE')
       OR NOT has_function_privilege('pinmarket_envelope_runtime',
          'proof_envelope_v1.consume_signed_command(bytea,bytea)', 'EXECUTE') THEN
        RAISE EXCEPTION 'Runtime replay-ledger privilege boundary is incorrect';
    END IF;
END
$proof$;

SELECT 'PASS: append-only verifier-owned command, nonce, and outcome ledgers provisioned.' AS result;
