-- Disposable signed Product Category transfer SUBMIT and DECIDE operations.
-- Run after postgres_category_transfer_proof.sql in isolated PostgreSQL 18 CI only.

ALTER TABLE proof_envelope_v1.proof_catalog_category_transfers
    ADD COLUMN operation_id uuid NOT NULL DEFAULT gen_random_uuid(),
    ADD COLUMN submitted_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    ADD COLUMN decided_at timestamptz;

ALTER TABLE proof_envelope_v1.proof_catalog_category_transfers
    DROP CONSTRAINT proof_catalog_category_transfers_status_check;
UPDATE proof_envelope_v1.proof_catalog_category_transfers
   SET decided_at=clock_timestamp()
 WHERE status IN ('APPROVED','REJECTED','STALE');

ALTER TABLE proof_envelope_v1.proof_catalog_category_transfers
    ADD CONSTRAINT proof_catalog_category_transfers_status_check
        CHECK (status IN ('SUBMITTED','APPROVED','REJECTED','STALE','COMMITTED')),
    ADD CONSTRAINT proof_catalog_category_transfers_operation_id_uniq UNIQUE (operation_id),
    ADD CONSTRAINT proof_catalog_category_transfers_decision_timestamps
        CHECK (
            (status='SUBMITTED' AND decided_at IS NULL AND committed_at IS NULL)
            OR (status IN ('APPROVED','REJECTED','STALE') AND decided_at IS NOT NULL AND committed_at IS NULL)
            OR (status='COMMITTED' AND decided_at IS NOT NULL AND committed_at IS NOT NULL)
        );

CREATE UNIQUE INDEX proof_catalog_category_transfer_open_product_uniq
    ON proof_envelope_v1.proof_catalog_category_transfers(product_id)
    WHERE status IN ('SUBMITTED','APPROVED');

ALTER TABLE proof_envelope_v1.proof_catalog_category_transfer_decisions
    ADD COLUMN comment text NOT NULL DEFAULT '',
    ADD COLUMN created_at timestamptz NOT NULL DEFAULT clock_timestamp();

CREATE SEQUENCE proof_envelope_v1.proof_catalog_category_transfer_id_seq AS bigint;
ALTER SEQUENCE proof_envelope_v1.proof_catalog_category_transfer_id_seq
    OWNER TO pinmarket_envelope_verifier;
ALTER TABLE proof_envelope_v1.proof_catalog_category_transfers
    ALTER COLUMN id SET DEFAULT nextval('proof_envelope_v1.proof_catalog_category_transfer_id_seq');
ALTER SEQUENCE proof_envelope_v1.proof_catalog_category_transfer_id_seq
    OWNED BY proof_envelope_v1.proof_catalog_category_transfers.id;
SELECT setval('proof_envelope_v1.proof_catalog_category_transfer_id_seq',129,TRUE);

CREATE SEQUENCE proof_envelope_v1.proof_catalog_category_transfer_decision_id_seq AS bigint;
ALTER SEQUENCE proof_envelope_v1.proof_catalog_category_transfer_decision_id_seq
    OWNER TO pinmarket_envelope_verifier;
ALTER TABLE proof_envelope_v1.proof_catalog_category_transfer_decisions
    ALTER COLUMN id SET DEFAULT nextval('proof_envelope_v1.proof_catalog_category_transfer_decision_id_seq');
ALTER SEQUENCE proof_envelope_v1.proof_catalog_category_transfer_decision_id_seq
    OWNED BY proof_envelope_v1.proof_catalog_category_transfer_decisions.id;
SELECT setval('proof_envelope_v1.proof_catalog_category_transfer_decision_id_seq',400,TRUE);

-- Runtime receives only application-facing reads and sequence reservation.
-- It still has no direct DML on Product, transfer, decisions, or history.
GRANT SELECT ON proof_envelope_v1.proof_catalog_categories,
    proof_envelope_v1.proof_catalog_products,
    proof_envelope_v1.proof_catalog_category_transfers,
    proof_envelope_v1.proof_catalog_category_transfer_decisions,
    proof_envelope_v1.proof_catalog_category_assignments
TO pinmarket_envelope_runtime;
GRANT USAGE, SELECT ON SEQUENCE
    proof_envelope_v1.proof_catalog_category_transfer_id_seq,
    proof_envelope_v1.proof_catalog_category_transfer_decision_id_seq
