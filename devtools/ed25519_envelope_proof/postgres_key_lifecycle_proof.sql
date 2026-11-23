-- Multi-key Ed25519 lifecycle and database-clock proof.
-- Run only in the disposable PostgreSQL 18 CI database, after
-- postgres_verifier_provision.sql and before postgres_verifier_runtime.sql.

-- CI-only key lifecycle operator used to exercise row-lock races.
CREATE ROLE pinmarket_key_admin
    LOGIN PASSWORD :'key_admin_password'
    NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS;

ALTER TABLE proof_envelope_v1.public_keys
    ADD COLUMN status text NOT NULL DEFAULT 'ACTIVE',
    ADD COLUMN not_before timestamptz NOT NULL DEFAULT (clock_timestamp() - interval '1 minute'),
    ADD COLUMN not_after timestamptz NOT NULL DEFAULT (clock_timestamp() + interval '1 day'),
    ADD COLUMN activated_at timestamptz,
    ADD COLUMN retired_at timestamptz,
    ADD COLUMN revoked_at timestamptz;

UPDATE proof_envelope_v1.public_keys
SET activated_at = clock_timestamp()
WHERE status = 'ACTIVE';

ALTER TABLE proof_envelope_v1.public_keys
    ADD CONSTRAINT public_keys_status_check
        CHECK (status IN ('PENDING', 'ACTIVE', 'RETIRING', 'REVOKED')),
    ADD CONSTRAINT public_keys_interval_check
        CHECK (not_after > not_before),
    ADD CONSTRAINT public_keys_active_timestamp_check
        CHECK (status <> 'ACTIVE' OR activated_at IS NOT NULL),
    ADD CONSTRAINT public_keys_retiring_timestamp_check
        CHECK (status <> 'RETIRING' OR retired_at IS NOT NULL),
    ADD CONSTRAINT public_keys_revoked_timestamp_check
        CHECK (status <> 'REVOKED' OR revoked_at IS NOT NULL),
    ADD CONSTRAINT public_keys_pending_timestamp_check
        CHECK (status <> 'PENDING' OR
               (activated_at IS NULL AND retired_at IS NULL AND revoked_at IS NULL)),
    ADD CONSTRAINT public_keys_active_retired_check
        CHECK (status NOT IN ('ACTIVE', 'PENDING') OR retired_at IS NULL),
    ADD CONSTRAINT public_keys_revocation_timestamp_check
        CHECK (status <> 'REVOKED' OR revoked_at IS NOT NULL);

CREATE FUNCTION proof_envelope_v1.guard_key_lifecycle()
RETURNS trigger
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog, proof_envelope_v1, pg_temp
AS $fn$
BEGIN
    IF TG_OP = 'DELETE' THEN
        RAISE EXCEPTION 'signing-key registry rows are append-only';
    END IF;

    IF NEW.key_id IS DISTINCT FROM OLD.key_id
       OR NEW.algorithm IS DISTINCT FROM OLD.algorithm
       OR NEW.public_key IS DISTINCT FROM OLD.public_key
       OR NEW.not_before IS DISTINCT FROM OLD.not_before
       OR NEW.not_after IS DISTINCT FROM OLD.not_after THEN
        RAISE EXCEPTION 'key identity, algorithm, public material, and validity bounds are immutable';
    END IF;

    IF NEW.status IS DISTINCT FROM OLD.status THEN
        IF OLD.status = 'PENDING' AND NEW.status = 'ACTIVE' THEN
            NEW.activated_at := clock_timestamp();
            NEW.retired_at := NULL;
            NEW.revoked_at := NULL;
        ELSIF OLD.status = 'PENDING' AND NEW.status = 'REVOKED' THEN
            NEW.activated_at := OLD.activated_at;
            NEW.retired_at := NULL;
            NEW.revoked_at := clock_timestamp();
        ELSIF OLD.status = 'ACTIVE' AND NEW.status = 'RETIRING' THEN
            NEW.activated_at := OLD.activated_at;
            NEW.retired_at := clock_timestamp();
            NEW.revoked_at := NULL;
        ELSIF OLD.status = 'ACTIVE' AND NEW.status = 'REVOKED' THEN
            NEW.activated_at := OLD.activated_at;
            NEW.retired_at := NULL;
            NEW.revoked_at := clock_timestamp();
        ELSIF OLD.status = 'RETIRING' AND NEW.status = 'REVOKED' THEN
            NEW.activated_at := OLD.activated_at;
            NEW.retired_at := OLD.retired_at;
            NEW.revoked_at := clock_timestamp();
        ELSE
            RAISE EXCEPTION 'invalid signing-key lifecycle transition: % -> %',
                OLD.status, NEW.status;
        END IF;
    ELSIF NEW.not_before IS DISTINCT FROM OLD.not_before
       OR NEW.not_after IS DISTINCT FROM OLD.not_after
       OR NEW.activated_at IS DISTINCT FROM OLD.activated_at
       OR NEW.retired_at IS DISTINCT FROM OLD.retired_at
       OR NEW.revoked_at IS DISTINCT FROM OLD.revoked_at THEN
        RAISE EXCEPTION 'key lifecycle timestamps change only with a valid state transition';
    END IF;

    RETURN NEW;
