-- Disposable PostgreSQL parser proof for canonical signed-envelope v1.
-- This file creates no application objects and must never be applied to a real DB.

CREATE SCHEMA proof_envelope_v1;
REVOKE ALL ON SCHEMA proof_envelope_v1 FROM PUBLIC;

CREATE TYPE proof_envelope_v1.parsed_envelope AS (
    key_id text,
    operation_code smallint,
    issued_at_us bigint,
    expires_at_us bigint,
    command_id uuid,
    nonce bytea,
    actor_type smallint,
    actor_id bigint,
    target_present boolean,
    target_type smallint,
    target_id bigint,
    scope_type smallint,
    scope_id bigint,
    payload_schema_version smallint,
    payload bytea
);

CREATE FUNCTION proof_envelope_v1.read_u8(p_data bytea, p_offset integer)
RETURNS integer
LANGUAGE plpgsql
IMMUTABLE STRICT
SET search_path = pg_catalog, proof_envelope_v1, pg_temp
AS $fn$
BEGIN
    IF p_offset < 0 OR p_offset >= octet_length(p_data) THEN
        RAISE EXCEPTION 'truncated envelope while reading u8';
    END IF;
    RETURN get_byte(p_data, p_offset);
END
$fn$;

CREATE FUNCTION proof_envelope_v1.read_u16(p_data bytea, p_offset integer)
RETURNS integer
LANGUAGE plpgsql
IMMUTABLE STRICT
SET search_path = pg_catalog, proof_envelope_v1, pg_temp
AS $fn$
BEGIN
    IF p_offset < 0 OR p_offset + 2 > octet_length(p_data) THEN
        RAISE EXCEPTION 'truncated envelope while reading u16';
    END IF;
    RETURN get_byte(p_data, p_offset) * 256
         + get_byte(p_data, p_offset + 1);
END
$fn$;

CREATE FUNCTION proof_envelope_v1.read_u32(p_data bytea, p_offset integer)
RETURNS bigint
LANGUAGE plpgsql
IMMUTABLE STRICT
SET search_path = pg_catalog, proof_envelope_v1, pg_temp
AS $fn$
BEGIN
    IF p_offset < 0 OR p_offset + 4 > octet_length(p_data) THEN
        RAISE EXCEPTION 'truncated envelope while reading u32';
    END IF;
    RETURN get_byte(p_data, p_offset)::bigint * 16777216
         + get_byte(p_data, p_offset + 1)::bigint * 65536
         + get_byte(p_data, p_offset + 2)::bigint * 256
         + get_byte(p_data, p_offset + 3)::bigint;
END
$fn$;

CREATE FUNCTION proof_envelope_v1.read_u63(p_data bytea, p_offset integer)
RETURNS bigint
LANGUAGE plpgsql
IMMUTABLE STRICT
SET search_path = pg_catalog, proof_envelope_v1, pg_temp
AS $fn$
DECLARE
    v_value numeric := 0;
    v_index integer;
BEGIN
    IF p_offset < 0 OR p_offset + 8 > octet_length(p_data) THEN
        RAISE EXCEPTION 'truncated envelope while reading u63';
    END IF;
    -- The wire field is 64-bit, but v1 IDs/timestamps are limited to
    -- PostgreSQL's positive signed BIGINT range. Reject a set high bit.
    IF get_byte(p_data, p_offset) >= 128 THEN
        RAISE EXCEPTION 'u63 value exceeds signed BIGINT range';
    END IF;
    FOR v_index IN 0..7 LOOP
        v_value := v_value * 256 + get_byte(p_data, p_offset + v_index);
    END LOOP;
    IF v_value > 9223372036854775807 THEN
        RAISE EXCEPTION 'u63 value exceeds signed BIGINT range';
    END IF;
    RETURN v_value::bigint;
END
$fn$;

