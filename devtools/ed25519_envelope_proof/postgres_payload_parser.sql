-- Strict PostgreSQL parser for the disposable role-grant/revoke payload v1.
-- Run only in the isolated PostgreSQL 18 CI database after verifier provisioning.
-- This parser does not authorize or mutate Catalog rows.

CREATE TYPE proof_envelope_v1.role_grant_payload_v1 AS (
    role_code smallint,
    authority_assignment_id bigint,
    authority_scope_id bigint,
    correlation_id uuid,
    reason text
);
ALTER TYPE proof_envelope_v1.role_grant_payload_v1 OWNER TO pinmarket_envelope_verifier;

CREATE TYPE proof_envelope_v1.role_revoke_payload_v1 AS (
    assignment_id bigint,
    authority_assignment_id bigint,
    authority_scope_id bigint,
    correlation_id uuid,
    reason text
);
ALTER TYPE proof_envelope_v1.role_revoke_payload_v1 OWNER TO pinmarket_envelope_verifier;

CREATE FUNCTION proof_envelope_v1.payload_read_positive_u64(
    p_data bytea,
    p_offset integer
)
RETURNS bigint
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog, proof_envelope_v1, pg_temp
AS $fn$
DECLARE
    v_value numeric := 0;
    i integer;
BEGIN
    IF p_data IS NULL OR p_offset < 0 OR p_offset + 8 > octet_length(p_data) THEN
        RAISE EXCEPTION 'truncated positive bigint field' USING ERRCODE = '22023';
    END IF;
    FOR i IN 0..7 LOOP
        v_value := v_value * 256 + get_byte(p_data, p_offset + i);
    END LOOP;
    IF v_value < 1 OR v_value > 9223372036854775807 THEN
        RAISE EXCEPTION 'payload ID is outside positive bigint range' USING ERRCODE = '22023';
    END IF;
    RETURN v_value::bigint;
END
$fn$;
ALTER FUNCTION proof_envelope_v1.payload_read_positive_u64(bytea, integer)
    OWNER TO pinmarket_envelope_verifier;


CREATE FUNCTION proof_envelope_v1.is_trimmed_nfc_text(p_text text, p_allow_empty boolean)
RETURNS boolean LANGUAGE plpgsql IMMUTABLE STRICT
SET search_path = pg_catalog, proof_envelope_v1, pg_temp
AS $fn$
DECLARE
    v_whitespace text[] := ARRAY[
        ' ', chr(9), chr(10), chr(11), chr(12), chr(13),
        chr(28), chr(29), chr(30), chr(31), chr(133), chr(160), chr(5760),
        chr(8192), chr(8193), chr(8194), chr(8195), chr(8196), chr(8197),
        chr(8198), chr(8199), chr(8200), chr(8201), chr(8202),
        chr(8232), chr(8233), chr(8239), chr(8287), chr(12288)
    ];
BEGIN
    IF p_text = '' THEN
        RETURN p_allow_empty;
    END IF;
    IF left(p_text,1)=ANY(v_whitespace) OR right(p_text,1)=ANY(v_whitespace) THEN
        RETURN FALSE;
    END IF;
    RETURN normalize(p_text,NFC)=p_text;
END
$fn$;
ALTER FUNCTION proof_envelope_v1.is_trimmed_nfc_text(text,boolean)
    OWNER TO pinmarket_envelope_verifier;
REVOKE ALL ON FUNCTION proof_envelope_v1.is_trimmed_nfc_text(text,boolean) FROM PUBLIC;

CREATE FUNCTION proof_envelope_v1.parse_role_grant_payload_v1(p_data bytea)
RETURNS proof_envelope_v1.role_grant_payload_v1
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog, proof_envelope_v1, pg_temp
AS $fn$
DECLARE
    v_role_code integer;
    v_authority_assignment_id bigint;
    v_authority_scope_id bigint;
    v_correlation_id uuid;
    v_reason_len integer;
    v_reason text;
    v_hex text;