TO pinmarket_envelope_runtime;
REVOKE INSERT, UPDATE, DELETE, TRUNCATE, REFERENCES, TRIGGER
ON proof_envelope_v1.proof_catalog_categories,
   proof_envelope_v1.proof_catalog_products,
   proof_envelope_v1.proof_catalog_category_transfers,
   proof_envelope_v1.proof_catalog_category_transfer_decisions,
   proof_envelope_v1.proof_catalog_category_assignments
FROM PUBLIC, pinmarket_envelope_runtime;

ALTER TABLE proof_envelope_v1.proof_catalog_audit_events
    DROP CONSTRAINT IF EXISTS proof_catalog_audit_events_action_check;
ALTER TABLE proof_envelope_v1.proof_catalog_audit_events
    ADD CONSTRAINT proof_catalog_audit_events_action_check CHECK (action IN (
        'CATALOG_ROLE_GRANTED','CATALOG_ROLE_REVOKED',
        'PRODUCT_CATEGORY_TRANSFER_SUBMITTED',
        'PRODUCT_CATEGORY_TRANSFER_SOURCE_APPROVED',
        'PRODUCT_CATEGORY_TRANSFER_TARGET_APPROVED',
        'PRODUCT_CATEGORY_TRANSFER_REJECTED',
        'PRODUCT_CATEGORY_TRANSFER_COMMITTED'
    ));

ALTER TABLE proof_envelope_v1.proof_catalog_outbox_events
    DROP CONSTRAINT IF EXISTS proof_catalog_outbox_events_event_type_check;
ALTER TABLE proof_envelope_v1.proof_catalog_outbox_events
    ADD CONSTRAINT proof_catalog_outbox_events_event_type_check CHECK (event_type IN (
        'catalog.governance.role_granted.v1',
        'catalog.governance.role_revoked.v1',
        'catalog.product_category_transfer.submitted.v1',
        'catalog.product_category_transfer.source_approved.v1',
        'catalog.product_category_transfer.target_approved.v1',
        'catalog.product_category_transfer.rejected.v1',
        'catalog.product_category_transfer.committed.v1'
    ));

CREATE FUNCTION proof_envelope_v1.guard_category_transfer_aggregate_update()
RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog, proof_envelope_v1, pg_temp
AS $fn$
BEGIN
    IF TG_OP='DELETE' THEN
        RAISE EXCEPTION 'Category transfer aggregates are immutable and cannot be deleted';
    END IF;
    IF (to_jsonb(NEW)-'status'-'decided_at'-'committed_at')
       IS DISTINCT FROM (to_jsonb(OLD)-'status'-'decided_at'-'committed_at') THEN
        RAISE EXCEPTION 'Category transfer request evidence is immutable';
    END IF;
    IF NOT (
        (OLD.status='SUBMITTED' AND NEW.status IN ('APPROVED','REJECTED','STALE'))
        OR (OLD.status='APPROVED' AND NEW.status IN ('COMMITTED','STALE'))
    ) THEN
        RAISE EXCEPTION 'Invalid Category transfer state transition';
    END IF;
    RETURN NEW;
END
$fn$;
ALTER FUNCTION proof_envelope_v1.guard_category_transfer_aggregate_update()
    OWNER TO pinmarket_envelope_verifier;
REVOKE ALL ON FUNCTION proof_envelope_v1.guard_category_transfer_aggregate_update() FROM PUBLIC;
CREATE TRIGGER proof_category_transfer_aggregate_guard
BEFORE UPDATE OR DELETE ON proof_envelope_v1.proof_catalog_category_transfers
FOR EACH ROW EXECUTE FUNCTION proof_envelope_v1.guard_category_transfer_aggregate_update();

CREATE FUNCTION proof_envelope_v1.reject_category_transfer_decision_mutation()
RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog, proof_envelope_v1, pg_temp
AS $fn$
BEGIN
    RAISE EXCEPTION 'Category transfer decisions are append-only';
END
$fn$;
ALTER FUNCTION proof_envelope_v1.reject_category_transfer_decision_mutation()
    OWNER TO pinmarket_envelope_verifier;
REVOKE ALL ON FUNCTION proof_envelope_v1.reject_category_transfer_decision_mutation() FROM PUBLIC;
CREATE TRIGGER proof_category_transfer_decision_append_only
BEFORE UPDATE OR DELETE ON proof_envelope_v1.proof_catalog_category_transfer_decisions
FOR EACH ROW EXECUTE FUNCTION proof_envelope_v1.reject_category_transfer_decision_mutation();

