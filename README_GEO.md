# PinMarket — زیرسیستم جغرافیایی (Geo)

این فایل فقط مربوط به بخش نقشه و موقعیت است و عمداً جدا از `README.md` نگه داشته شده تا هنگام ادغام با ریپازیتوری دیگر (بخش محصول) تداخلی پیش نیاید.

- منبع: ریپازیتوری `reza-7367/pinmarket-geo` (commit `825bf59f`، snapshot شاخهٔ `feature/location-postgis`؛ پایه: `architecture/reconciliation-v3.2`)
- **ادغام‌شده در این ریپازیتوری** روی شاخهٔ `integration/geo-postgis`؛ جزئیات، تصمیم‌ها و گیت‌های باز در `GEO_INTEGRATION_NOTES_v1.md`
- طرح معماری Phase 0 (snapshot، تغییرنکرده): `GEO_ARCHITECTURE_PHASE0_v1.md`
- تصمیم‌ها: `GEO_DECISION_RECORD_v1.md` (DM-078 تا DM-089) و بخش A11 در `DECISION_LOG_EN_final.md`؛ «Next free decision ID» برابر `DM-090` است.

## وضعیت (جدول زیر وضعیت در ریپازیتوری Geo پیش از ادغام است؛ روی درخت ادغام‌شده تست‌های geo و catalog در CI پاس شده‌اند؛ جزئیات در GEO_INTEGRATION_NOTES_v1.md)

| مورد | وضعیت |
|---|---|
| PR-1: یکسان‌سازی محدودهٔ ایران در `common/geo.py` (`in_iran`, `lat_in_iran`, `lng_in_iran`) | انجام و تست‌شده در CI |
| PR-2: رفع N+1 روی `weekly_hours` در `rank_stores` (با تست تعداد کوئری) | انجام و تست‌شده در CI |
| PR-3: تغییر engine به `django.contrib.gis.db.backends.postgis` + تست در دسترس بودن PostGIS و برابری فاصله | انجام و تست‌شده در CI |
| PR-5: `UserAddress.location` (GeneratedField؛ مایگریشن `accounts.0004`، بدون GiST) | انجام و تست‌شده در CI؛ ادغام نشده |
| PR-6: انتخاب مکانی PostGIS در API نقشه (`stores/spatial.py`) | انجام و تست‌شده در CI؛ ادغام نشده |
| PR-8a: یکی کردن محدودهٔ ایران در JS با `common.geo.IRAN_BOUNDS` | انجام و تست‌شده در CI؛ ادغام نشده |
| قرارداد `RoutingProvider` در `common/routing.py` (فقط interface + پیاده‌سازی خط مستقیم؛ به هیچ جا وصل نیست) | انجام و تست‌شده در CI؛ ادغام نشده |
| تست مقیاس ۳۰ هزار فروشگاه + مرتب‌سازی KNN روی GiST (`stores/test_spatial_performance.py`) | انجام و تست‌شده در CI؛ ادغام نشده |
| PR-4: `Store.location` (GeneratedField، `geography(Point,4326)`) + ایندکس GiST؛ مایگریشن `stores.0015` | انجام و تست‌شده در CI؛ ادغام نشده |
| rate limit در API (نیازمند طراحی سراسری پشت Nginx؛ ورودی‌ها اعتبارسنجی شده‌اند)، شهر/منطقه، routing، کارایی بیش از ۳۰ هزار فروشگاه؛ selector برای صفحهٔ فهرست | هنوز انجام نشده |

## پیش‌نیازهای اجرا (مهم)

از PR-3 به بعد، Django با backend مربوط به PostGIS بالا می‌آید. بنابراین:

1. کتابخانه‌های سیستمی GDAL، GEOS و PROJ باید نصب باشند. روی Ubuntu/Debian:
   `sudo apt-get install -y gdal-bin libgdal-dev libgeos-dev libproj-dev`
2. روی هر دیتابیس (توسعه، استقرار) باید یک بار extension ساخته شود:
   `CREATE EXTENSION IF NOT EXISTS postgis;`
   این کار عمداً در مایگریشن نیست، چون به superuser نیاز دارد و با
   `POSTGRES_RUNTIME_PRIVILEGE_BOUNDARY_DESIGN_v1.md` تعارض دارد. اجرای آن بر عهدهٔ هویت migrator یا DBA است.
   دیتابیس تست را runner خود Django می‌سازد.
