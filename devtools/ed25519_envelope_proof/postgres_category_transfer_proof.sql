-- Disposable signed Product Category transfer proof.
-- Run only in the isolated PostgreSQL 18 / pgsodium CI database, after
-- replay, Catalog authorization, and signed role-mutation provisioning.

CREATE TABLE proof_envelope_v1.proof_catalog_categories (
    id bigint PRIMARY KEY CHECK (id > 0),
    has_published_revision boolean NOT NULL,
    has_current_published_revision boolean NOT NULL,
    current_pointer_valid boolean NOT NULL,
    is_published_leaf boolean NOT NULL,
    CHECK (NOT has_current_published_revision OR has_published_revision),
    CHECK (NOT has_current_published_revision OR current_pointer_valid)
);
ALTER TABLE proof_envelope_v1.proof_catalog_categories OWNER TO pinmarket_envelope_verifier;

CREATE TABLE proof_envelope_v1.proof_catalog_products (
    id bigint PRIMARY KEY CHECK (id > 0),
    category_id bigint NOT NULL REFERENCES proof_envelope_v1.proof_catalog_categories(id)
);
ALTER TABLE proof_envelope_v1.proof_catalog_products OWNER TO pinmarket_envelope_verifier;

CREATE TABLE proof_envelope_v1.proof_catalog_category_transfers (
    id bigint PRIMARY KEY CHECK (id > 0),
    product_id bigint NOT NULL REFERENCES proof_envelope_v1.proof_catalog_products(id),
    source_category_id bigint NOT NULL REFERENCES proof_envelope_v1.proof_catalog_categories(id),
    target_category_id bigint NOT NULL REFERENCES proof_envelope_v1.proof_catalog_categories(id),
    submitted_by_id bigint NOT NULL REFERENCES proof_envelope_v1.proof_catalog_users(id),
    reason text NOT NULL,
    status text NOT NULL CHECK (status IN ('SUBMITTED','APPROVED','REJECTED','COMMITTED')),
    committed_at timestamptz,
    CHECK (source_category_id <> target_category_id),
    CHECK ((status = 'COMMITTED') = (committed_at IS NOT NULL))
);
ALTER TABLE proof_envelope_v1.proof_catalog_category_transfers OWNER TO pinmarket_envelope_verifier;

CREATE TABLE proof_envelope_v1.proof_catalog_category_transfer_decisions (
    id bigint PRIMARY KEY CHECK (id > 0),
    transfer_id bigint NOT NULL REFERENCES proof_envelope_v1.proof_catalog_category_transfers(id),
    side text NOT NULL CHECK (side IN ('SOURCE','TARGET')),
    decision text NOT NULL CHECK (decision IN ('APPROVE','REJECT')),
    reviewer_id bigint NOT NULL REFERENCES proof_envelope_v1.proof_catalog_users(id),
    authority_assignment_id bigint NOT NULL REFERENCES proof_envelope_v1.proof_catalog_assignments(id),
    authority_scope_id bigint NOT NULL REFERENCES proof_envelope_v1.proof_catalog_scopes(id),
    UNIQUE (transfer_id, side),
    UNIQUE (transfer_id, reviewer_id)
);
ALTER TABLE proof_envelope_v1.proof_catalog_category_transfer_decisions OWNER TO pinmarket_envelope_verifier;

CREATE TABLE proof_envelope_v1.proof_catalog_category_assignments (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    product_id bigint NOT NULL REFERENCES proof_envelope_v1.proof_catalog_products(id),
    category_id bigint NOT NULL REFERENCES proof_envelope_v1.proof_catalog_categories(id),
    previous_category_id bigint NOT NULL REFERENCES proof_envelope_v1.proof_catalog_categories(id),
    assignment_type text NOT NULL CHECK (assignment_type='TRANSFER'),
    transfer_id bigint NOT NULL UNIQUE REFERENCES proof_envelope_v1.proof_catalog_category_transfers(id),
    assigned_by_id bigint NOT NULL REFERENCES proof_envelope_v1.proof_catalog_users(id),
    event_id uuid NOT NULL UNIQUE,
    created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    CHECK (category_id <> previous_category_id)
);
ALTER TABLE proof_envelope_v1.proof_catalog_category_assignments OWNER TO pinmarket_envelope_verifier;