CREATE FUNCTION proof_envelope_v1.append_category_transfer_event(
    p_event_id uuid,
    p_actor_id bigint,
    p_action text,
    p_event_type text,
    p_transfer_id bigint,
    p_before_state jsonb,
    p_after_state jsonb,
    p_reason text,
    p_correlation_id uuid,
    p_data jsonb
)
RETURNS bigint LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog, proof_envelope_v1, pg_temp
AS $fn$
DECLARE
    v_audit_id bigint;
    v_expected_keys text[];
    v_expected_action text;
BEGIN
    IF p_event_id IS NULL OR p_actor_id IS NULL OR p_transfer_id IS NULL
       OR p_correlation_id IS NULL OR p_correlation_id='00000000-0000-0000-0000-000000000000'::uuid
       OR p_data IS NULL THEN
        RAISE EXCEPTION 'Category transfer event envelope is incomplete' USING ERRCODE='22023';
    END IF;

    IF p_event_type='catalog.product_category_transfer.submitted.v1' THEN
        v_expected_action := 'PRODUCT_CATEGORY_TRANSFER_SUBMITTED';
        v_expected_keys := ARRAY['transfer_request_id','product_id','source_category_id',
            'target_category_id','required_approvals'];
    ELSIF p_event_type='catalog.product_category_transfer.source_approved.v1' THEN
        v_expected_action := 'PRODUCT_CATEGORY_TRANSFER_SOURCE_APPROVED';
        v_expected_keys := ARRAY['transfer_request_id','product_id','source_category_id',
            'target_category_id','decision_id','reviewer_user_id','authority_assignment_id',
            'authority_scope_id','decision_side'];
    ELSIF p_event_type='catalog.product_category_transfer.target_approved.v1' THEN
        v_expected_action := 'PRODUCT_CATEGORY_TRANSFER_TARGET_APPROVED';
        v_expected_keys := ARRAY['transfer_request_id','product_id','source_category_id',
            'target_category_id','decision_id','reviewer_user_id','authority_assignment_id',
            'authority_scope_id','decision_side'];
    ELSIF p_event_type='catalog.product_category_transfer.rejected.v1' THEN
        v_expected_action := 'PRODUCT_CATEGORY_TRANSFER_REJECTED';
        v_expected_keys := ARRAY['transfer_request_id','product_id','source_category_id',
            'target_category_id','decision_id','reviewer_user_id','authority_assignment_id',
            'authority_scope_id','decision_side'];
    ELSE
        RAISE EXCEPTION 'Unsupported Category transfer event type' USING ERRCODE='22023';
    END IF;

    IF p_action IS DISTINCT FROM v_expected_action
       OR (SELECT count(*) FROM jsonb_object_keys(p_data))<>cardinality(v_expected_keys)
       OR NOT (p_data ?& v_expected_keys) THEN
        RAISE EXCEPTION 'Category transfer event does not match the closed event registry'
            USING ERRCODE='22023';
    END IF;

    INSERT INTO proof_envelope_v1.proof_catalog_audit_events(
        event_id,actor_id,action,entity_type,entity_id,before_state,after_state,reason,correlation_id
    ) VALUES (
        p_event_id,p_actor_id,p_action,'catalog.productcategorytransfer',p_transfer_id,
        p_before_state,p_after_state,coalesce(p_reason,''),p_correlation_id
    ) RETURNING id INTO v_audit_id;

    INSERT INTO proof_envelope_v1.proof_catalog_outbox_events(
        event_id,audit_event_id,event_type,aggregate_type,aggregate_id,payload
    ) VALUES (
        p_event_id,v_audit_id,p_event_type,'catalog.productcategorytransfer',p_transfer_id,
        jsonb_build_object(
            'event_id',p_event_id,'event_type',p_event_type,'schema_version',1,
            'audit_event_id',v_audit_id,'action',p_action,
            'entity_type','catalog.productcategorytransfer','entity_id',p_transfer_id,
            'revision_type','','revision_id',NULL,'correlation_id',p_correlation_id,'data',p_data
        )
    );
    RETURN v_audit_id;
END
$fn$;
ALTER FUNCTION proof_envelope_v1.append_category_transfer_event(
    uuid,bigint,text,text,bigint,jsonb,jsonb,text,uuid,jsonb
) OWNER TO pinmarket_envelope_verifier;
REVOKE ALL ON FUNCTION proof_envelope_v1.append_category_transfer_event(
    uuid,bigint,text,text,bigint,jsonb,jsonb,text,uuid,jsonb
) FROM PUBLIC;