3. از PR-4: `django.contrib.gis` و `django.contrib.postgres` در `INSTALLED_APPS` هستند (`GistIndex` بدون دومی خطای `postgres.E005` می‌دهد).
4. PostgreSQL 18 یا بالاتر لازم است (به‌خاطر مایگریشن `catalog.0026`).

## راه‌اندازی محلی (گام‌به‌گام)

> **وضعیت راهنما:** من این مراحل را روی یک سیستم واقعی اجرا نکرده‌ام. آنچه در CI واقعاً اجرا و تأیید شده نصب بسته‌های GDAL/GEOS/PROJ روی Ubuntu، image دیتابیس `postgis/postgis:18-3.6` و اجرای تست‌هاست؛ بقیهٔ دستورها (macOS، psql، چک‌لیست مرورگر) از مستندات رسمی گرفته شده و باید در اولین اجرا راستی‌آزمایی شوند.

### ۱. کتابخانه‌های سیستمی (روی ماشینی که Django اجرا می‌شود)

Django حتی با دیتابیس داخل Docker روی خودِ ماشین برنامه به GDAL/GEOS/PROJ نیاز دارد.

- **Ubuntu/Debian (یا WSL2 روی ویندوز؛ پیشنهاد برای ویندوز):**
  `sudo apt-get update && sudo apt-get install -y gdal-bin libgdal-dev libgeos-dev libproj-dev`
- **macOS (Homebrew):** `brew install gdal geos proj`
- **ویندوز بومی:** پیشنهاد نمی‌شود (نصب GDAL دشوار است)؛ از WSL2 + Ubuntu استفاده کنید.

### ۲. دیتابیس PostgreSQL 18 + PostGIS

**روش الف — Docker (ساده‌ترین):**
```bash
docker run --name pinmarket-pg -e POSTGRES_PASSWORD=postgres -e POSTGRES_DB=pinmarket_local_dev \
  -p 5432:5432 -d postgis/postgis:18-3.6
```
**روش ب — نصب مستقیم:** PostgreSQL 18 و بستهٔ PostGIS مربوط به آن (روی Ubuntu معمولاً از مخزن PGDG؛ نام بسته چیزی شبیه `postgresql-18-postgis-3`).

### ۳. فعال‌سازی extension (یک بار برای هر دیتابیس؛ نیازمند superuser)

```bash
psql -h localhost -U postgres -d pinmarket_local_dev -c "CREATE EXTENSION IF NOT EXISTS postgis;"
psql -h localhost -U postgres -d pinmarket_local_dev -c "SELECT PostGIS_Version();"   # باید یک نسخه چاپ کند
```
(در image بالا ممکن است از قبل فعال باشد؛ دستور idempotent است.)

### ۴. فایل `.env`

```
DJANGO_SECRET_KEY=یک-رشته-تصادفی-بلند
DJANGO_DEBUG=1
DB_NAME=pinmarket_local_dev
DB_USER=postgres
DB_PASSWORD=postgres
DB_HOST=localhost
DB_PORT=5432
```

