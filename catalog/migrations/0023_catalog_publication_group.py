# Generated manually for the publication-group boundary.
from django.conf import settings
import uuid

from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):

    dependencies = [
        ("catalog", "0022_catalog_review_workflow"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name="CatalogPublicationGroup",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("public_id", models.UUIDField(default=uuid.uuid4, editable=False, unique=True)),
                ("status", models.CharField(choices=[("DRAFT", "پیش‌نویس"), ("PUBLISHED", "منتشرشده")], default="DRAFT", max_length=12)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("published_at", models.DateTimeField(blank=True, null=True)),
                ("created_by", models.ForeignKey(
                    on_delete=django.db.models.deletion.PROTECT,
                    related_name="created_catalog_publication_groups",
                    to=settings.AUTH_USER_MODEL,
                )),
            ],
            options={"ordering": ("-created_at", "-id")},
        ),
        migrations.CreateModel(
            name="CatalogPublicationGroupMember",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("position", models.PositiveIntegerField()),
                ("group", models.ForeignKey(
                    on_delete=django.db.models.deletion.PROTECT,
                    related_name="members",
                    to="catalog.catalogpublicationgroup",
                )),
                ("review_request", models.OneToOneField(
                    on_delete=django.db.models.deletion.PROTECT,
                    related_name="publication_group_member",
                    to="catalog.catalogreviewrequest",
                )),
            ],
            options={"ordering": ("position", "id")},
        ),
        migrations.AddConstraint(
            model_name="catalogpublicationgroup",
            constraint=models.CheckConstraint(
                condition=(
                    models.Q(status="DRAFT", published_at__isnull=True)
                    | models.Q(status="PUBLISHED", published_at__isnull=False)
                ),
                name="catalog_publication_group_status_timestamp",
            ),
        ),
        migrations.AddConstraint(
            model_name="catalogpublicationgroupmember",
            constraint=models.UniqueConstraint(
                fields=("group", "position"),
                name="catalog_publication_group_position_uniq",
            ),
        ),
        migrations.RunSQL(
            sql="""
            CREATE FUNCTION catalog_publication_group_guard() RETURNS trigger AS $$
            BEGIN
                IF TG_OP = 'DELETE' THEN
                    RAISE EXCEPTION 'catalog publication group is immutable';
                END IF;
                IF OLD.public_id <> NEW.public_id
                   OR OLD.created_by_id <> NEW.created_by_id
                   OR OLD.created_at <> NEW.created_at
                   OR (OLD.status = 'PUBLISHED' AND (
                        NEW.status <> OLD.status OR NEW.published_at <> OLD.published_at
                   ))
                   OR (OLD.status = 'DRAFT' AND NEW.status NOT IN ('DRAFT', 'PUBLISHED'))
                THEN
                    RAISE EXCEPTION 'invalid catalog publication group mutation';
                END IF;
                RETURN NEW;
            END;
            $$ LANGUAGE plpgsql;

            CREATE TRIGGER catalog_publication_group_guard
            BEFORE UPDATE OR DELETE ON catalog_catalogpublicationgroup
            FOR EACH ROW EXECUTE FUNCTION catalog_publication_group_guard();

            CREATE FUNCTION catalog_publication_group_member_guard() RETURNS trigger AS $catalog_publication_group_member$
            BEGIN
                IF TG_OP = 'INSERT' THEN
                    IF EXISTS (
                        SELECT 1 FROM catalog_catalogpublicationgroup
                        WHERE id = NEW.group_id AND status = 'PUBLISHED'
                    ) THEN
                        RAISE EXCEPTION 'published catalog publication group membership is immutable';
                    END IF;
                    RETURN NEW;
                END IF;
                RAISE EXCEPTION 'catalog publication group membership is immutable';
            END;
            $catalog_publication_group_member$ LANGUAGE plpgsql;

            CREATE TRIGGER catalog_publication_group_member_guard
            BEFORE INSERT OR UPDATE OR DELETE ON catalog_catalogpublicationgroupmember
            FOR EACH ROW EXECUTE FUNCTION catalog_publication_group_member_guard();
            """,
            reverse_sql="""
            DROP TRIGGER IF EXISTS catalog_publication_group_member_guard ON catalog_catalogpublicationgroupmember;
            DROP FUNCTION IF EXISTS catalog_publication_group_member_guard();
            DROP TRIGGER IF EXISTS catalog_publication_group_guard ON catalog_catalogpublicationgroup;
            DROP FUNCTION IF EXISTS catalog_publication_group_guard();
            """,
        ),
    ]
