-- Owner-only assertions for the disposable signed role mutation proof.
DO $proof$
DECLARE a integer; o integer; g integer; r integer;
BEGIN
    SELECT count(*) INTO a FROM proof_envelope_v1.proof_catalog_audit_events;
    SELECT count(*) INTO o FROM proof_envelope_v1.proof_catalog_outbox_events;
    IF a <> 5 OR o <> 5 THEN RAISE EXCEPTION 'expected 5 paired Audit/Outbox rows, got %, %', a, o; END IF;
    IF EXISTS (
        SELECT 1 FROM proof_envelope_v1.proof_catalog_audit_events x
        FULL JOIN proof_envelope_v1.proof_catalog_outbox_events y ON y.event_id=x.event_id
        WHERE x.event_id IS NULL OR y.event_id IS NULL OR x.id<>y.audit_event_id
    ) THEN RAISE EXCEPTION 'Audit/Outbox pairing is inconsistent'; END IF;
    IF EXISTS (
        SELECT 1 FROM proof_envelope_v1.proof_catalog_audit_events x
        LEFT JOIN proof_envelope_v1.command_outcomes c ON c.outcome_ref=x.event_id
        WHERE c.command_id IS NULL OR c.operation_code NOT IN (2,3)
    ) THEN RAISE EXCEPTION 'Audit event is not bound to committed signed command outcome'; END IF;
    SELECT count(*) INTO g FROM proof_envelope_v1.proof_catalog_assignments
    WHERE created_by_id=100 AND is_active;
    IF g<>4 THEN RAISE EXCEPTION 'expected 4 committed grants, got %',g; END IF;
    SELECT count(*) INTO r FROM proof_envelope_v1.proof_catalog_assignments
    WHERE id=600 AND NOT is_active AND revoked_by_id=100 AND revoked_at IS NOT NULL;
    IF r<>1 THEN RAISE EXCEPTION 'expected designated assignment revoked exactly once'; END IF;
    IF EXISTS (SELECT 1 FROM proof_envelope_v1.proof_catalog_assignments
               WHERE user_id=400 AND role='CATALOG_EDITOR' AND scope_id=11) THEN
        RAISE EXCEPTION 'assignment survived post-mutation failure';
    END IF;
    IF EXISTS (SELECT 1 FROM proof_envelope_v1.proof_catalog_audit_events
               WHERE reason IN ('FAIL_AFTER_DOMAIN_MUTATION','FAIL_AFTER_AUDIT_INSERT','FAIL_AFTER_OUTBOX_INSERT')) THEN
        RAISE EXCEPTION 'Audit row survived injected failure';
    END IF;
END
$proof$;
SELECT 'PASS: committed grant/revoke, exact Audit/Outbox pairing, outcome linkage, and post-mutation rollback.' AS result;
