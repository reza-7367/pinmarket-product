from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("catalog", "0004_category_attributes"),
    ]

    operations = [
        migrations.AddConstraint(
            model_name="categoryattribute",
            constraint=models.CheckConstraint(
                condition=models.Q(is_required=False) | models.Q(is_enabled=True),
                name="catalog_category_attribute_required_enabled",
            ),
        ),
    ]