CREATE FUNCTION proof_envelope_v1.apply_signed_category_transfer_submit_command(
    p_envelope bytea,p_signature bytea,p_outcome_ref uuid,p_envelope_digest bytea
)
RETURNS void LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog, proof_envelope_v1, pg_temp
AS $fn$
DECLARE
    v proof_envelope_v1.parsed_envelope;
    p proof_envelope_v1.category_transfer_submit_payload_v1;
    v_product_category_id bigint;
    v_actor_active boolean;
    v_transfer_id bigint;
    v_locked_count integer;
    v_audit_id bigint;
BEGIN
    IF session_user<>'pinmarket_envelope_runtime' THEN
        RAISE EXCEPTION 'Runtime login required' USING ERRCODE='42501';
    END IF;
    IF p_outcome_ref IS NULL OR p_envelope_digest IS DISTINCT FROM sha256(p_envelope) THEN
        RAISE EXCEPTION 'invalid signed command transaction context' USING ERRCODE='22023';
    END IF;
    v:=proof_envelope_v1.verify_and_parse(p_envelope,p_signature);
    p:=proof_envelope_v1.parse_category_transfer_submit_payload_v1(v.payload);
    IF v.operation_code<>7 OR v.actor_type<>1 OR NOT v.target_present
       OR v.target_type<>3 OR v.scope_type<>2 OR v.payload_schema_version<>1
       OR v.target_id<>p.product_id OR v.scope_id<>p.source_category_id
       OR p_outcome_ref<>v.command_id THEN
        RAISE EXCEPTION 'unsupported signed Category transfer submit command shape' USING ERRCODE='22023';
    END IF;

    PERFORM id FROM proof_envelope_v1.proof_catalog_categories
     WHERE id IN (p.source_category_id,p.target_category_id)
     ORDER BY id FOR UPDATE;
    GET DIAGNOSTICS v_locked_count=ROW_COUNT;
    IF v_locked_count<>2 THEN
        RAISE EXCEPTION 'Category transfer endpoint does not exist' USING ERRCODE='23503';
    END IF;
    IF EXISTS (
        SELECT 1 FROM proof_envelope_v1.proof_catalog_categories c
         WHERE c.has_current_published_revision
           AND (NOT c.has_published_revision OR NOT c.current_pointer_valid)
    ) OR EXISTS (
        SELECT 1 FROM proof_envelope_v1.proof_catalog_categories c
         WHERE NOT c.has_current_published_revision AND c.has_published_revision
    ) THEN
        RAISE EXCEPTION 'Category publication pointers are malformed' USING ERRCODE='23514';
    END IF;
    IF NOT EXISTS (
        SELECT 1 FROM proof_envelope_v1.proof_catalog_categories
         WHERE id=p.target_category_id AND has_current_published_revision
           AND current_pointer_valid AND is_published_leaf
    ) THEN
        RAISE EXCEPTION 'Category transfer target is not a current published leaf' USING ERRCODE='23514';
    END IF;
    IF EXISTS (
        SELECT 1 FROM proof_envelope_v1.proof_catalog_categories
         WHERE id=p.source_category_id AND has_current_published_revision
           AND NOT is_published_leaf
    ) THEN
        RAISE EXCEPTION 'Category transfer source is not a current published leaf' USING ERRCODE='23514';
    END IF;

    SELECT category_id INTO v_product_category_id
      FROM proof_envelope_v1.proof_catalog_products
     WHERE id=p.product_id FOR UPDATE;
    IF NOT FOUND OR v_product_category_id IS DISTINCT FROM p.source_category_id THEN
        RAISE EXCEPTION 'Product no longer belongs to the expected source Category' USING ERRCODE='40001';
    END IF;

    PERFORM a.id
      FROM proof_envelope_v1.proof_catalog_assignments a
      JOIN proof_envelope_v1.proof_catalog_scopes s ON s.id=a.scope_id
      JOIN proof_envelope_v1.proof_catalog_role_permissions rp ON rp.role=a.role
     WHERE a.user_id=v.actor_id AND a.is_active
       AND rp.permission_code='catalog.edit_draft'
       AND ((s.scope_type='CATEGORY' AND s.category_id=p.source_category_id)
            OR s.scope_type='GLOBAL')
     ORDER BY a.id FOR SHARE OF a;

    SELECT is_active INTO v_actor_active
      FROM proof_envelope_v1.proof_catalog_users WHERE id=v.actor_id FOR SHARE;
    IF v_actor_active IS NOT TRUE OR NOT EXISTS (
        SELECT 1 FROM proof_envelope_v1.proof_catalog_assignments a
        JOIN proof_envelope_v1.proof_catalog_scopes s ON s.id=a.scope_id
        JOIN proof_envelope_v1.proof_catalog_role_permissions rp ON rp.role=a.role
        WHERE a.user_id=v.actor_id AND a.is_active
          AND rp.permission_code='catalog.edit_draft'
          AND ((s.scope_type='CATEGORY' AND s.category_id=p.source_category_id)
               OR s.scope_type='GLOBAL')
    ) THEN
        RAISE EXCEPTION 'Category transfer submitter lacks active edit authority' USING ERRCODE='42501';
    END IF;

    INSERT INTO proof_envelope_v1.proof_catalog_category_transfers(
        id,operation_id,product_id,source_category_id,target_category_id,
        submitted_by_id,reason,status
    ) VALUES (
        p.transfer_id,v.command_id,p.product_id,p.source_category_id,p.target_category_id,
        v.actor_id,p.reason,'SUBMITTED'
    ) RETURNING id INTO v_transfer_id;

    v_audit_id:=proof_envelope_v1.append_category_transfer_event(
        v.command_id,v.actor_id,'PRODUCT_CATEGORY_TRANSFER_SUBMITTED',
        'catalog.product_category_transfer.submitted.v1',v_transfer_id,
        jsonb_build_object('status',NULL,'product_category_id',p.source_category_id),
        jsonb_build_object('status','SUBMITTED','product_category_id',p.source_category_id),
        p.reason,p.correlation_id,
        jsonb_build_object(
            'transfer_request_id',v_transfer_id,'product_id',p.product_id,
            'source_category_id',p.source_category_id,'target_category_id',p.target_category_id,
            'required_approvals',2
        )
    );
