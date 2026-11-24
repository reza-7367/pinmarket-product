# طراحی F1 — اتصال Product Create امضاشده به PostgreSQL production (نسخه ۲)

وضعیت: **طراحی اصلاح‌شده بر اساس تصمیم‌های معمار؛ در انتظار بررسی معماری. هیچ migration، تغییر مدل، تغییر Production Path یا تغییر privilege انجام نشده است.**
مبنا: `main` @ `4ec77d9` · تاریخ: 2026-11-24

برچسب‌ها: **[سورس]** مستقیم از سورس بررسی شد · **[تصمیم]** تصمیم صریح معمار · **[پیشنهاد]** پیشنهاد این سند · **[باز]** نیازمند تصمیم/اقدام · **[اثبات‌نشده]** فرضی که باید در CI ثابت شود.

---

## ۱. تصمیم‌های معمار (ثبت‌شده)

| # | تصمیم |
|---|---|
| D1 | Provisioning نقش‌ها با اسکریپت نسخه‌بندی‌شده، تکرارپذیر و **خارج از Django migrations**؛ کنترل دقیق نقش/عضویت/مالکیت/grant؛ وضعیت ناسازگار ⇒ fail-closed؛ هیچ نقش یا عضویت ناخواسته‌ای ساخته نشود. |
| D2 | pgsodium در CI الزامی؛ در عملیات **مشروط** تا تأیید Managed PostgreSQL. فرض «migration بدون pgsodium اجرا می‌شود» **باطل** است؛ پیش‌نیاز و نسخه باید صریحاً بررسی شود. کلید خصوصی هرگز وارد PostgreSQL نشود. key_id، rotation و Threat Model مشخص شود. |
| D3 | بدون retry خودکار در فاز اول؛ **Idempotency الزامی**: command_id در retry ثابت؛ اجرای مجدد = بدون Product جدید؛ همان command_id با payload متفاوت = رد؛ هم‌زمانی با یک command_id = فقط یک اثر؛ در PostgreSQL واقعی آزمایش شود. |
| D4 | سلب INSERT مستقیم Runtime فقط در **آخرین مرحله** و جدا؛ ابتدا نصب و آزمایش، سپس Feature Flag، سپس انتقال همهٔ مسیرهای ساخت Product، سپس سلب؛ با برنامهٔ rollback اضطراری. |
| الزام | Proofهای روی stub با پیاده‌سازی واقعی اشتباه گرفته نشوند؛ همهٔ قراردادها باید روی schema و جداول واقعی PinMarket اثبات شوند. |

## ۲. مبنای شواهد و هشدار stub-در-برابر-واقعی

**[سورس]** سه چیز جدا وجود دارد و هیچ‌کدام «مسیر production» نیست:

1. **Envelope proof** (`devtools/ed25519_envelope_proof/`، schema `proof_envelope_v1`): کامل‌ترین منطق (parser، verify، ledger، Product Create، Category Transfer) ولی فقط روی جداول **stub** (`proof_catalog_users/scopes/role_permissions/assignments/categories/products/...`) و روی cluster مجرد بدون migrationهای Django. نقش‌های آن (`pinmarket_envelope_verifier/runtime`) نقش‌های production نیستند.
2. **Privilege Proof** (`devtools/postgres_privilege_proof/`): روی migrationهای **واقعی** Django و نقش‌های `pinmarket_owner/migrator/runtime/verifier` (+ `pinmarket_initial_history_writer`)، ولی پروتکل قدیمی HMAC (`proof_private`، `public.pinmarket_apply_signed_catalog_write`) و برای Product Create فقط آزمایش trigger.
3. **adapter جنگو** (`catalog/services/signed_product_create.py`) که `catalog_security.*` را صدا می‌زند؛ تست آن با `MagicMock` است.

**[سورس]** هیچ آزمایشی تاکنون «جداول واقعی + envelope v1 + pgsodium + نقش‌های واقعی + adapter واقعی» را با هم اجرا نکرده است. بنابراین هر ادعای «اثبات‌شده» در این سند فقط برای همان proof خاص است، مگر در بخش ۱۳ به‌عنوان تست واقعی تعریف شود.

### نگاشت proof → schema واقعی (ناتمام‌ترین بخش)

| مفهوم در proof (stub) | واقعیت در schema | وضعیت |
|---|---|---|
| `proof_catalog_users.is_active` | `accounts_user` (+ `is_active`) | [باز] نگاشت و grant |
| `proof_catalog_categories` | `catalog_category` | [باز] |
| `proof_catalog_products` | `catalog_product` (ستون‌ها: `lifecycle_status, lifecycle_changed_at, lifecycle_changed_by_id, created_at, created_by_id, category_id, current_published_revision_id`) | [سورس] ستون‌ها تأیید شد |
| scope با `(target_type, target_id)` | `catalog_catalogscope` با FKهای جدا (`category`, `product`, `product_model`, ...) و CHECK مربوط به GLOBAL/CATEGORY/ENTITY | [باز] پرس‌وجوی candidate باید بازنویسی شود |
| `permission_code` ساده در role_permissions | `catalog_catalogrolepermission(role, permission_id)` → `catalog_catalogpermission(code)` | [باز] join اضافه لازم است |
| `assignments.is_active` | `catalog_catalogroleassignment.is_active` + قید `revocation_consistent` + trigger/immutable-fields در مدل | [باز] |
| trigger initial assignment در proof | trigger واقعی `catalog_product_category_initial_assignment` (migration 0038، **SECURITY INVOKER**) | [سورس] بخش ۱۰ |

## ۳. Threat Model