CREATE FUNCTION proof_envelope_v1.reject_category_assignment_history_mutation()
RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog, proof_envelope_v1, pg_temp
AS $fn$
BEGIN
    RAISE EXCEPTION 'Product Category assignment history is append-only';
END
$fn$;
ALTER FUNCTION proof_envelope_v1.reject_category_assignment_history_mutation()
    OWNER TO pinmarket_envelope_verifier;
REVOKE ALL ON FUNCTION proof_envelope_v1.reject_category_assignment_history_mutation() FROM PUBLIC;
CREATE TRIGGER proof_category_assignment_history_append_only
BEFORE UPDATE OR DELETE ON proof_envelope_v1.proof_catalog_category_assignments
FOR EACH ROW EXECUTE FUNCTION proof_envelope_v1.reject_category_assignment_history_mutation();

-- The proof's shared Audit/Outbox tables now admit the Product aggregate as
-- well as the previously proven CatalogScope aggregate.
ALTER TABLE proof_envelope_v1.proof_catalog_audit_events
    DROP CONSTRAINT IF EXISTS proof_catalog_audit_events_action_check,
    DROP CONSTRAINT IF EXISTS proof_catalog_audit_events_entity_type_check,
    DROP CONSTRAINT IF EXISTS proof_catalog_audit_events_entity_id_fkey;
ALTER TABLE proof_envelope_v1.proof_catalog_audit_events
    ADD CONSTRAINT proof_catalog_audit_events_action_check
        CHECK (action IN ('CATALOG_ROLE_GRANTED','CATALOG_ROLE_REVOKED','PRODUCT_CATEGORY_TRANSFER_COMMITTED')),
    ADD CONSTRAINT proof_catalog_audit_events_entity_type_check
        CHECK (entity_type IN ('catalog.catalogscope','catalog.productcategorytransfer')),
    ADD CONSTRAINT proof_catalog_audit_events_entity_id_positive
        CHECK (entity_id > 0);

ALTER TABLE proof_envelope_v1.proof_catalog_outbox_events
    DROP CONSTRAINT IF EXISTS proof_catalog_outbox_events_event_type_check,
    DROP CONSTRAINT IF EXISTS proof_catalog_outbox_events_aggregate_type_check,
    DROP CONSTRAINT IF EXISTS proof_catalog_outbox_events_aggregate_id_fkey;
ALTER TABLE proof_envelope_v1.proof_catalog_outbox_events
    ADD CONSTRAINT proof_catalog_outbox_events_event_type_check
        CHECK (event_type IN ('catalog.governance.role_granted.v1',
                              'catalog.governance.role_revoked.v1',
                              'catalog.product_category_transfer.committed.v1')),
    ADD CONSTRAINT proof_catalog_outbox_events_aggregate_type_check
        CHECK (aggregate_type IN ('catalog.catalogscope','catalog.productcategorytransfer')),
    ADD CONSTRAINT proof_catalog_outbox_events_aggregate_id_positive
        CHECK (aggregate_id > 0);

-- Synthetic identities and authority evidence. Category 10 is deliberately
-- draft-only to prove the current policy permits it as a source, never as target.
INSERT INTO proof_envelope_v1.proof_catalog_users(id, is_active) VALUES
    (700, TRUE), (701, TRUE), (702, FALSE), (703, TRUE), (204, TRUE);

INSERT INTO proof_envelope_v1.proof_catalog_scopes
    (id, scope_type, target_type, target_id, category_id)
VALUES
    (30, 'CATEGORY', 'CATEGORY', 21, 21);

INSERT INTO proof_envelope_v1.proof_catalog_assignments
    (id, user_id, role, scope_id, is_active, created_by_id)
VALUES
    (603, 201, 'CATALOG_EDITOR', 10, TRUE, 201),
    (7001, 700, 'CATALOG_ADMIN', 10, TRUE, 201),
    (7002, 701, 'CATALOG_ADMIN', 20, TRUE, 201),
    (7003, 701, 'CATALOG_ADMIN', 30, TRUE, 201),
    (7004, 702, 'CATALOG_ADMIN', 10, TRUE, 201),
    (7005, 703, 'CATALOG_ADMIN', 10, TRUE, 201),
    (604, 204, 'CATALOG_EDITOR', 10, TRUE, 204);

