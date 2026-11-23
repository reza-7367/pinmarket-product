from django.db import migrations


FORWARD_SQL = r"""
CREATE OR REPLACE FUNCTION catalog_product_category_transfer_guard_fn()
RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE v_owner name; v_product_category_id bigint;
BEGIN
    SELECT pg_get_userbyid(relowner) INTO v_owner FROM pg_class WHERE oid = TG_RELID;
    IF current_user <> v_owner THEN
        RAISE EXCEPTION 'Product Category transfer aggregate requires the privileged verifier';
    END IF;
    IF TG_OP = 'DELETE' THEN
        RAISE EXCEPTION 'Product Category transfer requests are immutable and cannot be deleted';
    ELSIF TG_OP = 'INSERT' THEN
        -- Global lock order: Category identities, Product, then authority rows.
        PERFORM id FROM catalog_category
         WHERE id IN (NEW.source_category_id, NEW.target_category_id)
         ORDER BY id FOR UPDATE;
        SELECT category_id INTO v_product_category_id
          FROM catalog_product WHERE id = NEW.product_id FOR UPDATE;

        -- Prevent a concurrent role revocation or account deactivation from
        -- racing the authorization check for this submission.
        PERFORM a.id
          FROM catalog_catalogroleassignment a
          JOIN catalog_catalogscope s ON s.id = a.scope_id
          JOIN catalog_catalogrolepermission rp ON rp.role = a.role
          JOIN catalog_catalogpermission p ON p.id = rp.permission_id
         WHERE a.user_id = NEW.submitted_by_id
           AND a.is_active IS TRUE
           AND p.code = 'catalog.edit_draft'
           AND (
               (s.scope_type = 'CATEGORY' AND s.category_id = NEW.source_category_id)
               OR s.scope_type = 'GLOBAL'
           )
         ORDER BY a.id
         FOR SHARE OF a;
        PERFORM u.id
          FROM accounts_user u
         WHERE u.id = NEW.submitted_by_id
         FOR SHARE OF u;

        IF v_product_category_id IS DISTINCT FROM NEW.source_category_id
           OR NEW.source_category_id = NEW.target_category_id
           OR NOT catalog_category_is_valid_published_leaf_fn(NEW.target_category_id)
           OR (
                EXISTS (SELECT 1 FROM catalog_category WHERE id = NEW.source_category_id
                         AND current_published_revision_id IS NOT NULL)
                AND NOT catalog_category_is_valid_published_leaf_fn(NEW.source_category_id)
           )
           OR NEW.status <> 'SUBMITTED'
           OR NEW.decided_at IS NOT NULL OR NEW.committed_at IS NOT NULL
           OR NOT EXISTS (
                SELECT 1 FROM accounts_user u
                 WHERE u.id = NEW.submitted_by_id AND u.is_active IS TRUE
           )
           OR NOT EXISTS (
                SELECT 1
                  FROM catalog_catalogroleassignment a
                  JOIN catalog_catalogscope s ON s.id = a.scope_id
                  JOIN catalog_catalogrolepermission rp ON rp.role = a.role
                  JOIN catalog_catalogpermission p ON p.id = rp.permission_id
                 WHERE a.user_id = NEW.submitted_by_id
                   AND a.is_active IS TRUE
                   AND p.code = 'catalog.edit_draft'
                   AND (
                       (s.scope_type = 'CATEGORY' AND s.category_id = NEW.source_category_id)
                       OR s.scope_type = 'GLOBAL'
                   )
           ) THEN
            RAISE EXCEPTION 'Invalid or unauthorized Product Category transfer submission';
        END IF;
        RETURN NEW;
    END IF;
    IF (to_jsonb(NEW) - 'status' - 'decided_at' - 'committed_at')
       IS DISTINCT FROM (to_jsonb(OLD) - 'status' - 'decided_at' - 'committed_at') THEN
        RAISE EXCEPTION 'Product Category transfer request evidence is immutable';
    END IF;
    IF NOT ((OLD.status = 'SUBMITTED' AND NEW.status IN ('APPROVED','REJECTED','STALE'))
         OR (OLD.status = 'APPROVED' AND NEW.status IN ('COMMITTED','STALE'))) THEN
        RAISE EXCEPTION 'Invalid Product Category transfer state transition';
    END IF;
    RETURN NEW;
END;
$$;

CREATE OR REPLACE FUNCTION catalog_product_category_transfer_decision_apply_fn()
RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF NEW.decision = 'REJECT' THEN
        UPDATE catalog_productcategorytransfer
           SET status = 'REJECTED', decided_at = clock_timestamp()
         WHERE id = NEW.transfer_id AND status = 'SUBMITTED';
    ELSIF (
        SELECT count(*) = 2 AND count(DISTINCT reviewer_id) = 2
          FROM catalog_productcategorytransferdecision
         WHERE transfer_id = NEW.transfer_id AND decision = 'APPROVE'
    ) THEN
        -- Lock all approval assignments in PK order. Revocation must serialize
        -- before the final authorization check and APPROVED transition.
        PERFORM a.id
          FROM catalog_catalogroleassignment a
          JOIN catalog_productcategorytransferdecision d
            ON d.authority_assignment_id = a.id
         WHERE d.transfer_id = NEW.transfer_id
           AND d.decision = 'APPROVE'
         ORDER BY a.id
         FOR SHARE OF a;

        -- Account deactivation is also serialized with final approval.
        PERFORM u.id
          FROM accounts_user u
          JOIN catalog_productcategorytransferdecision d
            ON d.reviewer_id = u.id
         WHERE d.transfer_id = NEW.transfer_id
           AND d.decision = 'APPROVE'
         ORDER BY u.id
         FOR SHARE OF u;

        IF EXISTS (
            SELECT 1
              FROM catalog_productcategorytransferdecision d
              JOIN catalog_productcategorytransfer t ON t.id = d.transfer_id
              JOIN catalog_catalogroleassignment a ON a.id = d.authority_assignment_id
              JOIN catalog_catalogscope s ON s.id = a.scope_id
             WHERE d.transfer_id = NEW.transfer_id
               AND d.decision = 'APPROVE'
               AND (
                   a.is_active IS NOT TRUE
                   OR a.user_id IS DISTINCT FROM d.reviewer_id
                   OR a.role IS DISTINCT FROM 'CATALOG_ADMIN'
                   OR s.scope_type IS DISTINCT FROM 'CATEGORY'
                   OR s.category_id IS DISTINCT FROM
                      CASE d.side WHEN 'SOURCE' THEN t.source_category_id ELSE t.target_category_id END
                   OR NOT EXISTS (
                       SELECT 1 FROM catalog_catalogrolepermission rp
                       JOIN catalog_catalogpermission p ON p.id = rp.permission_id
                       WHERE rp.role = 'CATALOG_ADMIN' AND p.code = 'catalog.permission_manage'
                   )
                   OR NOT EXISTS (
                       SELECT 1 FROM accounts_user u
                       WHERE u.id = d.reviewer_id AND u.is_active IS TRUE
                   )
                   OR d.reviewer_id = t.submitted_by_id
               )
        ) THEN
            RAISE EXCEPTION 'A transfer approval authority was revoked or is no longer valid';
        END IF;
        UPDATE catalog_productcategorytransfer
           SET status = 'APPROVED', decided_at = clock_timestamp()
         WHERE id = NEW.transfer_id AND status = 'SUBMITTED';
    END IF;
    RETURN NEW;
END;
$$;
"""