### ۵. اجرا

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
```
**اگر دیتابیس توسعهٔ قدیمی با داده دارید، اول پشتیبان بگیرید:** `pg_dump -h localhost -U postgres pinmarket_local_dev > backup.sql`
(مایگریشن‌های `stores.0015` و `accounts.0004` جدول‌ها را بازنویسی می‌کنند و قفل می‌گیرند؛ روی داده‌ی کم سریع است.)
```bash
python manage.py migrate
python manage.py createsuperuser
python manage.py runserver
```

### ۶. راستی‌آزمایی داده

```bash
python manage.py shell -c "from stores.models import Store; print(Store.objects.count(), Store.objects.exclude(location=None).count())"
```
عدد دوم باید برابر تعداد فروشگاه‌هایی باشد که عرض و طول دارند (`location` خودکار از آن‌ها ساخته می‌شود).

### ۷. اجرای تست‌های geo

```bash
python manage.py test --tag geo --verbosity 2
```
کاربر دیتابیس برای ساخت دیتابیس تست باید اجازهٔ `CREATEDB` و ساخت extension (superuser) داشته باشد. تست‌ها هرگز روی SQLite اجرا نمی‌شوند.

### ۸. چک‌لیست دستی در مرورگر (تا کنون توسط هیچ‌کس انجام نشده)

۱. صفحهٔ نقشهٔ فروشگاه‌ها (`/map/`) باز شود و مارکرها نمایش داده شوند.
۲. zoom و جابه‌جایی: بعد از هر حرکت (۳۵۰ms) مارکرها به‌روز شوند؛ zoom خیلی دور و عبور از لبهٔ نقشه نباید پیام «دریافت فروشگاه‌ها ممکن نشد» بدهد.
۳. تعیین موقعیت با GPS یا انتخاب روی نقشه (نوار موقعیت) و فیلتر شعاع ۱/۲/۳/۵/۱۰ کیلومتر.
۴. ثبت فروشگاه: انتخاب نقطه روی نقشه داخل ایران پذیرفته و خارج از ایران رد شود (پیام «خارج از محدوده‌ی ایران»).
۵. پروفایل → آدرس‌ها و صفحهٔ ثبت سفارش: انتخاب موقعیت روی نقشه کار کند و هزینهٔ ارسال مثل قبل محاسبه شود.
۶. در کنسول مرورگر خطای جاوااسکریپت نباشد.

### ۹. خطاهای رایج

| پیام | علت و راه‌حل |
|---|---|
| `Could not find the GDAL library` | `libgdal-dev` نصب نیست. روی macOS Apple Silicon ممکن است لازم باشد در `settings.py` مقدارهای `GDAL_LIBRARY_PATH` و `GEOS_LIBRARY_PATH` را دستی بدهید (مثلاً زیر `/opt/homebrew/lib/`)؛ فقط `.env` کافی نیست. |
| `type "geography" does not exist` | extension روی همان دیتابیس ساخته نشده (مرحلهٔ ۳). |
| `permission denied to create extension "postgis"` | با کاربر superuser اجرا کنید. |
| `catalog.0026` خطا می‌دهد | PostgreSQL کمتر از ۱۸ است. |
| `postgres.E005` | `django.contrib.postgres` از `INSTALLED_APPS` حذف شده؛ برای `GistIndex` لازم است. |

## Store.location (PR-4)

- `latitude` و `longitude` (Decimal 9,6) همچنان منبع حقیقت‌اند و تغییری نکرده‌اند. `location` فقط‌خواندنی و مشتق‌شده است:
  `ST_SetSRID(ST_MakePoint(lng, lat), 4326)::geography` (ترتیب PostGIS: طول، عرض)؛ اگر هر کدام NULL باشد یا خارج از بازهٔ lat∈[-90,90] / lng∈[-180,180] باشد، NULL (DM-090؛ نه نقطهٔ «پیچانده‌شده»). Decimalهای اصلی هیچ‌وقت تغییر نمی‌کنند؛ قبل از مایگریشن: `python manage.py report_invalid_coordinates`.
- ایندکس: `stores_store_location_gist` (GiST). مایگریشن `0015` فقط به `0014` وابسته است.
- هشدار عملیاتی: افزودن ستون STORED جدول را بازنویسی می‌کند و قفل ACCESS EXCLUSIVE می‌گیرد؛ ایندکس هم CONCURRENTLY نیست. برای جدول کوچک قابل‌قبول است، وگرنه در پنجرهٔ نگهداری اجرا شود.
- هنگام ادغام با شاخهٔ محصول: اگر آن شاخه هم مایگریشن جدید `stores` دارد، شمارهٔ `0015` تداخل می‌کند؛ باید یکی تغییر شماره بدهد یا merge migration ساخته شود.

## قواعد این زیرسیستم

- قانون هزینهٔ ارسال (فاصلهٔ خط مستقیم، `haversine_km` با `EARTH_RADIUS_KM = 6371.0088`) تغییر نکرده است. PostGIS فقط برای انتخاب فروشگاه‌های نزدیک به کار می‌رود، نه برای مبلغ.
  حالت `sphere` در PostGIS با haversine پروژه هم‌خوان است (تست دارد)؛ حالت پیش‌فرض spheroid حدود ۰٫۳٪ فرق دارد و ممکن است مبلغ گردشده را جابه‌جا کند.
- مختصات `Order.latitude/longitude` عکس تاریخی و تغییرناپذیرند؛ دست‌نخورده می‌مانند.
- بدون تأیید جداگانه: سرویس پولی یا نیازمند API key، و ایمپورت دادهٔ بزرگ مرزی/جغرافیایی اضافه نمی‌شود.
- مدل‌های `Product`/`ProductModel`/`ProductVariant` و معماری کاتالوگ در دامنهٔ این بخش نیستند.

## تست و CI

- فایل workflow: `.github/workflows/tests.yml` (PostgreSQL 18 + PostGIS 3.6 در GitHub Actions؛ تست‌ها هرگز روی SQLite اجرا نمی‌شوند).
- job «geo tests (required)»: فقط تست‌های دارای تگ `geo` (`python manage.py test --tag geo`). تست جدید geo باید با `@tag('geo')` علامت بخورد.
- job «full suite (informational)»: کل مجموعه با `continue-on-error`. هنگام نوشتن این فایل ۱۶ تست قدیمی در `stores.test_admin_review` و `orders.tests` شکست می‌خوردند که روی commit پایه هم همین‌طور بودند (به نظر می‌رسد با تغییر `weekly_hours` قدیمی شده‌اند). این‌ها بخشی از کار geo نیستند.

اجرای محلی (با Django و PostGIS نصب‌شده):

```bash
python manage.py test --tag geo --verbosity 2
```

## نقشهٔ راه (پیشنهادی، هنوز اجرا نشده)

PR-4 `Store.location` + GiST → PR-5 `UserAddress.location` → PR-6 selectorهای مکانی (دو مرحله‌ای: PostGIS نزدیک‌ترین N، سپس مرتب‌سازی فعلی در پایتون) → PR-7 API → PR-8 رابط Leaflet (شامل یکی کردن دو کپی `inIran` در JS) → PR-9+ شهر/منطقه، routing، کارایی و امنیت.

مایگریشن‌های مربوط به geo باید طبق قاعدهٔ expand/contract و با هماهنگی با شاخهٔ محصول نوشته شوند تا leaf node تداخلی در مایگریشن‌ها ایجاد نشود.

## Rate limit برای API نقشه (پیشنهاد؛ اجرا و تست نشده)

عمداً در Django ساخته نشد: پشت Nginx، `REMOTE_ADDR` آدرس خود proxy است و یک محدودکنندهٔ داخل برنامه همهٔ کاربران را در یک سطل می‌ریزد (RISK-05: تنظیم proxy هنوز انجام نشده). جای درست آن لایهٔ Nginx است که IP واقعی را می‌بیند. نمونهٔ تنظیم (باید روی سرور واقعی آزمایش شود):

```nginx
# http { ... }
limit_req_zone $binary_remote_addr zone=map_api:10m rate=60r/m;

