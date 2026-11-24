# ممیزی Product/Catalog — baseline `4ec77d9`

تاریخ: 2026-11-24 · مخزن: `reza-7367/pinmarket-product` · شاخه مبنا: `main`
SHA: `4ec77d9d0e9bcb4b24ee74b864741dbe54825427` · Tree: `c0be68e78126cd772aa1cf772aa2af2f60e12dce`

برچسب‌ها: **[تأییدشده]** = مستقیم از سورس/GitHub بررسی شد · **[ادعای مأموریت]** = از متن مأموریت، مستقل بازبینی نشد.

## ۱. Baseline

- [تأییدشده] `main` برابر SHA بالا است؛ ۳۷۵ فایل tracked؛ working tree تمیز؛ ۲۲ فایل `.sql` tracked.
- [تأییدشده، بررسی ایستا] ۷۵ migration (catalog 44، stores 16، accounts 5، orders 5، measurement 3، cart 1، media_assets 1)؛ بدون شماره تکراری، بدون شکاف، بدون dependency گم‌شده. این جایگزین `makemigrations --check` نیست؛ آن را CI انجام داده است.
- [تأییدشده] اجراهای GitHub Actions روی همین SHA:
  - Geo: run `45293903784` — jobهای `geo tests (required)` و `full suite (required, DM-093)` موفق.
  - Catalog/Measurement: run `45293931163` — موفق؛ `Ran 367 tests in 973.009s`.
  - Privilege Proof: run `45293935952` — موفق.
  - pgsodium: run `45295163981` — هر دو job (با و بدون PostGIS) موفق.
- [ادعای مأموریت] شمار 80 تست Geo و 798 تست Full Suite را از لاگ استخراج نکردم؛ فقط موفق بودن jobها تأیید شد.
- [تأییدشده] `manage.py check` در CI فقط یک warning دارد: `gis.W001` (GDAL 3.8.4 روی runner). خطای کد نیست.
- محدودیت محیط ممیزی: Django، PostgreSQL، PostGIS و pgsodium به‌صورت محلی در دسترس نبود؛ هیچ تست محلی اجرا نشد. اعتبارسنجی فقط از طریق CI است.

## ۲. یافته‌ها (به ترتیب اولویت)

### F1 — بحرانی: مسیر امضاشدهٔ Product Create در Django به SQL نصب‌شده‌ای وصل نیست
- [تأییدشده] `catalog/services/signed_product_create.py` توابع `catalog_security.lock_product_create_authority` و `catalog_security.consume_signed_command` را صدا می‌زند.
- [تأییدشده] نام `catalog_security` فقط در همین adapter و تستش وجود دارد؛ در هیچ SQL و هیچ migration نیست.
- [تأییدشده] SQLهای اثبات همین توابع را در schema `proof_envelope_v1` تعریف می‌کنند (schema اثبات یک‌بارمصرف، نه محصول).
- [تأییدشده] هیچ migration شامل `SECURITY DEFINER`، `CREATE ROLE` یا `catalog_security` نیست.
- [تأییدشده] `test_signed_product_create_service.py` با `patch`/`MagicMock` روی `connection`، signer و `Product.objects.get` کار می‌کند؛ هیچ تستی adapter را روی PostgreSQL واقعی اجرا نمی‌کند.
- [تأییدشده] پرچم `CATALOG_SIGNED_PRODUCT_CREATE_ENABLED` پیش‌فرض `0` است (`FreshMarket/settings.py:39`). یعنی مسیر پیش‌فرض Product Create همان ایجاد مستقیم ORM است و مرز امنیتی PostgreSQL در مسیر واقعی Django اعمال نمی‌شود.
- نتیجه: «SQL proof دارد» ≠ «مسیر Django کامل است». با روشن کردن پرچم، فراخوانی با خطای undefined schema شکست می‌خورد.
- ریسک: امنیتی/معماری. پیش‌نیاز بخش‌های ۵ و ۷ مأموریت.

