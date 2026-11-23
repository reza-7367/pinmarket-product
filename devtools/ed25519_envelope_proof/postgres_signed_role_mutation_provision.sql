-- Disposable end-to-end signed Catalog role mutation proof.
-- Run after replay and Catalog authorization fixture provisioning.

ALTER TABLE proof_envelope_v1.proof_catalog_assignments
    ADD COLUMN created_by_id bigint
    REFERENCES proof_envelope_v1.proof_catalog_users(id);

CREATE TABLE proof_envelope_v1.proof_catalog_audit_events (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    event_id uuid NOT NULL UNIQUE,
    actor_id bigint NOT NULL REFERENCES proof_envelope_v1.proof_catalog_users(id),
    action text NOT NULL CHECK (action IN ('CATALOG_ROLE_GRANTED', 'CATALOG_ROLE_REVOKED')),
    entity_type text NOT NULL CHECK (entity_type = 'catalog.catalogscope'),
    entity_id bigint NOT NULL REFERENCES proof_envelope_v1.proof_catalog_scopes(id),
    before_state jsonb,
    after_state jsonb,
    reason text NOT NULL,
    correlation_id uuid NOT NULL,
    created_at timestamptz NOT NULL DEFAULT clock_timestamp()
);
ALTER TABLE proof_envelope_v1.proof_catalog_audit_events OWNER TO pinmarket_envelope_verifier;

CREATE TABLE proof_envelope_v1.proof_catalog_outbox_events (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    event_id uuid NOT NULL UNIQUE,
    audit_event_id bigint NOT NULL UNIQUE REFERENCES proof_envelope_v1.proof_catalog_audit_events(id),
    event_type text NOT NULL CHECK (event_type IN (
        'catalog.governance.role_granted.v1', 'catalog.governance.role_revoked.v1'
    )),
    aggregate_type text NOT NULL CHECK (aggregate_type = 'catalog.catalogscope'),
    aggregate_id bigint NOT NULL REFERENCES proof_envelope_v1.proof_catalog_scopes(id),
    payload jsonb NOT NULL,
    created_at timestamptz NOT NULL DEFAULT clock_timestamp()
);
ALTER TABLE proof_envelope_v1.proof_catalog_outbox_events OWNER TO pinmarket_envelope_verifier;

CREATE FUNCTION proof_envelope_v1.reject_catalog_proof_event_mutation()
RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog, proof_envelope_v1, pg_temp
AS $fn$
BEGIN
    RAISE EXCEPTION 'Catalog proof Audit/Outbox events are append-only';
END
$fn$;
ALTER FUNCTION proof_envelope_v1.reject_catalog_proof_event_mutation() OWNER TO pinmarket_envelope_verifier;
REVOKE ALL ON FUNCTION proof_envelope_v1.reject_catalog_proof_event_mutation() FROM PUBLIC;
CREATE TRIGGER proof_catalog_audit_append_only
BEFORE UPDATE OR DELETE ON proof_envelope_v1.proof_catalog_audit_events
FOR EACH ROW EXECUTE FUNCTION proof_envelope_v1.reject_catalog_proof_event_mutation();
CREATE TRIGGER proof_catalog_outbox_append_only
BEFORE UPDATE OR DELETE ON proof_envelope_v1.proof_catalog_outbox_events
FOR EACH ROW EXECUTE FUNCTION proof_envelope_v1.reject_catalog_proof_event_mutation();

CREATE FUNCTION proof_envelope_v1.apply_signed_role_command(
    p_envelope bytea, p_signature bytea, p_outcome_ref uuid, p_envelope_digest bytea
)
RETURNS void LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog, proof_envelope_v1, pg_temp
AS $fn$
DECLARE
    v proof_envelope_v1.parsed_envelope;
    v_grant proof_envelope_v1.role_grant_payload_v1;
    v_revoke proof_envelope_v1.role_revoke_payload_v1;
    v_role text;
    v_assignment_id bigint;
    v_user_id bigint;
    v_scope_id bigint;
    v_action text;
    v_event_type text;
    v_reason text;
    v_correlation_id uuid;
    v_before jsonb;
    v_after jsonb;
    v_is_active boolean;
    v_audit_id bigint;
    v_data jsonb;