BEGIN
    IF p_data IS NULL OR octet_length(p_data) < 36
       OR octet_length(p_data) > 35 + 512 THEN
        RAISE EXCEPTION 'invalid role-grant payload size' USING ERRCODE = '22023';
    END IF;

    v_role_code := get_byte(p_data, 0);
    IF v_role_code NOT IN (1, 2, 3, 4) THEN
        RAISE EXCEPTION 'unknown Catalog role code' USING ERRCODE = '22023';
    END IF;
    v_authority_assignment_id := proof_envelope_v1.payload_read_positive_u64(p_data, 1);
    v_authority_scope_id := proof_envelope_v1.payload_read_positive_u64(p_data, 9);

    v_hex := encode(substring(p_data FROM 18 FOR 16), 'hex');
    v_correlation_id := (
        substring(v_hex FROM 1 FOR 8) || '-' ||
        substring(v_hex FROM 9 FOR 4) || '-' ||
        substring(v_hex FROM 13 FOR 4) || '-' ||
        substring(v_hex FROM 17 FOR 4) || '-' ||
        substring(v_hex FROM 21 FOR 12)
    )::uuid;
    IF v_correlation_id = '00000000-0000-0000-0000-000000000000'::uuid THEN
        RAISE EXCEPTION 'zero correlation UUID is forbidden' USING ERRCODE = '22023';
    END IF;

    v_reason_len := get_byte(p_data, 33) * 256 + get_byte(p_data, 34);
    IF v_reason_len NOT BETWEEN 1 AND 512
       OR octet_length(p_data) <> 35 + v_reason_len THEN
        RAISE EXCEPTION 'invalid role-grant reason length or trailing bytes'
            USING ERRCODE = '22023';
    END IF;
    v_reason := convert_from(substring(p_data FROM 36 FOR v_reason_len), 'UTF8');
    IF NOT proof_envelope_v1.is_trimmed_nfc_text(v_reason,FALSE) THEN
        RAISE EXCEPTION 'role-grant reason is not canonical NFC text'
            USING ERRCODE = '22023';
    END IF;

    RETURN ROW(
        v_role_code, v_authority_assignment_id, v_authority_scope_id,
        v_correlation_id, v_reason
    )::proof_envelope_v1.role_grant_payload_v1;
END
$fn$;
ALTER FUNCTION proof_envelope_v1.parse_role_grant_payload_v1(bytea)
    OWNER TO pinmarket_envelope_verifier;

CREATE FUNCTION proof_envelope_v1.parse_role_revoke_payload_v1(p_data bytea)
RETURNS proof_envelope_v1.role_revoke_payload_v1
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog, proof_envelope_v1, pg_temp
AS $fn$
DECLARE
    v_assignment_id bigint;
    v_authority_assignment_id bigint;
    v_authority_scope_id bigint;
    v_correlation_id uuid;
    v_reason_len integer;
    v_reason text;
    v_hex text;
BEGIN
    IF p_data IS NULL OR octet_length(p_data) < 43
       OR octet_length(p_data) > 42 + 512 THEN
        RAISE EXCEPTION 'invalid role-revoke payload size' USING ERRCODE = '22023';
    END IF;

    v_assignment_id := proof_envelope_v1.payload_read_positive_u64(p_data, 0);
    v_authority_assignment_id := proof_envelope_v1.payload_read_positive_u64(p_data, 8);
    v_authority_scope_id := proof_envelope_v1.payload_read_positive_u64(p_data, 16);

    v_hex := encode(substring(p_data FROM 25 FOR 16), 'hex');
    v_correlation_id := (
        substring(v_hex FROM 1 FOR 8) || '-' ||
        substring(v_hex FROM 9 FOR 4) || '-' ||
        substring(v_hex FROM 13 FOR 4) || '-' ||
        substring(v_hex FROM 17 FOR 4) || '-' ||
        substring(v_hex FROM 21 FOR 12)
    )::uuid;
    IF v_correlation_id = '00000000-0000-0000-0000-000000000000'::uuid THEN
        RAISE EXCEPTION 'zero correlation UUID is forbidden' USING ERRCODE = '22023';
    END IF;

    v_reason_len := get_byte(p_data, 40) * 256 + get_byte(p_data, 41);
    IF v_reason_len NOT BETWEEN 1 AND 512
       OR octet_length(p_data) <> 42 + v_reason_len THEN
        RAISE EXCEPTION 'invalid role-revoke reason length or trailing bytes'
            USING ERRCODE = '22023';
    END IF;
    v_reason := convert_from(substring(p_data FROM 43 FOR v_reason_len), 'UTF8');
    IF NOT proof_envelope_v1.is_trimmed_nfc_text(v_reason,FALSE) THEN
        RAISE EXCEPTION 'role-revoke reason is not canonical NFC text'
            USING ERRCODE = '22023';
    END IF;

    RETURN ROW(
        v_assignment_id, v_authority_assignment_id, v_authority_scope_id,
        v_correlation_id, v_reason
    )::proof_envelope_v1.role_revoke_payload_v1;