| # | مهاجم / رویداد | توانایی | کنترل |
|---|---|---|---|
| T1 | SQL injection یا DML مستقیم با login Runtime | اجرای SQL دلخواه به‌عنوان `pinmarket_runtime` | بدون INSERT روی `catalog_product`/history (پس از مرحلهٔ ۶)؛ بدون SELECT روی کلید/ledger؛ بدون کلید خصوصی ⇒ جعل envelope ممکن نیست؛ EXECUTE فقط سه تابع |
| T2 | دسترسی فقط-خواندنی به DB/backup | خواندن داده | فقط کلید عمومی در DB؛ کلید خصوصی هیچ‌جا در DB نیست |
| T3 | بازپخش envelope ضبط‌شده | ارسال دوباره بایت‌های امضاشده | انقضا ≤ ۵ دقیقه (ساعت DB)؛ ledger یکتا روی command_id و nonce؛ ledger append-only |
| T4 | **کنترل کامل پردازش Runtime** | دارای کلید خصوصی (env var)؛ می‌تواند برای هر actor *دارای authority زندهٔ DB* امضا کند | **پذیرفته‌شده و مستند؛ حل نشده در F1.** PostgreSQL authority را از ردیف‌های DB دوباره بررسی می‌کند، پس فقط جعل هویت actorهای مجاز ممکن است، نه ایجاد authority. راه‌حل بلندمدت (signer جدا/KMS/تأیید کاربر) [باز] |
| T5 | سوءاستفاده از owner/migrator/superuser | کنترل کامل | خارج از محدوده؛ جدایی نقش و عدم استفاده از آن‌ها در Runtime |
| T6 | provisioning اشتباه (عضویت اضافه، PUBLIC EXECUTE، search_path قابل‌تغییر) | دور زدن مرز | اسکریپت وضعیت دقیق catalog را assert می‌کند (fail-closed)؛ دستور بررسی دوره‌ای؛ اثبات CI |
| T7 | Race: ابطال authority/کلید هم‌زمان با اجرا | TOCTOU | lock سپس بررسی مجدد؛ `FOR SHARE` روی ردیف کلید؛ تست دو-connection |
| T8 | drift/زنجیرهٔ تأمین pgsodium | نسخهٔ متفاوت رفتار متفاوت | نسخه و commit پین‌شده، checksum libsodium (الگوی CI فعلی) |
| T9 | دستکاری ساعت | عبور از انقضا | ساعت DB مرجع؛ skew آینده ≤ ۳۰ ثانیه؛ کلاینت مرجع نیست |
| T10 | DoS با قفل‌های advisory | نگه‌داشتن lock | فقط Runtime سرویس‌دار؛ `lock_timeout` برای توابع (بخش ۱۱) |

## ۴. معماری نقش‌ها و عضویت‌ها (دقیق)

الگو از Privilege Proof (CI واقعی) استخراج شد؛ نام‌ها حدس نیستند. همهٔ نقش‌ها: `NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS`.

| نقش | LOGIN | مالک/نقش |
|---|---|---|
| `pinmarket_owner` | خیر | مالک database و همهٔ جداول/sequence/تابعِ ساخته‌شده توسط migrationها |
| `pinmarket_migrator` | بله | اجرای migration؛ `current_user=pinmarket_owner` هنگام migrate |
| `pinmarket_runtime` | بله | اتصال اپلیکیشن |
| `pinmarket_verifier` | خیر | مالک schema `catalog_security`: جدول کلید، ledgerها، parserها، توابع SECURITY DEFINER |
| `pinmarket_initial_history_writer` | خیر | مالک **فقط** تابع trigger `catalog_product_category_initial_assignment_fn` |
| `pinmarket_key_admin` | **[پیشنهاد]** خیر | فقط مدیریت چرخهٔ حیات کلید؛ از طریق `SET ROLE` توسط اپراتور جدا (خارج از اپلیکیشن) |

**عضویت‌ها — مجموعهٔ مجاز (کامل، بسته):**
`GRANT pinmarket_owner TO pinmarket_migrator WITH ADMIN FALSE, INHERIT FALSE, SET TRUE` (دقیقاً فرم اثبات‌شده در `run.sh`). **هیچ عضویت دیگری وجود ندارد**؛ به‌ویژه `pinmarket_runtime` عضو هیچ نقش `pinmarket_*` نیست و هیچ نقش دیگری عضو verifier/owner/initial_history_writer نیست. (اگر اپراتور key_admin لازم باشد، عضویت آن جداگانه و صریح در اسکریپت تعریف می‌شود، نه ضمنی.) [باز: D-F1-8]

**هویت Runtime در توابع [تصمیم اصلاح‌شده نسبت به نسخه ۱]:** بررسی دقیق `session_user = 'pinmarket_runtime'` (همان الگوی اثبات‌شده) به‌عنوان دفاع در عمق؛ مدل «عضویت در نقش گروه» رد شد چون یک یال عضویت جدید و سطح حمله اضافه می‌کند و با D1 در تضاد است. مرز اصلی همچنان `EXECUTE` است.

**ماتریس privilege هدف:**
- `pinmarket_runtime`: `USAGE` روی schema `catalog_security`؛ `EXECUTE` فقط روی `lock_product_create_authority`, `consume_signed_command`, `get_command_outcome`؛ روی جداول `catalog_security.*` هیچ؛ روی جداول دامنه `SELECT`؛ `INSERT` روی `catalog_product`/`catalog_productcategoryassignment` و sequenceهایشان **تا مرحلهٔ ۶ حفظ، سپس سلب**.
- `pinmarket_verifier` (حداقل لازم، [اثبات‌نشده] تا اجرای واقعی): `SELECT` روی `accounts_user`, `catalog_category`, `catalog_catalogscope`, `catalog_catalogroleassignment`, `catalog_catalogrolepermission`, `catalog_catalogpermission`؛ `INSERT` روی `catalog_product` و `USAGE,SELECT` روی `catalog_product_id_seq`. **نکتهٔ PostgreSQL:** `SELECT … FOR UPDATE/FOR SHARE` علاوه بر SELECT نیاز به `UPDATE` (حتی ستونی) دارد؛ proof فعلی در `run.sh` همین را با `GRANT UPDATE (is_active)` آزموده است. grant ستونی حداقلی روی هر جدول قفل‌شونده و اثبات اینکه lock، triggerهای UPDATE را فعال نمی‌کند باید در CI انجام شود.
- `pinmarket_initial_history_writer`: `SELECT` روی `catalog_product`؛ `INSERT` روی `catalog_productcategoryassignment` و `USAGE` روی sequence آن؛ بدون INSERT روی Product و بدون UPDATE روی history (دقیقاً assertionهای P8 در `run.sh`).
- هیچ تابع SECURITY DEFINER قابل‌اجرا برای `PUBLIC`.