END
$fn$;
ALTER FUNCTION proof_envelope_v1.apply_signed_category_transfer_submit_command(bytea,bytea,uuid,bytea)
    OWNER TO pinmarket_envelope_verifier;
REVOKE ALL ON FUNCTION proof_envelope_v1.apply_signed_category_transfer_submit_command(bytea,bytea,uuid,bytea)
    FROM PUBLIC;
GRANT EXECUTE ON FUNCTION proof_envelope_v1.apply_signed_category_transfer_submit_command(bytea,bytea,uuid,bytea)
    TO pinmarket_envelope_verifier;

CREATE FUNCTION proof_envelope_v1.apply_signed_category_transfer_decision_command(
    p_envelope bytea,p_signature bytea,p_outcome_ref uuid,p_envelope_digest bytea
)
RETURNS void LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog, proof_envelope_v1, pg_temp
AS $fn$
DECLARE
    v proof_envelope_v1.parsed_envelope;
    p proof_envelope_v1.category_transfer_decision_payload_v1;
    v_product_category_id bigint;
    v_transfer proof_envelope_v1.proof_catalog_category_transfers%ROWTYPE;
    v_existing proof_envelope_v1.proof_catalog_category_transfer_decisions%ROWTYPE;
    v_has_existing boolean := FALSE;
    v_current_authority proof_envelope_v1.proof_catalog_assignments%ROWTYPE;
    v_current_scope proof_envelope_v1.proof_catalog_scopes%ROWTYPE;
    v_existing_authority proof_envelope_v1.proof_catalog_assignments%ROWTYPE;
    v_existing_scope proof_envelope_v1.proof_catalog_scopes%ROWTYPE;
    v_actor_active boolean;
    v_existing_active boolean;
    v_side_category_id bigint;
    v_after_status text;
    v_event_action text;
    v_event_type text;
    v_audit_id bigint;
    v_locked_count integer;