INSERT INTO proof_envelope_v1.proof_catalog_categories
    (id, has_published_revision, has_current_published_revision, current_pointer_valid, is_published_leaf)
VALUES
    (10, FALSE, FALSE, TRUE, FALSE),
    (20, TRUE, TRUE, TRUE, TRUE),
    (21, TRUE, TRUE, TRUE, FALSE);

INSERT INTO proof_envelope_v1.proof_catalog_products(id, category_id) VALUES
    (202,10),(203,10),(204,20),(205,20),(206,10),
    (210,10),(211,10),(212,10),(213,10),(214,10),
    (215,10),(216,10),(217,10),(218,10),(220,10),(223,10),
    (230,10),(231,10),(232,10),(233,10);

INSERT INTO proof_envelope_v1.proof_catalog_category_transfers
    (id, product_id, source_category_id, target_category_id, submitted_by_id, reason, status)
VALUES
    (101,202,10,20,201,'Move product to target','APPROVED'),
    (102,203,10,20,201,'Unapproved request','SUBMITTED'),
    (103,223,10,21,201,'Move to nonleaf','APPROVED'),
    (104,204,20,10,201,'Move to draft-only target','APPROVED'),
    (105,205,10,20,201,'Stale source request','APPROVED'),
    (106,206,10,20,201,'Wrong authority evidence','APPROVED'),
    (110,210,10,20,201,'FAIL_AFTER_PRODUCT_UPDATE','APPROVED'),
    (111,211,10,20,201,'FAIL_AFTER_HISTORY_INSERT','APPROVED'),
    (112,212,10,20,201,'FAIL_AFTER_TRANSFER_UPDATE','APPROVED'),
    (113,213,10,20,201,'FAIL_AFTER_AUDIT_INSERT','APPROVED'),
    (114,214,10,20,201,'FAIL_AFTER_OUTBOX_INSERT','APPROVED'),
    (115,215,10,20,201,'Revoked authority request','APPROVED'),
    (116,216,10,20,201,'Inactive reviewer request','APPROVED'),
    (117,217,10,20,201,'Permission revoked request','APPROVED'),
    (118,218,10,20,204,'Submitter authority revoked request','APPROVED'),
    (120,220,10,20,201,'Concurrent transfer request','APPROVED');

-- SOURCE and TARGET decisions use different active reviewer identities.
INSERT INTO proof_envelope_v1.proof_catalog_category_transfer_decisions
    (id,transfer_id,side,decision,reviewer_id,authority_assignment_id,authority_scope_id)
VALUES
    (301,101,'SOURCE','APPROVE',700,7001,10),(302,101,'TARGET','APPROVE',701,7002,20),
    (303,102,'SOURCE','APPROVE',700,7001,10),(304,102,'TARGET','APPROVE',701,7002,20),
    (305,103,'SOURCE','APPROVE',700,7001,10),(306,103,'TARGET','APPROVE',701,7003,30),
    (307,104,'SOURCE','APPROVE',701,7002,20),(308,104,'TARGET','APPROVE',700,7001,10),
    (309,105,'SOURCE','APPROVE',700,7001,10),(310,105,'TARGET','APPROVE',701,7002,20),
    (311,106,'SOURCE','APPROVE',700,7001,10),(312,106,'TARGET','APPROVE',701,7002,20),
    (320,110,'SOURCE','APPROVE',700,7001,10),(321,110,'TARGET','APPROVE',701,7002,20),
    (322,111,'SOURCE','APPROVE',700,7001,10),(323,111,'TARGET','APPROVE',701,7002,20),
    (324,112,'SOURCE','APPROVE',700,7001,10),(325,112,'TARGET','APPROVE',701,7002,20),
    (326,113,'SOURCE','APPROVE',700,7001,10),(327,113,'TARGET','APPROVE',701,7002,20),
    (328,114,'SOURCE','APPROVE',700,7001,10),(329,114,'TARGET','APPROVE',701,7002,20),
    (330,115,'SOURCE','APPROVE',700,7001,10),(331,115,'TARGET','APPROVE',701,7002,20),
    (332,116,'SOURCE','APPROVE',702,7004,10),(333,116,'TARGET','APPROVE',701,7002,20),
    (334,117,'SOURCE','APPROVE',703,7005,10),(335,117,'TARGET','APPROVE',701,7002,20),
    (336,118,'SOURCE','APPROVE',700,7001,10),(337,118,'TARGET','APPROVE',701,7002,20),
    (340,120,'SOURCE','APPROVE',700,7001,10),(341,120,'TARGET','APPROVE',701,7002,20);