BEGIN
    IF session_user <> 'pinmarket_envelope_runtime' THEN
        RAISE EXCEPTION 'Runtime login required' USING ERRCODE = '42501';
    END IF;
    IF p_outcome_ref IS NULL OR p_envelope_digest IS DISTINCT FROM sha256(p_envelope) THEN
        RAISE EXCEPTION 'invalid signed command transaction context' USING ERRCODE = '22023';
    END IF;

    -- Re-evaluate current authorization and acquire its scope/actor/assignment locks.
    PERFORM proof_envelope_v1.validate_signed_role_command(p_envelope, p_signature);
    v := proof_envelope_v1.verify_and_parse(p_envelope, p_signature);
    v_user_id := v.target_id;
    v_scope_id := v.scope_id;

    IF v.operation_code = 2 THEN
        v_grant := proof_envelope_v1.parse_role_grant_payload_v1(v.payload);
        v_role := CASE v_grant.role_code
            WHEN 1 THEN 'CATALOG_ADMIN' WHEN 2 THEN 'CATALOG_EDITOR'
            WHEN 3 THEN 'CATALOG_REVIEWER' WHEN 4 THEN 'CATALOG_VIEWER' END;
        IF v_role IS NULL THEN RAISE EXCEPTION 'unknown Catalog role' USING ERRCODE = '22023'; END IF;

        INSERT INTO proof_envelope_v1.proof_catalog_assignments(
            user_id, role, scope_id, is_active, created_by_id
        ) VALUES (v.target_id, v_role, v.scope_id, TRUE, v.actor_id)
        RETURNING id INTO v_assignment_id;

        v_action := 'CATALOG_ROLE_GRANTED';
        v_event_type := 'catalog.governance.role_granted.v1';
        v_reason := v_grant.reason;
        v_correlation_id := v_grant.correlation_id;
        v_before := NULL;
        v_after := jsonb_build_object(
            'assignment_id', v_assignment_id, 'user_id', v.target_id,
            'role', v_role, 'is_active', TRUE
        );
    ELSIF v.operation_code = 3 THEN
        v_revoke := proof_envelope_v1.parse_role_revoke_payload_v1(v.payload);
        SELECT user_id, role, scope_id, is_active
          INTO v_user_id, v_role, v_scope_id, v_is_active
        FROM proof_envelope_v1.proof_catalog_assignments
        WHERE id = v_revoke.assignment_id FOR UPDATE;
        IF NOT FOUND OR v_user_id <> v.target_id OR v_scope_id <> v.scope_id
           OR v_is_active IS DISTINCT FROM TRUE THEN
            RAISE EXCEPTION 'target assignment changed after authorization' USING ERRCODE = '40001';
        END IF;
        v_before := jsonb_build_object(
            'assignment_id', v_revoke.assignment_id, 'user_id', v_user_id,
            'role', v_role, 'is_active', TRUE
        );
        UPDATE proof_envelope_v1.proof_catalog_assignments
        SET is_active = FALSE, revoked_at = clock_timestamp(), revoked_by_id = v.actor_id
        WHERE id = v_revoke.assignment_id;
        v_assignment_id := v_revoke.assignment_id;
        v_action := 'CATALOG_ROLE_REVOKED';
        v_event_type := 'catalog.governance.role_revoked.v1';
        v_reason := v_revoke.reason;
        v_correlation_id := v_revoke.correlation_id;
        v_after := jsonb_build_object(
            'assignment_id', v_assignment_id, 'user_id', v_user_id,
            'role', v_role, 'is_active', FALSE
        );
    ELSE
        RAISE EXCEPTION 'unsupported Catalog role operation' USING ERRCODE = '22023';
    END IF;

    -- Fault injection after domain mutation and before Audit/Outbox.
    IF v_reason = 'FAIL_AFTER_DOMAIN_MUTATION' THEN
        RAISE EXCEPTION 'injected failure after Catalog role mutation' USING ERRCODE = 'P0001';
    END IF;

    INSERT INTO proof_envelope_v1.proof_catalog_audit_events(
        event_id, actor_id, action, entity_type, entity_id,
        before_state, after_state, reason, correlation_id
    ) VALUES (
        p_outcome_ref, v.actor_id, v_action, 'catalog.catalogscope', v.scope_id,
        v_before, v_after, v_reason, v_correlation_id
    ) RETURNING id INTO v_audit_id;

    IF v_reason = 'FAIL_AFTER_AUDIT_INSERT' THEN
        RAISE EXCEPTION 'injected failure after Audit append' USING ERRCODE = 'P0001';
    END IF;

    v_data := jsonb_build_object(
        'assignment_id', v_assignment_id, 'user_id', v_user_id,
        'role', v_role, 'scope_id', v_scope_id
    );
    INSERT INTO proof_envelope_v1.proof_catalog_outbox_events(
        event_id, audit_event_id, event_type, aggregate_type, aggregate_id, payload
    ) VALUES (
        p_outcome_ref, v_audit_id, v_event_type, 'catalog.catalogscope', v.scope_id,
        jsonb_build_object(
            'event_id', p_outcome_ref, 'event_type', v_event_type,
            'schema_version', 1, 'audit_event_id', v_audit_id,
            'action', v_action, 'entity_type', 'catalog.catalogscope',
            'entity_id', v.scope_id, 'correlation_id', v_correlation_id, 'data', v_data
        )
    );

    IF v_reason = 'FAIL_AFTER_OUTBOX_INSERT' THEN
        RAISE EXCEPTION 'injected failure after Outbox append' USING ERRCODE = 'P0001';
    END IF;
