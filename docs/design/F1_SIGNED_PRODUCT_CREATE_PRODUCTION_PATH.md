# طراحی F1 — اتصال Product Create امضاشده به PostgreSQL production

وضعیت: **پیشنهاد طراحی؛ تأییدنشده؛ هیچ migration یا کدی نوشته نشده.**
مبنا: `main` @ `4ec77d9` · تاریخ: 2026-11-24
برچسب‌ها: **[سورس]** مستقیم بررسی شد · **[پیشنهاد]** تصمیم پیشنهادی · **[باز]** نیازمند تصمیم مالک.

## ۰. واقعیت‌هایی که طراحی را شکل می‌دهند (از سورس)

1. [سورس] adapter (`catalog/services/signed_product_create.py`) دو تابع `catalog_security.lock_product_create_authority` و `catalog_security.consume_signed_command` را صدا می‌زند. هیچ SQL یا migrationای `catalog_security` را نمی‌سازد.
2. [سورس] SQLهای envelope (`devtools/ed25519_envelope_proof/*.sql`) توابع مشابه را در schema `proof_envelope_v1` و **فقط روی جداول stub** (`proof_catalog_users/scopes/assignments/products/categories/...`) تعریف می‌کنند. نام جداول stub با جداول واقعی فرق دارد (مثلاً proof: `catalog_products`، واقعی: `catalog_product`). پس کد proof مستقیماً قابل انتقال نیست.
3. [سورس] Privilege Proof (`devtools/postgres_privilege_proof/`) با migrationهای واقعی Django و نقش‌های `pinmarket_owner`, `pinmarket_migrator`, `pinmarket_runtime`, `pinmarket_verifier`, `pinmarket_key_admin`, `pinmarket_initial_history_writer` کار می‌کند، ولی روتین آن پروتکل متفاوت و قدیمی‌تری است (`public.pinmarket_apply_signed_catalog_write`، schema `proof_private`، کلید HMAC)، نه envelope v1 با Ed25519. این دو خانوادهٔ proof هرگز یکی نشده‌اند: **ترکیب «جداول واقعی + envelope v1 + pgsodium» تاکنون در هیچ CI اثبات نشده است.**
4. [سورس] خانوادهٔ envelope نقش‌های دیگری دارد (`pinmarket_envelope_verifier`, `pinmarket_envelope_runtime`) و در توابع، `session_user <> '<نام نقش>'` را hard-code می‌کند.
5. [سورس] README خود Privilege Proof صریحاً می‌گوید روتین proof نباید به production کپی شود و key custody، rotation، replay retention، break-glass، provisioning و review مستقل هنوز طراحی نشده‌اند.
6. [سورس] trigger واقعی انتساب اولیه: `catalog_product_category_initial_assignment` روی `catalog_product` (migration `0038`).
7. [سورس] Django به‌طور پیش‌فرض با `DB_USER=postgres` وصل می‌شود؛ جدایی نقش Runtime در تنظیمات اعمال نشده است. کلید خصوصی از `CATALOG_SIGNING_PRIVATE_KEY_HEX` (متغیر محیطی) در **همان پردازش Runtime** خوانده می‌شود.
8. [سورس] adapter برای هر فراخوانی `command_id` و `nonce` تازه می‌سازد (بدون کلید idempotency از فراخواننده).
9. [سورس] pgsodium: فقط `pgsodium.crypto_sign_verify_detached` استفاده می‌شود. سازگاری با Managed PostgreSQL مقصد تأیید نشده (مورد باز مأموریت).

## A. مدل امنیتی PostgreSQL

**تصمیم A1 [پیشنهاد]: نقش‌ها همان خانوادهٔ Privilege Proof (چون با migrationهای واقعی در CI اثبات شده)؛ خانوادهٔ `pinmarket_envelope_*` فقط proof باقی می‌ماند.**

| نقش | ماهیت | مسئولیت |
|---|---|---|
| `pinmarket_migrator` | LOGIN | اجرای migration؛ `current_user` طی migration = owner |
| `pinmarket_owner` | NOLOGIN | مالک جداول و اشیای اپلیکیشن |
| `pinmarket_verifier` | NOLOGIN | مالک schema/توابع `SECURITY DEFINER`، ledgerها، کلیدها؛ فقط DML لازم روی جداول دامنه |
| `pinmarket_runtime` | LOGIN | اتصال Django؛ SELECT بر جداول، بدون DML بر جداول محافظت‌شده |
| `pinmarket_key_admin` | NOLOGIN/LOGIN کنترل‌شده | فقط چرخهٔ حیات کلید (طبق `postgres_key_lifecycle_proof.sql`) |
| `pinmarket_initial_history_writer` | NOLOGIN | **[باز-فنی]** نقش دقیق آن در trigger واقعی `0038` در مرحلهٔ پیاده‌سازی از سورس/`run.sh` تثبیت شود؛ حدس نمی‌زنم. |