END
$fn$;
ALTER FUNCTION proof_envelope_v1.guard_key_lifecycle() OWNER TO pinmarket_envelope_verifier;

CREATE TRIGGER public_keys_lifecycle_guard
BEFORE UPDATE OR DELETE ON proof_envelope_v1.public_keys
FOR EACH ROW EXECUTE FUNCTION proof_envelope_v1.guard_key_lifecycle();

CREATE FUNCTION proof_envelope_v1.key_is_eligible(
    p_key_id text,
    p_issued_at_us bigint,
    p_expires_at_us bigint
)
RETURNS boolean
LANGUAGE plpgsql
SET search_path = pg_catalog, proof_envelope_v1, pg_temp
AS $fn$
DECLARE
    v_status text;
    v_not_before timestamptz;
    v_not_after timestamptz;
    v_retired_at timestamptz;
    v_revoked_at timestamptz;
    v_now_us numeric;
    v_not_before_us numeric;
    v_not_after_us numeric;
    v_retired_at_us numeric;
BEGIN
    IF p_key_id IS NULL OR p_issued_at_us IS NULL OR p_expires_at_us IS NULL
       OR p_issued_at_us < 0 OR p_expires_at_us <= p_issued_at_us
       OR p_expires_at_us::numeric - p_issued_at_us::numeric > 300000000 THEN
        RETURN FALSE;
    END IF;

    SELECT status, not_before, not_after, retired_at, revoked_at
      INTO v_status, v_not_before, v_not_after, v_retired_at, v_revoked_at
    FROM proof_envelope_v1.public_keys
    WHERE key_id = p_key_id;

    IF NOT FOUND OR v_revoked_at IS NOT NULL
       OR v_status NOT IN ('ACTIVE', 'RETIRING') THEN
        RETURN FALSE;
    END IF;

    -- One database wall-clock sample; exact numeric microseconds avoid float rounding.
    v_now_us := floor(extract(epoch FROM clock_timestamp()) * 1000000);
    v_not_before_us := floor(extract(epoch FROM v_not_before) * 1000000);
    v_not_after_us := floor(extract(epoch FROM v_not_after) * 1000000);

    IF p_issued_at_us::numeric > v_now_us + 30000000
       OR p_issued_at_us::numeric < v_not_before_us
       OR p_expires_at_us::numeric <= v_now_us
       OR v_not_after_us <= v_now_us THEN
        RETURN FALSE;
    END IF;

    IF v_status = 'RETIRING' THEN
        IF v_retired_at IS NULL THEN
            RETURN FALSE;
        END IF;
        v_retired_at_us := floor(extract(epoch FROM v_retired_at) * 1000000);
        IF p_issued_at_us::numeric > v_retired_at_us THEN
            RETURN FALSE;
        END IF;
    END IF;

    RETURN TRUE;
END
$fn$;
ALTER FUNCTION proof_envelope_v1.key_is_eligible(text, bigint, bigint)
    OWNER TO pinmarket_envelope_verifier;

CREATE OR REPLACE FUNCTION proof_envelope_v1.verify_and_parse(
    p_envelope bytea,
    p_signature bytea
)
RETURNS proof_envelope_v1.parsed_envelope
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog, proof_envelope_v1, pg_temp
AS $fn$
DECLARE
    v_parsed proof_envelope_v1.parsed_envelope;
    v_public_key bytea;