END
$fn$;
ALTER FUNCTION proof_envelope_v1.apply_signed_role_command(bytea,bytea,uuid,bytea)
    OWNER TO pinmarket_envelope_verifier;
ALTER FUNCTION proof_envelope_v1.apply_signed_role_command(bytea,bytea,uuid,bytea)
    SET search_path = pg_catalog, proof_envelope_v1, pg_temp;

REVOKE ALL ON TABLE proof_envelope_v1.proof_catalog_audit_events,
    proof_envelope_v1.proof_catalog_outbox_events FROM PUBLIC, pinmarket_envelope_runtime;
REVOKE ALL ON FUNCTION proof_envelope_v1.apply_signed_role_command(bytea,bytea,uuid,bytea)
    FROM PUBLIC, pinmarket_envelope_runtime;
REVOKE ALL ON FUNCTION proof_envelope_v1.validate_signed_role_command(bytea,bytea)
    FROM PUBLIC, pinmarket_envelope_runtime;
REVOKE ALL ON FUNCTION proof_envelope_v1.verify_and_parse(bytea,bytea)
    FROM pinmarket_envelope_runtime;

DO $proof$
BEGIN
    IF has_table_privilege('pinmarket_envelope_runtime','proof_envelope_v1.proof_catalog_audit_events','SELECT')
       OR has_table_privilege('pinmarket_envelope_runtime','proof_envelope_v1.proof_catalog_audit_events','INSERT')
       OR has_table_privilege('pinmarket_envelope_runtime','proof_envelope_v1.proof_catalog_outbox_events','SELECT')
       OR has_table_privilege('pinmarket_envelope_runtime','proof_envelope_v1.proof_catalog_outbox_events','INSERT')
       OR has_function_privilege('pinmarket_envelope_runtime','proof_envelope_v1.apply_signed_role_command(bytea,bytea,uuid,bytea)','EXECUTE')
       OR has_function_privilege('pinmarket_envelope_runtime','proof_envelope_v1.validate_signed_role_command(bytea,bytea)','EXECUTE')
       OR has_function_privilege('pinmarket_envelope_runtime','proof_envelope_v1.verify_and_parse(bytea,bytea)','EXECUTE')
       OR NOT has_function_privilege('pinmarket_envelope_runtime','proof_envelope_v1.consume_signed_command(bytea,bytea)','EXECUTE') THEN
        RAISE EXCEPTION 'Runtime signed Catalog mutation privilege boundary is incorrect';
    END IF;
END
$proof$;

SELECT 'PASS: signed role mutation, Audit, and Outbox are reachable only through consume_signed_command.' AS result;