CREATE FUNCTION proof_envelope_v1.validate_signed_category_transfer_command(
    p_envelope bytea, p_signature bytea
)
RETURNS boolean LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog, proof_envelope_v1, pg_temp
AS $fn$
DECLARE
    v proof_envelope_v1.parsed_envelope;
    p proof_envelope_v1.category_transfer_apply_payload_v1;
    v_product_category_id bigint;
    v_transfer proof_envelope_v1.proof_catalog_category_transfers%ROWTYPE;
    v_source_decision proof_envelope_v1.proof_catalog_category_transfer_decisions%ROWTYPE;
    v_target_decision proof_envelope_v1.proof_catalog_category_transfer_decisions%ROWTYPE;
    v_source_authority proof_envelope_v1.proof_catalog_assignments%ROWTYPE;
    v_target_authority proof_envelope_v1.proof_catalog_assignments%ROWTYPE;
    v_source_scope proof_envelope_v1.proof_catalog_scopes%ROWTYPE;
    v_target_scope proof_envelope_v1.proof_catalog_scopes%ROWTYPE;
    v_source_active boolean;
    v_target_active boolean;
    v_actor_active boolean;
BEGIN
    IF session_user <> 'pinmarket_envelope_runtime' THEN
        RAISE EXCEPTION 'Runtime login required' USING ERRCODE = '42501';
    END IF;
    v := proof_envelope_v1.verify_and_parse(p_envelope,p_signature);
    IF v.operation_code <> 6 OR v.actor_type <> 1 OR NOT v.target_present
       OR v.target_type <> 3 OR v.scope_type <> 2 OR v.payload_schema_version <> 1 THEN
        RAISE EXCEPTION 'unsupported signed Category transfer command shape' USING ERRCODE = '22023';
    END IF;
    p := proof_envelope_v1.parse_category_transfer_apply_payload_v1(v.payload);
    IF v.target_id <> p.product_id OR v.scope_id <> p.source_category_id THEN
        RAISE EXCEPTION 'envelope target/scope differs from signed Category transfer payload'
            USING ERRCODE = '22023';
    END IF;

    -- The verifier has already locked the signing-key row. Domain lock order:
    -- Category identities (ascending) -> Product -> transfer -> decisions
    -- -> authority Assignments (ascending) -> User rows (ascending).
    PERFORM id
      FROM proof_envelope_v1.proof_catalog_categories
     WHERE id IN (p.source_category_id,p.target_category_id)
     ORDER BY id FOR UPDATE;
    IF (SELECT count(*) FROM proof_envelope_v1.proof_catalog_categories
         WHERE id IN (p.source_category_id,p.target_category_id)) <> 2 THEN
        RAISE EXCEPTION 'source or target Category identity is missing' USING ERRCODE = '22023';
    END IF;

    IF EXISTS (
        SELECT 1 FROM proof_envelope_v1.proof_catalog_categories c
         WHERE (c.has_current_published_revision AND NOT c.current_pointer_valid)
            OR (c.has_published_revision AND NOT c.has_current_published_revision)
    ) THEN
        RAISE EXCEPTION 'Category published-pointer state is malformed' USING ERRCODE = '40001';
    END IF;
    IF EXISTS (
        SELECT 1 FROM proof_envelope_v1.proof_catalog_categories
         WHERE id=p.target_category_id
           AND (NOT has_current_published_revision OR NOT current_pointer_valid OR NOT is_published_leaf)
    ) THEN
        RAISE EXCEPTION 'target Category is not a valid current published leaf' USING ERRCODE = '22023';
    END IF;
    IF EXISTS (
        SELECT 1 FROM proof_envelope_v1.proof_catalog_categories
         WHERE id=p.source_category_id AND has_current_published_revision
           AND (NOT current_pointer_valid OR NOT is_published_leaf)
    ) THEN
        RAISE EXCEPTION 'published source Category is not a valid eligible leaf' USING ERRCODE = '22023';
    END IF;

    SELECT category_id INTO v_product_category_id
      FROM proof_envelope_v1.proof_catalog_products
     WHERE id=p.product_id FOR UPDATE;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'Product identity does not exist' USING ERRCODE = '22023';
    END IF;

    SELECT * INTO v_transfer
      FROM proof_envelope_v1.proof_catalog_category_transfers
     WHERE id=p.transfer_id FOR UPDATE;
    IF NOT FOUND OR v_transfer.status <> 'APPROVED' OR v_transfer.committed_at IS NOT NULL THEN
        RAISE EXCEPTION 'Category transfer is not approved or is already committed' USING ERRCODE = '40001';
    END IF;
    IF v_transfer.product_id <> p.product_id
       OR v_transfer.source_category_id <> p.source_category_id
       OR v_transfer.target_category_id <> p.target_category_id
       OR v_transfer.submitted_by_id <> v.actor_id
       OR v_transfer.reason <> p.reason THEN
        RAISE EXCEPTION 'signed Category transfer does not match immutable request evidence'
            USING ERRCODE = '22023';
    END IF;
    IF v_product_category_id <> p.source_category_id THEN
        RAISE EXCEPTION 'Product source Category is stale' USING ERRCODE = '40001';
    END IF;

    PERFORM id
      FROM proof_envelope_v1.proof_catalog_category_transfer_decisions
     WHERE id IN (p.source_decision_id,p.target_decision_id)
     ORDER BY id FOR SHARE;
    SELECT * INTO v_source_decision
      FROM proof_envelope_v1.proof_catalog_category_transfer_decisions
     WHERE id=p.source_decision_id;
    SELECT * INTO v_target_decision
      FROM proof_envelope_v1.proof_catalog_category_transfer_decisions
     WHERE id=p.target_decision_id;
    IF v_source_decision.id IS NULL OR v_target_decision.id IS NULL
       OR v_source_decision.transfer_id <> p.transfer_id
       OR v_target_decision.transfer_id <> p.transfer_id
       OR v_source_decision.side <> 'SOURCE' OR v_target_decision.side <> 'TARGET'
       OR v_source_decision.decision <> 'APPROVE' OR v_target_decision.decision <> 'APPROVE'
       OR v_source_decision.reviewer_id = v_target_decision.reviewer_id
       OR v_source_decision.reviewer_id = v.actor_id
       OR v_target_decision.reviewer_id = v.actor_id
       OR v_source_decision.authority_assignment_id <> p.source_authority_assignment_id
       OR v_target_decision.authority_assignment_id <> p.target_authority_assignment_id THEN
        RAISE EXCEPTION 'exact independent SOURCE/TARGET approval evidence is invalid'
            USING ERRCODE = '42501';
    END IF;

    -- Lock both reviewer authorities and every active submitter assignment
    -- that currently grants source-scope edit_draft, in one stable PK order.
    -- This serializes final apply against both reviewer-authority and
    -- submitter-authority revocation.
    PERFORM a.id
      FROM proof_envelope_v1.proof_catalog_assignments a
      LEFT JOIN proof_envelope_v1.proof_catalog_scopes s ON s.id=a.scope_id
      LEFT JOIN proof_envelope_v1.proof_catalog_role_permissions rp
        ON rp.role=a.role AND rp.permission_code='catalog.edit_draft'
     WHERE a.id IN (p.source_authority_assignment_id,p.target_authority_assignment_id)
        OR (a.user_id=v.actor_id AND a.is_active AND rp.permission_code IS NOT NULL
            AND ((s.scope_type='CATEGORY' AND s.category_id=p.source_category_id)
                 OR s.scope_type='GLOBAL'))
     ORDER BY a.id FOR SHARE OF a;
    SELECT * INTO v_source_authority
      FROM proof_envelope_v1.proof_catalog_assignments
     WHERE id=p.source_authority_assignment_id;
    SELECT * INTO v_target_authority
      FROM proof_envelope_v1.proof_catalog_assignments
     WHERE id=p.target_authority_assignment_id;
    IF v_source_authority.id IS NULL OR v_target_authority.id IS NULL
       OR NOT v_source_authority.is_active OR NOT v_target_authority.is_active
       OR v_source_authority.role <> 'CATALOG_ADMIN'
       OR v_target_authority.role <> 'CATALOG_ADMIN'
       OR v_source_authority.user_id <> v_source_decision.reviewer_id
       OR v_target_authority.user_id <> v_target_decision.reviewer_id
       OR v_source_authority.scope_id <> v_source_decision.authority_scope_id
       OR v_target_authority.scope_id <> v_target_decision.authority_scope_id THEN
        RAISE EXCEPTION 'a side-specific authority Assignment is missing, revoked, or mismatched'
            USING ERRCODE = '42501';
    END IF;

    SELECT * INTO v_source_scope FROM proof_envelope_v1.proof_catalog_scopes
     WHERE id=v_source_authority.scope_id;
    SELECT * INTO v_target_scope FROM proof_envelope_v1.proof_catalog_scopes
     WHERE id=v_target_authority.scope_id;
    IF v_source_scope.scope_type <> 'CATEGORY'
       OR v_source_scope.category_id <> p.source_category_id
       OR v_target_scope.scope_type <> 'CATEGORY'
       OR v_target_scope.category_id <> p.target_category_id THEN
        RAISE EXCEPTION 'approval authority must be exact CATEGORY scope for its side'
            USING ERRCODE = '42501';
    END IF;

    PERFORM id
      FROM proof_envelope_v1.proof_catalog_users
     WHERE id IN (v.actor_id,v_source_decision.reviewer_id,v_target_decision.reviewer_id)
     ORDER BY id FOR SHARE;
    SELECT is_active INTO v_actor_active
      FROM proof_envelope_v1.proof_catalog_users WHERE id=v.actor_id;
    SELECT is_active INTO v_source_active
      FROM proof_envelope_v1.proof_catalog_users WHERE id=v_source_decision.reviewer_id;
    SELECT is_active INTO v_target_active
      FROM proof_envelope_v1.proof_catalog_users WHERE id=v_target_decision.reviewer_id;
    IF v_actor_active IS NOT TRUE OR v_source_active IS NOT TRUE OR v_target_active IS NOT TRUE THEN
        RAISE EXCEPTION 'submitter or one of the reviewers is inactive' USING ERRCODE = '42501';
    END IF;

    IF NOT EXISTS (
        SELECT 1
          FROM proof_envelope_v1.proof_catalog_assignments a
          JOIN proof_envelope_v1.proof_catalog_scopes s ON s.id=a.scope_id
          JOIN proof_envelope_v1.proof_catalog_role_permissions rp
            ON rp.role=a.role AND rp.permission_code='catalog.edit_draft'
         WHERE a.user_id=v.actor_id AND a.is_active
           AND ((s.scope_type='CATEGORY' AND s.category_id=p.source_category_id)
                OR s.scope_type='GLOBAL')
    ) THEN
        RAISE EXCEPTION 'submitter no longer has source-scope edit authority' USING ERRCODE = '42501';
    END IF;
    IF NOT EXISTS (
        SELECT 1 FROM proof_envelope_v1.proof_catalog_role_permissions
         WHERE role='CATALOG_ADMIN' AND permission_code='catalog.permission_manage'
    ) THEN
        RAISE EXCEPTION 'CATALOG_ADMIN permission_manage authority was revoked' USING ERRCODE = '42501';
    END IF;
    RETURN TRUE;
