"""UserAddress.location: geography(Point,4326) مشتق‌شده از longitude/latitude (بدون ایندکس).

نکتهٔ عملیاتی: ستون STORED جدول را بازنویسی می‌کند (قفل ACCESS EXCLUSIVE).
قاعدهٔ مختصات (DM-090): اگر lat/lng ناقص یا خارج از [-90,90]/[-180,180] باشد ستون NULL می‌شود
(نه نقطهٔ پیچانده‌شده)؛ Decimalهای اصلی دست‌نخورده می‌مانند. گزارش قبل از مایگریشن: manage.py report_invalid_coordinates.
پیش‌نیاز: extension «postgis» روی دیتابیس (README_GEO.md).
"""
import django.contrib.gis.db.models.fields
import django.db.models.functions.comparison
from django.db import migrations, models
from django.db.models import Case, Func, Q, Value, When


class Migration(migrations.Migration):

    dependencies = [
        ('accounts', '0003_useraddress_latitude_longitude'),
    ]

    operations = [
        migrations.AddField(
            model_name='useraddress',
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
    ]