END
$fn$;
ALTER FUNCTION proof_envelope_v1.parse_role_revoke_payload_v1(bytea)
    OWNER TO pinmarket_envelope_verifier;


CREATE TYPE proof_envelope_v1.category_transfer_apply_payload_v1 AS (
    transfer_id bigint,
    product_id bigint,
    source_category_id bigint,
    target_category_id bigint,
    source_decision_id bigint,
    target_decision_id bigint,
    source_authority_assignment_id bigint,
    target_authority_assignment_id bigint,
    correlation_id uuid,
    reason text
);
ALTER TYPE proof_envelope_v1.category_transfer_apply_payload_v1 OWNER TO pinmarket_envelope_verifier;

CREATE FUNCTION proof_envelope_v1.parse_category_transfer_apply_payload_v1(p_data bytea)
RETURNS proof_envelope_v1.category_transfer_apply_payload_v1
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog, proof_envelope_v1, pg_temp
AS $fn$
DECLARE
    v_ids bigint[];
    v_correlation_id uuid;
    v_reason_len integer;
    v_reason text;
    v_hex text;
    i integer;
BEGIN
    IF p_data IS NULL OR octet_length(p_data) < 83
       OR octet_length(p_data) > 82 + 512 THEN
        RAISE EXCEPTION 'invalid Category transfer payload size' USING ERRCODE = '22023';
    END IF;
    FOR i IN 0..7 LOOP
        v_ids := array_append(v_ids, proof_envelope_v1.payload_read_positive_u64(p_data, i * 8));
    END LOOP;
    IF v_ids[3] = v_ids[4] OR v_ids[5] = v_ids[6] OR v_ids[7] = v_ids[8] THEN
        RAISE EXCEPTION 'Category transfer endpoints, decisions, and authorities must be distinct'
            USING ERRCODE = '22023';
    END IF;
    v_hex := encode(substring(p_data FROM 65 FOR 16), 'hex');
    v_correlation_id := (
        substring(v_hex FROM 1 FOR 8) || '-' ||
        substring(v_hex FROM 9 FOR 4) || '-' ||
        substring(v_hex FROM 13 FOR 4) || '-' ||
        substring(v_hex FROM 17 FOR 4) || '-' ||
        substring(v_hex FROM 21 FOR 12)
    )::uuid;
    IF v_correlation_id = '00000000-0000-0000-0000-000000000000'::uuid THEN
        RAISE EXCEPTION 'zero correlation UUID is forbidden' USING ERRCODE = '22023';
    END IF;
    v_reason_len := get_byte(p_data, 80) * 256 + get_byte(p_data, 81);
    IF v_reason_len NOT BETWEEN 1 AND 512
       OR octet_length(p_data) <> 82 + v_reason_len THEN
        RAISE EXCEPTION 'invalid Category transfer reason length or trailing bytes'
            USING ERRCODE = '22023';
    END IF;
    v_reason := convert_from(substring(p_data FROM 83 FOR v_reason_len), 'UTF8');
    IF v_reason = '' OR btrim(v_reason) <> v_reason
       OR normalize(v_reason, NFC) <> v_reason THEN
        RAISE EXCEPTION 'Category transfer reason is not canonical NFC text'
            USING ERRCODE = '22023';
    END IF;
    RETURN ROW(
        v_ids[1], v_ids[2], v_ids[3], v_ids[4], v_ids[5], v_ids[6],
        v_ids[7], v_ids[8], v_correlation_id, v_reason
    )::proof_envelope_v1.category_transfer_apply_payload_v1;
END
$fn$;
ALTER FUNCTION proof_envelope_v1.parse_category_transfer_apply_payload_v1(bytea)
    OWNER TO pinmarket_envelope_verifier;
GRANT EXECUTE ON FUNCTION proof_envelope_v1.parse_category_transfer_apply_payload_v1(bytea)
    TO pinmarket_envelope_verifier;

