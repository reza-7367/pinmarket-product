-- Execute as pinmarket_envelope_runtime with the psql variables supplied by CI.
CREATE TEMP TABLE envelope_vectors (
    label text PRIMARY KEY,
    envelope bytea NOT NULL,
    signature bytea NOT NULL
);

INSERT INTO envelope_vectors(label, envelope, signature) VALUES
    ('valid', decode(:'envelope_hex', 'hex'), decode(:'signature_hex', 'hex')),
    ('valid_rotation', decode(:'rotation_envelope_hex', 'hex'), decode(:'rotation_signature_hex', 'hex')),
    ('tampered_payload', decode(:'tampered_envelope_hex', 'hex'), decode(:'signature_hex', 'hex')),
    ('wrong_signer', decode(:'envelope_hex', 'hex'), decode(:'wrong_signature_hex', 'hex')),
    ('malformed_signature', decode(:'envelope_hex', 'hex'), decode(:'malformed_signature_hex', 'hex')),
    ('unknown_key_id', decode(:'unknown_envelope_hex', 'hex'), decode(:'unknown_signature_hex', 'hex'));

DO $proof$
DECLARE
    v proof_envelope_v1.parsed_envelope;
    v_case record;
    v_failed boolean;
    v_table_read boolean;
    v_table_write boolean;
    v_key_policy_execute boolean;
    v_pgsodium_usage boolean;
    v_parse_execute boolean;
    v_verify_execute boolean;
    v_verifier_set boolean;
    v_owner text;
    v_security_definer boolean;
    v_config text[];
BEGIN
    IF session_user <> 'pinmarket_envelope_runtime'
       OR current_user <> 'pinmarket_envelope_runtime' THEN
        RAISE EXCEPTION 'unexpected Runtime database identity';
    END IF;

    SELECT * INTO v
    FROM proof_envelope_v1.verify_and_parse(
        (SELECT envelope FROM pg_temp.envelope_vectors WHERE label = 'valid'),
        (SELECT signature FROM pg_temp.envelope_vectors WHERE label = 'valid')
    );
    IF v.key_id <> 'test-key-01'
       OR v.operation_code <> 1
       OR v.command_id <> '00112233-4455-6677-8899-aabbccddeeff'::uuid
       OR v.actor_id <> 42
       OR NOT v.target_present OR v.target_id <> 99
       OR v.scope_id <> 7
       OR v.payload <> decode('0100020003', 'hex') THEN
        RAISE EXCEPTION 'verified command fields differ from signed golden vector';
    END IF;

    SELECT * INTO v
    FROM proof_envelope_v1.verify_and_parse(
        (SELECT envelope FROM pg_temp.envelope_vectors WHERE label = 'valid_rotation'),
        (SELECT signature FROM pg_temp.envelope_vectors WHERE label = 'valid_rotation')
    );
    IF v.key_id <> 'rotation-key-02' THEN
        RAISE EXCEPTION 'multi-key registry did not resolve the second active key';
    END IF;

    FOR v_case IN
        SELECT label, envelope, signature
        FROM pg_temp.envelope_vectors
        WHERE label NOT IN ('valid', 'valid_rotation')
    LOOP
        v_failed := FALSE;
        BEGIN
            PERFORM proof_envelope_v1.verify_and_parse(v_case.envelope, v_case.signature);
        EXCEPTION WHEN OTHERS THEN
            v_failed := TRUE;
        END;
        IF NOT v_failed THEN
            RAISE EXCEPTION 'verifier accepted negative case: %', v_case.label;
        END IF;
    END LOOP;

    SELECT has_table_privilege(
        current_user, 'proof_envelope_v1.public_keys', 'SELECT'
    ) INTO v_table_read;
    SELECT has_table_privilege(current_user, 'proof_envelope_v1.public_keys', 'INSERT')
        OR has_table_privilege(current_user, 'proof_envelope_v1.public_keys', 'UPDATE')
        OR has_table_privilege(current_user, 'proof_envelope_v1.public_keys', 'DELETE')
    INTO v_table_write;
    SELECT has_function_privilege(
        current_user,
        'proof_envelope_v1.key_is_eligible(text,bigint,bigint)',
        'EXECUTE'
    ) INTO v_key_policy_execute;
    SELECT has_schema_privilege(current_user, 'pgsodium', 'USAGE')
    INTO v_pgsodium_usage;
    SELECT has_function_privilege(
        current_user, 'proof_envelope_v1.parse(bytea)', 'EXECUTE'
    ) INTO v_parse_execute;
    SELECT has_function_privilege(
        current_user, 'proof_envelope_v1.verify_and_parse(bytea,bytea)', 'EXECUTE'
    ) INTO v_verify_execute;
    SELECT pg_has_role(
        current_user, 'pinmarket_envelope_verifier', 'SET'
    ) INTO v_verifier_set;

    SELECT r.rolname, p.prosecdef, p.proconfig
    INTO v_owner, v_security_definer, v_config
    FROM pg_proc p
    JOIN pg_namespace n ON n.oid = p.pronamespace
    JOIN pg_roles r ON r.oid = p.proowner
    WHERE n.nspname = 'proof_envelope_v1'
      AND p.proname = 'verify_and_parse';

    IF v_table_read OR v_table_write OR v_key_policy_execute
       OR v_pgsodium_usage OR v_parse_execute OR v_verifier_set
       OR NOT v_verify_execute OR v_owner <> 'pinmarket_envelope_verifier'
       OR NOT v_security_definer
       OR NOT EXISTS (
           SELECT 1 FROM unnest(v_config) AS u(config_value)
           WHERE u.config_value = 'search_path=pg_catalog, proof_envelope_v1, pg_temp'
       ) THEN
        RAISE EXCEPTION 'Runtime/verifier privilege boundary is incorrect';
    END IF;
END
$proof$;

SELECT
    has_table_privilege(current_user, 'proof_envelope_v1.public_keys', 'SELECT')
        AS runtime_can_read_key_registry,
    (has_table_privilege(current_user, 'proof_envelope_v1.public_keys', 'INSERT')
     OR has_table_privilege(current_user, 'proof_envelope_v1.public_keys', 'UPDATE')
     OR has_table_privilege(current_user, 'proof_envelope_v1.public_keys', 'DELETE'))
        AS runtime_can_mutate_key_registry,
    has_function_privilege(current_user,
        'proof_envelope_v1.key_is_eligible(text,bigint,bigint)', 'EXECUTE')
        AS runtime_can_call_internal_key_policy,
    has_schema_privilege(current_user, 'pgsodium', 'USAGE')
        AS runtime_can_use_pgsodium,
    has_function_privilege(current_user, 'proof_envelope_v1.parse(bytea)', 'EXECUTE')
        AS runtime_can_call_parser,
    has_function_privilege(current_user, 'proof_envelope_v1.verify_and_parse(bytea,bytea)', 'EXECUTE')
        AS runtime_can_call_fixed_verifier;

SELECT 'PASS: Runtime verified envelopes under multiple active/retiring keys, rejected tampered/wrong-key/unknown-key/malformed signatures, and remained outside the verifier boundary.' AS result;