**A2 [پیشنهاد]: schema مستقل `catalog_security` (نام مورد انتظار adapter)، مالک `pinmarket_verifier`.** adapter تغییر نمی‌کند.

**A3 [پیشنهاد]: هر تابع SECURITY DEFINER:** مالک `pinmarket_verifier`؛ `SET search_path = pg_catalog, catalog_security, pg_temp` (`pg_temp` آخر)؛ همهٔ ارجاع به جداول واقعی با نام کامل (`public.catalog_product`)؛ `REVOKE ALL ... FROM PUBLIC`؛ پس از نصب `CREATE` روی schema از verifier گرفته شود.

**A4 [پیشنهاد]: EXECUTE برای Runtime فقط دو تابع:** `lock_product_create_authority` و `consume_signed_command`. هیچ دسترسی به ledger، جدول کلید، parser و توابع کمکی.

**A5 [پیشنهاد]: هویت Runtime در توابع به‌جای نام ثابت، با عضویت نقش بررسی شود** (`pg_has_role(session_user, 'pinmarket_runtime', 'MEMBER')`) تا نام login محیط‌ها قابل پیکربندی باشد. [باز-فنی] باید ثابت شود Runtime نمی‌تواند `SET ROLE` به نقش‌های owner/verifier بزند (Privilege Proof همین را برای نقش فعلی اثبات می‌کند).

**A6 [پیشنهاد]: sequenceها و trigger:** `pinmarket_verifier` فقط `USAGE` روی sequenceهای لازم (Product و history)؛ trigger `0038` همان‌طور که هست می‌ماند و تابع آن نباید توسط Runtime EXECUTE‌پذیر باشد (بررسی با `verify_real_product_trigger_invoker.py` موجود).

**A7 [پیشنهاد، مرحله‌ای]: سلب INSERT مستقیم Runtime از `catalog_product` و `catalog_product_category_assignment` در migration جداگانه و بعدی انجام شود، نه همراه نصب verifier.** دلیل: تا وقتی مسیر قدیمی ORM (پرچم خاموش) وجود دارد، سلب privilege آن را می‌شکند. ترتیب: (۱) نصب افزایشی verifier، (۲) تست واقعی، (۳) روشن‌کردن مسیر امضاشده، (۴) سلب INSERT. این سلب «تغییر privilege» است و فقط به‌صورت migration-as-code و پس از تأیید مالک.

**A8 — ایجاد نقش‌ها [باز]:** نقش‌ها سطح cluster‌اند و CREATE ROLE نیاز به CREATEROLE/superuser دارد.
- گزینه ۱ (پیشنهادی): migration نقش نمی‌سازد؛ اسکریپت نسخه‌بندی‌شده provisioning (اجراشده توسط DBA/مالک و اثبات‌شده در CI) نقش‌ها، مالکیت و grantها را اعمال می‌کند. توابع تا قبل از provisioning برای Runtime قابل اجرا نیستند (fail-closed).
- گزینه ۲ (ردشده): `CREATE ROLE` داخل migration اپلیکیشن؛ نیازمند دسترسی بالا در مسیر deploy و پنهان‌کردن escalation در migration.
- گزینه ۳ (ردشده): migration شرطی که اگر نقش نبود بی‌صدا رد شود؛ وضعیت امنیتی را مبهم می‌کند.

## B. مدل کلید

**B1 [پیشنهاد]:** جدول `catalog_security.public_keys` (مالک verifier) با چرخهٔ حیات `status/not_before/not_after/retired_at/revoked_at` و trigger `guard_key_lifecycle` و تابع `key_is_eligible`، طبق `postgres_key_lifecycle_proof.sql`. **migration هیچ کلیدی نمی‌گذارد** (کلید `test-key-01` فقط proof است).

**B2 [پیشنهاد]:** ثبت کلید عمومی فقط با `pinmarket_key_admin` از طریق اسکریپت/دستور نسخه‌بندی‌شده. کلید خصوصی هرگز در DB، migration، fixture یا مخزن نیست.

**B3 [پیشنهاد]:** verify با `pgsodium.crypto_sign_verify_detached(sig, envelope_bytes, public_key)` روی بایت‌های دقیق envelope، قبل از هر استفاده از مقادیر parse‌شده (همان الگوی proof).

