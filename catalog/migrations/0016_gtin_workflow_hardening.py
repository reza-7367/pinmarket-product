from django.db import migrations


FORWARD_SQL = r"""
-- A request can only enter the database as an unreviewed PENDING intent.
CREATE OR REPLACE FUNCTION catalog_gtin_request_guard_fn() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF TG_OP = 'DELETE' THEN
        RAISE EXCEPTION 'GTIN change requests are retained permanently';
    END IF;

    IF TG_OP = 'INSERT' THEN
        IF NEW.status <> 'PENDING' OR NEW.reviewed_by_id IS NOT NULL
           OR NEW.reviewed_at IS NOT NULL OR COALESCE(NEW.review_note, '') <> '' THEN
            RAISE EXCEPTION 'GTIN requests must be created as unreviewed PENDING requests';
        END IF;
        IF NEW.reason IS NULL OR btrim(NEW.reason) = '' THEN
            RAISE EXCEPTION 'GTIN request reason is required';
        END IF;
        RETURN NEW;
    END IF;

    IF OLD.action IS DISTINCT FROM NEW.action
       OR OLD.identifier_id IS DISTINCT FROM NEW.identifier_id
       OR OLD.target_revision_id IS DISTINCT FROM NEW.target_revision_id
       OR OLD.prior_assignment_id IS DISTINCT FROM NEW.prior_assignment_id
       OR OLD.requested_by_id IS DISTINCT FROM NEW.requested_by_id
       OR OLD.reason IS DISTINCT FROM NEW.reason
       OR OLD.created_at IS DISTINCT FROM NEW.created_at THEN
        RAISE EXCEPTION 'GTIN request intent is immutable';
    END IF;

    IF OLD.status <> 'PENDING'
       OR NEW.status NOT IN ('APPROVED', 'REJECTED', 'CANCELLED') THEN
        RAISE EXCEPTION 'Invalid GTIN request state transition';
    END IF;

    IF NEW.status IN ('APPROVED', 'REJECTED') AND
       (NEW.reviewed_by_id IS NULL OR NEW.reviewed_at IS NULL
        OR NEW.reviewed_by_id = NEW.requested_by_id) THEN
        RAISE EXCEPTION 'Independent reviewer and timestamp are required';
    END IF;

    IF NEW.status = 'CANCELLED' AND
       (NEW.reviewed_by_id IS NOT NULL OR NEW.reviewed_at IS NOT NULL) THEN
        RAISE EXCEPTION 'Cancelled requests cannot have reviewer fields';
    END IF;
    RETURN NEW;
END; $$;

DROP TRIGGER IF EXISTS catalog_gtin_request_guard ON catalog_gtinchangerequest;
CREATE TRIGGER catalog_gtin_request_guard
BEFORE INSERT OR UPDATE OR DELETE ON catalog_gtinchangerequest
FOR EACH ROW EXECUTE FUNCTION catalog_gtin_request_guard_fn();


-- Every immutable assignment must represent the exact approved request intent.
CREATE OR REPLACE FUNCTION catalog_gtin_assignment_immutable_fn() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE
    req_status varchar(12);
    req_action varchar(12);
    req_identifier bigint;
    req_revision bigint;
    req_prior bigint;
    prior_identifier bigint;
    prior_revision bigint;
BEGIN
    IF TG_OP IN ('UPDATE', 'DELETE') THEN
        RAISE EXCEPTION 'GTIN assignment history is immutable';
    END IF;

    SELECT status, action, identifier_id, target_revision_id, prior_assignment_id
      INTO req_status, req_action, req_identifier, req_revision, req_prior
      FROM catalog_gtinchangerequest WHERE id = NEW.request_id;

    IF req_status IS DISTINCT FROM 'APPROVED'
       OR req_action = 'REVOKE'
       OR req_identifier IS DISTINCT FROM NEW.identifier_id
       OR req_revision IS DISTINCT FROM NEW.package_revision_id THEN
        RAISE EXCEPTION 'GTIN assignment must match an approved assignment request';
    END IF;

    IF NOT EXISTS (
        SELECT 1 FROM catalog_variantpackagerevision
        WHERE id = NEW.package_revision_id AND status = 'PUBLISHED'
    ) THEN
        RAISE EXCEPTION 'GTIN assignment requires a published exact package revision';
    END IF;

    IF req_action = 'ASSIGN' THEN
        IF req_prior IS NOT NULL OR NEW.supersedes_id IS NOT NULL THEN
            RAISE EXCEPTION 'Initial GTIN assignment cannot supersede history';
        END IF;
    ELSIF req_action IN ('REASSIGN', 'CORRECT') THEN
        IF req_prior IS NULL OR NEW.supersedes_id IS DISTINCT FROM req_prior THEN
            RAISE EXCEPTION 'GTIN successor must supersede the request prior assignment';
        END IF;
        SELECT identifier_id, package_revision_id
          INTO prior_identifier, prior_revision
          FROM catalog_gtinassignment WHERE id = req_prior;
        IF prior_identifier IS NULL THEN
            RAISE EXCEPTION 'GTIN prior assignment does not exist';
        END IF;
        IF req_action = 'REASSIGN' AND
           (req_identifier IS DISTINCT FROM prior_identifier
            OR req_revision = prior_revision) THEN
            RAISE EXCEPTION 'Reassignment must retain the GTIN and change the exact package revision';
        END IF;
        IF req_action = 'CORRECT' AND
           (req_identifier = prior_identifier
            OR req_revision IS DISTINCT FROM prior_revision) THEN
            RAISE EXCEPTION 'Correction must change the GTIN on the same exact package revision';
        END IF;
    ELSE
        RAISE EXCEPTION 'Unsupported GTIN assignment action';
    END IF;
    RETURN NEW;
END; $$;

DROP TRIGGER IF EXISTS catalog_gtin_assignment_immutable ON catalog_gtinassignment;
CREATE TRIGGER catalog_gtin_assignment_immutable
BEFORE INSERT OR UPDATE OR DELETE ON catalog_gtinassignment
FOR EACH ROW EXECUTE FUNCTION catalog_gtin_assignment_immutable_fn();


-- The current pointer can only be removed by an approved change of its exact prior assignment.
CREATE OR REPLACE FUNCTION catalog_gtin_current_assignment_guard_fn() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE
    req_action varchar(12);
    req_identifier bigint;
    req_revision bigint;
BEGIN
    IF TG_OP = 'UPDATE' THEN
        RAISE EXCEPTION 'Current GTIN pointers are replaced, never edited';
    ELSIF TG_OP = 'DELETE' THEN
        SELECT action, identifier_id, target_revision_id
          INTO req_action, req_identifier, req_revision
          FROM catalog_gtinchangerequest
         WHERE status = 'APPROVED'
           AND prior_assignment_id = OLD.assignment_id
           AND action IN ('REVOKE', 'REASSIGN', 'CORRECT')
         ORDER BY id DESC LIMIT 1;

        IF req_action IS NULL THEN
            RAISE EXCEPTION 'Current GTIN pointer requires an approved revoke, reassign, or correction';
        END IF;

        IF req_action = 'REASSIGN' AND
           (req_identifier IS DISTINCT FROM OLD.identifier_id
            OR req_revision = OLD.package_revision_id) THEN
            RAISE EXCEPTION 'Approved reassignment does not match the current GTIN pointer';
        ELSIF req_action = 'CORRECT' AND
           (req_identifier = OLD.identifier_id
            OR req_revision IS DISTINCT FROM OLD.package_revision_id) THEN
            RAISE EXCEPTION 'Approved correction does not match the current GTIN pointer';
        END IF;
        RETURN OLD;
    END IF;

    IF NOT EXISTS (
        SELECT 1
          FROM catalog_gtinassignment a
          JOIN catalog_gtinchangerequest r ON r.id = a.request_id
          JOIN catalog_variantpackagerevision p ON p.id = a.package_revision_id
         WHERE a.id = NEW.assignment_id
           AND a.identifier_id = NEW.identifier_id
           AND a.package_revision_id = NEW.package_revision_id
           AND r.status = 'APPROVED'
           AND r.action IN ('ASSIGN', 'REASSIGN', 'CORRECT')
           AND p.status = 'PUBLISHED'
    ) THEN
        RAISE EXCEPTION 'Current GTIN pointer must match an approved assignment to a published revision';
    END IF;
    RETURN NEW;
END; $$;

DROP TRIGGER IF EXISTS catalog_gtin_current_assignment_guard ON catalog_gtincurrentassignment;
CREATE TRIGGER catalog_gtin_current_assignment_guard
BEFORE INSERT OR UPDATE OR DELETE ON catalog_gtincurrentassignment
FOR EACH ROW EXECUTE FUNCTION catalog_gtin_current_assignment_guard_fn();


-- Append-only events must describe the request's actual state and designated actor.
CREATE OR REPLACE FUNCTION catalog_gtin_event_guard_fn() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE
    req_status varchar(12);
    req_requester bigint;
    req_reviewer bigint;
BEGIN
    IF TG_OP IN ('UPDATE', 'DELETE') THEN
        RAISE EXCEPTION 'GTIN audit events are append-only';
    END IF;

    SELECT status, requested_by_id, reviewed_by_id
      INTO req_status, req_requester, req_reviewer
      FROM catalog_gtinchangerequest WHERE id = NEW.request_id;

    IF NEW.event_type = 'REQUESTED' AND
       (req_status <> 'PENDING' OR NEW.actor_id IS DISTINCT FROM req_requester) THEN
        RAISE EXCEPTION 'REQUESTED event must match a pending request and its requester';
    ELSIF NEW.event_type = 'APPROVED' AND
       (req_status <> 'APPROVED' OR NEW.actor_id IS DISTINCT FROM req_reviewer) THEN
        RAISE EXCEPTION 'APPROVED event must match the request reviewer';
    ELSIF NEW.event_type = 'REJECTED' AND
       (req_status <> 'REJECTED' OR NEW.actor_id IS DISTINCT FROM req_reviewer) THEN
        RAISE EXCEPTION 'REJECTED event must match the request reviewer';
    ELSIF NEW.event_type = 'CANCELLED' AND
       (req_status <> 'CANCELLED' OR NEW.actor_id IS DISTINCT FROM req_requester) THEN
        RAISE EXCEPTION 'CANCELLED event must match the requester';
    ELSIF NEW.event_type NOT IN ('REQUESTED', 'APPROVED', 'REJECTED', 'CANCELLED') THEN
        RAISE EXCEPTION 'Unsupported GTIN audit event type';
    END IF;
    RETURN NEW;
END; $$;

DROP TRIGGER IF EXISTS catalog_gtin_event_immutable ON catalog_gtinchangeevent;
CREATE TRIGGER catalog_gtin_event_immutable
BEFORE INSERT OR UPDATE OR DELETE ON catalog_gtinchangeevent
FOR EACH ROW EXECUTE FUNCTION catalog_gtin_event_guard_fn();

ALTER TABLE catalog_gtinchangeevent
    ADD CONSTRAINT catalog_gtin_event_type_per_request_uniq UNIQUE (request_id, event_type);
"""