CREATE FUNCTION proof_envelope_v1.parse(p_data bytea)
RETURNS proof_envelope_v1.parsed_envelope
LANGUAGE plpgsql
IMMUTABLE
SET search_path = pg_catalog, proof_envelope_v1, pg_temp
AS $fn$
DECLARE
    v_len integer;
    v_pos integer := 0;
    v_version integer;
    v_algorithm integer;
    v_key_len integer;
    v_key_bytes bytea;
    v_key_id text;
    v_operation integer;
    v_issued bigint;
    v_expires bigint;
    v_command_bytes bytea;
    v_command_hex text;
    v_command_id uuid;
    v_nonce bytea;
    v_actor_type integer;
    v_actor_id bigint;
    v_target_tag integer;
    v_target_type integer := NULL;
    v_target_id bigint := NULL;
    v_scope_type integer;
    v_scope_id bigint;
    v_payload_schema integer;
    v_payload_len bigint;
    v_payload bytea;
BEGIN
    IF p_data IS NULL THEN
        RAISE EXCEPTION 'envelope bytes must not be NULL';
    END IF;
    v_len := octet_length(p_data);
    IF v_len < 1 OR v_len > 1048768 THEN
        RAISE EXCEPTION 'envelope size outside v1 bounds';
    END IF;
    IF substring(p_data FROM 1 FOR 8) <> convert_to('PMCATSGN', 'UTF8') THEN
        RAISE EXCEPTION 'invalid envelope domain prefix';
    END IF;
    v_pos := 8;

    v_version := proof_envelope_v1.read_u16(p_data, v_pos);
    v_pos := v_pos + 2;
    IF v_version <> 1 THEN
        RAISE EXCEPTION 'unsupported envelope version';
    END IF;

    v_algorithm := proof_envelope_v1.read_u8(p_data, v_pos);
    v_pos := v_pos + 1;
    IF v_algorithm <> 1 THEN
        RAISE EXCEPTION 'unsupported signature algorithm';
    END IF;

    v_key_len := proof_envelope_v1.read_u16(p_data, v_pos);
    v_pos := v_pos + 2;
    IF v_key_len < 1 OR v_key_len > 64 THEN
        RAISE EXCEPTION 'invalid key ID length';
    END IF;
    v_key_bytes := substring(p_data FROM v_pos + 1 FOR v_key_len);
    IF octet_length(v_key_bytes) <> v_key_len THEN
        RAISE EXCEPTION 'truncated key ID';
    END IF;
    v_key_id := convert_from(v_key_bytes, 'UTF8');
    IF octet_length(v_key_bytes) > 64
       OR v_key_id = ''
       OR substring(v_key_id, 1, 1) !~ '^[A-Za-z0-9]'
       OR v_key_id ~ '[^A-Za-z0-9._-]' THEN
        RAISE EXCEPTION 'invalid key ID encoding';
    END IF;
    v_pos := v_pos + v_key_len;

    v_operation := proof_envelope_v1.read_u16(p_data, v_pos);
    v_pos := v_pos + 2;
    IF v_operation NOT BETWEEN 1 AND 9 THEN
        RAISE EXCEPTION 'unknown Runtime operation code';
    END IF;

    v_issued := proof_envelope_v1.read_u63(p_data, v_pos);
    v_pos := v_pos + 8;
    v_expires := proof_envelope_v1.read_u63(p_data, v_pos);
    v_pos := v_pos + 8;
    IF v_expires <= v_issued OR v_expires - v_issued > 300000000 THEN
        RAISE EXCEPTION 'invalid command validity interval';
    END IF;

    v_command_bytes := substring(p_data FROM v_pos + 1 FOR 16);
    IF octet_length(v_command_bytes) <> 16 THEN
        RAISE EXCEPTION 'truncated command UUID';
    END IF;
    v_command_hex := encode(v_command_bytes, 'hex');
    IF v_command_hex = repeat('0', 32) THEN
        RAISE EXCEPTION 'zero command UUID is forbidden';
    END IF;
    v_command_id := (
        substring(v_command_hex, 1, 8) || '-' ||
        substring(v_command_hex, 9, 4) || '-' ||
        substring(v_command_hex, 13, 4) || '-' ||
        substring(v_command_hex, 17, 4) || '-' ||
        substring(v_command_hex, 21, 12)
    )::uuid;
    v_pos := v_pos + 16;

    v_nonce := substring(p_data FROM v_pos + 1 FOR 16);
    IF octet_length(v_nonce) <> 16 OR v_nonce = decode(repeat('00', 16), 'hex') THEN
        RAISE EXCEPTION 'invalid nonce';
    END IF;
    v_pos := v_pos + 16;

    v_actor_type := proof_envelope_v1.read_u8(p_data, v_pos);
    v_pos := v_pos + 1;
    IF v_actor_type NOT IN (1, 2) THEN
        RAISE EXCEPTION 'unknown actor type';
    END IF;
    v_actor_id := proof_envelope_v1.read_u63(p_data, v_pos);
    v_pos := v_pos + 8;
    IF v_actor_id <= 0 THEN
        RAISE EXCEPTION 'actor ID must be positive';
    END IF;

    v_target_tag := proof_envelope_v1.read_u8(p_data, v_pos);
    v_pos := v_pos + 1;
    IF v_target_tag = 1 THEN
        v_target_type := proof_envelope_v1.read_u8(p_data, v_pos);
        v_pos := v_pos + 1;
        IF v_target_type NOT BETWEEN 1 AND 10 THEN
            RAISE EXCEPTION 'unknown target type';
        END IF;
        v_target_id := proof_envelope_v1.read_u63(p_data, v_pos);
        v_pos := v_pos + 8;
        IF v_target_id <= 0 THEN
            RAISE EXCEPTION 'target ID must be positive';
        END IF;
    ELSIF v_target_tag <> 0 THEN
        RAISE EXCEPTION 'invalid target presence tag';
    END IF;

    v_scope_type := proof_envelope_v1.read_u8(p_data, v_pos);
    v_pos := v_pos + 1;
    IF v_scope_type NOT BETWEEN 1 AND 3 THEN
        RAISE EXCEPTION 'unknown Scope type';
    END IF;
    v_scope_id := proof_envelope_v1.read_u63(p_data, v_pos);
    v_pos := v_pos + 8;
    IF v_scope_id <= 0 THEN
        RAISE EXCEPTION 'Scope ID must be positive';
    END IF;

    v_payload_schema := proof_envelope_v1.read_u16(p_data, v_pos);
    v_pos := v_pos + 2;
    IF v_payload_schema < 1 THEN
        RAISE EXCEPTION 'invalid payload schema version';
    END IF;
    v_payload_len := proof_envelope_v1.read_u32(p_data, v_pos);
    v_pos := v_pos + 4;
    IF v_payload_len < 1 OR v_payload_len > 1048576 THEN
        RAISE EXCEPTION 'payload length outside v1 bounds';
    END IF;
    IF v_pos::bigint + v_payload_len <> v_len THEN
        RAISE EXCEPTION 'payload length mismatch or trailing bytes';
    END IF;
    v_payload := substring(p_data FROM v_pos + 1 FOR v_payload_len::integer);
    IF octet_length(v_payload) <> v_payload_len THEN
        RAISE EXCEPTION 'truncated payload';
    END IF;

    RETURN ROW(
        v_key_id, v_operation, v_issued, v_expires, v_command_id, v_nonce,
        v_actor_type, v_actor_id, (v_target_tag = 1), v_target_type, v_target_id,
        v_scope_type, v_scope_id, v_payload_schema, v_payload
    )::proof_envelope_v1.parsed_envelope;