DO $proof$
DECLARE
    v proof_envelope_v1.category_transfer_apply_payload_v1;
    v_wire bytea := decode(
        '000000000000006500000000000000ca' ||
        '000000000000000a0000000000000014' ||
        '000000000000012d000000000000012e' ||
        '00000000000001910000000000000192' ||
        '112233445566778899aabbccddeeff00' ||
        '00164d6f76652070726f6475637420746f20746172676574',
        'hex'
    );
    v_failed boolean;
BEGIN
    v := proof_envelope_v1.parse_category_transfer_apply_payload_v1(v_wire);
    IF v.transfer_id <> 101 OR v.product_id <> 202
       OR v.source_category_id <> 10 OR v.target_category_id <> 20
       OR v.source_decision_id <> 301 OR v.target_decision_id <> 302
       OR v.source_authority_assignment_id <> 401
       OR v.target_authority_assignment_id <> 402
       OR v.correlation_id <> '11223344-5566-7788-99aa-bbccddeeff00'::uuid
       OR v.reason <> 'Move product to target' THEN
        RAISE EXCEPTION 'PostgreSQL Category transfer parser differs from Python golden vector';
    END IF;
    v_failed := FALSE;
    BEGIN
        PERFORM proof_envelope_v1.parse_category_transfer_apply_payload_v1(v_wire || decode('00','hex'));
    EXCEPTION WHEN OTHERS THEN v_failed := TRUE;
    END;
    IF NOT v_failed THEN RAISE EXCEPTION 'Category transfer parser accepted trailing bytes'; END IF;
    v_failed := FALSE;
    BEGIN
        PERFORM proof_envelope_v1.parse_category_transfer_apply_payload_v1(set_byte(v_wire, 31, 10));
    EXCEPTION WHEN OTHERS THEN v_failed := TRUE;
    END;
    IF NOT v_failed THEN RAISE EXCEPTION 'Category transfer parser accepted identical source/target Categories'; END IF;
    v_failed := FALSE;
    BEGIN
        PERFORM proof_envelope_v1.parse_category_transfer_apply_payload_v1(
            set_byte(v_wire, octet_length(v_wire) - 1, 255)
        );
    EXCEPTION WHEN OTHERS THEN v_failed := TRUE;
    END;
    IF NOT v_failed THEN RAISE EXCEPTION 'Category transfer parser accepted invalid UTF-8'; END IF;
END
$proof$;




CREATE TYPE proof_envelope_v1.category_transfer_submit_payload_v1 AS (
    transfer_id bigint,
    product_id bigint,
    source_category_id bigint,
    target_category_id bigint,
    correlation_id uuid,
    reason text
);
ALTER TYPE proof_envelope_v1.category_transfer_submit_payload_v1 OWNER TO pinmarket_envelope_verifier;

CREATE FUNCTION proof_envelope_v1.parse_category_transfer_submit_payload_v1(p_data bytea)
RETURNS proof_envelope_v1.category_transfer_submit_payload_v1
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog, proof_envelope_v1, pg_temp
AS $fn$
DECLARE
    v_transfer_id bigint;
    v_product_id bigint;
    v_source_id bigint;
    v_target_id bigint;
    v_hex text;
    v_correlation_id uuid;
    v_reason_len integer;
    v_reason text;
BEGIN
    IF p_data IS NULL OR octet_length(p_data) < 51 OR octet_length(p_data) > 50+512 THEN
        RAISE EXCEPTION 'invalid Category transfer submit payload size' USING ERRCODE='22023';
    END IF;
    v_transfer_id := proof_envelope_v1.payload_read_positive_u64(p_data,0);
    v_product_id := proof_envelope_v1.payload_read_positive_u64(p_data,8);
    v_source_id := proof_envelope_v1.payload_read_positive_u64(p_data,16);
    v_target_id := proof_envelope_v1.payload_read_positive_u64(p_data,24);
    IF v_source_id=v_target_id THEN
        RAISE EXCEPTION 'Category transfer submit endpoints must differ' USING ERRCODE='22023';
    END IF;
    v_hex := encode(substring(p_data FROM 33 FOR 16),'hex');
    v_correlation_id := (
        substring(v_hex FROM 1 FOR 8) || '-' || substring(v_hex FROM 9 FOR 4) || '-' ||
        substring(v_hex FROM 13 FOR 4) || '-' || substring(v_hex FROM 17 FOR 4) || '-' ||
        substring(v_hex FROM 21 FOR 12)
    )::uuid;
    IF v_correlation_id='00000000-0000-0000-0000-000000000000'::uuid THEN
        RAISE EXCEPTION 'zero correlation UUID is forbidden' USING ERRCODE='22023';
    END IF;
    v_reason_len := get_byte(p_data,48)*256+get_byte(p_data,49);
    IF v_reason_len NOT BETWEEN 1 AND 512 OR octet_length(p_data)<>50+v_reason_len THEN
        RAISE EXCEPTION 'invalid Category transfer submit reason length or trailing bytes' USING ERRCODE='22023';
    END IF;
    v_reason := convert_from(substring(p_data FROM 51 FOR v_reason_len),'UTF8');
    IF NOT proof_envelope_v1.is_trimmed_nfc_text(v_reason,FALSE) THEN
        RAISE EXCEPTION 'Category transfer submit reason is not canonical NFC text' USING ERRCODE='22023';
    END IF;
    RETURN ROW(v_transfer_id,v_product_id,v_source_id,v_target_id,v_correlation_id,v_reason)
        ::proof_envelope_v1.category_transfer_submit_payload_v1;
