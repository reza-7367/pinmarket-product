"""stores_store: CHECK constraint بر مختصات، با NOT VALID (DM-092).

Invariant برای INSERT/UPDATEهای جدید:
  - latitude و longitude یا هر دو NULL‌اند یا هر دو مقدار دارند؛
  - latitude در [-90, 90] و longitude در [-180, 180]؛ NaN پذیرفته نمی‌شود.

عمداً NOT VALID است: ردیف‌های قدیمی بررسی/اسکن نمی‌شوند و حذف یا دستکاری هم نمی‌شوند.
عواقب عملیاتی (مهم):
  * ADD CONSTRAINT ... NOT VALID فقط یک قفل کوتاه ACCESS EXCLUSIVE می‌گیرد و جدول را اسکن/بازنویسی نمی‌کند.
  * PostgreSQL محدودیت را روی «نسخهٔ جدید» هر ردیف اعمال می‌کند؛ پس هر UPDATE روی ردیف قدیمیِ نامعتبر
    (حتی تغییر نام) تا اصلاح مختصاتش با IntegrityError رد می‌شود. قبل از استقرار:
    python manage.py report_invalid_coordinates
  * VALIDATE عمداً اجرا نمی‌شود. پس از audit و پاک‌سازی داده:
        ALTER TABLE stores_store VALIDATE CONSTRAINT stores_store_lat_lng_wgs84_chk;
    (قفل SHARE UPDATE EXCLUSIVE؛ نوشتن‌ها را متوقف نمی‌کند.)
برگشت‌پذیر: reverse مایگریشن constraint را حذف می‌کند.
constraint عمداً در state مدل Django نیست (Django از NOT VALID پشتیبانی نمی‌کند)؛ makemigrations آن را نمی‌بیند.
"""
from django.db import migrations

ADD_SQL = """
ALTER TABLE stores_store
    ADD CONSTRAINT stores_store_lat_lng_wgs84_chk
    CHECK (
        (latitude IS NULL AND longitude IS NULL)
        OR (
            latitude IS NOT NULL AND longitude IS NOT NULL
            AND latitude <> 'NaN'::numeric AND longitude <> 'NaN'::numeric
            AND latitude BETWEEN -90 AND 90
            AND longitude BETWEEN -180 AND 180
        )
    ) NOT VALID;
"""
DROP_SQL = "ALTER TABLE stores_store DROP CONSTRAINT IF EXISTS stores_store_lat_lng_wgs84_chk;"


class Migration(migrations.Migration):

    dependencies = [
        ('stores', '0015_store_location_generated'),
    ]

    operations = [
        migrations.RunSQL(sql=ADD_SQL, reverse_sql=DROP_SQL),
    ]
