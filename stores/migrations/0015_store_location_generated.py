"""Store.location: geography(Point,4326) مشتق‌شده از longitude/latitude + ایندکس GiST.

نکتهٔ عملیاتی: افزودن ستون STORED generated جدول stores را بازنویسی می‌کند و
قفل ACCESS EXCLUSIVE می‌گیرد؛ ساخت ایندکس هم CONCURRENTLY نیست. برای جدول کوچک فروشگاه‌ها
قابل‌قبول است؛ در استقرار بزرگ‌تر در پنجرهٔ نگهداری اجرا شود.
قاعدهٔ مختصات (DM-090): اگر lat/lng ناقص یا خارج از [-90,90]/[-180,180] باشد ستون NULL می‌شود
(نه نقطهٔ پیچانده‌شده)؛ Decimalهای اصلی دست‌نخورده می‌مانند. گزارش قبل از مایگریشن: manage.py report_invalid_coordinates.
پیش‌نیاز: extension «postgis» روی دیتابیس (در مایگریشن ساخته نمی‌شود؛ README_GEO.md).
"""
import django.contrib.gis.db.models.fields
import django.contrib.postgres.indexes
import django.db.models.functions.comparison
from django.db import migrations, models
from django.db.models import Case, Func, Q, Value, When


class Migration(migrations.Migration):

    dependencies = [
        ('stores', '0014_storeeditrequest'),
    ]

    operations = [
        migrations.AddField(
            model_name='store',
            name='location',
            field=models.GeneratedField(
                db_persist=True,
                expression=Case(
                    When(
                        Q(
                            latitude__gte=-90,
                            latitude__lte=90,
                            longitude__gte=-180,
                            longitude__lte=180,
                        ),
                        then=django.db.models.functions.comparison.Cast(
                            Func(
                                Func(
                                    django.db.models.functions.comparison.Cast(
                                        'longitude', models.FloatField()
                                    ),
                                    django.db.models.functions.comparison.Cast(
                                        'latitude', models.FloatField()
                                    ),
                                    function='ST_MakePoint',
                                ),
                                Value(4326),
                                function='ST_SetSRID',
                            ),
                            output_field=django.contrib.gis.db.models.fields.PointField(
                                geography=True, spatial_index=False, srid=4326
                            ),
                        ),
                    ),
                    default=Value(None),
                    output_field=django.contrib.gis.db.models.fields.PointField(
                        geography=True, spatial_index=False, srid=4326
                    ),
                ),
                output_field=django.contrib.gis.db.models.fields.PointField(
                    geography=True, null=True, spatial_index=False, srid=4326
                ),
                verbose_name='موقعیت مکانی (مشتق‌شده)',
            ),
        ),
        migrations.AddIndex(
            model_name='store',
            index=django.contrib.postgres.indexes.GistIndex(
                fields=['location'], name='stores_store_location_gist'
            ),
        ),
    ]