END
$fn$;
ALTER FUNCTION proof_envelope_v1.parse_category_transfer_submit_payload_v1(bytea)
    OWNER TO pinmarket_envelope_verifier;
GRANT EXECUTE ON FUNCTION proof_envelope_v1.parse_category_transfer_submit_payload_v1(bytea)
    TO pinmarket_envelope_verifier;

CREATE TYPE proof_envelope_v1.category_transfer_decision_payload_v1 AS (
    decision_id bigint,
    transfer_id bigint,
    product_id bigint,
    source_category_id bigint,
    target_category_id bigint,
    side text,
    decision text,
    authority_assignment_id bigint,
    authority_scope_id bigint,
    correlation_id uuid,
    comment text
);
ALTER TYPE proof_envelope_v1.category_transfer_decision_payload_v1 OWNER TO pinmarket_envelope_verifier;

CREATE FUNCTION proof_envelope_v1.parse_category_transfer_decision_payload_v1(p_data bytea)
RETURNS proof_envelope_v1.category_transfer_decision_payload_v1
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog, proof_envelope_v1, pg_temp
AS $fn$
DECLARE
    v_decision_id bigint;
    v_transfer_id bigint;
    v_product_id bigint;
    v_source_id bigint;
    v_target_id bigint;
    v_side_code integer;
    v_decision_code integer;
    v_authority_assignment_id bigint;
    v_authority_scope_id bigint;
    v_hex text;
    v_correlation_id uuid;
    v_comment_len integer;
    v_comment text;
BEGIN
    IF p_data IS NULL OR octet_length(p_data)<76 OR octet_length(p_data)>76+512 THEN
        RAISE EXCEPTION 'invalid Category transfer decision payload size' USING ERRCODE='22023';
    END IF;
    v_decision_id := proof_envelope_v1.payload_read_positive_u64(p_data,0);
    v_transfer_id := proof_envelope_v1.payload_read_positive_u64(p_data,8);
    v_product_id := proof_envelope_v1.payload_read_positive_u64(p_data,16);
    v_source_id := proof_envelope_v1.payload_read_positive_u64(p_data,24);
    v_target_id := proof_envelope_v1.payload_read_positive_u64(p_data,32);
    v_side_code := get_byte(p_data,40);
    v_decision_code := get_byte(p_data,41);
    v_authority_assignment_id := proof_envelope_v1.payload_read_positive_u64(p_data,42);
    v_authority_scope_id := proof_envelope_v1.payload_read_positive_u64(p_data,50);
    IF v_source_id=v_target_id OR v_side_code NOT IN (1,2) OR v_decision_code NOT IN (1,2) THEN
        RAISE EXCEPTION 'invalid Category transfer decision side, decision, or endpoints' USING ERRCODE='22023';
    END IF;
    v_hex := encode(substring(p_data FROM 59 FOR 16),'hex');
    v_correlation_id := (
        substring(v_hex FROM 1 FOR 8) || '-' || substring(v_hex FROM 9 FOR 4) || '-' ||
        substring(v_hex FROM 13 FOR 4) || '-' || substring(v_hex FROM 17 FOR 4) || '-' ||
        substring(v_hex FROM 21 FOR 12)
    )::uuid;
    IF v_correlation_id='00000000-0000-0000-0000-000000000000'::uuid THEN
        RAISE EXCEPTION 'zero correlation UUID is forbidden' USING ERRCODE='22023';
    END IF;
    v_comment_len := get_byte(p_data,74)*256+get_byte(p_data,75);
    IF v_comment_len NOT BETWEEN 0 AND 512 OR octet_length(p_data)<>76+v_comment_len THEN
        RAISE EXCEPTION 'invalid Category transfer decision comment length or trailing bytes' USING ERRCODE='22023';
    END IF;
    v_comment := convert_from(substring(p_data FROM 77 FOR v_comment_len),'UTF8');
    IF NOT proof_envelope_v1.is_trimmed_nfc_text(v_comment,TRUE) THEN
        RAISE EXCEPTION 'Category transfer decision comment is not canonical NFC text' USING ERRCODE='22023';
    END IF;
    RETURN ROW(
        v_decision_id,v_transfer_id,v_product_id,v_source_id,v_target_id,
        CASE v_side_code WHEN 1 THEN 'SOURCE' ELSE 'TARGET' END,
        CASE v_decision_code WHEN 1 THEN 'APPROVE' ELSE 'REJECT' END,
        v_authority_assignment_id,v_authority_scope_id,v_correlation_id,v_comment
    )::proof_envelope_v1.category_transfer_decision_payload_v1;