END
$fn$;
ALTER FUNCTION proof_envelope_v1.validate_signed_category_transfer_command(bytea,bytea)
    OWNER TO pinmarket_envelope_verifier;
ALTER FUNCTION proof_envelope_v1.validate_signed_category_transfer_command(bytea,bytea)
    SET search_path = pg_catalog, proof_envelope_v1, pg_temp;

CREATE FUNCTION proof_envelope_v1.apply_signed_category_transfer_command(
    p_envelope bytea, p_signature bytea, p_outcome_ref uuid, p_envelope_digest bytea
)
RETURNS void LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog, proof_envelope_v1, pg_temp
AS $fn$
DECLARE
    v proof_envelope_v1.parsed_envelope;
    p proof_envelope_v1.category_transfer_apply_payload_v1;
    v_reason text;
    v_source_reviewer_id bigint;
    v_target_reviewer_id bigint;
    v_audit_id bigint;
    v_assignment_history_id bigint;
BEGIN
    IF session_user <> 'pinmarket_envelope_runtime' THEN
        RAISE EXCEPTION 'Runtime login required' USING ERRCODE = '42501';
    END IF;
    IF p_outcome_ref IS NULL OR p_envelope_digest IS DISTINCT FROM sha256(p_envelope) THEN
        RAISE EXCEPTION 'invalid signed command transaction context' USING ERRCODE = '22023';
    END IF;
    PERFORM proof_envelope_v1.validate_signed_category_transfer_command(p_envelope,p_signature);
    v := proof_envelope_v1.verify_and_parse(p_envelope,p_signature);
    p := proof_envelope_v1.parse_category_transfer_apply_payload_v1(v.payload);
    IF p_outcome_ref <> v.command_id THEN
        RAISE EXCEPTION 'Category transfer event ID must equal signed command ID' USING ERRCODE = '22023';
    END IF;

    SELECT reason INTO v_reason
      FROM proof_envelope_v1.proof_catalog_category_transfers
     WHERE id=p.transfer_id;
    SELECT reviewer_id INTO v_source_reviewer_id
      FROM proof_envelope_v1.proof_catalog_category_transfer_decisions
     WHERE id=p.source_decision_id;
    SELECT reviewer_id INTO v_target_reviewer_id
      FROM proof_envelope_v1.proof_catalog_category_transfer_decisions
     WHERE id=p.target_decision_id;

    UPDATE proof_envelope_v1.proof_catalog_products
       SET category_id=p.target_category_id
     WHERE id=p.product_id AND category_id=p.source_category_id;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'Product Category changed before transfer apply' USING ERRCODE = '40001';
    END IF;
    IF v_reason='FAIL_AFTER_PRODUCT_UPDATE' THEN
        RAISE EXCEPTION 'injected failure after Product update' USING ERRCODE = 'P0001';
    END IF;

    INSERT INTO proof_envelope_v1.proof_catalog_category_assignments(
        product_id,category_id,previous_category_id,assignment_type,
        transfer_id,assigned_by_id,event_id
    ) VALUES (
        p.product_id,p.target_category_id,p.source_category_id,'TRANSFER',
        p.transfer_id,v.actor_id,p_outcome_ref
    ) RETURNING id INTO v_assignment_history_id;
    IF v_reason='FAIL_AFTER_HISTORY_INSERT' THEN
        RAISE EXCEPTION 'injected failure after assignment history insert' USING ERRCODE = 'P0001';
    END IF;

    UPDATE proof_envelope_v1.proof_catalog_category_transfers
       SET status='COMMITTED', committed_at=clock_timestamp()
     WHERE id=p.transfer_id AND status='APPROVED' AND committed_at IS NULL;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'transfer aggregate changed before commit' USING ERRCODE = '40001';
    END IF;
    IF v_reason='FAIL_AFTER_TRANSFER_UPDATE' THEN
        RAISE EXCEPTION 'injected failure after transfer state update' USING ERRCODE = 'P0001';
    END IF;

    INSERT INTO proof_envelope_v1.proof_catalog_audit_events(
        event_id,actor_id,action,entity_type,entity_id,before_state,after_state,reason,correlation_id
    ) VALUES (
        p_outcome_ref,v.actor_id,'PRODUCT_CATEGORY_TRANSFER_COMMITTED','catalog.productcategorytransfer',p.transfer_id,
        jsonb_build_object('status','APPROVED','product_category_id',p.source_category_id),
        jsonb_build_object('status','COMMITTED','product_category_id',p.target_category_id,
                           'assignment_history_id',v_assignment_history_id),
        v_reason,p.correlation_id
    ) RETURNING id INTO v_audit_id;
    IF v_reason='FAIL_AFTER_AUDIT_INSERT' THEN
        RAISE EXCEPTION 'injected failure after Audit append' USING ERRCODE = 'P0001';
    END IF;

    INSERT INTO proof_envelope_v1.proof_catalog_outbox_events(
        event_id,audit_event_id,event_type,aggregate_type,aggregate_id,payload
    ) VALUES (
        p_outcome_ref,v_audit_id,'catalog.product_category_transfer.committed.v1',
        'catalog.productcategorytransfer',p.transfer_id,
        jsonb_build_object(
            'event_id',p_outcome_ref,'event_type','catalog.product_category_transfer.committed.v1',
            'schema_version',1,'audit_event_id',v_audit_id,
            'action','PRODUCT_CATEGORY_TRANSFER_COMMITTED',
            'entity_type','catalog.productcategorytransfer','entity_id',p.transfer_id,
            'revision_type','','revision_id',NULL,'correlation_id',p.correlation_id,
            'data',jsonb_build_object(
                'transfer_request_id',p.transfer_id,'product_id',p.product_id,
                'source_category_id',p.source_category_id,'target_category_id',p.target_category_id,
                'source_decision_id',p.source_decision_id,'target_decision_id',p.target_decision_id,
                'source_authority_assignment_id',p.source_authority_assignment_id,
                'target_authority_assignment_id',p.target_authority_assignment_id,
                'submitter_user_id',v.actor_id,
                'assignment_history_id',v_assignment_history_id,
                'source_reviewer_user_id',v_source_reviewer_id,
                'target_reviewer_user_id',v_target_reviewer_id
            )
        )
    );
    IF v_reason='FAIL_AFTER_OUTBOX_INSERT' THEN
        RAISE EXCEPTION 'injected failure after Outbox append' USING ERRCODE = 'P0001';
    END IF;