REVERSE_SQL = r"""
ALTER TABLE catalog_gtinchangeevent
    DROP CONSTRAINT IF EXISTS catalog_gtin_event_type_per_request_uniq;
DROP TRIGGER IF EXISTS catalog_gtin_event_immutable ON catalog_gtinchangeevent;
DROP FUNCTION IF EXISTS catalog_gtin_event_guard_fn();
DROP TRIGGER IF EXISTS catalog_gtin_current_assignment_guard ON catalog_gtincurrentassignment;
DROP FUNCTION IF EXISTS catalog_gtin_current_assignment_guard_fn();
DROP TRIGGER IF EXISTS catalog_gtin_assignment_immutable ON catalog_gtinassignment;
DROP FUNCTION IF EXISTS catalog_gtin_assignment_immutable_fn();
DROP TRIGGER IF EXISTS catalog_gtin_request_guard ON catalog_gtinchangerequest;
DROP FUNCTION IF EXISTS catalog_gtin_request_guard_fn();

-- Restore the protections installed by migration 0015. Migration 0016
-- replaces these same function/trigger names, so reversing it must restore
-- their previous definitions rather than leave the database unprotected.
CREATE OR REPLACE FUNCTION catalog_gtin_request_guard_fn() RETURNS trigger LANGUAGE plpgsql AS $gtin$
BEGIN
    IF TG_OP = 'DELETE' THEN RAISE EXCEPTION 'GTIN change requests are retained permanently'; END IF;
    IF OLD.action IS DISTINCT FROM NEW.action OR OLD.identifier_id IS DISTINCT FROM NEW.identifier_id
       OR OLD.target_revision_id IS DISTINCT FROM NEW.target_revision_id OR OLD.prior_assignment_id IS DISTINCT FROM NEW.prior_assignment_id
       OR OLD.requested_by_id IS DISTINCT FROM NEW.requested_by_id OR OLD.reason IS DISTINCT FROM NEW.reason
       OR OLD.created_at IS DISTINCT FROM NEW.created_at THEN RAISE EXCEPTION 'GTIN request intent is immutable'; END IF;
    IF OLD.status <> 'PENDING' OR NEW.status NOT IN ('APPROVED', 'REJECTED', 'CANCELLED') THEN
        RAISE EXCEPTION 'Invalid GTIN request state transition'; END IF;
    IF NEW.status IN ('APPROVED', 'REJECTED') AND
       (NEW.reviewed_by_id IS NULL OR NEW.reviewed_at IS NULL OR NEW.reviewed_by_id = NEW.requested_by_id) THEN
        RAISE EXCEPTION 'Independent reviewer and timestamp are required'; END IF;
    IF NEW.status = 'CANCELLED' AND (NEW.reviewed_by_id IS NOT NULL OR NEW.reviewed_at IS NOT NULL) THEN
        RAISE EXCEPTION 'Cancelled requests cannot have reviewer fields'; END IF;
    RETURN NEW;
END; $gtin$;
CREATE TRIGGER catalog_gtin_request_guard BEFORE UPDATE OR DELETE ON catalog_gtinchangerequest
FOR EACH ROW EXECUTE FUNCTION catalog_gtin_request_guard_fn();

CREATE OR REPLACE FUNCTION catalog_gtin_assignment_immutable_fn() RETURNS trigger LANGUAGE plpgsql AS $gtin$
DECLARE req_status varchar(12); req_action varchar(12); req_identifier bigint; req_revision bigint;
BEGIN
    IF TG_OP IN ('UPDATE', 'DELETE') THEN RAISE EXCEPTION 'GTIN assignment history is immutable'; END IF;
    SELECT status, action, identifier_id, target_revision_id INTO req_status, req_action, req_identifier, req_revision
      FROM catalog_gtinchangerequest WHERE id = NEW.request_id;
    IF req_status <> 'APPROVED' OR req_action = 'REVOKE' OR req_identifier IS DISTINCT FROM NEW.identifier_id
       OR req_revision IS DISTINCT FROM NEW.package_revision_id THEN
        RAISE EXCEPTION 'GTIN assignment must match an approved assignment request'; END IF;
    IF NOT EXISTS (SELECT 1 FROM catalog_variantpackagerevision WHERE id = NEW.package_revision_id AND status = 'PUBLISHED') THEN
        RAISE EXCEPTION 'GTIN assignment requires a published exact package revision'; END IF;
    RETURN NEW;
END; $gtin$;
CREATE TRIGGER catalog_gtin_assignment_immutable BEFORE INSERT OR UPDATE OR DELETE ON catalog_gtinassignment
FOR EACH ROW EXECUTE FUNCTION catalog_gtin_assignment_immutable_fn();

CREATE OR REPLACE FUNCTION catalog_gtin_current_assignment_guard_fn() RETURNS trigger LANGUAGE plpgsql AS $gtin$
BEGIN
    IF TG_OP = 'DELETE' THEN RETURN OLD; END IF;
    IF NOT EXISTS (SELECT 1 FROM catalog_gtinassignment a WHERE a.id = NEW.assignment_id
                   AND a.identifier_id = NEW.identifier_id AND a.package_revision_id = NEW.package_revision_id) THEN
        RAISE EXCEPTION 'Current GTIN pointer must match its immutable assignment'; END IF;
    RETURN NEW;
END; $gtin$;
CREATE TRIGGER catalog_gtin_current_assignment_guard BEFORE INSERT OR UPDATE OR DELETE ON catalog_gtincurrentassignment
FOR EACH ROW EXECUTE FUNCTION catalog_gtin_current_assignment_guard_fn();

CREATE OR REPLACE FUNCTION catalog_gtin_event_immutable_fn() RETURNS trigger LANGUAGE plpgsql AS $gtin$
BEGIN RAISE EXCEPTION 'GTIN audit events are append-only'; END; $gtin$;
CREATE TRIGGER catalog_gtin_event_immutable BEFORE UPDATE OR DELETE ON catalog_gtinchangeevent
FOR EACH ROW EXECUTE FUNCTION catalog_gtin_event_immutable_fn();
"""


class Migration(migrations.Migration):
    dependencies = [("catalog", "0015_gtin_integrity")]
    operations = [migrations.RunSQL(FORWARD_SQL, REVERSE_SQL)]