**SECURITY DEFINER:** مالک = `pinmarket_verifier` (و برای تابع trigger = `pinmarket_initial_history_writer`)؛ `SET search_path = pg_catalog, <schema خود>, pg_temp` با `pg_temp` آخر؛ تمام اشیای دامنه با نام کامل؛ `REVOKE ALL … FROM PUBLIC`؛ پس از نصب `CREATE` روی schema از مالک گرفته شود (الگوی proof).

## ۵. ترتیب provisioning و نصب pgsodium

**پیش‌نیاز pgsodium [سورس: workflow CI فعلی]:**
- PostgreSQL 18؛ pgsodium **v3.1.11** (commit `a8b8a2739bab1f7a07445b1c911e2bd1abf67784`)؛
- libsodium **≥ 1.0.21** (pgsodium 3.1.11 از APIهای IPcrypt استفاده می‌کند؛ CI نسخهٔ 1.0.22 با checksum پین‌شده می‌سازد)؛
- `shared_preload_libraries = 'pgsodium'` و `pgsodium.getkey_script` (در CI کلید زودگذر؛ در production یک راز سرور DB است که باید مدیریت شود)، `pgsodium.enable_event_trigger = off` (مطابق CI)؛
- `CREATE EXTENSION pgsodium` نیاز به superuser دارد و توسط migrator/owner انجام نمی‌شود (همان اصل DM-081 برای PostGIS).
- توجه: فقط `pgsodium.crypto_sign_verify_detached(bytea,bytea,bytea)` استفاده می‌شود؛ هیچ استفاده‌ای از کلیدهای سرور pgsodium برای امضا/رمزنگاری نیست.

**تصمیم اصلاح‌شده [بسته به D1/D2]: همهٔ verifier در یک wrapper واحد** `catalog_security.ed25519_verify(sig, msg, public_key)` فراخوانی شود تا اگر Managed PostgreSQL pgsodium را پشتیبانی نکرد، فقط همین یک تابع (و نه قرارداد envelope) تعویض شود. گزینه‌های ردشده: Ed25519 دست‌نویس در plpgsql (ریسک رمزنگاری)، verify فقط در Python (مرز DB را حذف می‌کند)، HMAC (راز تأیید = راز امضا ⇒ نقض «کلید خصوصی در PostgreSQL نیست»). **[باز]** وضعیت نگهداری/پشتیبانی upstream pgsodium و سازگاری Managed PostgreSQL مقصد قبل از وابستگی نهایی بررسی شود.

**ترتیب اجرا (هر مرحله idempotent؛ ناسازگاری ⇒ توقف با خطا، بدون اصلاح خودکار):**
1. **[ادمین/superuser] پیش‌نیازها:** نسخهٔ PostgreSQL، libsodium، preload، `getkey_script`، موجود بودن extension در دسترس؛ `CREATE EXTENSION pgsodium` اگر نیست؛ assert نسخهٔ پین‌شده و وجود `pgsodium.crypto_sign_verify_detached`.
2. **نقش‌ها:** ایجاد نقش‌های بخش ۴ اگر نیستند؛ اگر نقشی با صفات متفاوت وجود دارد ⇒ خطا (نه ALTER بی‌صدا). عضویت‌ها دقیقاً مجموعهٔ مجاز (با `pg_auth_members`).
3. **Django migrate** با `pinmarket_migrator` (مالک=owner). **[باز: D-F1-5]** نصب اشیای `catalog_security` (بخش ۷–۹) به‌صورت: گزینهٔ Q (پیشنهادی): نصب‌کنندهٔ نسخه‌بندی‌شدهٔ SQL خارج از Django migrations، با همان ابزار provisioning، با جدول `catalog_security.installer_version`؛ یا گزینهٔ P: Django migration با assert صریح پیش‌نیاز (که اجرای آن را روی هر DB بدون pgsodium، از جمله job فعلی Catalog و محیط dev، ناممکن می‌کند). توضیح در بخش ۱۴.
4. **grantها و مالکیت‌ها:** schema/توابع به verifier؛ تابع trigger به initial_history_writer؛ EXECUTE به runtime.
5. **ثبت کلید عمومی** توسط key_admin (بدون کلید خصوصی).
6. **assert نهایی:** اسکریپت وضعیت catalog را با انتظار مقایسه می‌کند (مالکیت، `prosecdef`، `proconfig`، ACL توابع و جداول، عدم وجود PUBLIC، عضویت‌ها) و کد خروج غیرصفر در هر انحراف. همین assert به‌صورت دستور بررسی دوره‌ای نیز اجرا می‌شود.

## ۶. قرارداد envelope و canonical serialization

**[سورس]** `catalog/security/envelope.py` منبع یکتاست؛ قرارداد v1 **بدون تغییر** (نقص واقعی در wire format پیدا نشد). همهٔ اعداد big-endian (`!`). پیام امضاشده = دقیقاً بایت‌های envelope.