BEGIN
    IF session_user <> 'pinmarket_envelope_runtime' THEN
        RAISE EXCEPTION 'Runtime login required' USING ERRCODE = '42501';
    END IF;
    IF p_envelope IS NULL OR p_signature IS NULL
       OR octet_length(p_signature) <> 64 THEN
        RAISE EXCEPTION 'invalid envelope/signature input' USING ERRCODE = '22023';
    END IF;

    v_parsed := proof_envelope_v1.parse(p_envelope);

    SELECT public_key INTO v_public_key
    FROM proof_envelope_v1.public_keys
    WHERE key_id = v_parsed.key_id
    FOR SHARE;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'unknown signing key ID' USING ERRCODE = '22023';
    END IF;

    IF pgsodium.crypto_sign_verify_detached(
        p_signature, p_envelope, v_public_key
    ) IS DISTINCT FROM TRUE THEN
        RAISE EXCEPTION 'Ed25519 signature verification failed' USING ERRCODE = '22000';
    END IF;

    IF NOT proof_envelope_v1.key_is_eligible(
        v_parsed.key_id, v_parsed.issued_at_us, v_parsed.expires_at_us
    ) THEN
        RAISE EXCEPTION 'signing key or command is outside its validity window'
            USING ERRCODE = '22000';
    END IF;

    RETURN v_parsed;
END
$fn$;
ALTER FUNCTION proof_envelope_v1.verify_and_parse(bytea, bytea)
    OWNER TO pinmarket_envelope_verifier;
ALTER FUNCTION proof_envelope_v1.verify_and_parse(bytea, bytea)
    SET search_path = pg_catalog, proof_envelope_v1, pg_temp;

GRANT USAGE ON SCHEMA proof_envelope_v1 TO pinmarket_key_admin;
GRANT SELECT (key_id), UPDATE (status) ON TABLE proof_envelope_v1.public_keys TO pinmarket_key_admin;

REVOKE ALL ON ALL FUNCTIONS IN SCHEMA proof_envelope_v1 FROM PUBLIC;
REVOKE ALL ON FUNCTION proof_envelope_v1.key_is_eligible(text, bigint, bigint)
    FROM pinmarket_envelope_runtime;
GRANT EXECUTE ON FUNCTION proof_envelope_v1.verify_and_parse(bytea, bytea)
    TO pinmarket_envelope_runtime;

-- Synthetic public keys exercise policy only; no private key is created or stored.
INSERT INTO proof_envelope_v1.public_keys
    (key_id, algorithm, public_key, status, not_before, not_after, activated_at, retired_at, revoked_at)
VALUES
    ('rotation-key-02', 'Ed25519', decode(:'rotation_public_key_hex', 'hex'),
     'ACTIVE', clock_timestamp() - interval '1 minute',
     clock_timestamp() + interval '1 day', clock_timestamp(), NULL, NULL),
    ('pending-key-01', 'Ed25519', decode(repeat('11', 32), 'hex'),
     'PENDING', clock_timestamp() - interval '1 day',
     clock_timestamp() + interval '1 day', NULL, NULL, NULL),
    ('retiring-key-01', 'Ed25519', decode(repeat('22', 32), 'hex'),
     'RETIRING', clock_timestamp() - interval '1 day',
     clock_timestamp() + interval '1 day',
     clock_timestamp() - interval '1 day',
     clock_timestamp() - interval '5 seconds', NULL),
    ('revoked-key-01', 'Ed25519', decode(repeat('33', 32), 'hex'),
     'REVOKED', clock_timestamp() - interval '1 day',
     clock_timestamp() + interval '1 day',
     clock_timestamp() - interval '1 day',
     NULL,
     clock_timestamp()),
    ('race-consume-first', 'Ed25519', decode(:'race_public_key_hex', 'hex'),
     'ACTIVE', clock_timestamp() - interval '1 minute',
     clock_timestamp() + interval '1 day', clock_timestamp(), NULL, NULL),
    ('race-revoke-first', 'Ed25519', decode(:'race_public_key_hex', 'hex'),
     'ACTIVE', clock_timestamp() - interval '1 minute',
     clock_timestamp() + interval '1 day', clock_timestamp(), NULL, NULL);

DO $proof$
DECLARE
    v_now_us bigint := floor(extract(epoch FROM clock_timestamp()) * 1000000)::bigint;
    v_failed boolean := FALSE;