END
$fn$;
ALTER FUNCTION proof_envelope_v1.apply_signed_category_transfer_command(bytea,bytea,uuid,bytea)
    OWNER TO pinmarket_envelope_verifier;
ALTER FUNCTION proof_envelope_v1.apply_signed_category_transfer_command(bytea,bytea,uuid,bytea)
    SET search_path = pg_catalog, proof_envelope_v1, pg_temp;

REVOKE ALL ON ALL TABLES IN SCHEMA proof_envelope_v1
    FROM PUBLIC, pinmarket_envelope_runtime;
REVOKE ALL ON FUNCTION proof_envelope_v1.validate_signed_category_transfer_command(bytea,bytea)
    FROM PUBLIC, pinmarket_envelope_runtime;
REVOKE ALL ON FUNCTION proof_envelope_v1.apply_signed_category_transfer_command(bytea,bytea,uuid,bytea)
    FROM PUBLIC, pinmarket_envelope_runtime;

DO $proof$
BEGIN
    IF has_table_privilege('pinmarket_envelope_runtime','proof_envelope_v1.proof_catalog_categories','SELECT')
       OR has_table_privilege('pinmarket_envelope_runtime','proof_envelope_v1.proof_catalog_products','SELECT')
       OR has_table_privilege('pinmarket_envelope_runtime','proof_envelope_v1.proof_catalog_category_transfers','SELECT')
       OR has_table_privilege('pinmarket_envelope_runtime','proof_envelope_v1.proof_catalog_category_transfer_decisions','SELECT')
       OR has_table_privilege('pinmarket_envelope_runtime','proof_envelope_v1.proof_catalog_category_assignments','SELECT')
       OR has_function_privilege('pinmarket_envelope_runtime','proof_envelope_v1.validate_signed_category_transfer_command(bytea,bytea)','EXECUTE')
       OR has_function_privilege('pinmarket_envelope_runtime','proof_envelope_v1.apply_signed_category_transfer_command(bytea,bytea,uuid,bytea)','EXECUTE')
       OR NOT has_function_privilege('pinmarket_envelope_runtime','proof_envelope_v1.consume_signed_command(bytea,bytea)','EXECUTE') THEN
        RAISE EXCEPTION 'Runtime Category transfer privilege boundary is incorrect';
    END IF;
END
$proof$;

SELECT 'PASS: disposable Category transfer domain, authority fixtures, and verifier-owned apply function provisioned.' AS result;