| ترتیب | فیلد | قالب | قید |
|---|---|---|---|
| 1 | magic | 8 بایت `PMCATSGN` | domain separation |
| 2 | version | u16 = 1 | |
| 3 | algorithm | u8 = 1 (Ed25519) | |
| 4 | key_id_len | u16 | 1..64 |
| 5 | key_id | ASCII | `[A-Za-z0-9][A-Za-z0-9._-]{0,63}` |
| 6 | operation | u16 | کدها 1..9؛ `PRODUCT_CREATE=9` |
| 7 | issued_at_us | i64 | ≥0 |
| 8 | expires_at_us | i64 | > issued و ≤ issued+300_000_000 µs |
| 9 | command_id | 16 بایت | غیرصفر |
| 10 | nonce | 16 بایت | غیرصفر |
| 11 | actor_type | u8 | USER=1, SYSTEM=2 |
| 12 | actor_id | u64 | 1..2^63−1 |
| 13 | target_present | u8 | 0 یا 1 |
| 14 | target (اگر present) | u8 type + u64 id | نوع در جدول TARGET_TYPES؛ `PRODUCT_CREATE` ⇒ `CATEGORY` |
| 15 | scope | u8 type + u64 id | GLOBAL=1, CATEGORY=2, ENTITY=3 |
| 16 | payload_schema_version | u16 | غیرصفر |
| 17 | payload_len | u32 | 1..1_048_576 |
| 18 | payload | بایت‌ها | بدون بایت اضافه پس از آن (trailing ممنوع) |

payload نسخهٔ 1 برای `PRODUCT_CREATE`: ۱۶ بایت `correlation_id` (UUID غیرصفر). حداکثر اندازهٔ envelope ۱٬۰۴۸٬۷۶۸ بایت.

**canonical بودن:** هر envelope دقیقاً یک بازنمایی دارد؛ decoder tag/نوع ناشناخته، کوتاه‌شدگی و trailing را رد می‌کند؛ `decode(encode(x)) == x`. **[سورس]** `test_codec.py` و `test_payloads.py` با golden vector وجود دارند و parser SQL (`postgres_parser.sql`, `postgres_payload_parser.sql`) در CI با همان vectorها آزموده می‌شود ولی روی proof schema. **الزام F1:** همان parser، بدون تغییر معنایی، در schema `catalog_security` نصب شود و همان golden vectorها علیه آن اجرا شوند؛ هر اختلاف بایتی یک شکست است.

**[باز-فنی] سه محدودیت قرارداد که باید در implementation صریح شوند:** (۱) `SYSTEM` به‌عنوان actor_type در wire هست ولی `_sign_envelope` فقط USER را امضا می‌کند؛ (۲) skew آینده ۳۰ ثانیه فقط در SQL است و در Python مستند نشده؛ (۳) ارتباط `scope` با authority واقعی در بخش ۱۱.

## ۷. امضای Ed25519 و اعتبارسنجی

**[سورس، proof]** ترتیب verify: طول امضا = ۶۴ ⇒ parse محدود و بدون اثر جانبی ⇒ بازیابی کلید عمومی با `key_id` (`FOR SHARE`) ⇒ `crypto_sign_verify_detached(sig, bytes_دقیق_envelope, pk)` ⇒ بررسی واجد-شرایط‌بودن کلید و پنجرهٔ زمان. **هیچ مقدار parse‌شده‌ای قبل از موفقیت verify برای تصمیم استفاده نمی‌شود.** خطاها: ورودی نامعتبر `22023`، امضا/پنجره `22000`، نقش نامعتبر `42501`. verify در هر retry تکرار می‌شود (idempotency راه دور زدن انقضا/ابطال نیست).

**الزام تست منفی (روی schema واقعی):** امضای دستکاری‌شده، envelope دستکاری‌شده (هر فیلد)، key_id ناشناخته، کلید دیگر، امضای ۶۳/۶۵ بایت، امضای غیرکانونی (S ≥ L) و کلید عمومی مرتبهٔ کوچک با vector شناخته‌شده — رفتار pgsodium روی ورودی‌های غیرکانونی/small-order **فرض نمی‌شود و باید با vector آزموده شود** [اثبات‌نشده].

## ۸. مدیریت کلید: public key، key_id، rotation، revocation

- **ثبت:** `catalog_security.public_keys(key_id PK, algorithm='Ed25519', public_key bytea[32], status, not_before, not_after, activated_at, retired_at, revoked_at)`؛ مالک verifier. **migration/نصب‌کننده هیچ کلیدی نمی‌گذارد** (کلیدهای `test-key-01` و مشابه فقط proof‌اند). کلید فقط با ابزار نسخه‌بندی‌شده و توسط `pinmarket_key_admin` ثبت می‌شود.
- **key_id:** فقط regex بالا؛ immutable؛ ledger با FK `ON DELETE RESTRICT` به کلید وابسته است؛ ردیف‌های کلید هرگز حذف نمی‌شوند.
- **چرخهٔ حیات [سورس: `guard_key_lifecycle`]:** مجاز: `PENDING→ACTIVE`, `PENDING→REVOKED`, `ACTIVE→RETIRING`, `ACTIVE→REVOKED`, `RETIRING→REVOKED`؛ هر گذار دیگر خطا؛ هویت، الگوریتم، کلید عمومی و حدود اعتبار immutable؛ DELETE ممنوع؛ زمان‌ها فقط با گذار معتبر تغییر می‌کنند.
- **واجد شرایط [سورس: `key_is_eligible`]:** وضعیت `ACTIVE/RETIRING`، بدون `revoked_at`، `issued_at ≤ now+30s`، `issued_at ≥ not_before`، `expires_at > now`، `not_after > now`، و برای `RETIRING` فقط `issued_at ≤ retired_at`.
- **Rotation (دستور عملیاتی، بدون downtime):** (۱) تولید جفت‌کلید جدید خارج از DB؛ (۲) ثبت کلید عمومی جدید `PENDING` با `not_before`؛ (۳) `PENDING→ACTIVE`؛ (۴) استقرار اپلیکیشن با `CATALOG_SIGNING_KEY_ID/…KEY_HEX` جدید؛ (۵) `ACTIVE→RETIRING` برای کلید قبلی؛ (۶) پس از حداقل ۵ دقیقه + skew، در صورت نیاز `REVOKED`. envelopeهای قبلی تا انقضا معتبرند.
- **Revocation اضطراری:** `ACTIVE→REVOKED` فوراً کلید را ناواجد می‌کند. چون verify روی ردیف کلید `FOR SHARE` می‌گیرد، revoke تا پایان تراکنشِ در حال verify منتظر می‌ماند و پس از آن هر تلاش جدید رد می‌شود (تست رقابت موجود: `test_postgres_key_revocation_concurrency.py`، باید روی schema واقعی تکرار شود). ابطال کلید Productهای ساخته‌شده را باطل نمی‌کند.
- **[باز: D-F1-8]** privilege دقیق key_admin: proof فقط `SELECT(key_id), UPDATE(status)` را نشان می‌دهد؛ `INSERT` برای ثبت کلید جدید و ستون‌های قابل‌درج باید صریح تعریف شود.
- **کلید خصوصی:** فعلاً env var پردازش Runtime (T4). هر تغییر آن تصمیم زیرساختی جداست.