BEGIN
    IF session_user<>'pinmarket_envelope_runtime' THEN
        RAISE EXCEPTION 'Runtime login required' USING ERRCODE='42501';
    END IF;
    IF p_outcome_ref IS NULL OR p_envelope_digest IS DISTINCT FROM sha256(p_envelope) THEN
        RAISE EXCEPTION 'invalid signed command transaction context' USING ERRCODE='22023';
    END IF;
    v:=proof_envelope_v1.verify_and_parse(p_envelope,p_signature);
    p:=proof_envelope_v1.parse_category_transfer_decision_payload_v1(v.payload);
    v_side_category_id:=CASE p.side WHEN 'SOURCE' THEN p.source_category_id ELSE p.target_category_id END;
    IF v.operation_code<>8 OR v.actor_type<>1 OR NOT v.target_present
       OR v.target_type<>3 OR v.scope_type<>2 OR v.payload_schema_version<>1
       OR v.target_id<>p.product_id OR v.scope_id<>v_side_category_id
       OR p_outcome_ref<>v.command_id THEN
        RAISE EXCEPTION 'unsupported signed Category transfer decision command shape' USING ERRCODE='22023';
    END IF;

    PERFORM id FROM proof_envelope_v1.proof_catalog_categories
     WHERE id IN (p.source_category_id,p.target_category_id)
     ORDER BY id FOR UPDATE;
    GET DIAGNOSTICS v_locked_count=ROW_COUNT;
    IF v_locked_count<>2 THEN
        RAISE EXCEPTION 'Category transfer endpoint does not exist' USING ERRCODE='23503';
    END IF;
    IF EXISTS (
        SELECT 1 FROM proof_envelope_v1.proof_catalog_categories c
         WHERE c.has_current_published_revision
           AND (NOT c.has_published_revision OR NOT c.current_pointer_valid)
    ) OR EXISTS (
        SELECT 1 FROM proof_envelope_v1.proof_catalog_categories c
         WHERE NOT c.has_current_published_revision AND c.has_published_revision
    ) THEN
        RAISE EXCEPTION 'Category publication pointers are malformed' USING ERRCODE='23514';
    END IF;
    IF NOT EXISTS (
        SELECT 1 FROM proof_envelope_v1.proof_catalog_categories
         WHERE id=p.target_category_id AND has_current_published_revision
           AND current_pointer_valid AND is_published_leaf
    ) THEN
        RAISE EXCEPTION 'Category transfer target is no longer a current published leaf' USING ERRCODE='23514';
    END IF;
    IF EXISTS (
        SELECT 1 FROM proof_envelope_v1.proof_catalog_categories
         WHERE id=p.source_category_id AND has_current_published_revision
           AND NOT is_published_leaf
    ) THEN
        RAISE EXCEPTION 'Category transfer source is no longer a current published leaf' USING ERRCODE='23514';
    END IF;

    SELECT category_id INTO v_product_category_id
      FROM proof_envelope_v1.proof_catalog_products WHERE id=p.product_id FOR UPDATE;
    IF NOT FOUND OR v_product_category_id IS DISTINCT FROM p.source_category_id THEN
        RAISE EXCEPTION 'Product no longer belongs to the expected source Category' USING ERRCODE='40001';
    END IF;
    SELECT * INTO v_transfer
      FROM proof_envelope_v1.proof_catalog_category_transfers
     WHERE id=p.transfer_id FOR UPDATE;
    IF NOT FOUND OR v_transfer.product_id IS DISTINCT FROM p.product_id
       OR v_transfer.source_category_id IS DISTINCT FROM p.source_category_id
       OR v_transfer.target_category_id IS DISTINCT FROM p.target_category_id
       OR v_transfer.status IS DISTINCT FROM 'SUBMITTED'
       OR v_transfer.decided_at IS NOT NULL OR v_transfer.committed_at IS NOT NULL
       OR v.actor_id=v_transfer.submitted_by_id THEN
        RAISE EXCEPTION 'Category transfer request is stale or reviewer is the submitter' USING ERRCODE='40001';
    END IF;

    SELECT * INTO v_existing
      FROM proof_envelope_v1.proof_catalog_category_transfer_decisions
     WHERE transfer_id=p.transfer_id FOR SHARE;
    v_has_existing:=FOUND;
    IF v_has_existing AND (v_existing.side=p.side OR v_existing.reviewer_id=v.actor_id) THEN
        RAISE EXCEPTION 'Category transfer side or reviewer already has a decision' USING ERRCODE='23505';
    END IF;

    PERFORM a.id
      FROM proof_envelope_v1.proof_catalog_assignments a
     WHERE a.id=p.authority_assignment_id
        OR (v_has_existing AND a.id=v_existing.authority_assignment_id)
     ORDER BY a.id FOR SHARE OF a;
    PERFORM u.id
      FROM proof_envelope_v1.proof_catalog_users u
     WHERE u.id=v.actor_id OR (v_has_existing AND u.id=v_existing.reviewer_id)
     ORDER BY u.id FOR SHARE OF u;

    SELECT * INTO v_current_authority
      FROM proof_envelope_v1.proof_catalog_assignments
     WHERE id=p.authority_assignment_id;
    SELECT * INTO v_current_scope
      FROM proof_envelope_v1.proof_catalog_scopes
     WHERE id=v_current_authority.scope_id;
    SELECT is_active INTO v_actor_active
      FROM proof_envelope_v1.proof_catalog_users WHERE id=v.actor_id;
    IF v_current_authority.user_id IS DISTINCT FROM v.actor_id
       OR v_current_authority.role IS DISTINCT FROM 'CATALOG_ADMIN'
       OR v_current_authority.is_active IS NOT TRUE
       OR v_current_authority.scope_id IS DISTINCT FROM p.authority_scope_id
       OR v_current_scope.scope_type IS DISTINCT FROM 'CATEGORY'
       OR v_current_scope.category_id IS DISTINCT FROM v_side_category_id
       OR v_actor_active IS NOT TRUE
       OR NOT EXISTS (
           SELECT 1 FROM proof_envelope_v1.proof_catalog_role_permissions
            WHERE role='CATALOG_ADMIN' AND permission_code='catalog.permission_manage'
       ) THEN
        RAISE EXCEPTION 'Reviewer lacks exact active side-specific CATALOG_ADMIN authority' USING ERRCODE='42501';
    END IF;

    IF p.decision='APPROVE' AND v_has_existing THEN
        SELECT * INTO v_existing_authority
          FROM proof_envelope_v1.proof_catalog_assignments
         WHERE id=v_existing.authority_assignment_id;
        SELECT * INTO v_existing_scope
          FROM proof_envelope_v1.proof_catalog_scopes
         WHERE id=v_existing_authority.scope_id;
        SELECT is_active INTO v_existing_active
          FROM proof_envelope_v1.proof_catalog_users WHERE id=v_existing.reviewer_id;
        IF v_existing.decision IS DISTINCT FROM 'APPROVE'
           OR v_existing.reviewer_id=v.actor_id
           OR v_existing.reviewer_id=v_transfer.submitted_by_id
           OR v_existing_authority.user_id IS DISTINCT FROM v_existing.reviewer_id
           OR v_existing_authority.role IS DISTINCT FROM 'CATALOG_ADMIN'
           OR v_existing_authority.is_active IS NOT TRUE
           OR v_existing_authority.scope_id IS DISTINCT FROM v_existing.authority_scope_id
           OR v_existing_scope.scope_type IS DISTINCT FROM 'CATEGORY'
           OR v_existing_scope.category_id IS DISTINCT FROM
                (CASE v_existing.side WHEN 'SOURCE' THEN p.source_category_id ELSE p.target_category_id END)
           OR v_existing_active IS NOT TRUE THEN
            RAISE EXCEPTION 'First Category transfer approval authority was revoked or is invalid' USING ERRCODE='42501';
        END IF;
    END IF;

    INSERT INTO proof_envelope_v1.proof_catalog_category_transfer_decisions(
        id,transfer_id,side,decision,reviewer_id,authority_assignment_id,authority_scope_id,comment
    ) VALUES (
        p.decision_id,p.transfer_id,p.side,p.decision,v.actor_id,
        p.authority_assignment_id,p.authority_scope_id,p.comment
    );

    IF p.decision='REJECT' THEN
        UPDATE proof_envelope_v1.proof_catalog_category_transfers
           SET status='REJECTED',decided_at=clock_timestamp()
         WHERE id=p.transfer_id AND status='SUBMITTED';
        v_after_status:='REJECTED';
        v_event_action:='PRODUCT_CATEGORY_TRANSFER_REJECTED';
        v_event_type:='catalog.product_category_transfer.rejected.v1';
    ELSIF v_has_existing THEN
        UPDATE proof_envelope_v1.proof_catalog_category_transfers
           SET status='APPROVED',decided_at=clock_timestamp()
         WHERE id=p.transfer_id AND status='SUBMITTED';
        v_after_status:='APPROVED';
        IF p.side='SOURCE' THEN
            v_event_action:='PRODUCT_CATEGORY_TRANSFER_SOURCE_APPROVED';
            v_event_type:='catalog.product_category_transfer.source_approved.v1';
        ELSE
            v_event_action:='PRODUCT_CATEGORY_TRANSFER_TARGET_APPROVED';
            v_event_type:='catalog.product_category_transfer.target_approved.v1';
        END IF;
    ELSE
        v_after_status:='SUBMITTED';
        IF p.side='SOURCE' THEN
            v_event_action:='PRODUCT_CATEGORY_TRANSFER_SOURCE_APPROVED';
            v_event_type:='catalog.product_category_transfer.source_approved.v1';
        ELSE
            v_event_action:='PRODUCT_CATEGORY_TRANSFER_TARGET_APPROVED';
            v_event_type:='catalog.product_category_transfer.target_approved.v1';
        END IF;
    END IF;

    v_audit_id:=proof_envelope_v1.append_category_transfer_event(
        v.command_id,v.actor_id,v_event_action,v_event_type,p.transfer_id,
        jsonb_build_object('status','SUBMITTED'),
        jsonb_build_object('status',v_after_status,'decision_side',p.side),
        p.comment,p.correlation_id,
        jsonb_build_object(
            'transfer_request_id',p.transfer_id,'product_id',p.product_id,
            'source_category_id',p.source_category_id,'target_category_id',p.target_category_id,
            'decision_id',p.decision_id,'reviewer_user_id',v.actor_id,
            'authority_assignment_id',p.authority_assignment_id,
            'authority_scope_id',p.authority_scope_id,'decision_side',p.side
        )
    );
