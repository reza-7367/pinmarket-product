-- Owner-only assertions for the disposable signed Category transfer lifecycle proof.
DO $proof$
DECLARE
    v_committed integer;
    v_history integer;
    v_audit integer;
    v_outbox integer;
BEGIN
    SELECT count(*) INTO v_committed
      FROM proof_envelope_v1.proof_catalog_category_transfers
     WHERE status='COMMITTED' AND id IN (101,120,130);
    IF v_committed<>3 THEN
        RAISE EXCEPTION 'expected three committed Category transfers, got %',v_committed;
    END IF;

    IF EXISTS (
        SELECT 1 FROM proof_envelope_v1.proof_catalog_products
         WHERE category_id<>CASE WHEN id IN (202,220,230,204,205) THEN 20 ELSE 10 END
    ) THEN
        RAISE EXCEPTION 'unexpected Product Category mutation or partial rollback';
    END IF;

    SELECT count(*) INTO v_history
      FROM proof_envelope_v1.proof_catalog_category_assignments;
    IF v_history<>3 THEN RAISE EXCEPTION 'expected three assignment history rows, got %',v_history; END IF;
    IF EXISTS (
        SELECT 1 FROM proof_envelope_v1.proof_catalog_category_assignments
         WHERE assignment_type<>'TRANSFER' OR assigned_by_id IS NULL
            OR transfer_id NOT IN (101,120,130)
    ) THEN
        RAISE EXCEPTION 'Category assignment history does not match the TRANSFER shape';
    END IF;
    IF EXISTS (
        SELECT 1 FROM proof_envelope_v1.proof_catalog_category_assignments h
        LEFT JOIN proof_envelope_v1.command_outcomes c
          ON c.outcome_ref=h.event_id AND c.operation_code=6
        WHERE c.command_id IS NULL OR h.event_id<>c.command_id
    ) THEN
        RAISE EXCEPTION 'Category assignment history is not bound to signed apply command outcome';
    END IF;
    IF EXISTS (
        SELECT 1
          FROM proof_envelope_v1.proof_catalog_category_assignments h
          JOIN proof_envelope_v1.proof_catalog_outbox_events o ON o.event_id=h.event_id
         WHERE o.payload->'data'->>'assignment_history_id'<>h.id::text
            OR o.payload->'data'->>'transfer_request_id'<>h.transfer_id::text
            OR o.payload->'data'->>'source_reviewer_user_id' IS NULL
            OR o.payload->'data'->>'target_reviewer_user_id' IS NULL
            OR o.payload->'data'->>'source_authority_assignment_id' IS NULL
            OR o.payload->'data'->>'target_authority_assignment_id' IS NULL
            OR o.payload->'data'->>'submitter_user_id' IS NULL
    ) THEN
        RAISE EXCEPTION 'Committed transfer Outbox payload differs from the closed event registry';
    END IF;

    SELECT count(*) INTO v_audit
      FROM proof_envelope_v1.proof_catalog_audit_events
     WHERE action IN (
        'PRODUCT_CATEGORY_TRANSFER_SUBMITTED',
        'PRODUCT_CATEGORY_TRANSFER_SOURCE_APPROVED',
        'PRODUCT_CATEGORY_TRANSFER_TARGET_APPROVED',
        'PRODUCT_CATEGORY_TRANSFER_REJECTED',
        'PRODUCT_CATEGORY_TRANSFER_COMMITTED'
     );
    SELECT count(*) INTO v_outbox
      FROM proof_envelope_v1.proof_catalog_outbox_events
     WHERE event_type IN (
        'catalog.product_category_transfer.submitted.v1',
        'catalog.product_category_transfer.source_approved.v1',
        'catalog.product_category_transfer.target_approved.v1',
        'catalog.product_category_transfer.rejected.v1',
        'catalog.product_category_transfer.committed.v1'
     );
    IF v_audit<>10 OR v_outbox<>10 THEN
        RAISE EXCEPTION 'expected ten Category lifecycle Audit/Outbox pairs, got %, %',v_audit,v_outbox;
    END IF;

    IF EXISTS (
        SELECT 1
          FROM proof_envelope_v1.proof_catalog_audit_events a
          JOIN proof_envelope_v1.proof_catalog_outbox_events o ON o.event_id=a.event_id
         WHERE a.action LIKE 'PRODUCT_CATEGORY_TRANSFER_%'
           AND (
                a.entity_type<>'catalog.productcategorytransfer'
                OR o.audit_event_id<>a.id
                OR o.aggregate_type<>'catalog.productcategorytransfer'
                OR o.aggregate_id<>a.entity_id
                OR o.payload->>'event_id'<>a.event_id::text
                OR o.payload->>'audit_event_id'<>a.id::text
                OR o.payload->>'entity_type'<>'catalog.productcategorytransfer'
                OR o.payload->>'entity_id'<>a.entity_id::text
                OR o.payload->>'correlation_id'<>a.correlation_id::text
                OR o.payload->>'schema_version'<>'1'
                OR o.payload->>'revision_type'<>''
                OR o.payload->'revision_id'<>'null'::jsonb
           )
    ) THEN
        RAISE EXCEPTION 'Category lifecycle Audit/Outbox envelope linkage is inconsistent';
    END IF;

    IF EXISTS (
        SELECT 1 FROM proof_envelope_v1.proof_catalog_outbox_events o
         WHERE o.event_type='catalog.product_category_transfer.submitted.v1'
           AND ((SELECT count(*) FROM jsonb_object_keys(o.payload->'data'))<>5 OR NOT (
             o.payload->'data' ?& ARRAY['transfer_request_id','product_id','source_category_id',
                 'target_category_id','required_approvals']))
    ) THEN RAISE EXCEPTION 'SUBMITTED event data differs from the closed registry'; END IF;
    IF EXISTS (
        SELECT 1 FROM proof_envelope_v1.proof_catalog_outbox_events o
         WHERE o.event_type IN (
            'catalog.product_category_transfer.source_approved.v1',
            'catalog.product_category_transfer.target_approved.v1',
            'catalog.product_category_transfer.rejected.v1'
         )
           AND ((SELECT count(*) FROM jsonb_object_keys(o.payload->'data'))<>9 OR NOT (
             o.payload->'data' ?& ARRAY['transfer_request_id','product_id','source_category_id',
                 'target_category_id','decision_id','reviewer_user_id','authority_assignment_id',
                 'authority_scope_id','decision_side']))
    ) THEN RAISE EXCEPTION 'DECISION event data differs from the closed registry'; END IF;
    IF EXISTS (
        SELECT 1 FROM proof_envelope_v1.proof_catalog_outbox_events o
         WHERE o.event_type='catalog.product_category_transfer.committed.v1'
           AND ((SELECT count(*) FROM jsonb_object_keys(o.payload->'data'))<>12 OR NOT (
             o.payload->'data' ?& ARRAY['transfer_request_id','product_id','source_category_id',
                 'target_category_id','source_decision_id','target_decision_id',
                 'source_reviewer_user_id','target_reviewer_user_id',
                 'source_authority_assignment_id','target_authority_assignment_id',
                 'submitter_user_id','assignment_history_id']))
    ) THEN RAISE EXCEPTION 'COMMITTED event data differs from the closed registry'; END IF;

    IF EXISTS (
        SELECT 1 FROM proof_envelope_v1.proof_catalog_category_transfers
         WHERE id=130 AND (status<>'COMMITTED' OR decided_at IS NULL OR committed_at IS NULL)
    ) OR EXISTS (
        SELECT 1 FROM proof_envelope_v1.proof_catalog_category_transfers
         WHERE id=131 AND (status<>'REJECTED' OR decided_at IS NULL OR committed_at IS NOT NULL)
    ) OR EXISTS (
        SELECT 1 FROM proof_envelope_v1.proof_catalog_category_transfers
         WHERE id=132 AND (status<>'SUBMITTED' OR decided_at IS NOT NULL OR committed_at IS NOT NULL)
    ) THEN
        RAISE EXCEPTION 'Transfer lifecycle states/timestamps are incorrect';
    END IF;
    IF (SELECT count(*) FROM proof_envelope_v1.proof_catalog_category_transfer_decisions WHERE transfer_id=130)<>2
       OR (SELECT count(*) FROM proof_envelope_v1.proof_catalog_category_transfer_decisions
            WHERE transfer_id=131 AND decision='REJECT')<>1
       OR (SELECT count(*) FROM proof_envelope_v1.proof_catalog_category_transfer_decisions
            WHERE transfer_id=132 AND side='SOURCE' AND decision='APPROVE')<>1
       OR (SELECT count(*) FROM proof_envelope_v1.proof_catalog_category_transfer_decisions WHERE transfer_id=132)<>1 THEN
        RAISE EXCEPTION 'Transfer decision rows do not match the tested lifecycle';
    END IF;
    IF EXISTS (
        SELECT 1 FROM proof_envelope_v1.proof_catalog_category_transfers
         WHERE id=133
    ) THEN RAISE EXCEPTION 'Revoked submitter created transfer 133'; END IF;

    IF EXISTS (
        SELECT 1 FROM proof_envelope_v1.proof_catalog_category_transfers
         WHERE id BETWEEN 110 AND 118 AND status='COMMITTED'
    ) THEN RAISE EXCEPTION 'a failure/revocation fixture transfer unexpectedly committed'; END IF;
    IF EXISTS (
        SELECT 1 FROM proof_envelope_v1.proof_catalog_category_assignments
         WHERE transfer_id BETWEEN 110 AND 118
    ) THEN RAISE EXCEPTION 'assignment history survived an injected failure/revocation'; END IF;
    IF EXISTS (
        SELECT 1 FROM proof_envelope_v1.proof_catalog_audit_events
         WHERE reason LIKE 'FAIL_AFTER_%'
    ) THEN RAISE EXCEPTION 'Audit row survived injected failure'; END IF;
    IF EXISTS (
        SELECT 1 FROM proof_envelope_v1.proof_catalog_outbox_events
         WHERE payload->>'action'='PRODUCT_CATEGORY_TRANSFER_COMMITTED'
           AND payload->'data'->>'transfer_request_id' IN ('110','111','112','113','114')
    ) THEN RAISE EXCEPTION 'Outbox row survived injected failure'; END IF;

    IF (SELECT count(*) FROM proof_envelope_v1.command_outcomes WHERE operation_code=6)<>3
       OR (SELECT count(*) FROM proof_envelope_v1.command_outcomes WHERE operation_code=7)<>3
       OR (SELECT count(*) FROM proof_envelope_v1.command_outcomes WHERE operation_code=8)<>4 THEN
        RAISE EXCEPTION 'Signed transfer lifecycle command outcome counts are incorrect';
    END IF;
    IF EXISTS (
        SELECT 1 FROM proof_envelope_v1.command_outcomes c
         WHERE c.operation_code=6 AND c.command_id NOT IN (
            SELECT event_id FROM proof_envelope_v1.proof_catalog_category_assignments
         )
    ) THEN RAISE EXCEPTION 'unexpected committed Category apply command outcome'; END IF;
    IF EXISTS (
        SELECT 1 FROM proof_envelope_v1.command_outcomes c
         WHERE c.operation_code=7 AND c.command_id NOT IN (
            SELECT operation_id FROM proof_envelope_v1.proof_catalog_category_transfers
             WHERE id IN (130,131,132)
         )
    ) THEN RAISE EXCEPTION 'unexpected committed Category submit command outcome'; END IF;
    IF EXISTS (
        SELECT 1 FROM proof_envelope_v1.command_outcomes c
         WHERE c.operation_code=8 AND c.command_id NOT IN (
            SELECT event_id FROM proof_envelope_v1.proof_catalog_audit_events
             WHERE action IN (
                'PRODUCT_CATEGORY_TRANSFER_SOURCE_APPROVED',
                'PRODUCT_CATEGORY_TRANSFER_TARGET_APPROVED',
                'PRODUCT_CATEGORY_TRANSFER_REJECTED'
             )
         )
    ) THEN RAISE EXCEPTION 'unexpected committed Category decision command outcome'; END IF;
END
$proof$;
SELECT 'PASS: complete signed Category transfer SUBMIT/DECIDE/APPLY lifecycle, exact Audit/Outbox registry, and no partial state.' AS result;