## ۹. قرارداد command_id و Idempotency، Replay Ledger

### ۹.۱ وضعیت فعلی و شکاف (سورس)
- adapter برای هر فراخوانی `command_id`, `nonce`, `correlation_id` تازه می‌سازد ⇒ retry در سطح Django **Product جدید می‌سازد** (نقض D3).
- ledger proof، envelope را با `sha256(بایت‌های کامل)` مقایسه می‌کند؛ این digest شامل `issued_at`, `expires_at`, `nonce`, `key_id` است. بنابراین retry با امضای تازه (زمان/نonce جدید) با همان command_id **به‌عنوان «بایت متفاوت» رد می‌شود** و نمی‌تواند outcome قبلی را بازیابی کند.
- ledger فعلی `actor_id` و digest معنایی ندارد.

### ۹.۲ قرارداد پیشنهادی [باز: D-F1-6]
- **هویت درخواست:** `command_id` را *فراخواننده* یک‌بار هنگام دریافت اقدام کاربر می‌سازد و برای retry پایدار نگه می‌دارد (فاز ۱: بدون retry خودکار؛ فقط فراخوانندهٔ انسانی/API با همان شناسه دوباره ارسال می‌کند). `create_product(category_id, actor, command_id=...)`؛ اگر ارائه نشود، تولید می‌شود و **هیچ ضمانت retry داده نمی‌شود** (مستند).
- `correlation_id` payload v1 = `command_id` (تعیین‌پذیر) یا مقدار پایدار فراخواننده؛ نه تصادفیِ هر تلاش.
- **`request_digest`** = SHA-256 روی tuple معنایی `(operation_code, actor_type, actor_id, target_type, target_id, payload_schema_version, payload)`؛ **خارج از آن:** `key_id`, `issued_at`, `expires_at`, `nonce` و **scope** (scope «شاهد authority» است نه هویت درخواست؛ اگر authority بین دو تلاش عوض شود، replay نباید رد شود).
- ledger: ستون‌های اضافه `actor_id`, `request_digest` علاوه بر `envelope_digest` (حفظ می‌شود برای ردیابی).
- **قواعد:**
  - R1: همان command_id + همان request_digest + outcome ثبت‌شده ⇒ بازگرداندن همان outcome (`was_replay=TRUE`) **بعد از** verify کامل envelope ارائه‌شده (امضا، کلید، انقضا). replay هرگز nonce جدید ثبت نمی‌کند؛ nonce ارائه‌شده باید برابر nonce ثبت‌شده یا در هیچ ledger دیگری نباشد.
  - R2: همان command_id + request_digest متفاوت ⇒ `23505` (`command_id_conflict`) بدون هیچ اثر.
  - R3: nonce مصرف‌شده توسط command_id دیگر ⇒ `23505`.
  - R4: دو درخواست هم‌زمان با یک command_id: lock advisory روی command_id (و nonce، به ترتیب عددی؛ الگوی proof) قبل از هر خواندن ledger ⇒ فقط یکی اجرا می‌شود و دیگری R1 یا R2 می‌بیند. **یک command_id هرگز بیش از یک Product نمی‌سازد.**
  - R5: ledger، nonce، outcome و Product در یک تراکنش‌اند؛ rollback یعنی هیچ ردی ⇒ retry با همان command_id یک اجرای تازه است.
- **`catalog_security.get_command_outcome(command_id, actor_id, request_digest)`** [پیشنهاد]: فقط‌خواندنی، بدون نیاز به امضای معتبر (برای بازیابی پس از انقضای ۵ دقیقه)، فقط اگر actor_id و request_digest با ledger برابر باشد، فقط `(entity_type, entity_id, history_id)` برمی‌گرداند. EXECUTE فقط Runtime.

### ۹.۳ خطای مبهم (قطع ارتباط پس از ارسال COMMIT)
1. فراخواننده با **همان command_id** ابتدا `get_command_outcome` را صدا می‌زند. اگر outcome هست ⇒ تمام (بدون Product جدید).
2. اگر نیست ⇒ یا rollback شده یا هنوز در جریان است؛ ارسال مجدد از طریق `consume_signed_command` با همان command_id امن است چون lock command_id پیش از بررسی ledger گرفته می‌شود و درخواست دوم منتظر می‌ماند تا اولی تمام شود، سپس R1/R2 یا اجرای تازه.
3. adapter خطای `23505` از R2 را صریحاً به‌عنوان «تعارض command_id» (نه شکست عمومی) نمایش می‌دهد.
4. `lock_timeout` برای انتظار روی lock تعریف می‌شود؛ پس از آن خطای قابل‌تشخیص به فراخواننده برمی‌گردد و retry همان مسیر را دارد.

**Retention [باز: D-F1-7]:** ledger append-only و فاز ۱ بدون حذف. حذف زودهنگام باعث می‌شود command_id قابل استفادهٔ مجدد شود؛ افق نگه‌داری باید ≥ بیشینهٔ زمانی باشد که فراخواننده می‌تواند retry کند. سیاست archival تصمیم مالک.