# server { ... }
location = /api/nearby/ {
    limit_req zone=map_api burst=30 nodelay;
    limit_req_status 429;
    proxy_pass http://app;
}
```

پیش‌نیاز: Nginx باید IP کلاینت را درست ببیند (اگر پشت CDN/لایهٔ دیگری است، `real_ip_header` و `set_real_ip_from`). مقدارها حدسی‌اند و باید با ترافیک واقعی تنظیم شوند. API اکنون ورودی را اعتبارسنجی می‌کند و خروجی را به ۳۰۰ ردیف محدود می‌کند.

## شهر / منطقه (Cities / Regions) — عمداً پیاده‌سازی نشد

دلایل: (۱) هیچ کدی هنوز به آن نیاز ندارد (`UserAddress.province/city` رشتهٔ آزاد است و جست‌وجوی نزدیک‌ترین فروشگاه به شهر وابسته نیست) و اصل «بدون انتزاع غیرضروری» را نقض می‌کند؛ (۲) منبع داده‌ی مرزها مجوز مسئله‌دار دارد (GADM غیرتجاری، OSM تحت ODbL، منابع رسمی ایران نامشخص) و طبق بریف بدون تأیید دادهٔ بزرگ وارد نمی‌شود؛ (۳) جدول تهی بدون داده ارزشی ندارد و مایگریشن اضافه به شاخهٔ محصول می‌افزاید.
طرح پیشنهادی برای زمانی که نیاز واقعی پیدا شد: اپ جدا (`geo`) با `Province` و `City` (نام فارسی، slug، `centroid` به‌صورت geography Point، اختیاری `boundary` MultiPolygon با GiST) و کلید خارجی اختیاری از `Store`/`UserAddress` به `City`؛ مایگریشن‌های اپ جدید با وابستگی صفر به اپ‌های دیگر؛ داده‌ی اولیه فقط از منبع با مجوز روشن و پس از تأیید مالک.

## نسخهٔ هدف PostGIS (DM-091)

سری **3.6.x** در همهٔ workflowها (image `postgis/postgis:18-3.6`، اثبات privilege، و اثبات pgsodium+PostGIS با بستهٔ PGDG نسخهٔ 3.6.4). هر job نسخه‌ها را چاپ می‌کند و خارج از 3.6.x شکست می‌خورد. آخرین مقدار تأییدشده: PostgreSQL 18.6/18.7، PostGIS 3.6.4، pgsodium 3.1.11 (جزئیات: `GEO_INTEGRATION_NOTES_v1.md`).