END
$fn$;

REVOKE ALL ON ALL FUNCTIONS IN SCHEMA proof_envelope_v1 FROM PUBLIC;

-- Fixed 113-byte Python golden vector, parsed independently by PostgreSQL.
DO $proof$
DECLARE
    v proof_envelope_v1.parsed_envelope;
    v_data bytea := decode(
        '504d43415453474e000101000b746573742d6b65792d3031' ||
        '00010006651728988000000665172c2c070000112233445566778899aabbccddeeff' ||
        'ffeeddccbbaa9988776655443322110001000000000000002a01' ||
        '0200000000000000630200000000000000070001000000050100020003',
        'hex'
    );
    v_bad bytea;
    v_failed boolean;
BEGIN
    SELECT * INTO v FROM proof_envelope_v1.parse(v_data);
    IF v.key_id <> 'test-key-01'
       OR v.operation_code <> 1
       OR v.issued_at_us <> 1800000000000000
       OR v.expires_at_us <> 1800000060000000
       OR v.command_id <> '00112233-4455-6677-8899-aabbccddeeff'::uuid
       OR v.nonce <> decode('ffeeddccbbaa99887766554433221100', 'hex')
       OR v.actor_type <> 1 OR v.actor_id <> 42
       OR NOT v.target_present OR v.target_type <> 2 OR v.target_id <> 99
       OR v.scope_type <> 2 OR v.scope_id <> 7
       OR v.payload_schema_version <> 1
       OR v.payload <> decode('0100020003', 'hex') THEN
        RAISE EXCEPTION 'PostgreSQL parsed values differ from the Python golden vector: %', row_to_json(v);
    END IF;

    -- Target-absent golden vector must produce NULL target type/ID and reparse identically.
    v_data := decode(
        '504d43415453474e000101000b746573742d6b65792d3031' ||
        '00010006651728988000000665172c2c070000112233445566778899aabbccddeeff' ||
        'ffeeddccbbaa9988776655443322110001000000000000002a00' ||
        '0200000000000000070001000000050100020003',
        'hex'
    );
    SELECT * INTO v FROM proof_envelope_v1.parse(v_data);
    IF v.target_present OR v.target_type IS NOT NULL OR v.target_id IS NOT NULL THEN
        RAISE EXCEPTION 'target-absent envelope parsed with target data';
    END IF;

    -- Operation code 9 is the newly registered Product-create operation.
    v_bad := set_byte(set_byte(v_data, 24, 0), 25, 9);
    SELECT * INTO v FROM proof_envelope_v1.parse(v_bad);
    IF v.operation_code <> 9 THEN
        RAISE EXCEPTION 'PostgreSQL parser did not recognize PRODUCT_CREATE operation code 9';
    END IF;

    -- NULL, truncated, trailing, bad-prefix, invalid-operation, and invalid-presence forms fail closed.
    v_failed := FALSE;
    BEGIN
        PERFORM proof_envelope_v1.parse(NULL::bytea);
    EXCEPTION WHEN OTHERS THEN
        v_failed := TRUE;
    END;
    IF NOT v_failed THEN
        RAISE EXCEPTION 'PostgreSQL parser accepted NULL envelope bytes';
    END IF;

    FOR v_bad IN
        SELECT substring(v_data FROM 1 FOR octet_length(v_data) - 1)
        UNION ALL SELECT v_data || decode('00', 'hex')
        UNION ALL SELECT set_byte(v_data, 0, 0)
        UNION ALL SELECT set_byte(v_data, 9, 2)
        UNION ALL SELECT set_byte(v_data, 10, 2)
        UNION ALL SELECT set_byte(v_data, 13, 33)
        UNION ALL SELECT set_byte(set_byte(v_data, 24, 0), 25, 10)
        UNION ALL SELECT set_byte(v_data, 83, 2)
    LOOP
        v_failed := FALSE;
        BEGIN
            PERFORM proof_envelope_v1.parse(v_bad);
        EXCEPTION WHEN OTHERS THEN
            v_failed := TRUE;
        END;
        IF NOT v_failed THEN
            RAISE EXCEPTION 'PostgreSQL parser accepted malformed envelope bytes';
        END IF;
    END LOOP;
END
$proof$;

SELECT 'PASS: PostgreSQL independently parsed canonical envelope v1 golden vectors and rejected malformed variants.' AS result;