## ۱۰. مدل مجوزدهی trigger ProductCategoryAssignment (بدون اتکا به INSERT مستقیم Runtime)

**[سورس]** trigger واقعی `catalog_product_category_initial_assignment` (AFTER INSERT روی `catalog_product`) تابع `catalog_product_category_initial_assignment_fn` را اجرا می‌کند که ردیف `INITIAL` را در `catalog_productcategoryassignment` می‌نویسد. این تابع **SECURITY INVOKER** است؛ `verify_real_product_trigger_invoker.py` اثبات می‌کند Runtime بدون INSERT روی history با خطای `42501` fail-closed می‌شود. یعنی با مدل فعلی، هر INSERT مستقیم Product نیازمند INSERT مستقیم Runtime روی history است — دقیقاً چیزی که می‌خواهیم سلب کنیم.

**مدل هدف [پیشنهاد، بر اساس آزمایش P8 در `run.sh`]:**
1. تابع trigger با **migration/نصب‌کنندهٔ forward-only جدید** (نه ویرایش 0038) به `SECURITY DEFINER` + `SET search_path = pg_catalog, public, pg_temp` + `REVOKE ALL … FROM PUBLIC` تبدیل می‌شود (`CREATE OR REPLACE` مالک را حفظ می‌کند).
2. مالک تابع = `pinmarket_initial_history_writer` (فقط `SELECT` روی Product، `INSERT` روی history و sequence آن) — در مرحلهٔ provisioning، نه migration.
3. Runtime هیچ INSERT مستقیمی روی history ندارد؛ فقط تابع `consume_signed_command` (مالک verifier با INSERT روی `catalog_product`) Product می‌سازد و trigger با مالک اختصاصی ردیف INITIAL را می‌نویسد.
4. دفاع در عمق: trigger guard موجود (`…assignment_insert_guard`، `…immutable`) و قید `catalog_initial_assignment_once` دست‌نخورده می‌مانند؛ تابع trigger برای `PUBLIC` و Runtime غیرقابل‌اجرا است.
5. **[اثبات‌نشده/باز-فنی]** رفتار تابع definer وقتی اشیای مالک هنوز provisioning نشده‌اند (محیط dev/CI فعلی با superuser): تابع باید همان رفتار قبلی را حفظ کند؛ باید در CI هر دو حالت (provisioned/unprovisioned) آزمایش شود.
6. تا قبل از مرحلهٔ ۶ rollout، تابع definer با Runtime دارای INSERT مستقیم نیز درست کار می‌کند (سازگار با مسیر قدیمی).

## ۱۱. مسیر Django → verifier → Product → CategoryAssignment، lock order و بررسی مجدد

**مسیر [سورس: adapter + proof]:**
`create_product(category_id, actor, command_id)` (`@transaction.atomic`) → اعتبارسنجی actor در Python (راحتی) → `catalog_security.lock_product_create_authority(actor, category, command_id, nonce)` → امضا در Python (`Ed25519CommandSigner`) → `catalog_security.consume_signed_command(envelope, signature)` که در **یک تراکنش**: verify ⇒ lock command/nonce ⇒ ledger+nonce ⇒ lock دامنه ⇒ **بررسی مجدد authority** ⇒ `INSERT catalog_product(created_by_id=actor, category_id=...)` ⇒ trigger ⇒ ردیف INITIAL ⇒ ثبت outcome ⇒ commit.

**ترتیب lock [سورس: proof؛ تصمیم‌های مصوب]:**
1. lock advisory `command_id` و `nonce` به ترتیب عددی؛ (۲) `catalog_category` `FOR UPDATE`؛ (۳) actor `FOR SHARE`؛ (۴) **همهٔ** Candidate Assignmentهای actor (فعال و غیرفعال، scope مرتبط ENTITY/CATEGORY/GLOBAL) با `ORDER BY id FOR UPDATE`؛ (۵) انتخاب: ENTITY > CATEGORY > GLOBAL، تساوی ⇒ PK کوچک‌تر؛ فقط ردیف‌های `is_active` رتبه می‌گیرند.
تطبیق با تصمیم‌های مصوب: ✔ هر Category identity مقصد معتبر است (فقط وجود آن)، ✔ قفل همهٔ candidateها با ترتیب PK، ✔ بررسی مجدد بعد از lock، ✔ بدون Event/Audit/Outbox جدید (فقط ledger/outcome). **مغایرتی با تصمیم‌های مصوب پیدا نشد.**

**نقاط بررسی مجدد زیر قفل (در تابع consume، نه فقط preflight):** وجود Category؛ actor فعال؛ مجوز `catalog.edit_draft` از طریق `catalogrolepermission→catalogpermission`؛ پوشش scope انتخاب‌شده Category هدف؛ برابری scope امضاشده با scope انتخاب‌شدهٔ زیر قفل (اگر authority بین preflight و consume تغییر کرده، رد یا — طبق قاعدهٔ مصوب — دوباره انتخاب؛ **[باز-فنی]** ثبت صریح یکی از دو رفتار و تست آن)؛ واجد‌بودن کلید و انقضا.

**هماهنگی با Global Lock Graph (اولویت ۵):** مسیرهای Python موجود `Category` را با `select_for_update().order_by("pk")` قفل می‌کنند (`revisions.py`, `category_transfer.py:25`). ترتیب Category→Actor→Assignment باید در ممیزی Lock Graph با مسیرهای Category Transfer و role-mutation سنجیده شود؛ هیچ ترتیب جدیدی در F1 ابداع نمی‌شود. `lock_timeout` برای هر تابع صراحتاً تعیین می‌شود.

