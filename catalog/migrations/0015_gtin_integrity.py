from django.db import migrations


FORWARD_SQL = r"""
CREATE OR REPLACE FUNCTION catalog_gtin_identifier_immutable_fn() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF NEW.gtin14 IS DISTINCT FROM OLD.gtin14 THEN RAISE EXCEPTION 'GTIN identifier is immutable'; END IF;
    RETURN NEW;
END; $$;
CREATE TRIGGER catalog_gtin_identifier_immutable BEFORE UPDATE OF gtin14 ON catalog_gtinidentifier
FOR EACH ROW EXECUTE FUNCTION catalog_gtin_identifier_immutable_fn();

CREATE OR REPLACE FUNCTION catalog_gtin_request_guard_fn() RETURNS trigger LANGUAGE plpgsql AS $$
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
END; $$;
CREATE TRIGGER catalog_gtin_request_guard BEFORE UPDATE OR DELETE ON catalog_gtinchangerequest
FOR EACH ROW EXECUTE FUNCTION catalog_gtin_request_guard_fn();

CREATE OR REPLACE FUNCTION catalog_gtin_assignment_immutable_fn() RETURNS trigger LANGUAGE plpgsql AS $$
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
END; $$;
CREATE TRIGGER catalog_gtin_assignment_immutable BEFORE INSERT OR UPDATE OR DELETE ON catalog_gtinassignment
FOR EACH ROW EXECUTE FUNCTION catalog_gtin_assignment_immutable_fn();

CREATE OR REPLACE FUNCTION catalog_gtin_current_assignment_guard_fn() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF TG_OP = 'DELETE' THEN RETURN OLD; END IF;
    IF NOT EXISTS (SELECT 1 FROM catalog_gtinassignment a WHERE a.id = NEW.assignment_id
                   AND a.identifier_id = NEW.identifier_id AND a.package_revision_id = NEW.package_revision_id) THEN
        RAISE EXCEPTION 'Current GTIN pointer must match its immutable assignment'; END IF;
    RETURN NEW;
END; $$;
CREATE TRIGGER catalog_gtin_current_assignment_guard BEFORE INSERT OR UPDATE OR DELETE ON catalog_gtincurrentassignment
FOR EACH ROW EXECUTE FUNCTION catalog_gtin_current_assignment_guard_fn();

CREATE OR REPLACE FUNCTION catalog_gtin_event_immutable_fn() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN RAISE EXCEPTION 'GTIN audit events are append-only'; END; $$;
CREATE TRIGGER catalog_gtin_event_immutable BEFORE UPDATE OR DELETE ON catalog_gtinchangeevent
FOR EACH ROW EXECUTE FUNCTION catalog_gtin_event_immutable_fn();

ALTER TABLE catalog_gtinidentifier ADD CONSTRAINT catalog_gtin14_ascii_digits CHECK (gtin14 ~ '^[0-9]{14}$');
"""

REVERSE_SQL = r"""
ALTER TABLE catalog_gtinidentifier DROP CONSTRAINT IF EXISTS catalog_gtin14_ascii_digits;
DROP TRIGGER IF EXISTS catalog_gtin_event_immutable ON catalog_gtinchangeevent;
DROP FUNCTION IF EXISTS catalog_gtin_event_immutable_fn();
DROP TRIGGER IF EXISTS catalog_gtin_current_assignment_guard ON catalog_gtincurrentassignment;
DROP FUNCTION IF EXISTS catalog_gtin_current_assignment_guard_fn();
DROP TRIGGER IF EXISTS catalog_gtin_assignment_immutable ON catalog_gtinassignment;
DROP FUNCTION IF EXISTS catalog_gtin_assignment_immutable_fn();
DROP TRIGGER IF EXISTS catalog_gtin_request_guard ON catalog_gtinchangerequest;
DROP FUNCTION IF EXISTS catalog_gtin_request_guard_fn();
DROP TRIGGER IF EXISTS catalog_gtin_identifier_immutable ON catalog_gtinidentifier;
DROP FUNCTION IF EXISTS catalog_gtin_identifier_immutable_fn();
"""


class Migration(migrations.Migration):
    dependencies = [("catalog", "0014_gtin_assignment_workflow")]
    operations = [migrations.RunSQL(FORWARD_SQL, REVERSE_SQL)]