END
$fn$;
ALTER FUNCTION proof_envelope_v1.parse_category_transfer_decision_payload_v1(bytea)
    OWNER TO pinmarket_envelope_verifier;
GRANT EXECUTE ON FUNCTION proof_envelope_v1.parse_category_transfer_decision_payload_v1(bytea)
    TO pinmarket_envelope_verifier;

DO $proof$
DECLARE
    v_submit proof_envelope_v1.category_transfer_submit_payload_v1;
    v_decision proof_envelope_v1.category_transfer_decision_payload_v1;
    v_submit_wire bytea := decode(
        '000000000000008200000000000000ca000000000000000a0000000000000014' ||
        '112233445566778899aabbccddeeff000016' ||
        '4d6f76652070726f6475637420746f20746172676574','hex');
    v_decision_wire bytea := decode(
        '0000000000000191000000000000008200000000000000ca' ||
        '000000000000000a0000000000000014' ||
        '01010000000000001b59000000000000000a' ||
        '112233445566778899aabbccddeeff000017' ||
        '617070726f766520736f75726365207472616e73666572','hex');
    v_bad bytea;
    v_failed boolean;
BEGIN
    v_submit := proof_envelope_v1.parse_category_transfer_submit_payload_v1(v_submit_wire);
    IF v_submit.transfer_id<>130 OR v_submit.product_id<>202 OR v_submit.source_category_id<>10 OR v_submit.target_category_id<>20
       OR v_submit.correlation_id<>'11223344-5566-7788-99aa-bbccddeeff00'::uuid
       OR v_submit.reason<>'Move product to target' THEN
        RAISE EXCEPTION 'PostgreSQL Category transfer submit parser differs from Python golden vector';
    END IF;
    v_decision := proof_envelope_v1.parse_category_transfer_decision_payload_v1(v_decision_wire);
    IF v_decision.decision_id<>401 OR v_decision.transfer_id<>130 OR v_decision.product_id<>202
       OR v_decision.source_category_id<>10 OR v_decision.target_category_id<>20
       OR v_decision.side<>'SOURCE' OR v_decision.decision<>'APPROVE'
       OR v_decision.authority_assignment_id<>7001 OR v_decision.authority_scope_id<>10
       OR v_decision.correlation_id<>'11223344-5566-7788-99aa-bbccddeeff00'::uuid
       OR v_decision.comment<>'approve source transfer' THEN
        RAISE EXCEPTION 'PostgreSQL Category transfer decision parser differs from Python golden vector';
    END IF;
    v_bad := v_submit_wire || decode('00','hex');
    v_failed := FALSE;
    BEGIN PERFORM proof_envelope_v1.parse_category_transfer_submit_payload_v1(v_bad);
    EXCEPTION WHEN OTHERS THEN v_failed:=TRUE; END;
    IF NOT v_failed THEN RAISE EXCEPTION 'submit parser accepted trailing bytes'; END IF;
    v_bad := substring(v_submit_wire FROM 1 FOR 48) || decode('0018','hex')
             || convert_to(chr(160)||'Move product to target','UTF8');
    v_failed := FALSE;
    BEGIN PERFORM proof_envelope_v1.parse_category_transfer_submit_payload_v1(v_bad);
    EXCEPTION WHEN OTHERS THEN v_failed:=TRUE; END;
    IF NOT v_failed THEN RAISE EXCEPTION 'submit parser accepted Unicode whitespace at reason boundary'; END IF;
    v_bad := set_byte(v_decision_wire,40,3);
    v_failed := FALSE;
    BEGIN PERFORM proof_envelope_v1.parse_category_transfer_decision_payload_v1(v_bad);
    EXCEPTION WHEN OTHERS THEN v_failed:=TRUE; END;
    IF NOT v_failed THEN RAISE EXCEPTION 'decision parser accepted unknown side code'; END IF;
    v_bad := v_decision_wire || decode('00','hex');
    v_failed := FALSE;
    BEGIN PERFORM proof_envelope_v1.parse_category_transfer_decision_payload_v1(v_bad);
    EXCEPTION WHEN OTHERS THEN v_failed:=TRUE; END;
    IF NOT v_failed THEN RAISE EXCEPTION 'decision parser accepted trailing bytes'; END IF;
