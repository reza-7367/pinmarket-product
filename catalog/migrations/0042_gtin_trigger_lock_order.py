from django.db import migrations


FORWARD_SQL = r"""
-- Approval must not resurrect or consume a stale GTIN assignment.
-- The application service performs the same checks; this trigger protects
-- the state transition when writes bypass that service.
CREATE OR REPLACE FUNCTION catalog_gtin_request_approval_guard_fn()
RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE
    prior_identifier bigint;
    prior_revision bigint;
    current_identifier bigint;
    current_revision bigint;
    locked_revision_count integer;
BEGIN
    IF OLD.status IS DISTINCT FROM 'PENDING'
       OR NEW.status IS DISTINCT FROM 'APPROVED' THEN
        RETURN NEW;
    END IF;

    IF NEW.action = 'ASSIGN' THEN
        -- Match the service path: package revision before GTIN identifier.
        PERFORM 1 FROM catalog_variantpackagerevision
         WHERE id = NEW.target_revision_id AND status = 'PUBLISHED'
         FOR UPDATE;
        IF NOT FOUND THEN
            RAISE EXCEPTION 'Initial GTIN assignment requires a published package revision';
        END IF;

        PERFORM 1 FROM catalog_gtinidentifier
         WHERE id = NEW.identifier_id FOR UPDATE;
        IF NOT FOUND THEN
            RAISE EXCEPTION 'GTIN identifier does not exist';
        END IF;

        IF EXISTS (
            SELECT 1 FROM catalog_gtincurrentassignment
             WHERE identifier_id = NEW.identifier_id
                OR package_revision_id = NEW.target_revision_id
        ) THEN
            RAISE EXCEPTION 'GTIN identifier or package revision already has a current assignment';
        END IF;

    ELSIF NEW.action IN ('REVOKE', 'REASSIGN', 'CORRECT') THEN
        SELECT identifier_id, package_revision_id
          INTO prior_identifier, prior_revision
          FROM catalog_gtinassignment
         WHERE id = NEW.prior_assignment_id;

        IF NOT FOUND THEN
            RAISE EXCEPTION 'Prior GTIN assignment does not exist';
        END IF;

        -- All GTIN state transitions lock package revisions before current
        -- assignment rows. REASSIGN locks both endpoints in stable PK order.
        IF NEW.action = 'REASSIGN' THEN
            PERFORM 1
              FROM catalog_variantpackagerevision
             WHERE id IN (prior_revision, NEW.target_revision_id)
             ORDER BY id
             FOR UPDATE;
            GET DIAGNOSTICS locked_revision_count = ROW_COUNT;
            IF locked_revision_count <> 2 THEN
                RAISE EXCEPTION 'REASSIGN source and target package revisions must exist';
            END IF;
        ELSE
            PERFORM 1
              FROM catalog_variantpackagerevision
             WHERE id = prior_revision
             FOR UPDATE;
            IF NOT FOUND THEN
                RAISE EXCEPTION 'Prior GTIN package revision does not exist';
            END IF;
        END IF;

        SELECT identifier_id, package_revision_id
          INTO current_identifier, current_revision
          FROM catalog_gtincurrentassignment
         WHERE assignment_id = NEW.prior_assignment_id
         FOR UPDATE;

        IF NOT FOUND THEN
            RAISE EXCEPTION 'Prior GTIN assignment is no longer current';
        END IF;

        IF current_identifier IS DISTINCT FROM prior_identifier
           OR current_revision IS DISTINCT FROM prior_revision THEN
            RAISE EXCEPTION 'Current GTIN pointer does not match the prior assignment';
        END IF;

        IF NEW.action = 'REVOKE' THEN
            IF NEW.identifier_id IS NOT NULL OR NEW.target_revision_id IS NOT NULL THEN
                RAISE EXCEPTION 'REVOKE request cannot specify a target identifier or revision';
            END IF;

        ELSIF NEW.action = 'REASSIGN' THEN
            IF NEW.identifier_id IS DISTINCT FROM prior_identifier
               OR NEW.target_revision_id = prior_revision THEN
                RAISE EXCEPTION 'REASSIGN must retain the GTIN and select a different exact package revision';
            END IF;

            IF NOT EXISTS (
                SELECT 1 FROM catalog_variantpackagerevision
                 WHERE id = NEW.target_revision_id AND status = 'PUBLISHED'
            ) THEN
                RAISE EXCEPTION 'REASSIGN target must be a published package revision';
            END IF;

            IF EXISTS (
                SELECT 1 FROM catalog_gtincurrentassignment
                 WHERE package_revision_id = NEW.target_revision_id
            ) THEN
                RAISE EXCEPTION 'REASSIGN target package revision already has a current GTIN';
            END IF;

        ELSIF NEW.action = 'CORRECT' THEN
            IF NEW.identifier_id = prior_identifier
               OR NEW.target_revision_id IS DISTINCT FROM prior_revision THEN
                RAISE EXCEPTION 'CORRECT must replace the GTIN on the same exact package revision';
            END IF;

            PERFORM 1 FROM catalog_gtinidentifier
             WHERE id = NEW.identifier_id FOR UPDATE;
            IF NOT FOUND THEN
                RAISE EXCEPTION 'Corrected GTIN identifier does not exist';
            END IF;

            IF EXISTS (
                SELECT 1 FROM catalog_gtincurrentassignment
                 WHERE identifier_id = NEW.identifier_id
            ) THEN
                RAISE EXCEPTION 'Corrected GTIN identifier is already current elsewhere';
            END IF;
        END IF;
    ELSE
        RAISE EXCEPTION 'Unsupported GTIN change action';
    END IF;

    RETURN NEW;
END;
$$;

DROP TRIGGER IF EXISTS catalog_gtin_request_guard_z_approval
    ON catalog_gtinchangerequest;
CREATE TRIGGER catalog_gtin_request_guard_z_approval
BEFORE UPDATE OF status ON catalog_gtinchangerequest
FOR EACH ROW
EXECUTE FUNCTION catalog_gtin_request_approval_guard_fn();
"""