**B4 — نصب بدون وابستگی ساختاری به pgsodium [پیشنهاد، نیازمند اثبات CI]:** بدنهٔ plpgsql در زمان CREATE وجود شیء را بررسی نمی‌کند، پس migration می‌تواند بدون extension اجرا شود و فراخوانی تا زمان provisioning (extension + `GRANT EXECUTE` به verifier) fail-closed شکست بخورد. مزیت: job فعلی Catalog (۳۶۷ تست) و محیط dev مالک بدون pgsodium سالم می‌مانند. این فرض باید در CI ثابت شود.

**B5 — چرخش/ابطال:** کلید جدید `ACTIVE` با `not_before`؛ قدیمی `RETIRED`؛ کلید revoke‌شده فوراً ناواجد شرایط است و هر retry هم مجدداً بررسی می‌شود (تست رقابت revoke موجود است: `test_postgres_key_revocation_concurrency.py`).

**B6 — محدودیت پذیرفته‌شده و مستند:** چون کلید خصوصی در پردازش Runtime است، امضا مانع جعل توسط مهاجم «فقط-DB» (SQL injection، DML مستقیم) می‌شود، نه مهاجمی که کل پردازش Runtime را کنترل می‌کند (README خود proof هم همین را می‌گوید). این طراحی آن را حل نمی‌کند؛ راه‌حل (signer جدا/KMS) تصمیم زیرساختی است. **[باز]**

**B7 — [باز] pgsodium در Managed PostgreSQL مقصد:** تا تأیید، وابستگی به pgsodium یک ریسک زیرساختی است. جایگزین‌های بررسی‌شده: پیاده‌سازی Ed25519 در plpgsql (ردشده: ریسک رمزنگاری خانگی)، verify فقط در Python (ردشده: مرز DB را از بین می‌برد)، HMAC (ردشده: کلید تأیید = کلید امضا، یعنی راز باید در DB باشد؛ ناقض اصل «کلید خصوصی در PostgreSQL نباشد»).

## C. قرارداد envelope

**C1 [پیشنهاد]: قرارداد v1 بدون تغییر** (`catalog/security/envelope.py` منبع یکتا): magic `PMCATSGN`، نسخه 1، الگوریتم Ed25519، `key_id`، `operation`، `issued_at_us/expires_at_us` (حداکثر ۵ دقیقه)، `command_id`، `nonce` (۱۶ بایت غیرصفر)، `actor_type/actor_id`، `target`، `scope_type/scope_id`، `payload_schema_version`، `payload`. عملیات: `PRODUCT_CREATE=9` و ... تا `CATEGORY_TRANSFER_*`.

**C2 [پیشنهاد]:** parserهای SQL (`postgres_parser.sql`، `postgres_payload_parser.sql`) بدون تغییر معنایی به schema production منتقل شوند و با همان golden vectorهای Python (`test_codec.py`, `test_payloads.py`) علیه توابع production اجرا شوند تا drift ممکن نباشد.

**C3 — semantics:** هویت replay = `command_id` + `nonce` + `sha256(envelope)`. همان `command_id` با همان بایت‌ها → بازگرداندن outcome ثبت‌شده (`was_replay=true`)؛ همان `command_id` با بایت‌های متفاوت → `23505`؛ نونس مصرف‌شده → `23505`. ledgerها append-only (trigger) و مالک verifier.

## D. مسیر Django ↔ PostgreSQL

`create_product_signed` (داخل `transaction.atomic`) → `lock_product_create_authority(actor, category, command_id, nonce)` → امضا در Python → `consume_signed_command(envelope, signature)`:
1. verify کلید/امضا/انقضا (تکرار در retry)
2. lock خیلی‌اول: `command_id` و `nonce` به ترتیب عددی (جلوگیری از چرخه)
3. ثبت ledger + nonce
4. lock Category ← Actor ← تمام Candidate Assignmentها (فعال و غیرفعال) به ترتیب PK
5. **بررسی مجدد permission پس از lock** و انتخاب assignment (ENTITY > CATEGORY > GLOBAL، تساوی: PK کوچک‌تر)
6. درج `catalog_product` → trigger `0038` ردیف INITIAL را می‌سازد
7. ثبت outcome؛ commit.

| Invariant | محل enforce |
|---|---|
| امضا، کلید، انقضا، replay، nonce | تابع PG + constraintهای ledger + trigger append-only |
| authority/scope/permission | تابع PG (پس از lock) |
| Product و INITIAL اتمیک | تابع PG + trigger `0038` + `catalog_initial_assignment_once` constraint |
| اینکه Runtime مستقیم درج نکند | privilege PG (مرحله A7) |
| بررسی actor فعال/احراز هویت | Python (راحتی) **و** PG (مرجع) |

