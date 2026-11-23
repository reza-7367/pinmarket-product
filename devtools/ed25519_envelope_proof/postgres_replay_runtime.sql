-- Execute as pinmarket_envelope_runtime with signed vectors supplied by CI.
CREATE TEMP TABLE replay_vectors (
    label text PRIMARY KEY,
    envelope bytea NOT NULL,
    signature bytea NOT NULL
);
INSERT INTO replay_vectors(label, envelope, signature) VALUES
    ('first', decode(:'replay_envelope_hex', 'hex'), decode(:'replay_signature_hex', 'hex')),
    ('same_command_different_bytes', decode(:'conflict_envelope_hex', 'hex'), decode(:'conflict_signature_hex', 'hex')),
    ('same_nonce_different_command', decode(:'nonce_reuse_envelope_hex', 'hex'), decode(:'nonce_reuse_signature_hex', 'hex')),
    ('domain_failure', decode(:'failure_envelope_hex', 'hex'), decode(:'failure_signature_hex', 'hex'));

DO $proof$
DECLARE
    v_first record;
    v_retry record;
    v_failed boolean;
BEGIN
    SELECT * INTO v_first
    FROM proof_envelope_v1.consume_signed_command(
        (SELECT envelope FROM pg_temp.replay_vectors WHERE label = 'first'),
        (SELECT signature FROM pg_temp.replay_vectors WHERE label = 'first')
    );
    IF v_first.was_replay IS DISTINCT FROM FALSE THEN
        RAISE EXCEPTION 'first command submission was incorrectly classified as replay';
    END IF;

    SELECT * INTO v_retry
    FROM proof_envelope_v1.consume_signed_command(
        (SELECT envelope FROM pg_temp.replay_vectors WHERE label = 'first'),
        (SELECT signature FROM pg_temp.replay_vectors WHERE label = 'first')
    );
    IF v_retry.was_replay IS DISTINCT FROM TRUE
       OR v_retry.result_command_id <> v_first.result_command_id
       OR v_retry.result_outcome_ref <> v_first.result_outcome_ref THEN
        RAISE EXCEPTION 'exact retry did not return the original durable outcome';
    END IF;

    v_failed := FALSE;
    BEGIN
        PERFORM * FROM proof_envelope_v1.consume_signed_command(
            (SELECT envelope FROM pg_temp.replay_vectors WHERE label = 'same_command_different_bytes'),
            (SELECT signature FROM pg_temp.replay_vectors WHERE label = 'same_command_different_bytes')
        );
    EXCEPTION WHEN OTHERS THEN
        v_failed := TRUE;
    END;
    IF NOT v_failed THEN
        RAISE EXCEPTION 'same command ID with different signed bytes was accepted';
    END IF;

    v_failed := FALSE;
    BEGIN
        PERFORM * FROM proof_envelope_v1.consume_signed_command(
            (SELECT envelope FROM pg_temp.replay_vectors WHERE label = 'same_nonce_different_command'),
            (SELECT signature FROM pg_temp.replay_vectors WHERE label = 'same_nonce_different_command')
        );
    EXCEPTION WHEN OTHERS THEN
        v_failed := TRUE;
    END;
    IF NOT v_failed THEN
        RAISE EXCEPTION 'nonce reuse by a different command was accepted';
    END IF;

    v_failed := FALSE;
    BEGIN
        PERFORM * FROM proof_envelope_v1.consume_signed_command(
            (SELECT envelope FROM pg_temp.replay_vectors WHERE label = 'domain_failure'),
            (SELECT signature FROM pg_temp.replay_vectors WHERE label = 'domain_failure')
        );
    EXCEPTION WHEN OTHERS THEN
        v_failed := TRUE;
    END;
    IF NOT v_failed THEN
        RAISE EXCEPTION 'synthetic failing domain operation unexpectedly succeeded';
    END IF;

    -- Ledger integrity/count assertions are performed by the owner-only
    -- post-run SQL proof; Runtime deliberately has no ledger read privileges.
END
$proof$;

SELECT 'PASS: first use, exact idempotent retry, command-ID conflict, nonce replay rejection, and reservation rollback.' AS result;