REVERSE_SQL = r"""
CREATE OR REPLACE FUNCTION catalog_product_category_transfer_guard_fn()
RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE v_owner name; v_product_category_id bigint;
BEGIN
    SELECT pg_get_userbyid(relowner) INTO v_owner FROM pg_class WHERE oid = TG_RELID;
    IF current_user <> v_owner THEN
        RAISE EXCEPTION 'Product Category transfer aggregate requires the privileged verifier';
    END IF;
    IF TG_OP = 'DELETE' THEN
        RAISE EXCEPTION 'Product Category transfer requests are immutable and cannot be deleted';
    ELSIF TG_OP = 'INSERT' THEN
        PERFORM id FROM catalog_category
         WHERE id IN (NEW.source_category_id, NEW.target_category_id)
         ORDER BY id FOR UPDATE;
        SELECT category_id INTO v_product_category_id
          FROM catalog_product WHERE id = NEW.product_id FOR UPDATE;
        IF v_product_category_id IS DISTINCT FROM NEW.source_category_id
           OR NEW.source_category_id = NEW.target_category_id
           OR NOT catalog_category_is_valid_published_leaf_fn(NEW.target_category_id)
           OR (
                EXISTS (SELECT 1 FROM catalog_category WHERE id = NEW.source_category_id
                         AND current_published_revision_id IS NOT NULL)
                AND NOT catalog_category_is_valid_published_leaf_fn(NEW.source_category_id)
           )
           OR NEW.status <> 'SUBMITTED'
           OR NEW.decided_at IS NOT NULL OR NEW.committed_at IS NOT NULL
           OR NOT EXISTS (
                SELECT 1 FROM accounts_user u
                 WHERE u.id = NEW.submitted_by_id AND u.is_active IS TRUE
           )
           OR NOT EXISTS (
                SELECT 1
                  FROM catalog_catalogroleassignment a
                  JOIN catalog_catalogscope s ON s.id = a.scope_id
                  JOIN catalog_catalogrolepermission rp ON rp.role = a.role
                  JOIN catalog_catalogpermission p ON p.id = rp.permission_id
                 WHERE a.user_id = NEW.submitted_by_id
                   AND a.is_active IS TRUE
                   AND p.code = 'catalog.edit_draft'
                   AND (
                       (s.scope_type = 'CATEGORY' AND s.category_id = NEW.source_category_id)
                       OR s.scope_type = 'GLOBAL'
                   )
           ) THEN
            RAISE EXCEPTION 'Invalid or unauthorized Product Category transfer submission';
        END IF;
        RETURN NEW;
    END IF;
    IF (to_jsonb(NEW) - 'status' - 'decided_at' - 'committed_at')
       IS DISTINCT FROM (to_jsonb(OLD) - 'status' - 'decided_at' - 'committed_at') THEN
        RAISE EXCEPTION 'Product Category transfer request evidence is immutable';
    END IF;
    IF NOT ((OLD.status = 'SUBMITTED' AND NEW.status IN ('APPROVED','REJECTED','STALE'))
         OR (OLD.status = 'APPROVED' AND NEW.status IN ('COMMITTED','STALE'))) THEN
        RAISE EXCEPTION 'Invalid Product Category transfer state transition';
    END IF;
    RETURN NEW;
END;
$$;

CREATE OR REPLACE FUNCTION catalog_product_category_transfer_decision_apply_fn()
RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF NEW.decision = 'REJECT' THEN
        UPDATE catalog_productcategorytransfer
           SET status = 'REJECTED', decided_at = clock_timestamp()
         WHERE id = NEW.transfer_id AND status = 'SUBMITTED';
    ELSIF (
        SELECT count(*) = 2 AND count(DISTINCT reviewer_id) = 2
          FROM catalog_productcategorytransferdecision
         WHERE transfer_id = NEW.transfer_id AND decision = 'APPROVE'
    ) THEN
        IF EXISTS (
            SELECT 1
              FROM catalog_productcategorytransferdecision d
              JOIN catalog_productcategorytransfer t ON t.id = d.transfer_id
              JOIN catalog_catalogroleassignment a ON a.id = d.authority_assignment_id
              JOIN catalog_catalogscope s ON s.id = a.scope_id
             WHERE d.transfer_id = NEW.transfer_id
               AND d.decision = 'APPROVE'
               AND (
                   a.is_active IS NOT TRUE
                   OR a.user_id IS DISTINCT FROM d.reviewer_id
                   OR a.role IS DISTINCT FROM 'CATALOG_ADMIN'
                   OR s.scope_type IS DISTINCT FROM 'CATEGORY'
                   OR s.category_id IS DISTINCT FROM
                      CASE d.side WHEN 'SOURCE' THEN t.source_category_id ELSE t.target_category_id END
                   OR NOT EXISTS (
                       SELECT 1 FROM catalog_catalogrolepermission rp
                       JOIN catalog_catalogpermission p ON p.id = rp.permission_id
                       WHERE rp.role = 'CATALOG_ADMIN' AND p.code = 'catalog.permission_manage'
                   )
                   OR NOT EXISTS (
                       SELECT 1 FROM accounts_user u
                       WHERE u.id = d.reviewer_id AND u.is_active IS TRUE
                   )
                   OR d.reviewer_id = t.submitted_by_id
               )
        ) THEN
            RAISE EXCEPTION 'A transfer approval authority was revoked or is no longer valid';
        END IF;
        UPDATE catalog_productcategorytransfer
           SET status = 'APPROVED', decided_at = clock_timestamp()
         WHERE id = NEW.transfer_id AND status = 'SUBMITTED';
    END IF;
    RETURN NEW;
END;
$$;
"""


class Migration(migrations.Migration):
    dependencies = [
        ("catalog", "0040_product_category_assignment_index_name"),
    ]

    operations = [
        migrations.RunSQL(sql=FORWARD_SQL, reverse_sql=REVERSE_SQL),
    ]