## E. Locking
[پیشنهاد] ترتیب proof بدون تغییر: command↔nonce (عددی) → Category → Actor → Assignmentها (PK). ترتیب نهایی با Global Lock Graph (اولویت ۵) تثبیت می‌شود؛ هیچ ترتیب جدیدی ابداع نمی‌شود. نکته: مسیرهای Python موجود (`revisions.py:80,216`، `category_transfer.py:25`) Category را با `select_for_update` و ترتیب `pk` قفل می‌کنند؛ سازگاری آن‌ها با ترتیب بالا در ممیزی Lock Graph بررسی می‌شود.

## F. Replay / idempotency
- سطح PG: یک `command_id` هرگز دو Product نمی‌سازد (ledger + outcome).
- **شکاف [باز-طراحی] G-F1-IDEMP:** adapter برای هر فراخوانی شناسهٔ تازه می‌سازد؛ بنابراین retry در سطح Django پس از خطای مبهم (مثلاً timeout بعد از commit) می‌تواند Product دوم بسازد. چون `issued_at` در بایت‌های امضاشده است، retry امن مستلزم نگه‌داشتن همان زوج (envelope, signature) تا معلوم‌شدن نتیجه است. پیشنهاد: فاز ۱ بدون retry خودکار (خطا به فراخواننده)، فاز ۲ ثبت درخواست پایدار. تصمیم نهایی با مالک.

## G. مرز تراکنش
یک `transaction.atomic()` بیرونی (adapter آن را اجباری می‌کند). Product، INITIAL، ledger، nonce و outcome همگی در همان تراکنش‌اند و با هر شکست کامل rollback می‌شوند. طبق تصمیم مصوب، **هیچ Audit/Outbox/Event جدیدی** برای Product Create تولید نمی‌شود. تست rollback: شکست تزریق‌شده بعد از درج Product، و بررسی نبود Product/Assignment/ledger/nonce/outcome (الگوی `postgres_product_create_failure_*.sql`).

## ۸. برنامهٔ تست (بدون Mock)
تست‌های `django.test`/`TransactionTestCase` روی PostgreSQL 18 + pgsodium + PostGIS با migrationهای واقعی و provisioning نقش‌ها:
1. تولید envelope واقعی توسط Django؛ ۲. اتصال با نقش `pinmarket_runtime`؛ ۳. اجرای `catalog_security.*`؛ ۴. verify واقعی؛ ۵. permission واقعی؛ ۶. lock واقعی؛ ۷. Product واقعی؛ ۸. INITIAL واقعی؛ ۹. commit؛ ۱۰. امضای نامعتبر رد؛ ۱۱. replay رد؛ ۱۲. actor غیرمجاز رد؛ ۱۳. INSERT مستقیم Runtime رد (پس از A7)؛ ۱۴. دو connection مستقل: رقابت Product Create هم‌زمان و لغو authority هم‌زمان.
محل اجرا: job CI **جدید** (PG18+pgsodium+PostGIS، با Django). job فعلی Catalog بدون تغییر.

## ۹. مراحل پیشنهادی پیاده‌سازی (هر مرحله مستقل و قابل review)
1. اسکریپت provisioning نقش‌ها + job CI جدید (بدون هیچ تغییر دامنه).
2. migration افزایشی: schema، جدول کلید، ledgerها، parserها (بدون grant به Runtime).
3. توابع `lock_product_create_authority` و `consume_signed_command` روی جداول واقعی + `GRANT EXECUTE` در provisioning.
4. تست‌های واقعی و concurrency.
5. روشن‌کردن پرچم (پس از سبز شدن و تأیید مالک).
6. migration سلب INSERT مستقیم (تأییدشده توسط مالک).

## ۱۰. تصمیم‌های لازم از مالک
1. A8: provisioning نقش‌ها خارج از migration (پیشنهاد ۱).
2. B7/B6: پذیرش pgsodium به‌عنوان وابستگی؛ تأیید Managed PostgreSQL؛ پذیرش محدودیت کلید در پردازش Runtime فعلاً.
3. F: سیاست retry (فاز ۱ بدون retry).
4. A7: ترتیب مرحله‌ای سلب privilege.

## ۱۱. ریسک‌های باقی‌مانده
فرض B4 (اجرای migration بدون extension) هنوز اثبات نشده؛ نقش دقیق `pinmarket_initial_history_writer` باید تثبیت شود؛ اجرای job جدید CI نیازمند ساخت pgsodium از سورس است (زمان ~ طولانی)؛ هیچ rehearsal روی داده واقعی انجام نشده.
