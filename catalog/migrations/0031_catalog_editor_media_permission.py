from django.db import migrations


def grant_editor_media_management(apps, schema_editor):
    Permission = apps.get_model("catalog", "CatalogPermission")
    RolePermission = apps.get_model("catalog", "CatalogRolePermission")
    permission = Permission.objects.filter(code="catalog.media_manage").first()
    if permission is None:
        raise RuntimeError("catalog.media_manage permission is required before granting it to Catalog Editor.")
    RolePermission.objects.get_or_create(role="CATALOG_EDITOR", permission_id=permission.pk)


class Migration(migrations.Migration):
    dependencies = [
        ("catalog", "0030_catalog_media_usage"),
    ]

    operations = [
        migrations.RunPython(grant_editor_media_management, migrations.RunPython.noop),
    ]