END
$fn$;
ALTER FUNCTION proof_envelope_v1.apply_signed_category_transfer_decision_command(bytea,bytea,uuid,bytea)
    OWNER TO pinmarket_envelope_verifier;
REVOKE ALL ON FUNCTION proof_envelope_v1.apply_signed_category_transfer_decision_command(bytea,bytea,uuid,bytea)
    FROM PUBLIC;
GRANT EXECUTE ON FUNCTION proof_envelope_v1.apply_signed_category_transfer_decision_command(bytea,bytea,uuid,bytea)
    TO pinmarket_envelope_verifier;

-- The verifier owns protected domain rows. Runtime receives SELECT only,
-- sequence reservation, and EXECUTE on the single fixed consume API.
DO $proof$
DECLARE
    v_table text;
BEGIN
    FOREACH v_table IN ARRAY ARRAY[
        'proof_envelope_v1.proof_catalog_categories',
        'proof_envelope_v1.proof_catalog_products',
        'proof_envelope_v1.proof_catalog_category_transfers',
        'proof_envelope_v1.proof_catalog_category_transfer_decisions',
        'proof_envelope_v1.proof_catalog_category_assignments'
    ] LOOP
        IF NOT has_table_privilege('pinmarket_envelope_runtime',v_table,'SELECT') THEN
            RAISE EXCEPTION 'Runtime lacks required read-only domain access to %',v_table;
        END IF;
        IF has_table_privilege('pinmarket_envelope_runtime',v_table,'INSERT')
           OR has_table_privilege('pinmarket_envelope_runtime',v_table,'UPDATE')
           OR has_table_privilege('pinmarket_envelope_runtime',v_table,'DELETE')
           OR has_table_privilege('pinmarket_envelope_runtime',v_table,'TRUNCATE') THEN
            RAISE EXCEPTION 'Runtime has direct DML on protected domain table %',v_table;
        END IF;
    END LOOP;
    IF has_table_privilege('pinmarket_envelope_runtime',
           'proof_envelope_v1.command_ledger','SELECT')
       OR has_table_privilege('pinmarket_envelope_runtime',
           'proof_envelope_v1.nonce_ledger','SELECT')
       OR has_table_privilege('pinmarket_envelope_runtime',
           'proof_envelope_v1.command_outcomes','SELECT')
       OR has_table_privilege('pinmarket_envelope_runtime',
           'proof_envelope_v1.proof_catalog_audit_events','SELECT')
       OR has_table_privilege('pinmarket_envelope_runtime',
           'proof_envelope_v1.proof_catalog_outbox_events','SELECT') THEN
        RAISE EXCEPTION 'Runtime can inspect verifier internals or Audit/Outbox tables';
    END IF;
    IF NOT has_function_privilege('pinmarket_envelope_runtime',
           'proof_envelope_v1.consume_signed_command(bytea,bytea)','EXECUTE') THEN
        RAISE EXCEPTION 'Runtime cannot execute the fixed signed-command API';
    END IF;
    IF has_function_privilege('pinmarket_envelope_runtime',
           'proof_envelope_v1.apply_signed_category_transfer_submit_command(bytea,bytea,uuid,bytea)','EXECUTE')
       OR has_function_privilege('pinmarket_envelope_runtime',
           'proof_envelope_v1.apply_signed_category_transfer_decision_command(bytea,bytea,uuid,bytea)','EXECUTE')
       OR has_function_privilege('pinmarket_envelope_runtime',
           'proof_envelope_v1.append_category_transfer_event(uuid,bigint,text,text,bigint,jsonb,jsonb,text,uuid,jsonb)','EXECUTE') THEN
        RAISE EXCEPTION 'Runtime can invoke internal Category transfer helpers';
    END IF;
END
$proof$;