**انتقال همهٔ مسیرهای ساخت Product [سورس]:** در کد غیرتست، `catalog.models.identity.Product` تنها در **یک نقطه** ساخته می‌شود: `catalog/services/revisions.py:218` (داخل `create_product`)، که قبلاً با پرچم به `create_product_signed` شاخه می‌شود. هیچ INSERT خام در کد برنامه نیست. `Product.objects.create(...)` در `catalog/tests.py` (۷ مورد) fixture تست است و با کاربر superuser/owner اجرا می‌شود؛ مرز Runtime را نمی‌شکند. (مدل `stores.Product` موجودیت جدا و legacy است — بخش ۱۴، G-14.)

## ۱۲. Rollout، Feature Flag، Rollback

**مراحل (هر کدام PR/commit جدا و CI-سبز؛ مراحل ۴ به بعد نیازمند اقدام/تأیید مالک):**
1. اسکریپت provisioning + job CI جدید (PostgreSQL 18 + pgsodium + PostGIS، migrationهای واقعی با migrator/owner، سپس نصب، سپس تست). بدون هیچ تغییر دامنه.
2. نصب اشیای `catalog_security` (و تبدیل تابع trigger به definer) بدون هیچ مصرف‌کننده؛ Runtime فعلاً EXECUTE ندارد.
3. تست‌های واقعی بخش ۱۳ و concurrency؛ CI سبز روی SHA مشخص.
4. **[اقدام مالک]** staging: provisioning، ثبت کلید عمومی، `CATALOG_SIGNED_PRODUCT_CREATE_ENABLED=1`.
5. تأیید «همهٔ مسیرها از مسیر جدید می‌روند»: کوئری تطبیق: هر Product با `created_at ≥ T` باید یک outcome در ledger داشته باشد؛ هر Product بدون outcome = مسیر قدیمی هنوز فعال است ⇒ ممنوعیت ادامهٔ مرحلهٔ ۶. (T4 همچنان حل‌نشده؛ این فقط کنترل یکپارچگی مسیر است.)
6. **[مرحله مستقل، تأییدشدهٔ مالک]** سلب `INSERT` Runtime از `catalog_product` و `catalog_productcategoryassignment` و sequenceها. (Runtime عملاً INSERT ندارد؛ فقط definer functions.)
Feature Flag همان `CATALOG_SIGNED_PRODUCT_CREATE_ENABLED` (پیش‌فرض `0`) می‌ماند. **[پیشنهاد]** وقتی پرچم روشن است، یک Django system check (برچسب `deploy`) خطا بدهد اگر نصب/provisioning ناقص است (توابع در دسترس Runtime نیستند، کلید فعال وجود ندارد، نسخهٔ نصب‌کننده با انتظار نمی‌خواند) — fail-closed قبل از خدمت‌دهی.

**Rollback (فقط forward-only؛ هیچ DROP دادهٔ ledger):**
- R-a (قبل از مرحلهٔ ۶): پرچم `0` ⇒ مسیر قدیمی ORM (Runtime هنوز INSERT دارد).
- R-b (بعد از مرحلهٔ ۶): اسکریپت نسخه‌بندی‌شدهٔ `restore_runtime_product_insert` (اثبات‌شده در CI در حالت round-trip: سلب→بازگردانی→ORM insert موفق) که INSERT را برمی‌گرداند؛ سپس پرچم `0`. این اسکریپت از قبل نوشته و آزموده می‌شود و در runbook هست.
- R-c (kill switch سریع مسیر جدید): `REVOKE EXECUTE` از Runtime روی سه تابع (بدون حذف داده).
- ابطال کلید **راه rollback نیست** (فقط امضای جدید را متوقف می‌کند).
- ledger/outcomeها در هر rollback باقی می‌مانند (append-only).

## ۱۳. برنامهٔ تست (روی schema واقعی؛ بدون Mock)

زیرساخت: job جدید CI با PostgreSQL 18 + pgsodium + PostGIS؛ `migrate` توسط `pinmarket_migrator`؛ اتصال Django/psycopg واقعی با `pinmarket_runtime`. تست‌های وابسته به نقش با harness شبیه Privilege Proof (psycopg + migrationهای واقعی) و تست‌های adapter با Django `connections` واقعی؛ **[باز-فنی]** نحوهٔ اتصال Django test runner به alias نقش Runtime (طراحی در پیاده‌سازی مرحله ۳). Job فعلی Catalog بدون تغییر.

**مثبت (۱۰ مرحلهٔ ذکرشده):** envelope واقعی → connection واقعی → `catalog_security.*` → verify واقعی → permission واقعی → lock واقعی → Product واقعی → ردیف INITIAL واقعی (از طریق trigger definer) → commit؛ و بررسی اینکه `created_by_id` برابر actor امضاشده است.

**منفی:** امضای نامعتبر (دستکاری هر فیلد، کلید ناشناخته، کلید دیگر، امضای کوتاه/بلند، S غیرکانونی، small-order)؛ envelope منقضی/آینده؛ کلید `PENDING/RETIRING(بعد از retired_at)/REVOKED`؛ actor غیرفعال؛ actor بدون assignment؛ assignment غیرفعال؛ scope ناپوشان؛ Category ناموجود؛ replay همان بایت‌ها؛ همان command_id با request_digest متفاوت (R2)؛ nonce مصرف‌شده با command_id دیگر؛ INSERT مستقیم Runtime روی `catalog_product`/history (پس از مرحلهٔ ۶، `42501`)؛ تغییر GUC‌ها (`SET` هر GUC معروف) بی‌اثر؛ `SET ROLE` به owner/verifier رد؛ SELECT/DML Runtime روی `catalog_security.*` رد؛ فراخوانی توابع کمکی غیرمجاز؛ search_path hijack با شیء در `pg_temp`/`public`؛ ownership/ACL/`prosecdef/proconfig` همهٔ توابع مطابق انتظار؛ **rollback:** شکست تزریق‌شده بعد از درج Product ⇒ نبود Product/INITIAL/ledger/nonce/outcome.