END
$proof$;


REVOKE ALL ON ALL FUNCTIONS IN SCHEMA proof_envelope_v1 FROM PUBLIC;
GRANT EXECUTE ON FUNCTION proof_envelope_v1.parse_role_grant_payload_v1(bytea)
    TO pinmarket_envelope_verifier;
GRANT EXECUTE ON FUNCTION proof_envelope_v1.parse_role_revoke_payload_v1(bytea)
    TO pinmarket_envelope_verifier;

DO $proof$
DECLARE
    v_grant proof_envelope_v1.role_grant_payload_v1;
    v_revoke proof_envelope_v1.role_revoke_payload_v1;
    v_bad bytea;
    v_failed boolean;
    v_grant_hex text :=
        '0200000000000000110000000000000004' ||
        '112233445566778899aabbccddeeff00' ||
        '000c4772616e7420656469746f72';
    v_revoke_hex text :=
        '000000000000001700000000000000110000000000000004' ||
        '00112233445566778899aabbccddeeff' ||
        '001152656d6f7665207374616c6520726f6c65';
BEGIN
    v_grant := proof_envelope_v1.parse_role_grant_payload_v1(decode(v_grant_hex, 'hex'));
    IF v_grant.role_code <> 2
       OR v_grant.authority_assignment_id <> 17
       OR v_grant.authority_scope_id <> 4
       OR v_grant.correlation_id <> '11223344-5566-7788-99aa-bbccddeeff00'::uuid
       OR v_grant.reason <> 'Grant editor' THEN
        RAISE EXCEPTION 'PostgreSQL role-grant payload differs from Python golden vector';
    END IF;

    v_revoke := proof_envelope_v1.parse_role_revoke_payload_v1(decode(v_revoke_hex, 'hex'));
    IF v_revoke.assignment_id <> 23
       OR v_revoke.authority_assignment_id <> 17
       OR v_revoke.authority_scope_id <> 4
       OR v_revoke.correlation_id <> '00112233-4455-6677-8899-aabbccddeeff'::uuid
       OR v_revoke.reason <> 'Remove stale role' THEN
        RAISE EXCEPTION 'PostgreSQL role-revoke payload differs from Python golden vector';
    END IF;

    v_failed := FALSE;
    BEGIN
        PERFORM proof_envelope_v1.parse_role_grant_payload_v1(decode(v_grant_hex, 'hex') || decode('00', 'hex'));
    EXCEPTION WHEN OTHERS THEN
        v_failed := TRUE;
    END;
    IF NOT v_failed THEN
        RAISE EXCEPTION 'role-grant parser accepted trailing bytes';
    END IF;

    v_bad := set_byte(decode(v_grant_hex, 'hex'), 0, 255);
    v_failed := FALSE;
    BEGIN
        PERFORM proof_envelope_v1.parse_role_grant_payload_v1(v_bad);
    EXCEPTION WHEN OTHERS THEN
        v_failed := TRUE;
    END;
    IF NOT v_failed THEN
        RAISE EXCEPTION 'role-grant parser accepted an unknown role code';
    END IF;

    v_bad := set_byte(decode(v_grant_hex, 'hex'), octet_length(decode(v_grant_hex, 'hex')) - 1, 255);
    v_failed := FALSE;
    BEGIN
        PERFORM proof_envelope_v1.parse_role_grant_payload_v1(v_bad);
    EXCEPTION WHEN OTHERS THEN
        v_failed := TRUE;
    END;
    IF NOT v_failed THEN
        RAISE EXCEPTION 'role-grant parser accepted invalid UTF-8';
    END IF;

    v_failed := FALSE;
    BEGIN
        PERFORM proof_envelope_v1.parse_role_revoke_payload_v1(
            decode(v_revoke_hex, 'hex') || decode('00', 'hex')
        );
    EXCEPTION WHEN OTHERS THEN
        v_failed := TRUE;
    END;
    IF NOT v_failed THEN
        RAISE EXCEPTION 'role-revoke parser accepted trailing bytes';
    END IF;