REVERSE_SQL = r"""
-- Approval must not resurrect or consume a stale GTIN assignment.
-- The application service performs the same checks; this trigger protects
-- the state transition when writes bypass that service.
CREATE OR REPLACE FUNCTION catalog_gtin_request_approval_guard_fn()
RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE
    prior_identifier bigint;
    prior_revision bigint;
    current_identifier bigint;
    current_revision bigint;
BEGIN
    IF OLD.status IS DISTINCT FROM 'PENDING'
       OR NEW.status IS DISTINCT FROM 'APPROVED' THEN
        RETURN NEW;
    END IF;

    IF NEW.action = 'ASSIGN' THEN
        PERFORM 1 FROM catalog_gtinidentifier
         WHERE id = NEW.identifier_id FOR UPDATE;
        IF NOT FOUND THEN
            RAISE EXCEPTION 'GTIN identifier does not exist';
        END IF;

        PERFORM 1 FROM catalog_variantpackagerevision
         WHERE id = NEW.target_revision_id AND status = 'PUBLISHED'
         FOR UPDATE;
        IF NOT FOUND THEN
            RAISE EXCEPTION 'Initial GTIN assignment requires a published package revision';
        END IF;

        IF EXISTS (
            SELECT 1 FROM catalog_gtincurrentassignment
             WHERE identifier_id = NEW.identifier_id
                OR package_revision_id = NEW.target_revision_id
        ) THEN
            RAISE EXCEPTION 'GTIN identifier or package revision already has a current assignment';
        END IF;

    ELSIF NEW.action IN ('REVOKE', 'REASSIGN', 'CORRECT') THEN
        SELECT identifier_id, package_revision_id
          INTO prior_identifier, prior_revision
          FROM catalog_gtinassignment
         WHERE id = NEW.prior_assignment_id;

        IF NOT FOUND THEN
            RAISE EXCEPTION 'Prior GTIN assignment does not exist';
        END IF;

        SELECT identifier_id, package_revision_id
          INTO current_identifier, current_revision
          FROM catalog_gtincurrentassignment
         WHERE assignment_id = NEW.prior_assignment_id
         FOR UPDATE;

        IF NOT FOUND THEN
            RAISE EXCEPTION 'Prior GTIN assignment is no longer current';
        END IF;

        IF current_identifier IS DISTINCT FROM prior_identifier
           OR current_revision IS DISTINCT FROM prior_revision THEN
            RAISE EXCEPTION 'Current GTIN pointer does not match the prior assignment';
        END IF;

        IF NEW.action = 'REVOKE' THEN
            IF NEW.identifier_id IS NOT NULL OR NEW.target_revision_id IS NOT NULL THEN
                RAISE EXCEPTION 'REVOKE request cannot specify a target identifier or revision';
            END IF;

        ELSIF NEW.action = 'REASSIGN' THEN
            IF NEW.identifier_id IS DISTINCT FROM prior_identifier
               OR NEW.target_revision_id = prior_revision THEN
                RAISE EXCEPTION 'REASSIGN must retain the GTIN and select a different exact package revision';
            END IF;

            PERFORM 1 FROM catalog_variantpackagerevision
             WHERE id = NEW.target_revision_id AND status = 'PUBLISHED'
             FOR UPDATE;
            IF NOT FOUND THEN
                RAISE EXCEPTION 'REASSIGN target must be a published package revision';
            END IF;

            IF EXISTS (
                SELECT 1 FROM catalog_gtincurrentassignment
                 WHERE package_revision_id = NEW.target_revision_id
            ) THEN
                RAISE EXCEPTION 'REASSIGN target package revision already has a current GTIN';
            END IF;

        ELSIF NEW.action = 'CORRECT' THEN
            IF NEW.identifier_id = prior_identifier
               OR NEW.target_revision_id IS DISTINCT FROM prior_revision THEN
                RAISE EXCEPTION 'CORRECT must replace the GTIN on the same exact package revision';
            END IF;

            PERFORM 1 FROM catalog_gtinidentifier
             WHERE id = NEW.identifier_id FOR UPDATE;
            IF NOT FOUND THEN
                RAISE EXCEPTION 'Corrected GTIN identifier does not exist';
            END IF;

            IF EXISTS (
                SELECT 1 FROM catalog_gtincurrentassignment
                 WHERE identifier_id = NEW.identifier_id
            ) THEN
                RAISE EXCEPTION 'Corrected GTIN identifier is already current elsewhere';
            END IF;
        END IF;
    ELSE
        RAISE EXCEPTION 'Unsupported GTIN change action';
    END IF;

    RETURN NEW;
END;
$$;

DROP TRIGGER IF EXISTS catalog_gtin_request_guard_z_approval
    ON catalog_gtinchangerequest;
CREATE TRIGGER catalog_gtin_request_guard_z_approval
BEFORE UPDATE OF status ON catalog_gtinchangerequest
FOR EACH ROW
EXECUTE FUNCTION catalog_gtin_request_approval_guard_fn();
"""


class Migration(migrations.Migration):
    dependencies = [
        ("catalog", "0041_serialize_category_transfer_approval_authority"),
    ]

    operations = [
        migrations.RunSQL(sql=FORWARD_SQL, reverse_sql=REVERSE_SQL),
    ]
