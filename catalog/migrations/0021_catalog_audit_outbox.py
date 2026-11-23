import django.db.models.deletion
import uuid
from django.conf import settings
from django.db import migrations, models


FORWARD_SQL = """
CREATE OR REPLACE FUNCTION catalog_audit_event_immutable_fn()
RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF TG_OP = 'UPDATE'
       AND OLD.actor_id IS NOT NULL
       AND NEW.actor_id IS NULL
       AND NEW.event_id IS NOT DISTINCT FROM OLD.event_id
       AND NEW.action IS NOT DISTINCT FROM OLD.action
       AND NEW.entity_type IS NOT DISTINCT FROM OLD.entity_type
       AND NEW.entity_id IS NOT DISTINCT FROM OLD.entity_id
       AND NEW.revision_type IS NOT DISTINCT FROM OLD.revision_type
       AND NEW.revision_id IS NOT DISTINCT FROM OLD.revision_id
       AND NEW.before_state IS NOT DISTINCT FROM OLD.before_state
       AND NEW.after_state IS NOT DISTINCT FROM OLD.after_state
       AND NEW.reason IS NOT DISTINCT FROM OLD.reason
       AND NEW.correlation_id IS NOT DISTINCT FROM OLD.correlation_id
       AND NEW.occurred_at IS NOT DISTINCT FROM OLD.occurred_at THEN
        RETURN NEW;
    END IF;
    RAISE EXCEPTION 'Catalog audit events are append-only (except actor FK nullification)';
END;
$$;
CREATE TRIGGER catalog_audit_event_immutable
BEFORE UPDATE OR DELETE ON catalog_catalogauditevent
FOR EACH ROW EXECUTE FUNCTION catalog_audit_event_immutable_fn();

CREATE OR REPLACE FUNCTION catalog_outbox_guard_fn()
RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF TG_OP = 'DELETE' THEN
        RAISE EXCEPTION 'Catalog outbox events cannot be deleted';
    END IF;
    IF NEW.event_id IS DISTINCT FROM OLD.event_id
       OR NEW.event_type IS DISTINCT FROM OLD.event_type
       OR NEW.aggregate_type IS DISTINCT FROM OLD.aggregate_type
       OR NEW.aggregate_id IS DISTINCT FROM OLD.aggregate_id
       OR NEW.schema_version IS DISTINCT FROM OLD.schema_version
       OR NEW.payload IS DISTINCT FROM OLD.payload
       OR NEW.created_at IS DISTINCT FROM OLD.created_at THEN
        RAISE EXCEPTION 'Catalog outbox event identity and payload are immutable';
    END IF;
    IF NEW.attempt_count < OLD.attempt_count THEN
        RAISE EXCEPTION 'Catalog outbox attempt count cannot decrease';
    END IF;
    IF OLD.status = 'DELIVERED' OR OLD.status = 'DEAD' THEN
        RAISE EXCEPTION 'Terminal Catalog outbox events cannot be changed';
    END IF;
    IF NEW.status NOT IN ('PENDING', 'PROCESSING', 'DELIVERED', 'DEAD') THEN
        RAISE EXCEPTION 'Invalid Catalog outbox status';
    END IF;
    RETURN NEW;
END;
$$;
CREATE TRIGGER catalog_outbox_guard
BEFORE UPDATE OR DELETE ON catalog_catalogoutboxevent
FOR EACH ROW EXECUTE FUNCTION catalog_outbox_guard_fn();
"""

REVERSE_SQL = """
DROP TRIGGER IF EXISTS catalog_outbox_guard ON catalog_catalogoutboxevent;
DROP FUNCTION IF EXISTS catalog_outbox_guard_fn();
DROP TRIGGER IF EXISTS catalog_audit_event_immutable ON catalog_catalogauditevent;
DROP FUNCTION IF EXISTS catalog_audit_event_immutable_fn();
"""


class Migration(migrations.Migration):
    dependencies = [
        ("catalog", "0020_catalog_scope_assignment_guards"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name="CatalogAuditEvent",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("event_id", models.UUIDField(default=uuid.uuid4, editable=False, unique=True)),
                ("action", models.CharField(max_length=64)),
                ("entity_type", models.CharField(max_length=48)),
                ("entity_id", models.PositiveBigIntegerField()),
                ("revision_type", models.CharField(blank=True, max_length=48)),
                ("revision_id", models.PositiveBigIntegerField(blank=True, null=True)),
                ("before_state", models.JSONField(blank=True, null=True)),
                ("after_state", models.JSONField(blank=True, null=True)),
                ("reason", models.TextField(blank=True)),
                ("correlation_id", models.UUIDField()),
                ("occurred_at", models.DateTimeField(auto_now_add=True)),
                ("actor", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name="catalog_audit_events", to=settings.AUTH_USER_MODEL)),
            ],
            options={"ordering": ("occurred_at", "id")},
        ),
        migrations.CreateModel(
            name="CatalogOutboxEvent",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("event_id", models.UUIDField(unique=True)),
                ("event_type", models.CharField(max_length=96)),
                ("aggregate_type", models.CharField(max_length=48)),
                ("aggregate_id", models.PositiveBigIntegerField()),
                ("schema_version", models.PositiveSmallIntegerField(default=1)),
                ("payload", models.JSONField(default=dict)),
                ("status", models.CharField(choices=[("PENDING", "در انتظار"), ("PROCESSING", "در حال پردازش"), ("DELIVERED", "تحویل‌شده"), ("DEAD", "متوقف‌شده")], default="PENDING", max_length=12)),
                ("attempt_count", models.PositiveIntegerField(default=0)),
                ("next_attempt_at", models.DateTimeField()),
                ("delivered_at", models.DateTimeField(blank=True, null=True)),
                ("last_error", models.CharField(blank=True, max_length=500)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
            ],
            options={"ordering": ("created_at", "id")},
        ),
        migrations.AddIndex(model_name="catalogauditevent", index=models.Index(fields=["entity_type", "entity_id", "occurred_at"], name="catalog_audit_entity_time_idx")),
        migrations.AddIndex(model_name="catalogauditevent", index=models.Index(fields=["actor", "occurred_at"], name="catalog_audit_actor_time_idx")),
        migrations.AddIndex(model_name="catalogauditevent", index=models.Index(fields=["action", "occurred_at"], name="catalog_audit_action_time_idx")),
        migrations.AddIndex(model_name="catalogoutboxevent", index=models.Index(fields=["status", "next_attempt_at", "created_at"], name="catalog_outbox_ready_idx")),
        migrations.AddIndex(model_name="catalogoutboxevent", index=models.Index(fields=["aggregate_type", "aggregate_id", "created_at"], name="catalog_outbox_aggregate_idx")),
        migrations.AddConstraint(model_name="catalogoutboxevent", constraint=models.CheckConstraint(condition=models.Q(("status__in", ["PENDING", "PROCESSING", "DELIVERED", "DEAD"])), name="catalog_outbox_status_valid")),
        migrations.AddConstraint(model_name="catalogoutboxevent", constraint=models.CheckConstraint(condition=models.Q(("attempt_count__gte", 0)), name="catalog_outbox_attempt_nonnegative")),
        migrations.AddConstraint(model_name="catalogoutboxevent", constraint=models.CheckConstraint(condition=models.Q(models.Q(("status", "DELIVERED"), ("delivered_at__isnull", False)), models.Q(("status__in", ["PENDING", "PROCESSING", "DEAD"]), ("delivered_at__isnull", True)), _connector="OR"), name="catalog_outbox_delivery_state_consistent")),
        migrations.RunSQL(FORWARD_SQL, REVERSE_SQL),
    ]