END
$proof$;

SELECT 'PASS: PostgreSQL independently parsed strict role-grant/revoke payload golden vectors and rejected malformed variants.' AS result;


-- Closed Product-create v1 payload: one non-zero correlation UUID.
CREATE TYPE proof_envelope_v1.product_create_payload_v1 AS (
    correlation_id uuid
);
ALTER TYPE proof_envelope_v1.product_create_payload_v1 OWNER TO pinmarket_envelope_verifier;

CREATE FUNCTION proof_envelope_v1.parse_product_create_payload_v1(p_data bytea)
RETURNS proof_envelope_v1.product_create_payload_v1
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog, proof_envelope_v1, pg_temp
AS $fn$
DECLARE
    v_hex text;
    v_correlation_id uuid;
BEGIN
    IF p_data IS NULL OR octet_length(p_data) <> 16 THEN
        RAISE EXCEPTION 'Product-create payload must contain exactly 16 bytes'
            USING ERRCODE = '22023';
    END IF;
    v_hex := encode(p_data, 'hex');
    v_correlation_id := (
        substring(v_hex FROM 1 FOR 8) || '-' ||
        substring(v_hex FROM 9 FOR 4) || '-' ||
        substring(v_hex FROM 13 FOR 4) || '-' ||
        substring(v_hex FROM 17 FOR 4) || '-' ||
        substring(v_hex FROM 21 FOR 12)
    )::uuid;
    IF v_correlation_id = '00000000-0000-0000-0000-000000000000'::uuid THEN
        RAISE EXCEPTION 'zero Product-create correlation UUID is forbidden'
            USING ERRCODE = '22023';
    END IF;
    RETURN ROW(v_correlation_id)::proof_envelope_v1.product_create_payload_v1;
END
$fn$;
ALTER FUNCTION proof_envelope_v1.parse_product_create_payload_v1(bytea)
    OWNER TO pinmarket_envelope_verifier;
REVOKE ALL ON FUNCTION proof_envelope_v1.parse_product_create_payload_v1(bytea) FROM PUBLIC;


DO $product_create_proof$
DECLARE
    v proof_envelope_v1.product_create_payload_v1;
    v_bad boolean := FALSE;
    v_wire bytea := decode('112233445566778899aabbccddeeff00','hex');
BEGIN
    v := proof_envelope_v1.parse_product_create_payload_v1(v_wire);
    IF v.correlation_id <> '11223344-5566-7788-99aa-bbccddeeff00'::uuid THEN
        RAISE EXCEPTION 'PostgreSQL Product-create payload differs from Python golden vector';
    END IF;

    v_bad := FALSE;
    BEGIN
        PERFORM proof_envelope_v1.parse_product_create_payload_v1(v_wire || decode('00','hex'));
    EXCEPTION WHEN OTHERS THEN
        v_bad := TRUE;
    END;
    IF NOT v_bad THEN
        RAISE EXCEPTION 'Product-create parser accepted trailing bytes';
    END IF;

    v_bad := FALSE;
    BEGIN
        PERFORM proof_envelope_v1.parse_product_create_payload_v1(decode(repeat('00',16),'hex'));
    EXCEPTION WHEN OTHERS THEN
        v_bad := TRUE;
    END;
    IF NOT v_bad THEN
        RAISE EXCEPTION 'Product-create parser accepted zero correlation UUID';
    END IF;
END
$product_create_proof$;

GRANT EXECUTE ON FUNCTION proof_envelope_v1.parse_product_create_payload_v1(bytea)
    TO pinmarket_envelope_verifier;
SELECT 'PASS: PostgreSQL parsed Product-create payload golden vector and rejected malformed variants.' AS result;
