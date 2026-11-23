-- Disposable signature-bound envelope verifier proof.
-- Requires postgres_parser.sql to have created proof_envelope_v1.
-- Run only in the isolated CI PostgreSQL cluster.

CREATE ROLE pinmarket_envelope_verifier
    NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS;
CREATE ROLE pinmarket_envelope_runtime
    LOGIN PASSWORD :'runtime_password'
    NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS;

REVOKE ALL ON SCHEMA pgsodium FROM PUBLIC;
GRANT USAGE ON SCHEMA pgsodium TO pinmarket_envelope_verifier;
GRANT EXECUTE ON FUNCTION pgsodium.crypto_sign_verify_detached(bytea, bytea, bytea)
    TO pinmarket_envelope_verifier;

GRANT USAGE, CREATE ON SCHEMA proof_envelope_v1 TO pinmarket_envelope_verifier;
ALTER TYPE proof_envelope_v1.parsed_envelope OWNER TO pinmarket_envelope_verifier;
ALTER FUNCTION proof_envelope_v1.read_u8(bytea, integer) OWNER TO pinmarket_envelope_verifier;
ALTER FUNCTION proof_envelope_v1.read_u16(bytea, integer) OWNER TO pinmarket_envelope_verifier;
ALTER FUNCTION proof_envelope_v1.read_u32(bytea, integer) OWNER TO pinmarket_envelope_verifier;
ALTER FUNCTION proof_envelope_v1.read_u63(bytea, integer) OWNER TO pinmarket_envelope_verifier;
ALTER FUNCTION proof_envelope_v1.parse(bytea) OWNER TO pinmarket_envelope_verifier;
ALTER FUNCTION proof_envelope_v1.parse(bytea) SECURITY DEFINER;
ALTER FUNCTION proof_envelope_v1.parse(bytea)
    SET search_path = pg_catalog, proof_envelope_v1, pg_temp;

CREATE TABLE proof_envelope_v1.public_keys (
    key_id text PRIMARY KEY,
    algorithm text NOT NULL CHECK (algorithm = 'Ed25519'),
    public_key bytea NOT NULL CHECK (octet_length(public_key) = 32)
);
ALTER TABLE proof_envelope_v1.public_keys OWNER TO pinmarket_envelope_verifier;
INSERT INTO proof_envelope_v1.public_keys(key_id, algorithm, public_key)
VALUES ('test-key-01', 'Ed25519', decode(:'public_key_hex', 'hex'));

CREATE FUNCTION proof_envelope_v1.verify_and_parse(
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

    -- Parsing is bounded and side-effect-free. No parsed value is returned or
    -- used for authorization until the exact original envelope bytes verify.
    v_parsed := proof_envelope_v1.parse(p_envelope);

    SELECT public_key INTO v_public_key
    FROM proof_envelope_v1.public_keys
    WHERE key_id = v_parsed.key_id;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'unknown signing key ID' USING ERRCODE = '22023';
    END IF;

    IF pgsodium.crypto_sign_verify_detached(
        p_signature, p_envelope, v_public_key
    ) IS DISTINCT FROM TRUE THEN
        RAISE EXCEPTION 'Ed25519 signature verification failed' USING ERRCODE = '22000';
    END IF;

    RETURN v_parsed;
END
$fn$;
ALTER FUNCTION proof_envelope_v1.verify_and_parse(bytea, bytea)
    OWNER TO pinmarket_envelope_verifier;
ALTER FUNCTION proof_envelope_v1.verify_and_parse(bytea, bytea)
    SET search_path = pg_catalog, proof_envelope_v1, pg_temp;

REVOKE ALL ON ALL FUNCTIONS IN SCHEMA proof_envelope_v1 FROM PUBLIC;
REVOKE ALL ON TABLE proof_envelope_v1.public_keys
    FROM PUBLIC, pinmarket_envelope_runtime;
REVOKE ALL ON TYPE proof_envelope_v1.parsed_envelope FROM PUBLIC;
GRANT USAGE ON SCHEMA proof_envelope_v1 TO pinmarket_envelope_runtime;
GRANT USAGE ON TYPE proof_envelope_v1.parsed_envelope TO pinmarket_envelope_runtime;
GRANT EXECUTE ON FUNCTION proof_envelope_v1.verify_and_parse(bytea, bytea)
    TO pinmarket_envelope_runtime;

REVOKE CREATE ON SCHEMA proof_envelope_v1 FROM pinmarket_envelope_verifier;