**Idempotency (D3):** همان command_id دوبار ⇒ یک Product؛ همان command_id با envelope دوباره‌امضاشده (زمان/nonce جدید) و همان request_digest ⇒ همان outcome؛ با request_digest متفاوت ⇒ رد؛ `get_command_outcome` پس از انقضای envelope؛ خطای مبهم شبیه‌سازی‌شده (قطع connection بعد از COMMIT).

**دو connection مستقل (PostgreSQL واقعی):** (۱) دو درخواست هم‌زمان با یک command_id ⇒ یک Product؛ (۲) دو درخواست هم‌زمان با command_id متفاوت و nonce یکسان ⇒ یکی رد؛ (۳) ابطال assignment هم‌زمان با Product Create (هر دو ترتیب ممکن، بدون deadlock، نتیجهٔ سازگار با ترتیب commit)؛ (۴) revoke کلید هم‌زمان با verify؛ (۵) تغییر `is_active` actor هم‌زمان؛ (۶) دو Product Create هم‌زمان در یک Category بدون deadlock؛ (۷) deadlock-detection: اجرای معکوس‌ترتیب lock نباید چرخه بسازد. هر تست باید با `pg_stat_activity`/`pg_locks` نشان دهد connectionها واقعاً مستقل و منتظر هم بوده‌اند (نه صرفاً ترتیب فراخوانی در یک connection).

## ۱۴. گزارش Gapها

| ID | شدت | شرح | منبع |
|---|---|---|---|
| G-01 | بحرانی | `catalog_security` در هیچ migration/SQL نصب‌شدنی نیست؛ adapter به schema ناموجود وصل است؛ پرچم پیش‌فرض خاموش ⇒ مسیر واقعی ORM مستقیم | [سورس] |
| G-02 | بحرانی | منطق envelope فقط روی جداول stub اثبات شده؛ نگاشت به schema واقعی (scope/permission/assignment/user/category) انجام نشده | [سورس] |
| G-03 | بالا | دو خانوادهٔ proof با نقش و پروتکل متفاوت یکی نشده‌اند | [سورس] |
| G-04 | بالا | adapter retry را به Product جدید تبدیل می‌کند؛ ledger digest شامل فیلدهای ناپایدار است؛ actor/request_digest ثبت نمی‌شود | [سورس] |
| G-05 | بالا | trigger واقعی SECURITY INVOKER؛ مدل definer فقط در آزمایش `run.sh` اثبات شده، نه در migration | [سورس] |
| G-06 | بالا | نام نقش Runtime در توابع hard-code است و دو نام متفاوت در دو proof | [سورس] |
| G-07 | بالا | هیچ اسکریپت provisioning production/assert وضعیت وجود ندارد؛ Django به‌طور پیش‌فرض با `postgres` وصل می‌شود؛ تفکیک credential migrator/runtime در settings پیاده نشده | [سورس] |
| G-08 | متوسط | وابستگی pgsodium: preload + `getkey_script` + libsodium≥1.0.21؛ سازگاری Managed نامشخص | [سورس] |
| G-09 | متوسط (پذیرفته) | کلید خصوصی در پردازش Runtime (T4) | [سورس] |
| G-10 | متوسط | هیچ system check برای نصب‌ناقص هنگام روشن‌بودن پرچم | [سورس] |
| G-11 | متوسط | نیاز UPDATE برای `FOR UPDATE/SHARE` روی جداول قفل‌شونده؛ grantهای verifier و بی‌اثری lock روی triggerها اثبات‌نشده | [اثبات‌نشده] |
| G-12 | متوسط | privilege دقیق `pinmarket_key_admin` برای INSERT/ثبت کلید تعریف‌نشده | [سورس] |
| G-13 | متوسط | سیاست retention ledger تعریف‌نشده | [باز] |
| G-14 | اطلاعی (خارج F1) | مدل legacy `stores.Product` قیمت/موجودی را در خود دارد (`store, name, price, stock`)؛ با مرز Catalog/Commerce در تعارض است و در طراحی Commerce باید جداگانه حل شود | [سورس] |
| G-15 | اطلاعی | رفتار pgsodium روی امضای غیرکانونی/small-order آزموده نشده | [اثبات‌نشده] |

## ۱۵. تصمیم‌های باقی‌مانده برای معمار
- **D-F1-5 (مهم):** محل نصب اشیای `catalog_security`: **Q** (پیشنهادی) نصب‌کنندهٔ SQL نسخه‌بندی‌شده خارج از Django migrations با ابزار provisioning، که گراف migration و محیط dev/CI فعلی را به pgsodium وابسته نمی‌کند، ولی اشیا خارج از گراف migration‌اند (خطر drift؛ جبران: `installer_version` + assert + system check)؛ یا **P**: Django migration با assert صریح پیش‌نیاز، که pgsodium را برای هر DB مهاجرت‌شده (شامل job فعلی Catalog، Full Suite و dev) الزامی می‌کند. هر دو برای D2 قابل قبول‌اند؛ انتخاب با شماست.
- **D-F1-6:** تأیید تغییر معنایی ledger: `request_digest` (بدون scope/nonce/زمان) + ستون‌های `actor_id/request_digest` + `get_command_outcome`.
- **D-F1-7:** سیاست retention ledger.
- **D-F1-8:** نقش/عضویت اپراتور key_admin و privilege ثبت کلید.
- **D-F1-9:** پذیرش T4 (کلید خصوصی در پردازش Runtime) برای فاز ۱.

## ۱۶. خارج از محدودیت این مرحله
هیچ migration، تغییر مدل، تغییر Production Path یا privilege انجام نشده؛ این سند فقط طراحی و گزارش Gap است. هیچ تست محلی اجرا نشده (Django/PostgreSQL محلی در دسترس نیست)؛ گزاره‌های «[سورس]» از خواندن فایل‌ها و CI سبز baseline، و گزاره‌های «[اثبات‌نشده]» فرض‌هایی‌اند که باید در CI واقعی ثابت شوند.