### F2 — بالا: Category Transfer در Django فقط primitiveهای خواندنی دارد
- [تأییدشده] `catalog/services/category_transfer.py` فقط `lock_category_transfer_endpoints` و `validate_published_leaf_category` را دارد.
- [تأییدشده] سرویس Submit / Source decision / Target decision / Apply / Reject در Django وجود ندارد؛ چرخهٔ کامل فقط در SQL اثبات (`postgres_category_transfer_proof.sql`، `postgres_category_transfer_lifecycle_proof.sql`) است.

### F3 — بالا: Outbox بدون worker
- [تأییدشده] جست‌وجوی `dead-letter`، `SKIP LOCKED`، claim و worker در کد پایتون `catalog` نتیجه‌ای نداد. ثبت (append) وجود دارد؛ مالکیت worker، retry و dead-letter در Django پیاده نشده است. (جست‌وجوی متنی است، نه ممیزی کامل مدل.)

### F4 — متوسط: سه workflow کلیدی روی `main` و PR خودکار اجرا نمی‌شدند
- [تأییدشده] `catalog-postgres-tests`، `postgres-privilege-proof`، `pgsodium-ed25519-proof` فقط روی push به `architecture/reconciliation-v3.2` و `integration/geo-postgis` و `workflow_dispatch` فعال بودند. سبز بودن baseline وابسته به اجرای دستی بود و این‌ها در مخزن مستقل (شاخه `main`) هرگز خودکار اجرا نمی‌شدند.
- اصلاح شد (بخش ۳).

### F5 — متوسط: `.gitignore` فایل‌های SQL جدید را بی‌صدا نادیده می‌گرفت
- [تأییدشده] قاعدهٔ `*.sql` بدون استثنا بود؛ ۲۲ فایل موجود tracked‌اند، اما هر SQL اثبات جدید زیر `devtools/` بدون `git add -f` از commit جا می‌افتاد.
- اصلاح شد (بخش ۳).

## ۳. اصلاحات این مرحله (شاخه `ci/main-and-pr-triggers`)

1. افزودن `main` به push و `pull_request` (به `main`، بدون path filter تا required check هرگز pending نماند) در سه workflow.
2. در `catalog-postgres-tests`: شرط گام Full Regression برای `pull_request` تکمیل شد. بدون آن، رویداد PR هر دو گام تست را skip می‌کرد و job بدون اجرای تست سبز می‌شد.
3. `.gitignore`: استثنای `!devtools/**/*.sql`. بررسی‌شده با `git check-ignore`: SQL جدید زیر devtools ignore نمی‌شود؛ `backup.sql` و `catalog/migrations/*.sql` همچنان ignore می‌شوند.
- [تأییدشده] همهٔ YAMLها parse می‌شوند. هیچ `continue-on-error` اضافه نشده. Branch protection تغییر نکرده.
- هنوز **اجرای CI روی این تغییر** بررسی نشده است.

## ۴. هنوز ممیزی نشده (بدون ادعا)
Event registry و schema payload، ProductRelationship/GTIN، Revision/Publication، Media، Review، Lock Graph کامل، پوشش تست concurrency، ارتباط Catalog با Commerce.

## ۵. ترتیب پیشنهادی ادامه
1. F1: طراحی و نصب verifier به‌صورت migration (schema `catalog_security`، نقش‌ها، `SECURITY DEFINER`، `EXECUTE`)، با تست Django↔PostgreSQL واقعی و دو connection. تصمیم‌های وابسته: نحوهٔ دسترسی به کلید عمومی/pgsodium در migration، و نام‌گذاری نقش‌ها؛ تغییر privilege محیط واقعی ممنوع است و فقط migration-as-code با اثبات در CI.
2. F2: سرویس‌های Django برای چرخهٔ Category Transfer روی همان verifier.
3. F3 و ممیزی Event/Outbox، سپس Global Lock Graph.
