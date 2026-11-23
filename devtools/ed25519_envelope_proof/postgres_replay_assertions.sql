-- Owner-only post-run assertions for the disposable replay proof.
-- Invoke with -v expected_rows=N as postgres, never as Runtime.

CREATE TEMP TABLE replay_expected_rows (expected_count integer NOT NULL);
INSERT INTO replay_expected_rows(expected_count) VALUES (:'expected_rows');

DO $proof$
DECLARE
    v_expected integer;
    v_commands integer;
    v_nonces integer;
    v_outcomes integer;
BEGIN
    SELECT expected_count INTO v_expected FROM pg_temp.replay_expected_rows;
    SELECT count(*) INTO v_commands FROM proof_envelope_v1.command_ledger;
    SELECT count(*) INTO v_nonces FROM proof_envelope_v1.nonce_ledger;
    SELECT count(*) INTO v_outcomes FROM proof_envelope_v1.command_outcomes;

    IF v_commands <> v_expected OR v_nonces <> v_expected OR v_outcomes <> v_expected THEN
        RAISE EXCEPTION 'unexpected replay ledger counts: commands %, nonces %, outcomes %, expected %',
            v_commands, v_nonces, v_outcomes, v_expected;
    END IF;

    IF EXISTS (
        SELECT 1
        FROM proof_envelope_v1.command_ledger AS c
        LEFT JOIN proof_envelope_v1.nonce_ledger AS n
          ON n.command_id = c.command_id AND n.nonce = c.nonce
        LEFT JOIN proof_envelope_v1.command_outcomes AS o
          ON o.command_id = c.command_id
         AND o.outcome_ref = c.outcome_ref
         AND o.envelope_digest = c.envelope_digest
         AND o.operation_code = c.operation_code
        WHERE n.command_id IS NULL OR o.command_id IS NULL
    ) THEN
        RAISE EXCEPTION 'command, nonce, and outcome ledgers are inconsistent';
    END IF;

    IF EXISTS (
        SELECT 1
        FROM proof_envelope_v1.nonce_ledger AS n
        LEFT JOIN proof_envelope_v1.command_ledger AS c
          ON c.command_id = n.command_id AND c.nonce = n.nonce
        WHERE c.command_id IS NULL
    ) THEN
        RAISE EXCEPTION 'orphan nonce reservation exists';
    END IF;
END
$proof$;

SELECT format(
    'PASS: verifier-owned replay ledgers are consistent (%s command(s), nonce(s), and durable outcome(s)).',
    (SELECT expected_count FROM pg_temp.replay_expected_rows)
) AS result;