BEGIN
    IF NOT proof_envelope_v1.key_is_eligible(
        'test-key-01', v_now_us - 1000000, v_now_us + 60000000
    ) THEN
        RAISE EXCEPTION 'ACTIVE key rejected a currently valid command';
    END IF;

    IF NOT proof_envelope_v1.key_is_eligible(
        'test-key-01', v_now_us + 30000000, v_now_us + 60000000
    ) THEN
        RAISE EXCEPTION 'command at the inclusive 30-second skew boundary was rejected';
    END IF;

    IF proof_envelope_v1.key_is_eligible(
        'test-key-01', v_now_us + 31000000, v_now_us + 60000000
    ) THEN
        RAISE EXCEPTION 'future-issued command beyond 30-second skew was accepted';
    END IF;

    IF proof_envelope_v1.key_is_eligible(
        'test-key-01', v_now_us - 1000000, v_now_us
    ) THEN
        RAISE EXCEPTION 'command at the exclusive expiry boundary was accepted';
    END IF;

    IF proof_envelope_v1.key_is_eligible(
        'pending-key-01', v_now_us - 1000000, v_now_us + 60000000
    ) THEN
        RAISE EXCEPTION 'PENDING key was accepted';
    END IF;

    IF NOT proof_envelope_v1.key_is_eligible(
        'retiring-key-01', v_now_us - 10000000, v_now_us + 60000000
    ) THEN
        RAISE EXCEPTION 'RETIRING key rejected a command issued before retirement';
    END IF;

    IF proof_envelope_v1.key_is_eligible(
        'retiring-key-01', v_now_us - 1000000, v_now_us + 60000000
    ) THEN
        RAISE EXCEPTION 'RETIRING key accepted a command issued after retirement';
    END IF;

    IF proof_envelope_v1.key_is_eligible(
        'revoked-key-01', v_now_us - 1000000, v_now_us + 60000000
    ) THEN
        RAISE EXCEPTION 'REVOKED key was accepted';
    END IF;

    -- Prove only the intended forward transitions are possible.
    UPDATE proof_envelope_v1.public_keys SET status = 'ACTIVE'
    WHERE key_id = 'pending-key-01';
    IF NOT EXISTS (
        SELECT 1 FROM proof_envelope_v1.public_keys
        WHERE key_id = 'pending-key-01' AND status = 'ACTIVE'
          AND activated_at IS NOT NULL
    ) THEN
        RAISE EXCEPTION 'PENDING -> ACTIVE transition did not stamp activation';
    END IF;

    UPDATE proof_envelope_v1.public_keys SET status = 'RETIRING'
    WHERE key_id = 'test-key-01';
    IF NOT EXISTS (
        SELECT 1 FROM proof_envelope_v1.public_keys
        WHERE key_id = 'test-key-01' AND status = 'RETIRING'
          AND retired_at IS NOT NULL
    ) THEN
        RAISE EXCEPTION 'ACTIVE -> RETIRING transition did not stamp retirement';
    END IF;

    BEGIN
        UPDATE proof_envelope_v1.public_keys SET status = 'ACTIVE'
        WHERE key_id = 'test-key-01';
    EXCEPTION WHEN OTHERS THEN
        v_failed := TRUE;
    END;
    IF NOT v_failed THEN
        RAISE EXCEPTION 'RETIRING -> ACTIVE transition was accepted';
    END IF;

    v_failed := FALSE;
    BEGIN
        UPDATE proof_envelope_v1.public_keys
        SET public_key = decode(repeat('44', 32), 'hex')
        WHERE key_id = 'pending-key-01';
    EXCEPTION WHEN OTHERS THEN
        v_failed := TRUE;
    END;
    IF NOT v_failed THEN
        RAISE EXCEPTION 'public-key material mutation was accepted';
    END IF;

    v_failed := FALSE;
    BEGIN
        DELETE FROM proof_envelope_v1.public_keys
        WHERE key_id = 'pending-key-01';
    EXCEPTION WHEN OTHERS THEN
        v_failed := TRUE;
    END;
    IF NOT v_failed THEN
        RAISE EXCEPTION 'key registry row deletion was accepted';
    END IF;
END
$proof$;

SELECT 'PASS: multi-key lifecycle states, rotation cutoff, database-time validity, immutable key material, and forward-only transitions.' AS result;
