import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models
from django.db.models import Q


class Migration(migrations.Migration):
    dependencies = [("catalog", "0013_variant_package_integrity"), migrations.swappable_dependency(settings.AUTH_USER_MODEL)]

    operations = [
        migrations.CreateModel(name="GTINIdentifier", fields=[
            ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
            ("gtin14", models.CharField(max_length=14, unique=True)), ("created_at", models.DateTimeField(auto_now_add=True)),
            ("created_by", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name="created_catalog_gtin_identifiers", to=settings.AUTH_USER_MODEL)),
        ], options={"ordering": ("gtin14",)}),
        migrations.CreateModel(name="GTINChangeRequest", fields=[
            ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
            ("action", models.CharField(choices=[("ASSIGN", "تخصیص اولیه"), ("REVOKE", "ابطال"), ("REASSIGN", "تخصیص مجدد"), ("CORRECT", "اصلاح تخصیص")], max_length=12)),
            ("status", models.CharField(choices=[("PENDING", "در انتظار بررسی"), ("APPROVED", "تأییدشده"), ("REJECTED", "ردشده"), ("CANCELLED", "لغوشده")], default="PENDING", max_length=12)),
            ("reason", models.TextField()), ("review_note", models.TextField(blank=True)),
            ("created_at", models.DateTimeField(auto_now_add=True)), ("reviewed_at", models.DateTimeField(blank=True, null=True)),
            ("identifier", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name="change_requests", to="catalog.gtinidentifier")),
            ("requested_by", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="requested_catalog_gtin_changes", to=settings.AUTH_USER_MODEL)),
            ("reviewed_by", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name="reviewed_catalog_gtin_changes", to=settings.AUTH_USER_MODEL)),
            ("target_revision", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name="gtin_change_requests", to="catalog.variantpackagerevision")),
        ], options={"ordering": ("-created_at", "-id")}),
        migrations.CreateModel(name="GTINAssignment", fields=[
            ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
            ("created_at", models.DateTimeField(auto_now_add=True)),
            ("identifier", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="assignments", to="catalog.gtinidentifier")),
            ("package_revision", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="gtin_assignments", to="catalog.variantpackagerevision")),
            ("request", models.OneToOneField(on_delete=django.db.models.deletion.PROTECT, related_name="created_assignment", to="catalog.gtinchangerequest")),
            ("supersedes", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name="superseded_by", to="catalog.gtinassignment")),
        ], options={"ordering": ("-created_at", "-id")}),
        migrations.AddField(model_name="gtinchangerequest", name="prior_assignment", field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name="successor_requests", to="catalog.gtinassignment")),
        migrations.CreateModel(name="GTINCurrentAssignment", fields=[
            ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
            ("activated_at", models.DateTimeField(auto_now_add=True)),
            ("assignment", models.OneToOneField(on_delete=django.db.models.deletion.PROTECT, related_name="current_record", to="catalog.gtinassignment")),
            ("identifier", models.OneToOneField(on_delete=django.db.models.deletion.PROTECT, related_name="current_assignment", to="catalog.gtinidentifier")),
            ("package_revision", models.OneToOneField(on_delete=django.db.models.deletion.PROTECT, related_name="current_gtin_assignment", to="catalog.variantpackagerevision")),
        ], options={"ordering": ("identifier_id",)}),
        migrations.CreateModel(name="GTINChangeEvent", fields=[
            ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
            ("event_type", models.CharField(choices=[("REQUESTED", "ثبت درخواست"), ("APPROVED", "تأیید"), ("REJECTED", "رد"), ("CANCELLED", "لغو")], max_length=12)),
            ("note", models.TextField(blank=True)), ("created_at", models.DateTimeField(auto_now_add=True)),
            ("actor", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name="catalog_gtin_events", to=settings.AUTH_USER_MODEL)),
            ("request", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="events", to="catalog.gtinchangerequest")),
        ], options={"ordering": ("created_at", "id")}),
        migrations.AddConstraint(model_name="gtinchangerequest", constraint=models.CheckConstraint(condition=Q(action__in=["ASSIGN", "REVOKE", "REASSIGN", "CORRECT"]), name="catalog_gtin_request_action_valid")),
        migrations.AddConstraint(model_name="gtinchangerequest", constraint=models.CheckConstraint(condition=Q(status__in=["PENDING", "APPROVED", "REJECTED", "CANCELLED"]), name="catalog_gtin_request_status_valid")),
        migrations.AddConstraint(model_name="gtinchangerequest", constraint=models.CheckConstraint(condition=(Q(action="ASSIGN", identifier__isnull=False, target_revision__isnull=False, prior_assignment__isnull=True) | Q(action="REVOKE", identifier__isnull=True, target_revision__isnull=True, prior_assignment__isnull=False) | Q(action="REASSIGN", identifier__isnull=False, target_revision__isnull=False, prior_assignment__isnull=False) | Q(action="CORRECT", identifier__isnull=False, target_revision__isnull=False, prior_assignment__isnull=False)), name="catalog_gtin_request_shape_valid")),
        migrations.AddConstraint(model_name="gtinchangerequest", constraint=models.CheckConstraint(condition=(Q(status="PENDING", reviewed_by__isnull=True, reviewed_at__isnull=True) | Q(status__in=["APPROVED", "REJECTED"], reviewed_by__isnull=False, reviewed_at__isnull=False) | Q(status="CANCELLED", reviewed_by__isnull=True, reviewed_at__isnull=True)), name="catalog_gtin_request_review_state_valid")),
        migrations.AddConstraint(model_name="gtinchangerequest", constraint=models.UniqueConstraint(fields=("identifier",), condition=Q(status="PENDING", identifier__isnull=False), name="catalog_gtin_pending_identifier_uniq")),
        migrations.AddConstraint(model_name="gtinchangerequest", constraint=models.UniqueConstraint(fields=("target_revision",), condition=Q(status="PENDING", target_revision__isnull=False), name="catalog_gtin_pending_target_uniq")),
        migrations.AddConstraint(model_name="gtinchangerequest", constraint=models.UniqueConstraint(fields=("prior_assignment",), condition=Q(status="PENDING", prior_assignment__isnull=False), name="catalog_gtin_pending_prior_uniq")),
    ]
