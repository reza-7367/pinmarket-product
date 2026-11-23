from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):
    """Reflect required Product.category in Django state only.

    Migration 0036 installs a PostgreSQL CHECK ... NOT VALID constraint.
    It rejects NULL on every new or updated row while leaving untouched
    legacy rows alone. This state-only AlterField makes application
    validation and generated forms treat category as required without
    rewriting legacy rows or weakening the database write boundary.
    """

    dependencies = [
        ("catalog", "0036_product_identity_category_authority"),
    ]

    operations = [
        migrations.SeparateDatabaseAndState(
            database_operations=[],
            state_operations=[
                migrations.AlterField(
                    model_name="product",
                    name="category",
                    field=models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="products",
                        to="catalog.category",
                    ),
                ),
            ],
        ),
    ]
