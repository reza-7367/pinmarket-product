# طراحی F1 — اتصال Product Create امضاشده به PostgreSQL production (نسخه ۴)

وضعیت: **طراحی اصلاح‌شده؛ در انتظار بازبینی مستقل معماری. هیچ کد، migration، SQL/Installer، تغییر نقش/grant/ownership/privilege، Feature Flag، تغییر Runtime، commit یا push انجام نشده است.**
مبنا: `main` @ `4ec77d9` · تاریخ: 2026-11-24

**تغییرات نسبت به نسخه ۳:** (۱) §۱۱ بازنویسی کامل: Global Lock Order رسمی، نمودار وابستگی، جدول مسیرهای متقاطع، راهکار جلوگیری از Deadlock، و **اصلاح یک ادعای نادرست نسخه ۳ دربارهٔ G-17** (proof پیش از lockهای دامنه، advisory lock می‌گیرد)؛ (۲) §۱۰.۳ فهرست واقعی triggerهای `catalog_product` از بدنهٔ migrationهای 0001/0027/0029/0036/0038 (G-18)؛ (۳) §۱۰.۴ طراحی ضد-Drift تابع trigger و ترتیب دقیق Migration/Installer (G-19)؛ (۴) §۹.۴ سیاست **RP-2** (تصمیم D-F1-10)؛ (۵) §۸.۴ تعریف کامل `key_audit_log` (D-F1-12)؛ (۶) D-F1-13/14/15 با پیامدهای امنیتی (§۱۶)؛ (۷) برنامهٔ تست و جدول Gap/ادعاها به‌روز شد.

**بازبینی ۴.۱ (همین نسخه؛ فقط سه موضوع باقی‌مانده):** (۱) **G-17b** — مسیر واقعی `grant/revoke_catalog_role` از سورس بررسی شد؛ Deadlock با F1 **ممکن است** (self-revoke)؛ قرارداد اصلاحی CL-1..CL-7 و **Global Lock Order واقعی (GLO)** در §۱۱.۸ تعریف شد؛ (۲) **Publication** — `publication.py` به‌طور کامل خوانده شد، همهٔ lockها استخراج و با GLO مقایسه شد (§۱۱.۴، §۱۱.۸)؛ (۳) **G-19** — انتقال موقت مالکیت تابع به `pinmarket_owner` **پذیرفته نشد** (شکاف امنیتی و ناسازگار با D4)؛ جایگزین «تکامل تابع فقط از طریق Installer، بدون انتقال مالکیت» در §۱۰.۴؛ (۴) **G-25** — ستون‌های NOT NULL بدون default از migrationها استخراج شد (§۱۰.۳)؛ (۵) §۱۸ وضعیت Design Freeze. هیچ کد/migration/SQL/نقش/privilege/پرچم تغییر نکرد؛ commit/push انجام نشد.

**دربارهٔ «سند Gap Analysis مربوط به F1»:** فایل جداگانه‌ای در مخزن وجود ندارد؛ Gap Analysis در بخش‌های ۱۴ و ۱۵ همین سند است (طبق محدودیت «فقط سند طراحی F1»، فایل جدید ساخته نشد).

برچسب‌های ادعا: **[مستند]** فقط در این سند طراحی شده · **[سورس]** از فایل واقعی خوانده شد · **[اثبات‌شده-proof]** با تست CI فقط روی proof/stub (نه schema واقعی؛ در این مرحله دوباره اجرا نشد) · **[اثبات‌نشده]** باید در CI واقعی ثابت شود. همچنین **[تصمیم]** تصمیم صریح معمار · **[پیشنهاد]** پیشنهاد این سند (قطعی نیست) · **[باز]** نیازمند تصمیم.


> **Current implementation supersession notice (2026-11-30):** This v4 design is retained as historical architecture/provenance. Its earlier D-F1-9 Phase-1 environment-variable signer approach and in-process Python signing flow are superseded by the approved B5 boundary and F1-P1 implementation. The current web application must never load `CATALOG_SIGNING_PRIVATE_KEY_HEX` or hold the private seed. It builds the canonical Product-create envelope and requests a detached signature from the standalone `catalog.security.signer_daemon` over a protected AF_UNIX socket; the daemon runs under a distinct OS UID, verifies the caller with `SO_PEERCRED`, and reads a signer-owned protected seed file. The current code and acceptance boundaries are recorded in `docs/design/F1_P1_SIGNER_AND_PRODUCT_CREATE_IMPLEMENTATION.md`. This notice does not authorize a real key, provider, service deployment, Staging provisioning or Feature Flag enablement. B5/B8 remain open pending CI and operational proof; B9 remains open.

---

## ۱. تصمیم‌های معمار (نهایی)

| # | تصمیم |
|---|---|
| D1 | Provisioning نقش‌ها خارج از Django migrations؛ نسخه‌بندی‌شده، تکرارپذیر، fail-closed؛ بدون نقش/عضویت ناخواسته. |
| D2 | pgsodium در CI الزامی، در عملیات مشروط؛ فرض «migration بدون pgsodium اجرا می‌شود» باطل؛ کلید خصوصی هرگز در PostgreSQL نیست. |
| D3 | بدون retry خودکار در فاز ۱؛ Idempotency الزامی (command_id پایدار، replay بدون Product جدید، conflict برای digest متفاوت، هم‌زمانی ⇒ یک اثر). |
| D4 | سلب INSERT مستقیم Runtime فقط آخرین مرحله، جدا، با rollback اضطراری. |
| **D-F1-5** | نصب نقش‌ها و توابع امنیتی با **SQL Installer نسخه‌بندی‌شده، خارج از Django migrations (گزینهٔ Q)**؛ Idempotent؛ دارای version و checksum؛ ناسازگاری ساختار/مجوز ⇒ fail-closed؛ اجرای تکراری در CI آزموده شود؛ نصب روی PostgreSQL واقعی + pgsodium در CI اثبات شود. |
| **D-F1-6** | `request_digest` = Semantic Digest نسخه‌بندی‌شده روی `operation, actor, target, payload`؛ **بدون** `scope, nonce, timestamp, key_id`؛ serialization canonical و با domain separation. `get_command_outcome(command_id, actor_id, request_digest)` **پذیرفته نشد** (actor_id و digest هویت را اثبات نمی‌کنند). بازیابی نتیجه باید احراز هویت رمزنگاری‌شده داشته باشد؛ replay نباید جعل actor یا دیدن نتیجهٔ actor دیگر را ممکن کند. |
| **D-F1-7** | فاز ۱: هیچ حذف/پاک‌سازی خودکار Ledger، Nonce، Outcome؛ حفظ پایدار برای یکتایی command_id؛ Archive/Partitioning مرحلهٔ مستقل بعدی. |
| **D-F1-8** | `pinmarket_key_admin` جدا از Runtime و NOLOGIN؛ دسترسی از طریق حساب اپراتوری کنترل‌شده با عضویت صریح و محدود؛ ثبت کلید فقط `PENDING`؛ تغییر وضعیت فقط با تابع کنترل‌شده و audit؛ ممنوع: تغییر مستقیم کلید عمومی، حذف کلید، دسترسی Runtime به مدیریت کلید. |
| **D-F1-9** | کلید خصوصی در Environment فقط **موقت برای فاز ۱**، نه تأیید نهایی production؛ هرگز در DB/لاگ/پیام خطا؛ Rotation و Revocation تعریف و آزموده شود؛ KMS/signer مستقل در مرحلهٔ بعد؛ فعال‌سازی production منوط به بررسی مستقل Secret Management. |
| **D-F1-10** | سیاست **RP-2**: Replay هیچ اثر تجاری جدیدی ندارد؛ امضا و هویت actor بررسی می‌شود؛ **مجوز فعلی برای افشای نتیجه دوباره ارزیابی می‌شود**؛ با لغو مجوز نتیجه افشا نمی‌شود؛ وضعیت Commit قبلی حفظ می‌شود و درخواست «اجرای جدید» تلقی نمی‌شود (§۹.۴). |
| **D-F1-12** | `key_audit_log` به‌عنوان **Audit مستقل مدیریت کلید** پذیرفته شد، مشروط به تعریف کامل: عملیات تحت پوشش، هویت اپراتور، زمان و وضعیت قبل/بعد، عدم امکان تغییر/حذف توسط Runtime، Atomicity با عملیات (§۸.۴). |
| الزام | Proofهای stub با پیاده‌سازی واقعی اشتباه گرفته نشوند. |

## ۲. مبنای شواهد و هشدار stub-در-برابر-واقعی

**[سورس]** سه چیز جدا وجود دارد و هیچ‌کدام «مسیر production» نیست:
1. **Envelope proof** (`devtools/ed25519_envelope_proof/`، schema `proof_envelope_v1`): کامل‌ترین منطق ولی فقط روی جداول **stub** (`proof_catalog_*`)؛ نقش‌های `pinmarket_envelope_verifier/runtime` نقش production نیستند.
2. **Privilege Proof** (`devtools/postgres_privilege_proof/`): روی migrationهای **واقعی** و نقش‌های `pinmarket_owner/migrator/runtime/verifier` (+ `pinmarket_initial_history_writer`) ولی پروتکل قدیمی HMAC؛ برای Product Create فقط آزمایش trigger.
3. **adapter جنگو** (`catalog/services/signed_product_create.py`) که `catalog_security.*` را صدا می‌زند؛ تست آن `MagicMock` است.

هیچ آزمایشی تاکنون «جداول واقعی + envelope v1 + pgsodium + نقش‌های واقعی + adapter واقعی» را با هم اجرا نکرده است؛ پس هر ادعای «اثبات‌شده» فقط برای همان proof است.

| مفهوم در proof (stub) | واقعیت schema | وضعیت |
|---|---|---|
| `proof_catalog_users.is_active` | `accounts_user.is_active` | [باز] نگاشت/grant |
| `proof_catalog_categories` | `catalog_category` | [باز] |
| `proof_catalog_products` | `catalog_product` (`lifecycle_status, lifecycle_changed_at, lifecycle_changed_by_id, created_at, created_by_id, category_id, current_published_revision_id`) | [سورس] |
| scope `(target_type,target_id)` | `catalog_catalogscope` با FKهای جدا + CHECK GLOBAL/CATEGORY/ENTITY | [باز] بازنویسی کوئری candidate |
| `permission_code` ساده | `catalog_catalogrolepermission → catalog_catalogpermission(code)` | [باز] join |
| `assignments.is_active` | `catalog_catalogroleassignment.is_active` + قید `revocation_consistent` | [باز] |
| trigger initial assignment | `catalog_product_category_initial_assignment` (0038، **SECURITY INVOKER**) | [سورس] بخش ۱۰ |

## ۳. Threat Model

| # | مهاجم / رویداد | کنترل |
|---|---|---|
| T1 | SQL injection/DML مستقیم با login Runtime | بدون INSERT روی `catalog_product`/history (پس از مرحلهٔ ۶)؛ بدون هر دسترسی به `catalog_security.*` جز EXECUTE دو تابع؛ بدون کلید خصوصی جعل envelope ممکن نیست |
| T2 | دسترسی فقط-خواندنی به DB/backup | فقط کلید عمومی در DB |
| T3 | بازپخش envelope ضبط‌شده | انقضا ≤ ۵ دقیقه (ساعت DB)؛ ledger یکتا روی command_id و nonce؛ replay هیچ اثر جدیدی ندارد (بخش ۹) |
| T4 | **کنترل کامل پردازش Runtime** | دارای کلید خصوصی؛ می‌تواند برای هر actor *دارای authority زندهٔ DB* امضا کند و برای هر command_id شناخته‌شده بازیابی نتیجه بخواهد. **پذیرفته‌شده فقط برای فاز ۱ (D-F1-9)، حل‌نشده.** DB authority را از ردیف‌ها دوباره می‌سنجد، پس authority ساخته نمی‌شود. راه‌حل: KMS/signer مستقل (مرحلهٔ بعد) |
| T5 | سوءاستفاده از owner/migrator/superuser | خارج از محدوده؛ جدایی نقش |
| T6 | provisioning اشتباه (عضویت اضافه، PUBLIC EXECUTE، search_path قابل‌تغییر) | Installer + assert fail-closed + دستور بررسی دوره‌ای (بخش ۵) |
| T7 | Race ابطال authority/کلید هم‌زمان با اجرا | lock سپس بررسی مجدد؛ `FOR SHARE` روی کلید؛ تست دو-connection |
| T8 | drift/زنجیرهٔ تأمین pgsodium | نسخه/commit پین‌شده؛ checksum libsodium |
| T9 | دستکاری ساعت | ساعت DB مرجع؛ skew آینده ≤ ۳۰ ثانیه |
| T10 | DoS با lockهای advisory | `lock_timeout` توابع؛ فقط Runtime |
| T11 | جعل هویت actor در بازیابی نتیجه / دیدن نتیجهٔ actor دیگر | بازیابی فقط با envelope امضاشده و `actor_id` امضاشده = actor ثبت‌شده در ledger (بخش ۹.۴) |
| T12 | حذف/دستکاری ledger برای استفادهٔ مجدد command_id | بدون DELETE/TRUNCATE/UPDATE برای هیچ نقش؛ trigger append-only؛ بدون cleanup خودکار (D-F1-7) |
| T13 | ثبت کلید مهاجم توسط حساب مدیریتی یا Runtime | ثبت فقط `PENDING` با تابع کنترل‌شده؛ فعال‌سازی audit؛ Runtime هیچ دسترسی به مدیریت کلید ندارد (بخش ۸) |
| T14 | نشت کلید خصوصی از لاگ/خطا/صفحهٔ debug | بخش ۸.۳ |

## ۴. نقش‌ها، مالکیت، عضویت و هویت session (دقیق — اصلاح C)

الگو از Privilege Proof استخراج شد **[سورس: run.sh]**؛ نام‌ها حدس نیستند و **ثابت‌اند** (نام Runtime پارامتر محیطی نیست؛ proof دوم با نام متفاوت باید یکسان شود — G-06). همهٔ نقش‌ها: `NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS`.

### ۴.۱ نقش‌ها

| نقش | LOGIN | مالک چه چیزی |
|---|---|---|
| `pinmarket_owner` | خیر | database و جداول/sequence/توابع ساخته‌شده توسط migrationها (به‌جز آنچه Installer منتقل می‌کند) |
| `pinmarket_migrator` | بله | فقط اجرای migration؛ `current_user=pinmarket_owner` هنگام migrate |
| `pinmarket_runtime` | بله | هیچ شیئی؛ اتصال اپلیکیشن |
| `pinmarket_verifier` | خیر | schema `catalog_security` و همهٔ اشیا/توابع داخل آن |
| `pinmarket_initial_history_writer` | خیر | **فقط** `catalog_product_category_initial_assignment_fn` |
| `pinmarket_key_admin` | **خیر (NOLOGIN) [تصمیم D-F1-8]** | هیچ شیئی؛ فقط EXECUTE دو تابع مدیریت کلید |
| `pinmarket_key_operator` (نام پیشنهادی) | بله، **فقط در محیطی که اپراتور کلید دارد** | حساب فردی/کنترل‌شده؛ بدون مالکیت؛ بدون دسترسی برنامه |

### ۴.۲ عضویت‌ها — مجموعهٔ بسته (کامل)

| # | عضویت | قید |
|---|---|---|
| M1 | `pinmarket_owner` ← `pinmarket_migrator` | `ADMIN FALSE, INHERIT FALSE, SET TRUE` (دقیقاً فرم `run.sh`) |
| M2 | `pinmarket_key_admin` ← `pinmarket_key_operator` | `ADMIN FALSE, INHERIT FALSE, SET TRUE`؛ حداکثر یک اپراتور؛ ایجاد توسط ops، نه Installer؛ بدون رمز در Installer **[پیشنهاد]** |

هیچ عضویت دیگری مجاز نیست. به‌ویژه: `pinmarket_runtime` عضو هیچ نقشی نیست و هیچ نقشی عضو verifier/owner/initial_history_writer نیست. Installer مجموعهٔ `pg_auth_members` را با {M1, M2(اختیاری)} مقایسه و در هر عضویت اضافه یا ناقص **fail** می‌کند؛ هیچ‌گاه عضویت را بی‌صدا اصلاح نمی‌کند.

### ۴.۳ مالکیت و EXECUTE

| شیء | مالک | privilege |
|---|---|---|
| schema `catalog_security` | verifier | `USAGE` فقط برای runtime و key_admin؛ `CREATE` از همه (حتی مالک پس از نصب) سلب |
| توابع ورودی runtime: `lock_product_create_authority` (preflight؛ نام فعلی adapter)، `consume_signed_command` | verifier، `SECURITY DEFINER` | `EXECUTE` فقط runtime؛ `REVOKE ALL FROM PUBLIC` |
| توابع داخلی (parser، `verify_and_parse`، `ed25519_verify`، `key_is_eligible`، `apply_*`) | verifier، `SECURITY DEFINER` | بدون EXECUTE برای runtime/PUBLIC |
| توابع مدیریت کلید: `register_public_key`, `transition_key_status` | verifier، `SECURITY DEFINER` | `EXECUTE` فقط key_admin؛ `REVOKE ALL FROM PUBLIC` و از runtime |
| جداول `catalog_security.*` (کلید، ledger، nonce، outcome، audit کلید) | verifier | **هیچ privilege مستقیم برای هیچ نقشی به‌جز verifier**؛ حتی SELECT برای runtime/key_admin نیست |
| `catalog_product_category_initial_assignment_fn` | initial_history_writer، `SECURITY DEFINER` | `REVOKE ALL FROM PUBLIC`؛ بدون EXECUTE برای runtime (trigger بدون نیاز EXECUTE فراخوانی‌کننده اجرا می‌شود — **[اثبات‌نشده]** باید با تست روی schema واقعی ثابت شود) |

**هویت session:** داخل توابع definer، `current_user` = مالک تابع و `session_user` = نقش login واقعی. بررسی `session_user = 'pinmarket_runtime'` فقط **دفاع در عمق** است؛ مرز اصلی `EXECUTE` است. چون Runtime عضو هیچ نقشی نیست، `SET ROLE` به نقش دیگر رد می‌شود و `session_user` قابل تغییر نیست (pooler که `SET SESSION AUTHORIZATION` بزند پشتیبانی نمی‌شود). پیامد: تست‌هایی که با superuser/owner تابع را صدا می‌زنند به‌عمد رد می‌شوند؛ تست‌های واقعی باید با login `pinmarket_runtime` اجرا شوند. مدل «عضویت در نقش گروه» رد شد (یال اضافه).

### ۴.۴ ماتریس privilege هدف
- `pinmarket_runtime`: `USAGE` روی `catalog_security`؛ `EXECUTE` **فقط روی دو تابع** (`lock_product_create_authority`, `consume_signed_command`)؛ روی `catalog_security.*` هیچ؛ روی جداول دامنه `SELECT`؛ `INSERT` روی `catalog_product`/history/sequenceها تا مرحلهٔ ۶ حفظ، سپس سلب. **`get_command_outcome` حذف شد (D-F1-6).**
- `pinmarket_verifier` (حداقل لازم، **[اثبات‌نشده]**): `SELECT` روی `accounts_user`, `catalog_category`, `catalog_catalogscope`, `catalog_catalogroleassignment`, `catalog_catalogrolepermission`, `catalog_catalogpermission`؛ `INSERT` روی `catalog_product` + `USAGE,SELECT` روی `catalog_product_id_seq`؛ برای `FOR UPDATE/SHARE` گرانت ستونی `UPDATE` نیز لازم است (نشان‌داده‌شده در `run.sh` با `GRANT UPDATE (is_active)`). **[سورس، §۱۰.۳]** triggerهای 0001/0027/0029 روی INSERT Product با pointer=NULL و `lifecycle_status='ACTIVE'` هیچ جدول دیگری نمی‌خوانند؛ پس نیاز privilege اضافه‌ای از آن‌ها نمی‌آید. این نتیجه از **خواندن بدنه‌ها** است، با اجرا ثابت نشده (TRG-06). `INSERT` verifier باید ستون‌های `created_at` و `lifecycle_status` را **صریحاً** بدهد (G-25).
- `pinmarket_initial_history_writer`: `SELECT` روی `catalog_product`؛ `INSERT` روی history + `USAGE` روی sequence آن؛ بدون INSERT روی Product و بدون UPDATE/DELETE روی history **[اثبات‌شده-proof: P8]**.
- `pinmarket_key_admin`: **هیچ privilege جدولی**؛ فقط EXECUTE دو تابع مدیریت کلید (جایگزین گرانت ستونی `SELECT(key_id),UPDATE(status)` در proof).
- هیچ تابع SECURITY DEFINER برای `PUBLIC` قابل‌اجرا نیست.

**SECURITY DEFINER:** `SET search_path = pg_catalog, <schema خود>, pg_temp` (`pg_temp` آخر)؛ همهٔ اشیای دامنه با نام کامل؛ پس از نصب `CREATE` روی schema سلب.

## ۵. Installer نسخه‌بندی‌شده و ترتیب Provisioning (D-F1-5)

**تصمیم: گزینهٔ Q.** گزینهٔ P (Django migration) رد شد چون pgsodium را برای هر DB مهاجرت‌شده (Full Suite، dev) الزامی می‌کند. هزینهٔ Q (اشیا خارج از گراف migration ⇒ ریسک drift) با version/checksum/assert جبران می‌شود. **هیچ Installer یا SQL تاکنون ساخته/اجرا نشده؛ این بخش فقط قرارداد است.**

### ۵.۱ قرارداد Installer
- **بسته:** مجموعهٔ فایل‌های SQL مرتب‌شده + `manifest` شامل SHA-256 هر فایل و SHA-256 کل manifest + شمارهٔ `installer_version` (عدد صحیح یکنواخت). **[هشدار]** `.gitignore` فعلی `*.sql` را نادیده می‌گیرد؛ استثنای `!devtools/**/*.sql` (یا مسیر Installer) باید در PR پیاده‌سازی باشد.
- **ثبت نسخه:** جدول append-only `catalog_security.installer_state(version, manifest_sha256, installed_at, installed_by)`.
- **Idempotent:** هم‌نسخه و هم‌checksum ⇒ بدون تغییر + assert کامل؛ هم‌نسخه با checksum متفاوت ⇒ **خطا**؛ نسخهٔ کمتر از نصب‌شده ⇒ **خطا**؛ نسخهٔ بالاتر ⇒ فقط گام‌های forward-only بعدی؛ هیچ DROP دادهٔ ledger/کلید.
- **Fail-closed:** هر انحراف (نقش با صفت متفاوت، عضویت اضافه، مالکیت، ACL، `prosecdef`، `proconfig`، PUBLIC EXECUTE، schema غیر `public` برای جداول دامنه، CREATE غیرمالک روی `public`، hash بدنهٔ تابع) ⇒ کد خروج غیرصفر، **بدون ALTER خودکار**. assert همان‌طور به‌صورت دستور بررسی دوره‌ای و (با پرچم روشن) Django system check اجرا می‌شود.
- **hash بدنهٔ توابع:** `sha256(prosrc)` هر تابع با manifest مقایسه می‌شود؛ شامل تابع trigger 0038 (بدنهٔ آن باید برابر بدنهٔ migration بماند — بخش ۱۰).
- **هم‌زمانی:** advisory lock اختصاصی Installer؛ فاز اشیا در یک تراکنش.
- **پیش‌شرط migration:** وجود جداول/migration `catalog.0044` و `accounts` لازم‌شده؛ در غیر این صورت fail.

### ۵.۲ ترتیب اجرا
1. **[ادمین/superuser] پیش‌نیاز:** PostgreSQL ≥ نسخهٔ پین‌شده؛ libsodium ≥ 1.0.21؛ `shared_preload_libraries='pgsodium'`، `pgsodium.getkey_script`، `pgsodium.enable_event_trigger=off`؛ `CREATE EXTENSION pgsodium` (superuser، نه migrator)؛ assert نسخهٔ pgsodium (v3.1.11، commit `a8b8a2739bab1f7a07445b1c911e2bd1abf67784`) و وجود `pgsodium.crypto_sign_verify_detached(bytea,bytea,bytea)`.
2. **نقش‌ها:** ایجاد اگر نیستند؛ نقش موجود با صفات متفاوت ⇒ fail؛ عضویت‌ها دقیقاً M1 (و M2 اختیاری ایجادشده توسط ops).
3. **Django migrate** با `pinmarket_migrator` (قبل از نصب اشیا).
4. **اشیای `catalog_security`:** schema، جداول، توابع، wrapper `ed25519_verify`.
5. **تبدیل تابع trigger** (بخش ۱۰) و grantها/مالکیت‌ها.
6. **assert نهایی.**
7. **ثبت کلید عمومی** توسط key_operator (فقط `PENDING`).

**گزینه‌های ردشده برای verify:** Ed25519 دست‌نویس در plpgsql، verify فقط در Python، HMAC (راز تأیید = راز امضا). **[باز]** پشتیبانی/نگهداری upstream pgsodium و سازگاری Managed PostgreSQL مقصد.

## ۶. قرارداد envelope و canonical serialization

**[سورس]** `catalog/security/envelope.py` منبع یکتاست؛ قرارداد v1 **بدون تغییر**. اعداد big-endian؛ پیام امضاشده = دقیقاً بایت‌های envelope.

| ترتیب | فیلد | قالب | قید |
|---|---|---|---|
| 1 | magic | 8 بایت `PMCATSGN` | domain separation |
| 2 | version | u16=1 | |
| 3 | algorithm | u8=1 | Ed25519 |
| 4 | key_id_len | u16 | 1..64 |
| 5 | key_id | ASCII | `[A-Za-z0-9][A-Za-z0-9._-]{0,63}` |
| 6 | operation | u16 | 1..9؛ `PRODUCT_CREATE=9` |
| 7 | issued_at_us | i64 | ≥0 |
| 8 | expires_at_us | i64 | > issued و ≤ issued+300_000_000 |
| 9 | command_id | 16B | غیرصفر |
| 10 | nonce | 16B | غیرصفر |
| 11 | actor_type | u8 | USER=1, SYSTEM=2 |
| 12 | actor_id | u64 | 1..2^63−1 |
| 13 | target_present | u8 | 0/1 |
| 14 | target | u8+u64 | `PRODUCT_CREATE` ⇒ CATEGORY |
| 15 | scope | u8+u64 | GLOBAL=1, CATEGORY=2, ENTITY=3 |
| 16 | payload_schema_version | u16 | غیرصفر |
| 17 | payload_len | u32 | 1..1_048_576 |
| 18 | payload | بایت‌ها | trailing ممنوع |

payload v1 برای `PRODUCT_CREATE`: ۱۶ بایت `correlation_id` (UUID غیرصفر). decoder تگ/نوع ناشناخته، کوتاه‌شدگی و trailing را رد می‌کند؛ `decode(encode(x))==x` **[سورس: test_codec/test_payloads؛ اثبات‌شده-proof روی parser SQL فقط روی proof schema]**. **الزام F1:** همان parser، بدون تغییر معنایی، در `catalog_security` نصب و همان golden vectorها علیه آن اجرا شوند؛ هر اختلاف بایتی شکست است.

**[باز-فنی]** (۱) `SYSTEM` در wire هست ولی adapter فقط USER را امضا می‌کند؛ (۲) skew ۳۰ ثانیه فقط در SQL مستند است.

## ۷. امضای Ed25519 و اعتبارسنجی

**[سورس، proof]** ترتیب: طول امضا=۶۴ ⇒ parse محدود بدون اثر جانبی ⇒ کلید با `key_id` (`FOR SHARE`) ⇒ `crypto_sign_verify_detached(sig, بایت‌های_دقیق, pk)` ⇒ واجد‌بودن کلید و پنجرهٔ زمان. **هیچ مقدار parse‌شده‌ای قبل از موفقیت verify برای تصمیم استفاده نمی‌شود.** خطاها: ورودی `22023`، امضا/پنجره `22000`، نقش `42501`. **verify در هر فراخوانی از جمله replay تکرار می‌شود.** رفتار pgsodium روی امضای غیرکانونی (S≥L) و کلید small-order **فرض نمی‌شود** (G-15).

## ۸. مدیریت کلید

### ۸.۱ ثبت و کنترل (D-F1-8)
- جدول `catalog_security.public_keys(key_id PK, algorithm='Ed25519', public_key bytea[32], status, not_before, not_after, activated_at, retired_at, revoked_at)`؛ مالک verifier؛ هیچ کلیدی در migration/Installer نیست (کلیدهای `test-key-*` فقط proof‌اند).
- **`register_public_key(key_id, public_key, not_before, not_after)`** [پیشنهاد]: همیشه `status='PENDING'` می‌نویسد؛ طول ۳۲ بایت، غیرصفر، regex `key_id`، `not_before<not_after`؛ هیچ پارامتر status ندارد؛ هر تلاش برای ثبت `ACTIVE` ممکن نیست. EXECUTE: فقط key_admin.
- **`transition_key_status(key_id, new_status, reason)`** [پیشنهاد]: فقط گذارهای مجاز؛ هر گذار یک ردیف در جدول append-only `catalog_security.key_audit_log(key_id, old_status, new_status, session_user, current_user, reason, txid, at)` می‌نویسد (در همان تراکنش؛ نبود ردیف audit ⇒ rollback). EXECUTE: فقط key_admin. تعریف کامل audit در §۸.۴. این audit مخصوص مدیریت کلید است و Event/Audit/Outbox برای Product Create نیست (تصمیم مصوب «بدون Event/Audit/Outbox جدید برای Product Create» دست‌نخورده می‌ماند).
- **ممنوع:** UPDATE/DELETE مستقیم جدول کلید برای هر نقش؛ تغییر `public_key`؛ حذف کلید؛ هر دسترسی Runtime. guard trigger `guard_key_lifecycle` **[سورس: proof]** به‌عنوان دفاع در عمق می‌ماند.
- ledger با FK `ON DELETE RESTRICT` به کلید وابسته است؛ ردیف‌های کلید هرگز حذف نمی‌شوند.

### ۸.۲ چرخهٔ حیات و Rotation/Revocation
گذارهای مجاز **[سورس: guard]**: `PENDING→ACTIVE|REVOKED`, `ACTIVE→RETIRING|REVOKED`, `RETIRING→REVOKED`. واجد شرایط **[سورس: key_is_eligible]**: ACTIVE/RETIRING، بدون revoked_at، `issued_at ≤ now+30s`، `issued_at ≥ not_before`، `expires_at > now`، `not_after > now`، و برای RETIRING `issued_at ≤ retired_at`.
- **Rotation:** ثبت کلید جدید PENDING ⇒ `PENDING→ACTIVE` ⇒ استقرار اپلیکیشن با `CATALOG_SIGNING_KEY_ID/…KEY_HEX` جدید ⇒ `ACTIVE→RETIRING` برای قبلی ⇒ پس از ≥۵ دقیقه + skew ⇒ `REVOKED` در صورت نیاز. envelopeهای قبلی تا انقضا معتبرند.
- **Revocation اضطراری:** `ACTIVE→REVOKED`؛ verify روی ردیف کلید `FOR SHARE` دارد، پس revoke تا پایان verify در حال اجرا منتظر می‌ماند و پس از آن همه رد می‌شوند. **اثر روی replay:** replay هم verify کامل می‌خواهد ⇒ با کلید revoke‌شده، بازیابی با envelopeهای امضاشده با آن کلید ممکن نیست؛ باید با کلید فعال جدید دوباره امضا شود (بخش ۹.۴). ابطال کلید Productهای ساخته‌شده را باطل نمی‌کند.
- Rotation و Revocation **باید در CI آزموده شوند** (بخش ۱۳)؛ تاکنون فقط روی proof stub آزموده شده‌اند **[اثبات‌شده-proof]**.

### ۸.۳ نگهداری کلید خصوصی (D-F1-9)
- فاز ۱: env var پردازش Runtime (`CATALOG_SIGNING_PRIVATE_KEY_HEX`) — **موقت، تأیید نهایی production نیست** (G-09).
- کلید هرگز: وارد DB (فقط کلید عمومی)، SQL پارامتر یا لاگ SQL (adapter فقط envelope+signature می‌فرستد **[سورس]**)، `repr/str` signer، پیام استثنا، log اپلیکیشن، یا traceback/صفحهٔ debug شود. (Django نام‌های تنظیماتی شامل `KEY` را در صفحهٔ debug پنهان می‌کند؛ برای این پروژه **[اثبات‌نشده]** و باید تست شود.) فرمت کلید در راه‌اندازی fail-closed بررسی شود؛ خطا فقط طول/فرمت را بگوید، نه مقدار.
- بعدی: ارزیابی KMS یا سرویس signer مستقل (مرحلهٔ جدا، تصمیم معمار).
- **Gate:** فعال‌سازی production پرچم منوط به بررسی مستقل Secret Management؛ تا آن زمان فقط staging.

### ۸.۴ `catalog_security.key_audit_log` — Audit مستقل مدیریت کلید [تصمیم D-F1-12؛ تعریف: مستند، اجرا نشده]
**عملیات تحت پوشش:** هر تغییر وضعیت یا ثبت ردیف در `public_keys`: `REGISTER` (ثبت PENDING) و `TRANSITION` (PENDING→ACTIVE|REVOKED، ACTIVE→RETIRING|REVOKED، RETIRING→REVOKED). **خارج از پوشش:** ثبت Product Create، Category Transfer یا هر رویداد دامنهٔ Catalog؛ و تلاش‌های ردشده توسط privilege (EXECUTE منع‌شده خطای PostgreSQL است و از داخل DB قابل ثبت نیست — لاگ سرور/pgaudit خارج از F1، **[باز]**).

| ستون | مقدار | منبع |
|---|---|---|
| `audit_id` | identity PK | DB |
| `key_id` | کلید مورد عملیات | ورودی تابع (اعتبارسنجی regex) |
| `operation` | `REGISTER` \| `TRANSITION` | تابع |
| `old_status` | NULL برای REGISTER، وگرنه وضعیت قبلی | خوانده‌شده از ردیف قفل‌شده |
| `new_status` | وضعیت بعدی (`PENDING` برای REGISTER) | تابع (هرگز از ورودی خام برای REGISTER) |
| `reason` | متن 1..500 نویسه، NOT NULL | ورودی اپراتور |
| `public_key_sha256` | SHA-256 کلید عمومی | محاسبه در DB |
| `operator_session_user` | `session_user` (حساب login اپراتور) | DB — **هویت اپراتور** |
| `operator_effective_role` | `current_user` پیش از ورود به definer نیست؛ نقش مؤثر با `SET ROLE` از `pg_has_role`/`session_user` قابل استنتاج است؛ ثبت `session_user` کافی و غیرقابل‌جعل است | DB |
| `client_addr`, `backend_pid`, `txid` | `inet_client_addr()`, `pg_backend_pid()`, `txid_current()` | DB |
| `occurred_at` | `clock_timestamp()` | DB (هرگز از ورودی) |

**Atomicity:** (۱) `register_public_key` و `transition_key_status` در **یک تراکنش** ابتدا ردیف کلید را می‌نویسند و همان‌جا ردیف audit؛ هر شکست ⇒ rollback هر دو. (۲) دفاع در عمق: constraint trigger `DEFERRABLE INITIALLY DEFERRED` روی `public_keys` (AFTER INSERT OR UPDATE) هنگام commit بررسی می‌کند برای هر تغییر `status` ردیفی در `key_audit_log` با همان `txid` و همان `key_id/new_status` وجود دارد؛ نبود ⇒ commit شکست می‌خورد (هر مسیر آیندهٔ ناقص که audit را دور بزند fail-closed است). محدودیت: superuser می‌تواند trigger را غیرفعال کند (T5، خارج از محدوده؛ Installer `tgenabled='O'` را assert می‌کند).
**عدم تغییر/حذف:** مالک verifier؛ `REVOKE ALL` از همه (Runtime، key_admin، PUBLIC) روی جدول و sequence؛ triggerهای `BEFORE UPDATE`, `BEFORE DELETE`, `BEFORE TRUNCATE` همیشه خطا می‌دهند (قابل‌اجرا تنها با غیرفعال‌سازی trigger توسط superuser)؛ نه cleanup خودکار (D-F1-7)؛ ledger کلید با FK `ON DELETE RESTRICT`.
**دسترسی خواندن:** هیچ‌یک از Runtime/key_admin حق SELECT ندارند؛ خواندن توسط ops با نقش جداگانه یا تابع فقط‌خواندنی — تصمیم باز D-F1-20 (پیش‌فرض: بدون دسترسی برنامه).
**اثبات:** هیچ‌کدام از موارد این بخش اجرا/اثبات نشده؛ تست‌ها KEY-08..KEY-12 (§۱۳).

## ۹. Idempotency، Replay، بازیابی نتیجه و Ledger

### ۹.۱ وضعیت فعلی (سورس) و شکاف
- adapter در هر فراخوانی `command_id`, `nonce`, `correlation_id` تازه می‌سازد ⇒ retry Product جدید می‌سازد (نقض D3).
- ledger در proof با `sha256(بایت‌های کامل envelope)` مقایسه می‌کند؛ این digest شامل `issued_at`, `expires_at`, `nonce`, `key_id` است ⇒ retry با امضای تازه «بایت متفاوت» تلقی و رد می‌شود.
- ledger فعلی `actor_id` و digest معنایی ندارد.

### ۹.۲ Semantic `request_digest` (D-F1-6)
- فرمت (نسخهٔ digest = 1)، canonical و با domain separation **متمایز** از envelope:
  `SHA-256( "PMCATSEM"(8B) ‖ u16 digest_version ‖ u16 operation ‖ u8 actor_type ‖ u64 actor_id ‖ u8 target_present ‖ [u8 target_type ‖ u64 target_id] ‖ u16 payload_schema_version ‖ u32 payload_len ‖ payload )` — همه big-endian، بدون هیچ فیلد اختیاری/متغیر‌الطول مبهم.
- **خارج از digest:** `scope`, `nonce`, `issued_at`, `expires_at`, `key_id`, و خودِ `command_id` (کلید ledger است).
- digest **داخل SQL از envelope تأییدشده** محاسبه می‌شود (هرگز از ورودی خام کلاینت)؛ `sha256(bytea)` داخلی PostgreSQL.
- ledger: ستون‌های `actor_id`, `target_type`, `target_id`, `digest_version`, `request_digest` علاوه بر `envelope_digest` (برای ردیابی). `target_*` برای ارزیابی مجوز در Replay (§۹.۴) لازم است. تغییر آیندهٔ فرمت ⇒ `digest_version` جدید؛ مقایسه فقط بین هم‌نسخه، و نسخهٔ نامعلوم ⇒ رد.
- `command_id` را *فراخواننده* یک‌بار می‌سازد و برای retry ثابت نگه می‌دارد؛ `correlation_id` payload = `command_id` (تعیین‌پذیر) مگر فراخواننده مقدار پایدار بدهد. اگر `command_id` داده نشود، ضمانت retry **نیست**.

### ۹.۳ مسیر اجرا: اجرای اولیه در برابر Replay (اصلاح A)
تابع `consume_signed_command` ترتیب ثابت دارد:
1. اعتبار فرمت/طول؛ verify امضا؛ واجد‌بودن کلید (`FOR SHARE`)؛ پنجرهٔ زمان.
2. lock advisory روی command_id و nonce به ترتیب عددی. تابع باید در `READ COMMITTED` اجرا شود (`transaction_isolation` در ورودی بررسی و در غیر آن رد شود)، چون در REPEATABLE READ snapshot قبل از انتظار lock، commit دیگری را نمی‌بیند.
3. خواندن ledger با command_id:
   - **ردیف با outcome هست ⇒ مسیر Replay (۹.۴).**
   - **نیست ⇒ اجرای اولیه (۹.۵).**

### ۹.۴ Replay پس از commit موفق و بازیابی نتیجه — سیاست RP-2 [تصمیم D-F1-10]
**اصل:** بازیابی نتیجه = ارسال دوبارهٔ همان فرمان معنایی با envelope **تازه‌امضاشده** (همان `command_id`) از طریق همان `consume_signed_command`. هیچ تابع بدون-امضا وجود ندارد (`get_command_outcome` حذف شد). Replay هیچ اثر تجاری جدیدی ندارد، ولی **نتیجهٔ قبلی فقط در صورتی افشا می‌شود که درخواست‌کننده «اکنون» مجاز باشد.**

**ترتیب دقیق در مسیر Replay** (پس از گام ۳ در §۹.۳ که ledger را یافته):
1. امضا معتبر، کلید واجد‌شرایط، envelope منقضی‌نشده (گام ۱ §۹.۳).
2. **هویت:** `actor_id` امضاشده ≠ `actor_id` ثبت‌شده در ledger ⇒ `42501` **عمومی** (پیام یکسان با «بدون مجوز»؛ وجود command_id برای actor دیگر افشا نمی‌شود).
3. **digest:** `request_digest` محاسبه‌شده ≠ ثبت‌شده ⇒ `23505` (`command_id_conflict`) بدون هیچ اثر (فقط مالک command_id به اینجا می‌رسد).
4. **nonce:** برابر nonce ثبت‌شده، یا در هیچ ledger دیگری نیست؛ مصرف‌شدهٔ command_id دیگر ⇒ `23505` (R3). Replay هیچ nonce جدیدی ثبت نمی‌کند.
5. **ارزیابی مجدد مجوز فعلی** با **همان روال و همان ترتیب lock اجرای اولیه** (§۱۱): `catalog_category` هدف ثبت‌شده در ledger `FOR UPDATE` ⇒ actor `FOR SHARE` و فعال‌بودن ⇒ همهٔ Candidate Assignmentها به ترتیب PK `FOR UPDATE` ⇒ انتخاب ENTITY>CATEGORY>GLOBAL ⇒ مجوز `catalog.edit_draft` ⇒ برابری scope امضاشده با scope زنده.
   - authority زنده نیست / actor غیرفعال / Category ناموجود ⇒ `42501` **عمومی**؛ **نتیجه افشا نمی‌شود.**
   - scope امضاشده ≠ scope زنده ⇒ `scope_mismatch` (فراخواننده دوباره امضا می‌کند، §۹.۵)؛ ledger دست‌نخورده.
6. همهٔ شرایط برقرار ⇒ بازگرداندن `(entity_type, entity_id, history_id)` با `was_replay=TRUE`. **در کل مسیر Replay هیچ INSERT/UPDATE/DELETE وجود ندارد** (نه Product، نه history، نه ledger/nonce/outcome).

**ضمانت‌ها:**
- **وضعیت Commit قبلی حفظ می‌شود:** رد Replay (مثلاً پس از لغو مجوز) Product و ردیف ledger را تغییر نمی‌دهد؛ command_id همچنان به همان Product بسته است. رد = «افشا نشد»، نه «اجرا نشد».
- **اجرای جدید تلقی نمی‌شود:** پس از ledger موجود هیچ مسیری به INSERT Product نمی‌رسد؛ `command_id` مصرف‌شده هرگز دوباره اجرا نمی‌شود، حتی اگر مجوز بعداً بازگردد (در آن صورت Replay همان نتیجه را می‌دهد).
- **بدون oracle:** خطای actor نادرست و خطای مجوز لغوشده و command_id ناموجود (برای اجرای اولیهٔ بدون مجوز) یکسان `42501` است.
- **خطی‌سازی:** چون Replay همان lockها را می‌گیرد، لغو assignment و Replay هم‌زمان هم‌ارز ترتیب commitشان‌اند (تست IDM-07/CON).
- هزینه: Replay lock سنگین Category می‌گیرد؛ پذیرفته چون نادر است و یک روال مشترک ریسک پیاده‌سازی را کم می‌کند. **[باز-فنی D-F1-21]** مجوز روی Category هدف **ثبت‌شده در ledger** سنجیده می‌شود نه Category فعلی Product (که ممکن است منتقل شده باشد)؛ جایگزین (Category فعلی) نیاز به خواندن Product و lock اضافه دارد.
- **[اثبات‌نشده]** همهٔ موارد؛ اجرا نشده.

### ۹.۵ اجرای اولیه و عدم‌تطابق scope (اصلاح A و B)
پس از lock advisory و **زیر lockهای دامنه** (ترتیب §۱۱، همان روال Replay) authority زنده انتخاب می‌شود. **[پیشنهاد]** درج ledger/nonce/outcome بعد از ارزیابی authority و درج Product انجام شود (در proof پیش از آن «رزرو» می‌شود)؛ درج‌های ledger به‌خاطر lock advisory هیچ‌گاه رقابتی نیستند، پس Lock Graph را تغییر نمی‌دهند. اگر نه، همان ترتیب proof هم پذیرفتنی است (هر دو در §۱۱ تحلیل شده‌اند). قاعدهٔ انتخاب (ENTITY > CATEGORY > GLOBAL، تساوی ⇒ PK کوچک‌تر، فقط ردیف‌های `is_active`):
- authority زنده‌ای نیست ⇒ `42501` (`no_authority`).
- scope امضاشده ≠ scope انتخاب‌شدهٔ زنده ⇒ **رد** با خطای قابل‌تشخیص مجزا (`scope_mismatch`؛ SQLSTATE/کد دقیق در پیاده‌سازی تثبیت و با تست قفل می‌شود). **scope هرگز بی‌صدا تغییر نمی‌کند؛ envelope دوباره امضا نمی‌شود توسط DB.** خطا شامل scope زنده نیست (نشت اطلاعات authority).
- چون خطا کل تراکنش را rollback می‌کند، **هیچ ردی** (ledger/nonce/outcome/Product) نمی‌ماند ⇒ `command_id` مصرف نشده و برای همان درخواست معنایی قابل‌استفادهٔ مجدد است.
- adapter `scope_mismatch` را به‌صورت استثنای صریح به فراخواننده برمی‌گرداند؛ **retry خودکار نیست (D3).** فراخواننده با **همان command_id و همان correlation_id** دوباره فراخوانی می‌کند ⇒ preflight جدید ⇒ امضای تازه ⇒ `request_digest` یکسان (scope خارج از digest) ⇒ اجرای تازه.
- scope منطبق ⇒ INSERT Product با `created_by_id=actor` ⇒ trigger ⇒ ردیف INITIAL ⇒ ثبت outcome.

### ۹.۶ سایر قواعد
- R2: همان command_id + digest متفاوت ⇒ `23505` بدون اثر. R4: دو درخواست هم‌زمان با یک command_id ⇒ فقط یکی اجرا می‌شود (lock advisory)، دیگری Replay یا conflict می‌بیند؛ یک command_id هرگز بیش از یک Product نمی‌سازد. R5: ledger، nonce، outcome، Product در یک تراکنش‌اند.
- **خطای مبهم:** فراخواننده با همان command_id دوباره امضا و ارسال می‌کند؛ lock command_id تضمین می‌کند اجرای دوم پس از اولی ببیند (Replay یا اجرای تازه). `23505`/`command_id_conflict` صریح در adapter نمایش داده شود؛ `lock_timeout` خطای قابل‌تشخیص بدهد.

### ۹.۷ Retention (D-F1-7)
- فاز ۱: **هیچ DELETE/TRUNCATE/cleanup خودکار** برای `command_ledger`, `nonce_ledger`, `command_outcomes` (و `key_audit_log`)؛ هیچ job پاک‌سازی؛ هیچ `ON DELETE CASCADE`؛ DELETE/UPDATE/TRUNCATE برای همهٔ نقش‌ها سلب و با trigger append-only (شامل `BEFORE TRUNCATE`) محافظت می‌شود (TRUNCATE-block در proof **[اثبات‌نشده]**).
- دلیل: حذف رکورد، یکتایی command_id را می‌شکند و replay را به Product جدید تبدیل می‌کند.
- رشد نامحدود به‌عنوان ریسک پذیرفته‌شدهٔ فاز ۱ با پایش اندازهٔ جدول؛ طراحی Archive/Partitioning مرحلهٔ مستقل (G-21).
- ابزار تست نباید با cleanup رکورد ledger ایزوله شود؛ ایزولیه با command_id یکتا و DB یک‌بارمصرف CI است.

## ۱۰. تابع trigger تاریخچهٔ اولیه، triggerهای Product و حفاظت ضد-Drift (G-05، G-18، G-19)

### ۱۰.۱ وضع فعلی — migration 0038 [سورس، خوانده‌شده]
- `catalog_product_category_initial_assignment_fn()`: plpgsql، **بدون `SECURITY DEFINER`**، **بدون `SET search_path`**، بدون تعیین مالک (مالک = نقش اجراکنندهٔ migration؛ CI: `postgres`). بدنه نام‌ها را بدون schema می‌نویسد: `INSERT INTO catalog_productcategoryassignment (event_id, assignment_type, created_at, assigned_by_id, product_id, category_id, previous_category_id) VALUES (gen_random_uuid(), 'INITIAL', clock_timestamp(), NEW.created_by_id, NEW.id, NEW.category_id, NULL)`.
- trigger `catalog_product_category_initial_assignment` `AFTER INSERT ... FOR EACH ROW` روی `catalog_product`.
- روی history: `catalog_product_category_assignment_insert_guard` (BEFORE INSERT) و `..._immutable`. **تعریف جاری تابع guard در migration 0039 (خط ~289) است** که تعریف 0038 را با `CREATE OR REPLACE` عوض کرده [سورس]: شاخهٔ `INITIAL`: شرط `pg_trigger_depth() >= 2` و دو `SELECT` ساده (بدون `FOR UPDATE`) روی `catalog_product` برای تطابق `category_id` و `created_by_id` با `assigned_by_id`؛ شاخهٔ `TRANSFER`: شرط `current_user = مالک جدول` و `SELECT ... FROM catalog_product ... FOR UPDATE`. پس **مسیر INITIAL فقط `SELECT` روی `catalog_product` لازم دارد، نه `UPDATE`**.
- `DATABASES['default']` با `-c search_path=public` اتصال می‌گیرد [سورس: `FreshMarket/settings.py:136`]؛ پس جداول دامنه در `public` فرض می‌شوند (Installer باید assert کند).
- **[سورس: `verify_real_product_trigger_invoker.py`]** با وضع فعلی INVOKER، INSERT مستقیم Product توسط Runtime بدون INSERT روی history با `42501` fail می‌شود.

### ۱۰.۲ طرح هدف [پیشنهاد؛ پیاده‌سازی نشده؛ نباید موجود فرض شود]
فقط در Installer (نه ویرایش 0038، نه migration جدید):
1. **فقط صفات** تابع: `ALTER FUNCTION ... SECURITY DEFINER`, `SET search_path = pg_catalog, public, pg_temp`, `OWNER TO pinmarket_initial_history_writer`, `REVOKE ALL ... FROM PUBLIC`. بدنه دست‌نخورده. با آن search_path نام‌های بدون schema به `public.catalog_productcategoryassignment` و `pg_catalog.gen_random_uuid/clock_timestamp` حل می‌شوند. (D-F1-13: بازنویسی بدنه با نام‌های کامل جایگزین است؛ §۱۶.)
2. **پیش‌شرط‌های assert:** جداول دامنه در `public`؛ هیچ نقشی جز مالک `CREATE` روی `public` ندارد (وگرنه shadowing).
3. privilege مالک جدید: `SELECT` روی `catalog_product`؛ `INSERT` روی history + `USAGE` sequence آن؛ بدون INSERT روی Product؛ بدون UPDATE روی history **[اثبات‌شده-proof: P8 در run.sh]**. چون guard INITIAL در همان trigger با هویت مالک اجرا می‌شود، `SELECT` روی `catalog_product` کافی است (باید روی schema واقعی تأیید شود).
4. تا قبل از مرحلهٔ ۶، تابع definer با Runtime دارای INSERT مستقیم هم درست کار می‌کند.
5. **[اثبات‌نشده]** فعال‌شدن trigger با `REVOKE EXECUTE FROM PUBLIC` و رفتار در محیط provision‌نشده (superuser).

### ۱۰.۳ فهرست واقعی triggerهای INSERT روی `catalog_product` (G-18) [سورس — بدنه‌ها خوانده شد؛ هیچ trigger/privilege تغییر نکرد]
روش استخراج: جست‌وجوی `ON catalog_product` در همهٔ migrationهای `catalog/` (فقط migrationهای 0001، 0027، 0029، 0036، 0038 triggerی روی این جدول می‌سازند) و خواندن بدنهٔ هر تابع. **محدودیت:** triggerهای ساخته‌شده خارج از migrationها (مثلاً در proof یا دستی) از این راه دیده نمی‌شوند؛ فهرست runtime از `pg_trigger` در تست TRG-06a تثبیت می‌شود.

| Migration | Trigger | جدول/رویداد | تابع و امنیت | عمل روی **INSERT Product (Create)** | دسترسی/مجوز لازم | سازگاری با Runtime/Verifier |
|---|---|---|---|---|---|---|
| 0001 | `catalog_product_current_revision_guard` | `catalog_product` BEFORE INSERT OR UPDATE OF `current_published_revision_id` | `catalog_check_current_revision_pointer()` — plpgsql، **INVOKER**، بدون search_path | اگر `NEW.current_published_revision_id IS NULL` هیچ جدولی نمی‌خواند؛ وگرنه `SELECT product_id,status FROM catalog_productrevision` | Create (pointer=NULL): **هیچ**. pointer غیرتهی: `SELECT` روی `catalog_productrevision` | سازگار به‌شرط آنکه `consume` pointer را NULL بنویسد |
| 0027 | `catalog_product_current_revision_context_guard` | همان رویدادها | `catalog_identity_current_revision_context_guard_fn()` — plpgsql، **INVOKER**، بدون search_path | pointer=NULL روی INSERT ⇒ `RETURN NEW` پیش از هر خواندن؛ pointer غیرتهی ⇒ SQL پویا روی جدول revision و `catalogreviewrequest/publicationgroupmember/publicationgroup` + GUC `pinmarket.catalog_publication_group_id` | Create: **هیچ**؛ غیرتهی: SELECT روی ۴ جدول | سازگار؛ pointer هرگز در Create نباید پر شود (وگرنه نیازمند Group تأییدشده) |
| 0029 | `catalog_product_lifecycle_guard` | `catalog_product` BEFORE INSERT OR UPDATE OR DELETE | `catalog_identity_lifecycle_guard_fn()` — plpgsql، **INVOKER**، بدون search_path | INSERT: الزام `lifecycle_status='ACTIVE'` و `lifecycle_changed_at/by` تهی؛ برای `catalog_product` هیچ خواندنی (خواندن/`FOR UPDATE` فقط برای شاخه‌های ProductModel/ProductVariant)؛ DELETE همیشه خطا | **هیچ** | سازگار؛ INSERT باید `lifecycle_status='ACTIVE'` را **صریح** بدهد (DB default یافت نشد، G-25) |
| 0036 | `catalog_product_category_immutable` | `catalog_product` BEFORE **UPDATE OF category_id** | `catalog_product_category_immutable_fn()` — **INVOKER**؛ فقط OLD/NEW را مقایسه می‌کند | روی INSERT اجرا نمی‌شود | هیچ | مرتبط با F2 (Category Transfer)، نه F1. قید `catalog_product_category_required` (NOT VALID ولی برای ردیف‌های جدید اعمال می‌شود) ⇒ `category_id` تهی نباشد |
| 0036 | `catalog_product_revision_category_guard` | **`catalog_productrevision`** (نه Product) | `..._guard_fn()` — INVOKER؛ `SELECT` از `catalog_product` و `catalog_categoryrevision` | خارج از مسیر Product Create | — | خارج از F1 |
| 0038 | `catalog_product_category_initial_assignment` | `catalog_product` AFTER INSERT | `catalog_product_category_initial_assignment_fn()` — INVOKER (هدف: DEFINER، §۱۰.۲) | INSERT ردیف INITIAL در history | وضع فعلی: `INSERT` روی history برای invoker؛ هدف: مالک `initial_history_writer` (§۱۰.۲) | نیازمند طرح §۱۰.۲؛ بدون آن Runtime/Verifier باید INSERT مستقیم history داشته باشد |
| 0038 (تعریف جاری: 0039) | `catalog_product_category_assignment_insert_guard` (روی history) | history BEFORE INSERT | `catalog_product_category_assignment_insert_guard_fn()` — INVOKER؛ تعریف جاری در 0039 | INITIAL: `pg_trigger_depth()>=2` + `SELECT` (بدون lock) از `catalog_product`؛ TRANSFER: `current_user=مالک جدول` + `FOR UPDATE` روی Product | INITIAL: `SELECT` روی `catalog_product` برای هویت اجراکننده (writer)؛ TRANSFER (F2): هویت = مالک جدول | سازگار با §۱۰.۲ (بند ۳)؛ شاخهٔ TRANSFER ناسازگار با مدل نقش F1 است و مربوط به F2 (G-27) |

**نتایج [سورس؛ اجرا نشده]:** (الف) هیچ‌کدام `SECURITY DEFINER` نیستند و هیچ‌کدام `search_path` ندارند؛ (ب) هیچ‌کدام در مسیر Create به sequenceای دسترسی ندارند (تنها `nextval` ستون `id` Product و history از خود INSERT می‌آید و نیاز `USAGE` دارد)؛ (پ) **برای Product Create (pointer=NULL، ACTIVE) سه trigger قدیمی هیچ privilege اضافه‌ای از verifier نمی‌خواهند**؛ (ت) بنابراین مجموعهٔ INSERT/USAGE در §۴.۴ برای این triggerها کافی است و این نتیجه با TRG-06/06a/06b باید اجرا شود؛ (ث) کنترل‌های FK (category، created_by، lifecycle_changed_by، revision pointer) توسط triggerهای RI سیستم اجرا می‌شوند که طبق رفتار PostgreSQL با هویت مالک جدول مرجع کوئری می‌زنند؛ پس نیاز SELECT verifier روی `catalog_category`/`accounts_user` از FK نمی‌آید — **[اثبات‌نشده]** باید با TRG-06b ثابت شود.
**G-25 — تأیید ستون‌های `catalog_product` که INSERT باید صریح پر کند** [سورس: `CreateModel Product` در 0001 و همهٔ `AddField(model_name="product")` در 0001/0029/0036/0037؛ `ALTER TABLE catalog_product` در 0036 فقط guard/CHECK است]:

| ستون فیزیکی | NOT NULL | DB default | مقدار INSERT توسط consume |
|---|---|---|---|
| `id` | بله | بله (BigAutoField؛ identity/sequence) | از default؛ نیازمند `USAGE` روی sequence اگر serial باشد |
| `created_at` | **بله** | **ندارد** (`auto_now_add` پایتونی) | **صریح:** `now()` |
| `created_by_id` | خیر | — | `actor_id` امضاشده |
| `category_id` | **فیزیکی خیر** (0036 با `null=True` افزوده؛ 0037 فقط state را NOT NULL کرد) | — | **صریح** هدف؛ قید `catalog_product_category_required CHECK (category_id IS NOT NULL) NOT VALID` برای ردیف جدید اعمال می‌شود |
| `current_published_revision_id` | خیر | — | `NULL` (صریح) |
| `lifecycle_status` | **بله** | **ندارد** (default پایتونی؛ `AddField` در 0029 default ندارد جز آنکه Django پس از افزودن ستون default را حذف می‌کند — رفتار Django، **[اثبات‌نشده]** تا `\d catalog_product`) | **صریح:** `'ACTIVE'` |
| `lifecycle_changed_at` | خیر | — | `NULL` (صریح) |
| `lifecycle_changed_by_id` | خیر | — | `NULL` (صریح) |

**نتیجه:** تنها ستون‌های «NOT NULL فیزیکی بدون default» `created_at` و `lifecycle_status` هستند؛ `category_id` با CHECK الزامی می‌شود. **هیچ ستون دیگری پیدا نشد؛ Gap جدیدی اضافه نمی‌شود.** قرارداد: `consume` INSERT را با فهرست ستون **صریح و کامل** (همهٔ ردیف‌های جدول بالا به‌جز `id`) می‌نویسد؛ INSERT بدون فهرست ستون یا وابسته به default ممنوع است. تأیید نهایی روی DB واقعی: TRG-06 + TRG-06d (مقایسهٔ `information_schema.columns` با این جدول؛ ستون جدید ⇒ قرمز). **وضعیت G-25: Closed (طراحی)؛ اثبات اجرایی باز.**

### ۱۰.۴ راهکار G-19 — تکامل تابع trigger بدون انتقال مالکیت (بازبینی ۴.۱)

**پرسش:** آیا انتقال موقت مالکیت تابع به `pinmarket_owner` در Migration Window قابل‌قبول است؟ **پاسخ: خیر؛ خودش شکاف امنیتی/عملیاتی می‌سازد و حذف شد.**
دلایل [تحلیل طراحی؛ اجرا نشده]:
1. در پنجره تابع `SECURITY DEFINER` با هویت **مالک جدول‌ها** اجرا می‌شود (همهٔ privilegeها)؛ تنها مانع، ثابت‌بودن بدنه است. هر خطا در بدنه/`search_path` در آن پنجره بدون مرز privilege اجرا می‌شود؛ این دقیقاً چیزی است که مالک اختصاصی با privilege حداقلی (P8) از آن جلوگیری می‌کرد.
2. نسخهٔ ۴ می‌گفت در پنجره پرچم خاموش و «مسیر قدیمی ORM» فعال شود؛ ولی پس از مرحلهٔ ۶ (D4) INSERT مستقیم Runtime سلب شده است؛ پس پنجره یا **ساخت Product را متوقف** می‌کند یا باید INSERT را موقتاً بازگرداند (گسترش privilege Runtime) — هر دو غیرقابل‌قبول.
3. چرخهٔ «release → migrate → seal» دو انتقال مالکیت توسط ops لازم دارد و مرحلهٔ میانی خودش یک وضعیت مجاز-ولی-ناامن است.

**راهکار اصلاح‌شده (بدون تغییر معماری اصلی): «Installer-owned function evolution»** [پیشنهاد؛ نیازمند تأیید D-F1-15]:
- مالک تابع **هرگز** از `pinmarket_initial_history_writer` خارج نمی‌شود.
- پس از پذیرش Installer، تعریف **جاری** تابع trigger (و تابع guard history) در manifest Installer نگهداری می‌شود؛ تغییر بدنه/صفات فقط با **نسخهٔ جدید Installer** انجام می‌شود، با `CREATE OR REPLACE FUNCTION ... SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp` که در **یک دستور و یک تراکنش** صفات را نیز می‌نویسد (هیچ لحظه‌ای INVOKER دیده نمی‌شود؛ `CREATE OR REPLACE` مالک و ACL را حفظ می‌کند)، سپس assert.
- **migrationهای آینده حق ندارند** این توابع/triggerها را تعریف یا تغییر دهند (دروازهٔ ایستای CI، لایهٔ ۳). تغییر طرح جدول که تابع به آن وابسته است با **الگوی expand/contract** هماهنگ می‌شود (جدول زیر).
- اجرای Installer فقط با نقش ops/superuser است (عضو هیچ نقش `pinmarket_*` نیست؛ پس عضویت جدید اضافه نمی‌شود).

**لایه‌های دفاعی (بدون تغییر نسبت به نسخهٔ ۴ جز لایهٔ ۱):**
- **لایه ۱ — مالکیت:** migrator نمی‌تواند تابع را `CREATE OR REPLACE/ALTER/DROP` کند ⇒ `42501` بلند؛ بازگشت بی‌صدا به INVOKER در production ممکن نیست. (ریسک باقی‌مانده: اجرای migration با superuser/مالک در محیطی که Installer ندارد یا ops اشتباه کند؛ لایه‌های ۲ و ۳ آن را می‌گیرند.)
- **لایه ۲ — تشخیص Drift (`--verify`، system check، دستور دوره‌ای):** برای تابع trigger، تابع guard و هر trigger روی `catalog_product`/history، assert با manifest؛ هر انحراف ⇒ خروج غیرصفر، **بدون ترمیم خودکار**: `prosecdef`، `proconfig` دقیقاً `{search_path=pg_catalog, public, pg_temp}`، `proowner`، `proacl`، `prolang`، `sha256(prosrc)`، `tgenabled='O'`، hash `pg_get_triggerdef`، مجموعهٔ دقیق triggerهای `catalog_product` برابر §۱۰.۳، مالکیت/ACL جدول‌ها و sequenceها، نبود CREATE برای غیرمالک روی `public`.
- **لایه ۳ — دروازهٔ ایستای CI:** هر migration که نام توابع/triggerهای محافظت‌شده را ذکر کند و در فهرست مجاز manifest نباشد ⇒ قرمز («تغییر تابع فقط از Installer»). فهرست مجاز اولیه: 0038 و 0039 (تعاریف تاریخی).
- **لایه ۴ — Event Trigger (اختیاری، [باز])** برای رد `CREATE OR REPLACE` غیر-Installer؛ نیازمند superuser/Managed؛ قطعی نیست.

**ترتیب دقیق و قابل‌آزمایش:**
| حالت | گام‌ها (هر گام یک assert/تست متناظر) |
|---|---|
| A. استقرار عادی (بدون تغییر در تابع) | ۱) `migrate` (migrator) ⇒ ۲) `installer --verify` ⇒ ۳) اجرای اپلیکیشن. verify قرمز ⇒ پرچم روشن شروع نمی‌شود (system check). |
| B. تغییر تابع، بدون تغییر ساختار جدول | ۱) انتشار بستهٔ Installer نسخهٔ N+1 (manifest + hash جدید) ⇒ ۲) `installer --apply` (یک تراکنش: `CREATE OR REPLACE ... SECURITY DEFINER SET search_path`, assert) ⇒ ۳) `--verify`. بدون پنجرهٔ نگه‌داری؛ ساخت Product در طول آن بدون وقفه (تراکنش‌های جاری تعریف قبلی را تا commit می‌بینند). |
| C. تغییر تابع **و** افزودن ستون/جدول مورد نیاز تابع (expand) | ۱) `migrate` (فقط additive) ⇒ ۲) `installer --apply` نسخهٔ N+1 ⇒ ۳) `--verify`. |
| D. حذف/تغییر مخرب ستونی که تابع به آن وابسته است (contract) | ۱) `installer --apply` نسخهٔ N+1 که دیگر به آن ستون ارجاع نمی‌دهد ⇒ ۲) `migrate` مخرب ⇒ ۳) `--verify`. |
| E. نصب مجدد | `--apply` با همان نسخه/checksum بدون تغییر؛ هم‌نسخه با checksum متفاوت ⇒ خطا؛ نسخهٔ پایین‌تر ⇒ خطا. |
| F. محیط بدون Installer (dev/CI عمومی) | تابع INVOKER می‌ماند؛ رفتار قبلی؛ مسیر امضاشده غیرفعال. |

**Preconditions برای `installer --apply` (هر کدام برقرار نبود ⇒ fail-closed قبل از هر تغییر):**
P-1 `installer_state` نسخه ≤ نسخهٔ بسته و چک‌سام manifest درست؛ P-2 جداول دامنه در `public` و `catalog.0044` اعمال‌شده؛ P-3 pgsodium/نقش‌ها/عضویت‌ها مطابق §۴–۵؛ P-4 هیچ trigger ناشناخته روی `catalog_product`؛ P-5 مالک فعلی تابع = writer (یا تابع هنوز از migration ساخته‌شده و مالک = `pinmarket_owner`/superuser در نصب اولیه)؛ P-6 اجرای‌کننده superuser/ops و عضو هیچ نقش `pinmarket_*` نیست؛ P-7 advisory lock Installer گرفته شد.
**Postconditions (assert در همان تراکنش؛ شکست ⇒ rollback کامل):**
Q-1 `prosecdef=true`؛ Q-2 `proconfig` دقیقاً مورد انتظار؛ Q-3 `proowner=pinmarket_initial_history_writer` (**هرگز** `pinmarket_owner`)؛ Q-4 `proacl` فقط مالک؛ Q-5 hash بدنه = manifest؛ Q-6 همهٔ triggerهای §۱۰.۳ با `tgenabled='O'` و hash تعریف برابر؛ Q-7 privilegeهای writer و verifier برابر ماتریس §۴.۴؛ Q-8 ردیف `installer_state` (version, checksum) درج شد.
**Fail-closed conditions (هرکدام ⇒ خروج غیرصفر، بدون ترمیم خودکار، system check قرمز):**
F-1 هر انحراف از Q-1..Q-8 هنگام `--verify`؛ F-2 نسخه/چک‌سام ناسازگار؛ F-3 migration ناشناخته که توابع محافظت‌شده را لمس می‌کند (CI)؛ F-4 مالکیت تابع غیر از writer؛ F-5 trigger غیرفعال/اضافی؛ F-6 `public` با CREATE برای غیرمالک.
**ریسک‌های باقی‌مانده (پذیرفته/ثبت‌شده):** (۱) تابع guard (`..._insert_guard_fn`) نیز باید در manifest/hash بیاید چون در 0039 جایگزین شده؛ (۲) نسخهٔ Installer باید همراه هر تغییر تابع انتشار یابد (فرایند انسانی)؛ (۳) برگشت (reverse) migration 0038/0039 در production پشتیبانی نمی‌شود؛ (۴) نیاز به تأیید D-F1-15.

## ۱۱. مسیر Django → verifier → Product → CategoryAssignment، Global Lock Order، نمودار وابستگی (G-17)

### ۱۱.۱ مسیر [سورس: adapter + proof]
`create_product(category_id, actor, command_id)` (`@transaction.atomic`) ⇒ **preflight** `lock_product_create_authority(actor, category, command_id, nonce)` ⇒ امضا در Python (`Ed25519CommandSigner`) ⇒ `consume_signed_command(envelope, signature)` در **همان تراکنش** (§۹.۳–۹.۵). Lockهای preflight تا پایان تراکنش نگه داشته می‌شوند.

**اصلاح نسخهٔ ۳ [سورس]:** نسخهٔ ۳ نوشته بود preflight ابتدا lockهای دامنه می‌گیرد و `consume` ابتدا advisory. این **نادرست** بود: در proof، `lock_product_create_authority` ابتدا `lock_product_create_command(command_id, nonce)` (advisory) را می‌گیرد و سپس Category→Actor→Assignment (`postgres_product_create_proof.sql` ~خط ۲۰۵–۲۴۰)، و `consume` همان advisory را (دوباره، reentrant) می‌گیرد. پس **بین preflight و consume وارونگی ترتیب وجود ندارد.** G-17 بنابراین با این ادعا بسته نمی‌شود؛ مسئلهٔ واقعی G-17 چهار بخش است: (الف) ترتیب رسمی تعریف‌شده نبود (اکنون §۱۱.۲)؛ (ب) مسیرهای Python با ترتیب متفاوت assignment (§۱۱.۴، P3)؛ (پ) نگه‌داشتن lockها در طول امضای Python؛ (ت) رتبهٔ lock ردیف کلید.

### ۱۱.۲ ترتیب lock رسمی F1 (کل مسیر: Preflight، Consume، Replay) — زیرمجموعهٔ GLO در §۱۱.۸
**قاعده:** هر تراکنش F1 lockها را فقط به‌ترتیب صعودی رتبه می‌گیرد؛ گرفتن مجدد lock موجود (reentrant) بی‌اثر است و ترتیب را نمی‌شکند. مسیر Replay و اجرای اولیه **دقیقاً همین روال را** اجرا می‌کنند و فقط پس از آن شاخه می‌شوند.

| رتبه | منبع | حالت | کجا | یادداشت |
|---|---|---|---|---|
| L0 | بدون lock: خواندن عادی در Python، امضا، parse محدود envelope، خواندن ledger (`SELECT` بدون قفل) | — | adapter / ورودی consume | هیچ یالی در گراف نمی‌سازد |
| L1 | advisory transaction lock روی `command_id` و `nonce` | exclusive | preflight و consume | **درون L1 ترتیب عددی** مقدار کلید (`hashtextextended`) [سورس: proof؛ **اثبات‌شده-proof**]؛ ترتیب عددی یک ترتیب کل است حتی با برخورد hash (برخورد فقط سریال‌سازی بیشتر می‌دهد) |
| L2 | ردیف کلید `catalog_security.public_keys` | `FOR SHARE` | verify در consume | **قفل پایانی ایمن (terminal-safe):** تنها نویسندهٔ آن تراکنش‌های `register/transition_key_status` است که پس از ردیف کلید فقط audit را درج می‌کنند (هیچ lock رتبه‌دار دیگری نمی‌گیرند)؛ پس هیچ مسیر خروجی از L2 نیست و گرفتن آن قبل/بعد L1 چرخه نمی‌سازد. (اثبات: LCK-09) |
| L3 | `catalog_category` هدف | `FOR UPDATE` | preflight/consume/replay | مصوب |
| L4 | `accounts_user` actor | `FOR SHARE` | همان | مصوب |
| L5 | همهٔ Candidate Assignmentهای actor (فعال و غیرفعال) | `FOR UPDATE`، `ORDER BY id` | همان | مصوب؛ `catalog_catalogscope` فقط خوانده می‌شود، lock نمی‌شود |
| L6 | درج `command_ledger`/`nonce_ledger`/Product/history/`command_outcomes` | درج | فقط اجرای اولیه | ledger/nonce **رقابتی نیستند** (L1 یکتایی را تضمین می‌کند)؛ FKهای درج‌شده `FOR KEY SHARE` می‌گیرند که با `FOR UPDATE/SHARE` همان تراکنش سازگار است |

مسیر Replay: L0 ⇒ L1 ⇒ L2 ⇒ L3 ⇒ L4 ⇒ L5 ⇒ بازگرداندن (بدون L6).

### ۱۱.۳ نمودار وابستگی lockها
```
 [Python/adapter: L0 — امضا، خواندن]                       (بدون lock)
        │
        ▼
 L1  advisory(command_id) ──► advisory(nonce)               (ترتیب عددی کلید)
        │
        ▼
 L2  public_keys[key_id]  FOR SHARE   ◄── key-admin: UPDATE(key) ─► INSERT(audit)   (پایانی؛ بدون یال خروجی)
        │
        ▼
 L3  catalog_category[target]  FOR UPDATE
        │
        ▼
 L4  accounts_user[actor]  FOR SHARE
        │
        ▼
 L5  catalogroleassignment[actor, همهٔ candidateها]  FOR UPDATE   (ORDER BY id)
        │
        ▼
 L6  INSERT ledger/nonce ─► Product ─► (trigger) history INITIAL ─► outcome      (فقط اجرای اولیه)

 مسیرهای بیرونی (فقط زیرمجموعهٔ ترتیب یا مجزا):
   P2 legacy create_product : L3 ─► L5(all by pk)                     ⊂ ترتیب F1
   P4 scope-creation        : L3 ─► (Product-family) ─► Scope(U) ─► L5(first-ranked)   ⊂ + Scope
   P5/P6 Category Transfer/hierarchy : Category(U) بالا به ترتیب pk (دو Category)       ⊂ (F1 فقط یک Category)
   P3 grant/revoke : Scope(U) ─► L5(authority، first-ranked) ─► L5(target/existing)   ⚠ وارونگی ممکن (§۱۱.۴)
   P8 bootstrap admin : User(U) ─► Scope(U)                           جدا از L3؛ بدون یال برگشتی
   P9 stores/services : User(U) ─► StoreMembership(U)                 فقط L4 مشترک؛ بدون یال برگشتی
```

### ۱۱.۴ مسیرهای متقاطع [سورس: grep `select_for_update` + خواندن `authorization.py`, `revisions.py`, `category_transfer.py`]
| مسیر | ترتیب lock | نسبت به F1 | وضعیت |
|---|---|---|---|
| P1 F1 (اجرای اولیه/Replay) | L1→L2→L3→L4→L5(همه، PK)→L6 | — | proof؛ اثبات‌نشده روی schema واقعی |
| P2 `revisions.create_product` قدیمی (`revisions.py:216-218`) | Category(U) → `require_catalog_permission` (`authorization.py:~215-222`: همهٔ candidateها `order_by("pk")` U) → INSERT | زیرمجموعهٔ ترتیب F1 | ✔ سازگار |
| P3 `grant_catalog_role` / `revoke_catalog_role` (`authorization.py:462-545`) | **grant:** Scope(U, `get(pk)`) → authority = `_catalog_scope_authority(lock=True)` (فقط assignmentهای **فعال** با نقشِ دارای `catalog.permission_manage` — در registry فقط `CATALOG_ADMIN` — و scope منطبق؛ `order_by(rank, pk)`؛ `.first()` ⇒ **فقط یک ردیف** `FOR UPDATE OF self`) → `existing` (user,role,scope,is_active) U؛ **revoke:** Scope(U) → همان authority (یک ردیف) → assignment هدف `select_for_update().get(pk)` | grant: self-grant ممنوع ⇒ ردیف‌های متفاوت کاربر؛ **revoke: self-revoke ممنوع نشده** (فقط «آخرین ADMIN سراسری» محافظت دارد). اگر actor دارای ADMIN سراسری A_a (pk=50) و assignment ویرایشگر A_t (pk=3) در Scope همان دسته باشد و A_t را لغو کند: P3 ترتیب 50→3 دارد؛ F1 (و publication، `require_catalog_permission`، review، lifecycle) برای همان actor candidateها را `ORDER BY pk` می‌گیرند: 3→50 (هر دو در مجموعهٔ candidate چون ADMIN همهٔ مجوزها را دارد). **چرخه: T1 {3} منتظر 50، P3 {50} منتظر 3** | **ثابت‌شده از سورس (خواندن کد)** — Deadlock ممکن؛ اجرا نشده؛ **G-17b: قرارداد اصلاحی CL-1..CL-7 در §۱۱.۸**؛ اگر PK هدف > PK authority باشد ترتیب P3 صعودی است و چرخه‌ای نیست |
| P4 ایجاد Scope (`_lock_scope_target_identity` + خطوط ~430-460) | Category(U) → Product-family → Scope(U) → assignment اول | Category قبل از assignment ✔؛ F1 Scope را lock نمی‌کند | ✔ سازگار |
| P5 `category_transfer.lock_category_transfer_endpoints` (`:25`) و P6 hierarchy (`revisions.py:80`) | Categoryها `ORDER BY pk` U | F1 فقط یک Category می‌گیرد و هرگز منتظر Category دوم نمی‌ماند | ✔ بدون چرخه |
| P7 `publication.py` — `create_catalog_publication_group` (خط 296) و `publish_catalog_publication_group` (خط 373) | **publish:** Group(U) → Members(U، `order_by pk`) → ReviewRequests(U، pk) → Revisionهای عضو (U، `(priority, pk)`) → Categoryهای child+parent (U، pk) → `_validate_dependencies`: Revisionهای سر رابطه (U، مرتب) → `require_identity_set_effectively_active` = `lock_identity_set` (Product→Model→Variant، هر کدام pk) → owner identityها (AttributeDefinition/Choice/Brand/VariantPackage/Relationship، rank/pk) → `require_catalog_permissions` = **همهٔ candidateهای actor، `ORDER BY pk`، `FOR UPDATE OF self`** → بروزرسانی ردیف‌های قفل‌شده + audit. **create:** Requests(U، pk) → Categoryها (pk) → همان `_validate_dependencies` → `require_catalog_permissions`. هیچ Scope/User/`catalog_security` lock نمی‌گیرد | با F1: فقط در Category و Assignment مشترک؛ هر دو با ترتیب صعودی pk؛ F1 ردیف‌های Revision/Request/Group را lock نمی‌کند | **COMPATIBLE** (§۱۱.۸). تنها چرخهٔ شامل publication از طریق P3 (assignment نزولی) است که همان G-17b است. **هشدار F2:** Revisionهای عضو **قبل از** Category و Revisionهای سر رابطه **بعد از** Category قفل می‌شوند؛ F2 نباید Revision را بعد از Category قفل کند (G-17c) |
| P8 `bootstrap_catalog_admin` | User(U) → Scope(U) | بخش User با L4(S) تداخل دارد؛ هیچ lock نگه‌داشته‌شده توسط F1 مورد نیاز P8 نیست | ✔ بدون چرخه (بر اساس خواندن) |
| P9 `stores/services.py` | User(U) → Membership(U) | فقط تداخل L4 | ✔ |
| P10 key-admin | key row(U) → audit INSERT | L2 پایانی | ✔ |
| P11 trigger 0024 | `pg_advisory_xact_lock(hashtext('catalog-product-relationship:'...))` | فضای bigint مشترک با L1؛ برخورد بسیار نادر و بی‌ضرر؛ F1 هرگز آن را نمی‌گیرد | ✔ |
| P12 DB-level Category Transfer guards (0039/0041): `catalog_product_category_transfer_guard_fn`, `..._decision_guard_fn`, `..._decision_apply_fn` | Category (`ORDER BY id FOR UPDATE`) → Product (`FOR UPDATE`) → Transfer (`FOR UPDATE`) → authority Assignment(ها) (`ORDER BY id FOR SHARE`) → User (`ORDER BY id FOR SHARE`)؛ در کد خود نوشته: «Global lock order: Category identities, Product, then authority rows» | Category اول ✔ سازگار با F1؛ Assignment به‌صورت **SHARE صعودی** ✔؛ **User بعد از Assignment** (F1/bootstrap/stores: User قبل از Assignment) — چون هر دو SHARE‌اند F1 با آن چرخه نمی‌سازد؛ ولی قفل `FOR UPDATE` روی User (bootstrap/stores) می‌تواند با Transfer چرخه بسازد | **سازگار با F1** به‌شرط CL-7 (User در F1 فقط `FOR SHARE`)؛ ناهمگونی User/Assignment بین Transfer و bootstrap = **G-17d** (خارج F1؛ F2) |

### ۱۱.۵ چگونه از Deadlock جلوگیری می‌شود
1. **ترتیب کل:** همهٔ مسیرهای F1 فقط صعودی L1→L5 می‌گیرند؛ L2 پایانی است؛ L6 رقابتی نیست ⇒ بین مسیرهای F1 هیچ چرخه‌ای ممکن نیست.
2. **مسیرهای دیگر زیرمجموعهٔ ترتیب‌اند** (P2، P4، P5، P6) یا lock مشترکی ندارند (P8، P9، P10، P11) ⇒ چرخه‌ای با F1 نمی‌سازند. **تنها استثنای شناخته‌شده P3×P1 (G-17b)** است.
3. **P3 در این مرحله تغییر نمی‌کند (کد production دست‌نخورده)؛ قرارداد اصلاحی در §۱۱.۸ (CL-1..CL-7) تعریف شد** و پیاده‌سازی آن **Gate پیش از روشن‌شدن پرچم** است (I-1، §۱۴). تا آن زمان تنها مسیر Deadlock شناخته‌شده self-revoke است و PostgreSQL آن را با `40P01` رها می‌کند (بند ۴).
4. **دفاع در عمق تا آن زمان:** `lock_timeout` درون توابع (`SET LOCAL`، مقدار باز D-F1-22)؛ تشخیص Deadlock PostgreSQL (`deadlock_timeout` پیش‌فرض ۱s) ⇒ یکی از دو تراکنش با `40P01` rollback می‌شود؛ **هیچ ردی** (Product/ledger/nonce/outcome) نمی‌ماند (R5)؛ adapter `40P01` و `55P03` را به استثنای مجز `CatalogLockContention` تبدیل می‌کند؛ **retry خودکار نیست (D3)** و retry دستی با همان command_id یک اجرا یا Replay می‌دهد.
5. **طول نگه‌داشتن lock:** preflight lockها را در طول امضای Python نگه می‌دارد. کنترل‌ها: امضا بدون I/O (فقط محاسبهٔ Ed25519)؛ `idle_in_transaction_session_timeout` برای نقش Runtime **[پیشنهاد، D-F1-22]**؛ آستانهٔ تأخیر امضا در تست ثبت می‌شود.
6. **D-F1-14 (preflight):** گزینهٔ پیش‌فرض = حفظ preflight قفل‌دار فعلی (ترتیبش درست است؛ TOCTOU بین preflight و consume حذف می‌شود و `scope_mismatch` عملاً فقط برای خطای adapter/دستکاری رخ می‌دهد). جایگزین: `select_product_create_scope` فقط‌خواندنی بدون lock (lock کوتاه‌تر؛ ولی `scope_mismatch` واقعی می‌شود و مسیر دوم امضا بیشتر). **قطعی نیست**؛ وابسته به اندازه‌گیری اندازهٔ lock-hold در CI و تأیید معمار (§۱۶).

### ۱۱.۶ نقاط بررسی مجدد زیر قفل
وجود Category؛ actor فعال؛ مجوز `catalog.edit_draft` از `catalogrolepermission→catalogpermission`؛ پوشش scope انتخاب‌شده؛ **برابری scope امضاشده با scope زنده (اختلاف ⇒ `scope_mismatch`)**؛ واجد‌بودن کلید و انقضا. تطبیق با تصمیم‌های مصوب: ✔ هر Category identity مقصد معتبر، ✔ قفل همهٔ candidateها به ترتیب PK و بررسی مجدد، ✔ بدون Event/Audit/Outbox جدید برای Product Create.

### ۱۱.۷ انتقال همهٔ مسیرهای ساخت Product [سورس]
در کد غیرتست `Product` فقط در `catalog/services/revisions.py:218` ساخته می‌شود (با پرچم به `create_product_signed` شاخه می‌شود). `Product.objects.create` در `catalog/tests.py` fixture است. `stores.Product` موجودیت جدا و legacy است (G-14).

### ۱۱.۸ Global Lock Order واقعی (GLO) و قراردادهای اصلاحی — G-17b، Publication
**هدف:** ترتیب lock برای **همهٔ** تراکنش‌های Catalog، نه فقط F1. ترتیب زیر از سورس‌های خوانده‌شده استخراج شد: `authorization.py`، `revisions.py`، `category_transfer.py`، `lifecycle.py`، `review.py`، `publication.py`، `bootstrap_catalog_admin.py`، migrationهای 0039/0041 (توابع Transfer) و proofهای F1. تفاوت‌ها صریحاً ثبت شده‌اند.

| رتبه | منبع (کلید ترتیب داخلی) | F1 | Legacy create | Publication | Lifecycle/Review | Scope create | Grant/Revoke (P3) | Transfer guards (DB) |
|---|---|---|---|---|---|---|---|---|
| R1 | advisory (command/nonce؛ مقدار عددی) | ✔ | — | — | — | — | — | — |
| R2 | ردیف کلید `public_keys` `FOR SHARE` (پایانی) | ✔ | — | — | — | — | — | — |
| R3 | Group → Members → ReviewRequest (**revision-based**) (pk) | — | — | ✔ | request→(permission) | — | — | — |
| R4 | Revisionهای عضو (`(priority,pk)`) | — | — | ✔ | submit: revision→permission | — | — | — |
| R5 | `catalog_category` (pk صعودی) | ✔ | ✔ | ✔ | — | ✔ | — | ✔ |
| R6 | Product→Model→Variant (pk صعودی) | — | — | ✔ | ✔ (identity chain) | ✔ | — | ✔ (Product) |
| R6' | ReviewRequest **identity-target** (retire/recover) | — | — | — | ✔ بعد از R6 | — | — | — |
| R7 | Revisionهای سر رابطه + owner identityها (AttributeDefinition/Choice/Brand/VariantPackage/Relationship) | — | — | ✔ (داخلی؛ **بعد از R5**) | — | — | — | — |
| R7' | ردیف Transfer | — | — | — | — | — | — | ✔ بعد از Product |
| R8 | `accounts_user` | ✔ `FOR SHARE` | — | — | — | — | — | ✔ `FOR SHARE` (**بعد** از R10) ⚠ |
| R9 | `catalog_catalogscope` | ✘ (هرگز) | — | ✘ | ✘ | ✔ `FOR UPDATE` | ✔ `FOR UPDATE` | — |
| R10 | `catalog_catalogroleassignment` (pk صعودی؛ در **یک دستور**) | ✔ همهٔ candidate | ✔ | ✔ | ✔ | ✔ (اولی) | ⚠ نزولی ممکن | ✔ `FOR SHARE` صعودی |
| R11 | ردیف‌های جدید/به‌روزشده و audit | ✔ | ✔ | ✔ | ✔ | ✔ | ✔ | ✔ |

**استثناها/ناهمگونی‌ها:** (الف) در `publish`/`create`، Revisionهای **سر رابطه** بعد از Category قفل می‌شوند (R7 بعد از R5)، در حالی که Revisionهای عضو قبل از آن (R4) — درون‌مسیری و سازگار با تمام مسیرهای فعلی؛ برای F2 قید G-17c. (ب) Transfer: User (R8) **بعد از** Assignment (R10)، هر دو `SHARE` — با F1 (User `SHARE` قبل از Assignment) چرخه نمی‌سازد؛ با `FOR UPDATE` روی User (bootstrap/stores) می‌تواند (G-17d، خارج F1). (ج) P3 Assignment را غیرصعودی می‌گیرد (G-17b).

**قراردادهای اصلاحی (فقط طراحی؛ هیچ کد production در این مرحله تغییر نکرد):**
- **CL-1 (قاعدهٔ Assignment):** هر تراکنشی که بیش از یک ردیف `CatalogRoleAssignment` را lock می‌کند باید همهٔ آن‌ها را در **یک دستور** `... ORDER BY pk FOR UPDATE OF <assignment>` (یا `FOR SHARE` برای Transfer) بگیرد؛ قفل ردیف با pk بالاتر قبل از pk پایین‌تر ممنوع است. چون pk سراسری است این یک ترتیب کل روی همهٔ کاربران و مسیرها می‌دهد.
- **CL-2 (revoke):** پس از lock Scope، مجموعهٔ `S = candidateهای authority actor (همان فیلتر require_catalog_permissions شامل غیرفعال‌ها؛ نقش دارای catalog.permission_manage؛ scope منطبق) ∪ {assignment هدف}` با یک دستور صعودی lock می‌شود؛ سپس authority از ردیف‌های قفل‌شده با `(rank, pk)` **دوباره** انتخاب و تصمیم گرفته می‌شود (الگوی `require_catalog_permissions`).
- **CL-3 (grant):** `S = candidateهای authority ∪ {existing(user,role,scope,is_active)}`؛ `existing` ابتدا بدون قفل یافت می‌شود، `S` صعودی lock می‌شود، `existing` زیر قفل دوباره خوانده می‌شود.
- **CL-4 (Scope):** Scope فقط **قبل از** Assignment (R9<R10) و هرگز از مسیرهای F1/permission-helper قفل نمی‌شود. SQL کاندیدای F1 باید `FOR UPDATE OF <alias assignment>` باشد (نه روی join کامل). نقض ⇒ F1 منتظر Scope می‌ماند که P3 نگه داشته و P3 منتظر Assignment که F1 نگه داشته (چرخه‌ای که کامنت `authorization.py:432-436` نیز دربارهٔ آن هشدار می‌دهد).
- **CL-5 (self-revoke):** مجاز می‌ماند مگر معمار بخواهد (D-F1-25)؛ با CL-1/CL-2 بی‌خطر است.
- **CL-6 (User):** F1 فقط `FOR SHARE` روی `accounts_user` می‌گیرد، همیشه **قبل** از Assignment؛ هر مسیری که User را `FOR UPDATE` می‌کند نباید پس از آن Assignment/Scope را منتظر بماند مگر طبق R8<R9<R10.
- **CL-7 (Revision/Category):** مسیر جدید (F2) نباید Revisionها را بعد از Category قفل کند، مگر طبق همان ترتیب publication (R4 قبل از R5؛ سر رابطه R7 بعد از R5).
- **گیت اجرا (I-1):** پیش از `CATALOG_SIGNED_PRODUCT_CREATE_ENABLED=1` در staging: (۱) CL-1..CL-4 در P3 پیاده، (۲) LCK-07/LCK-15 سبز، (۳) LCK-13 (lint ترتیب lock) سبز. تا آن زمان LCK-07 بازتولیدکنندهٔ شناخته‌شدهٔ Deadlock است.

**نتیجهٔ بررسی Publication — `COMPATIBLE`:** همهٔ lockهای `publication.py` (Group، Members، Requests، Revisionها، Categoryها، Revisionهای سر رابطه، هویت‌های Product-family، owner identityها، Assignmentها) با GLO سازگارند؛ هیچ lock روی Scope/User/`catalog_security` ندارد و Assignmentها را صعودی و در یک دستور می‌گیرد؛ با F1، Scope، و Transfer (توابع کنونی `lock_category_transfer_endpoints` و guardهای DB) **چرخه‌ای** نمی‌سازد. تنها چرخهٔ شامل Publication از طریق P3 است (نه ناشی از ترتیب Publication) و همان G-17b/CL-1 است. محدودیت: ترتیب lock داخلی `attribute_values.py`/`media.py`/`gtin.py`/`relationships.py` و مسیرهای F2 هنوز در ممیزی Lock Graph (D-F1-24) باقی است؛ آن‌ها F1 را lock نمی‌کنند.
**نتیجهٔ G-17b:** Deadlock **ممکن است** (self-revoke با PK هدف < PK authority). قرارداد CL-1..CL-4 تعریف شد؛ **Closed (طراحی)**، اجرای کد P3 = Gap پیاده‌سازی I-1 (گیت پیش از پرچم).

## ۱۲. Rollout، Feature Flag، Rollback

**مراحل (هرکدام PR/commit جدا و CI-سبز؛ مراحل ≥۴ نیازمند تأیید/اقدام مالک):**
1. Installer + job CI جدید (PostgreSQL 18 + pgsodium + PostGIS؛ migrationهای واقعی با migrator؛ سپس نصب؛ سپس تست؛ سپس نصب دوباره). بدون تغییر دامنه.
2. نصب اشیا و تبدیل تابع trigger بدون مصرف‌کننده؛ Runtime فعلاً EXECUTE ندارد.
3. تست‌های بخش ۱۳ و concurrency؛ CI سبز روی SHA مشخص.
4. **[مالک]** staging: Installer، ثبت کلید PENDING→ACTIVE، `CATALOG_SIGNED_PRODUCT_CREATE_ENABLED=1`. **Production ممنوع تا بررسی مستقل Secret Management (D-F1-9).**
5. تأیید «همهٔ مسیرها از مسیر جدید» (هر Product با `created_at ≥ T` باید outcome ledger داشته باشد).
6. **[مرحلهٔ مستقل، تأییدشدهٔ مالک]** سلب INSERT Runtime از `catalog_product`/history/sequenceها.
پرچم همان `CATALOG_SIGNED_PRODUCT_CREATE_ENABLED` (پیش‌فرض `0`). **[پیشنهاد]** با پرچم روشن، system check (`deploy`) در نصب ناقص/نبود کلید فعال/ناسازگاری نسخهٔ Installer خطا می‌دهد.

**یادداشت G-19:** تغییر تابع trigger در آینده فقط با نسخهٔ جدید Installer (حالت B/C/D در §۱۰.۴) انجام می‌شود؛ **هیچ انتقال مالکیت و هیچ پنجرهٔ نگه‌داری لازم نیست**.

**Gateهای پیش از روشن‌شدن پرچم (staging):** I-1 (هم‌ترازی P3 با CL-1..CL-4 و تست‌های LCK-07/LCK-15 سبز)؛ نصب Installer با `--verify` سبز در CI واقعی؛ TRG-06/06d سبز؛ همهٔ تست‌های IDM/CON/LCK سبز روی PostgreSQL واقعی.

**Rollback (forward-only؛ بدون DROP دادهٔ ledger):** R-a (قبل از ۶): پرچم `0`. R-b (بعد از ۶): اسکریپت نسخه‌بندی‌شدهٔ `restore_runtime_product_insert` (آزموده در CI به‌صورت round-trip)، سپس پرچم `0`. R-c (kill switch): `REVOKE EXECUTE` از Runtime روی دو تابع. ابطال کلید راه rollback نیست. ledger/outcome در هر rollback باقی می‌ماند.

## ۱۳. فهرست دقیق تست‌ها برای مرحلهٔ پیاده‌سازی (روی PostgreSQL واقعی؛ بدون Mock)

زیرساخت: job جدید CI با PostgreSQL 18 + pgsodium + PostGIS؛ migrate با `pinmarket_migrator`؛ اتصال با `pinmarket_runtime`. job فعلی Catalog بدون تغییر. **[باز-فنی]** نحوهٔ اتصال Django test runner به alias نقش Runtime.

**INS — Installer (D-F1-5)**
- INS-01 نصب تمیز روی DB تازه با pgsodium واقعی ⇒ موفق؛ assert کامل سبز.
- INS-02 اجرای دوباره (هم‌نسخه، هم‌checksum) ⇒ بدون تغییر ⇒ سه بار پشت‌سرهم؛ snapshot `pg_proc/pg_class/pg_auth_members/ACL` یکسان.
- INS-03 manifest دست‌کاری‌شده / هم‌نسخه با checksum متفاوت ⇒ fail بدون تغییر.
- INS-04 نسخهٔ پایین‌تر از نصب‌شده ⇒ fail.
- INS-05 drift: افزودن `EXECUTE` برای PUBLIC؛ تغییر `search_path` تابع؛ تغییر مالک تابع؛ حذف `SECURITY DEFINER`؛ تغییر بدنهٔ تابع؛ هرکدام ⇒ assert غیرصفر و بدون ترمیم خودکار.
- INS-06 نقش با صفت اشتباه (مثلاً LOGIN برای key_admin، CREATEROLE) ⇒ fail.
- INS-07 عضویت اضافه (runtime عضو هر نقش `pinmarket_*`؛ عضو دوم key_admin؛ `INHERIT TRUE` روی M1/M2) ⇒ fail.
- INS-08 pgsodium نصب‌نشده / نسخهٔ نادرست / `crypto_sign_verify_detached` ناموجود ⇒ fail.
- INS-09 نبود migration/جدول لازم ⇒ fail.
- INS-10 اجرای هم‌زمان دو Installer ⇒ یکی منتظر/رد؛ حالت نهایی سازگار.
- INS-11 CI: اجرای Installer روی Django DB با migrationهای واقعی سپس `manage.py migrate --check`/`makemigrations --check` بدون تغییر.

**ROLE — نقش و privilege (اصلاح C)**
- ROLE-01 `pg_auth_members` دقیقاً {M1[, M2]}.
- ROLE-02 runtime: `SET ROLE` به هر نقش `pinmarket_*` رد؛ `session_user` تغییرناپذیر؛ `SET` هر GUC معروف (`search_path`, `role`, `session_authorization`) بی‌اثر روی توابع.
- ROLE-03 runtime: SELECT/INSERT/UPDATE/DELETE/TRUNCATE روی هر جدول `catalog_security.*` ⇒ `42501`.
- ROLE-04 runtime: EXECUTE فقط دو تابع؛ هر تابع داخلی/مدیریت کلید ⇒ `42501`؛ `PUBLIC` هیچ EXECUTE.
- ROLE-05 همهٔ توابع: `prosecdef`, `proconfig` (search_path با `pg_temp` آخر), مالک، ACL مطابق §۴.۳.
- ROLE-06 key_admin: بدون LOGIN؛ هیچ privilege جدولی؛ فقط دو EXECUTE؛ اپراتور فقط با `SET ROLE`.
- ROLE-07 فراخوانی توابع با `pinmarket_owner`/`pinmarket_migrator`/superuser ⇒ رد (شرط session_user) — تست مستند رفتار.
- ROLE-08 search_path hijack: شیء همنام در `pg_temp` و `public` ⇒ بی‌اثر.
- ROLE-09 verifier: حداقل privilege؛ حذف هر grant لازم ⇒ شکست قابل‌تشخیص؛ نبود grant اضافی (مقایسه با فهرست مورد انتظار).
- ROLE-10 `FOR UPDATE/SHARE` با گرانت ستونی: lock موفق و triggerهای UPDATE فعال نمی‌شوند.

**TRG — Trigger اولیه (اصلاح D)**
- TRG-01 قبل از Installer: trigger 0038 INVOKER؛ Runtime بدون INSERT history ⇒ `42501` (بازتولید `verify_real_product_trigger_invoker`).
- TRG-02 پس از Installer: `prosecdef`, `proconfig`, مالک، ACL تابع؛ `prosrc` = بدنهٔ 0038 (hash).
- TRG-03 Product Create از مسیر `consume` با Runtime بدون INSERT مستقیم روی history ⇒ ردیف INITIAL با `assigned_by_id=created_by_id=actor`.
- TRG-04 `REVOKE EXECUTE FROM PUBLIC` تابع trigger ⇒ trigger همچنان کار می‌کند.
- TRG-05 فراخوانی مستقیم تابع trigger / INSERT مستقیم `INITIAL` در history توسط Runtime ⇒ رد (guard عمق ≥۲).
- TRG-06 Product Create با هویت verifier و ستون‌های صریح (§۱۰.۳: `created_at=now()`, `lifecycle_status='ACTIVE'`, pointer=NULL) بدون هیچ خطای privilege؛ سپس هر ستون NOT NULL دیگر از `\d catalog_product` تأیید شود.
- TRG-06a `pg_trigger` برای `catalog_product` (غیر internal) دقیقاً برابر فهرست §۱۰.۳ (نام + hash تعریف)؛ trigger ناشناخته ⇒ قرمز.
- TRG-06b triggerهای RI/FK: verifier بدون SELECT روی `catalog_category`/`accounts_user` (جز آنچه lock لازم دارد) درج را کامل می‌کند.
- TRG-06c pointer غیرتهی در INSERT (دستکاری) ⇒ رد توسط guardهای 0001/0027؛ `lifecycle_status='RETIRED'` یا `lifecycle_changed_at` پر ⇒ رد توسط 0029؛ `category_id` تهی ⇒ رد توسط قید 0036.
- TRG-06d مقایسهٔ `information_schema.columns` برای `catalog_product` با جدول G-25 (ستون جدید NOT NULL بدون default یا تغییر nullable/default ⇒ قرمز)؛ INSERT با فهرست ستون ناقص ⇒ تست منفی (`created_at`/`lifecycle_status` بدون مقدار ⇒ خطا).
- TRG-07 محیط provision‌نشده (superuser) ⇒ رفتار قبلی حفظ.
- TRG-08 `CREATE OR REPLACE` ساختگی تابع (شبیه migration آینده) ⇒ assert Installer drift را کشف کند.
- TRG-09 migrator پس از انتقال مالکیت نمی‌تواند تابع را replace کند (`42501` بلند) — جزئیات در گروه MIG.

**MIG — ترتیب Migration/Installer و Drift (G-19؛ D-F1-15)**
- MIG-01 حالت A: `migrate` ⇒ `--apply` ⇒ `--verify` سبز؛ دوبار `--apply` بدون تغییر snapshot.
- MIG-02 `CREATE OR REPLACE` ساختگی تابع توسط superuser/owner (شبیه migration آینده) ⇒ `--verify` قرمز با ذکر صفت منحرف (prosecdef/proconfig/hash/owner).
- MIG-03 همان replace توسط `pinmarket_migrator` ⇒ `42501` (قفل مالکیت).
- MIG-04 تغییر هر یک: مالک تابع، `proconfig`، ACL (افزودن PUBLIC/runtime)، بدنه ⇒ `--verify` قرمز؛ بدون ترمیم خودکار.
- MIG-05 `ALTER TABLE catalog_product DISABLE TRIGGER ...` برای هر trigger §۱۰.۳ ⇒ `--verify` قرمز (`tgenabled`).
- MIG-06 افزودن trigger ناشناخته روی `catalog_product` ⇒ `--verify` قرمز.
- MIG-07 حالت B (بسته نسخهٔ N+1): `--apply` یک تراکنش با `CREATE OR REPLACE ... SECURITY DEFINER SET search_path`؛ در طول اجرا Product Create هم‌زمان (حلقه) بدون خطا؛ پس از آن `--verify` سبز؛ `proowner` همواره writer (نمونه‌برداری قبل/حین/بعد)؛ **هرگز** `pinmarket_owner`.
- MIG-11 حالت C (expand): migration additive ⇒ Installer N+1 ⇒ verify؛ حالت D (contract): Installer N+1 ⇒ migration مخرب ⇒ verify؛ ترتیب معکوس در حالت D ⇒ شکست قابل‌تشخیص (بدنهٔ قدیمی به ستون حذف‌شده ارجاع دارد) و ثبت شود که ترتیب مجاز نیست.
- MIG-12 Preconditions P-1..P-7 هرکدام جداگانه نقض شود ⇒ fail قبل از هر تغییر (snapshot کاتالوگ قبل/بعد یکسان).
- MIG-13 Postconditions Q-1..Q-8: هر کدام با تزریق انحراف ⇒ rollback کامل و کد خروج غیرصفر.
- MIG-14 تابع guard history (0039) هم در manifest/hash و drift آزموده شود (تغییر بدنه ⇒ قرمز).
- MIG-08 تست ایستا: migration که نام تابع/triggerهای §۱۰.۳ را ذکر می‌کند و در manifest مجاز نیست ⇒ قرمز.
- MIG-09 Django test DB (superuser، بدون Installer): کل Full Suite سبز و تابع INVOKER (حالت D).
- MIG-10 `installer --verify` پیش از `migrate` روی DB تازه ⇒ خطای پیش‌شرط، نه crash مبهم.

**LCK — Global Lock Order و Deadlock (G-17؛ هر تست با دو connection مستقل و تأیید `pg_locks`/`pg_stat_activity`)**
- LCK-01 ترتیب رتبه‌ها: برای هر رتبهٔ k ∈ {L1..L5} یک تراکنش «مسدودکننده» منبع k را نگه می‌دارد، F1 شروع می‌شود؛ باید ثابت شود F1 روی k منتظر است (`granted=false`) در حالی که دقیقاً رتبه‌های `<k` را گرفته و هیچ رتبهٔ `≥k` را نگرفته؛ سپس آزادسازی و تکمیل. (برای preflight، consume و Replay جداگانه.)
- LCK-02 **ترتیب معکوس دو-تراکنشی:** برای هر زوج رتبهٔ (i<j) تراکنش T_r (SQL خام، خارج از ترتیب) j سپس i را می‌گیرد در حالی که F1 i سپس j؛ نتیجه باید `40P01` برای دقیقاً یکی باشد، تراکنش بازمانده کامل شود، و در هر دو حالت **هیچ ردی** (ledger/nonce/outcome/Product/history) از قربانی نماند؛ adapter `40P01` را `CatalogLockContention` گزارش کند.
- LCK-03 ماتریس تصادفی (≥۲۰۰ اجرا، ≥۴ connection): دو F1 با (command A, nonce X) و (command B, nonce X)، (A, Y)، با ترکیب‌هایی که ترتیب عددی `hash(command)<hash(nonce)` و برعکس دارند (جفت‌ها از پیش با `hashtextextended` محاسبه) ⇒ هیچ `40P01`؛ هر command_id حداکثر یک Product.
- LCK-04 F1 در برابر مسیر قدیمی P2 روی یک Category (هر دو ترتیب شروع) ⇒ بدون deadlock.
- LCK-05 F1 در برابر Category Transfer lock (P5) و hierarchy (P6) با Category هدف کوچک‌تر/بزرگ‌تر از دو endpoint ⇒ بدون deadlock.
- LCK-06 F1 در برابر grant/revoke اجرا بر assignmentهای **غیرمرتبط** ⇒ بدون انتظار.
- LCK-07 **G-17b (بازتولید):** actor X با ADMIN سراسری A_a (pk بزرگ‌تر) و assignment ویرایشگر A_t (pk کوچک‌تر) در Scope همان Category؛ T1 = F1 برای X روی همان Category (candidateها 3→50)، T2 = `revoke_catalog_role(actor=X, assignment=A_t)` (50→3)، با همگام‌سازی `pg_locks` تا T1 pk کوچک‌تر را گرفته و T2 pk بزرگ‌تر را. **انتظار تا قبل از I-1:** `40P01` برای یکی؛ حالت نهایی سازگار؛ **پس از I-1:** بدون deadlock و هر دو موفق/یکی مرتب‌شده.
- LCK-08 تغییر وضعیت کلید (L2/key-admin) هم‌زمان با verify و هم‌زمان با F1 منتظر Category که تراکنش سومی نگه داشته ⇒ زنجیره، بدون چرخه؛ پس از آزادسازی همه کامل می‌شوند.
- LCK-09 اصل «terminal-safe»: ساختاری — در بدنهٔ `register_public_key`/`transition_key_status` پس از UPDATE کلید هیچ `FOR UPDATE/SHARE`/advisory دیگری وجود ندارد (lint بر منبع نصب‌شده).
- LCK-10 Replay هم‌زمان با لغو assignment (هر دو ترتیب) ⇒ خطی: لغو commit شده قبل ⇒ `42501`؛ بعد ⇒ outcome؛ بدون deadlock.
- LCK-11 `lock_timeout`: مسدودکننده Category را نگه می‌دارد ⇒ F1 در بازهٔ تعیین‌شده `55P03` ⇒ بدون اثر؛ `idle_in_transaction_session_timeout` تراکنش رهاشده را می‌بندد.
- LCK-12 retry پس از `CatalogLockContention` با همان command_id ⇒ دقیقاً یک Product.
- LCK-13 lint ایستا: ترتیب دستورهای `FOR UPDATE/SHARE`/`pg_advisory_xact_lock` در بدنهٔ توابع نصب‌شده برابر جدول §۱۱.۲ است؛ هر lock جدید خارج از جدول ⇒ قرمز.
- LCK-14 اندازه‌گیری: بیشینهٔ زمان نگه‌داشتن L3..L5 بین preflight و commit ثبت می‌شود (ورودی تصمیم D-F1-14).
- LCK-15 قرارداد P3 پس از I-1: همان سناریوی LCK-07 + سه جایگشت دیگر (T2 هدف pk بزرگ‌تر؛ هدف = خود authority؛ هدف کاربر دیگر) و هر دو ترتیب شروع ⇒ هیچ `40P01`؛ `pg_locks` نشان دهد lock Assignmentها در یک دستور صعودی گرفته شد.
- LCK-16 grant هم‌زمان با F1 (actor متفاوت/یکسان) و F1 هم‌زمان با scope-create (P4) روی یک assignment ⇒ بدون deadlock.
- LCK-17 **Publication × F1:** `publish_catalog_publication_group` (گروه شامل CategoryRevision با parent) و F1 روی همان Category و actor مشترک، هر دو ترتیب شروع ⇒ بدون deadlock؛ نتیجه سازگار با ترتیب commit.
- LCK-18 **Publication × P3:** publish و `revoke_catalog_role` (self-revoke) برای یک actor ⇒ قبل از I-1 مشابه LCK-07 (ثبت شود)، پس از I-1 بدون deadlock.
- LCK-19 **Publication × Category Transfer lock:** publish با Category child/parent و `lock_category_transfer_endpoints` با endpointهای کوچک‌تر/بزرگ‌تر ⇒ بدون deadlock.
- LCK-20 **F1 × Transfer DB guards (0041):** درج `ProductCategoryTransfer` (Category→Product→Assignment SHARE→User SHARE) هم‌زمان با F1 همان actor/Category ⇒ بدون deadlock؛ تست منفی CL-6: اگر در یک تست F1 تعمداً User را `FOR UPDATE` بگیرد و بعد Assignment، Transfer هم‌زمان باید چرخه بسازد (اثبات اینکه قرارداد لازم است؛ تست مستندساز).
- LCK-21 **CL-4:** SQL candidate F1 فقط ردیف‌های assignment را lock می‌کند: در حالی که تراکنش دیگری Scope را `FOR UPDATE` نگه می‌دارد، F1 بدون انتظار candidateها را می‌گیرد؛ `pg_locks` هیچ lock ردیف روی `catalog_catalogscope`/`catalog_catalogrolepermission` برای F1 نشان ندهد.
- LCK-22 CL-6: `pg_locks` در F1 روی `accounts_user` فقط `RowShareLock` (FOR SHARE) نشان دهد.

**ENV/SIG — Envelope و امضا**
- SIG-01 مثبت کامل: envelope واقعی → connection Runtime → `catalog_security` → verify واقعی → permission/lock/Product/INITIAL واقعی → commit؛ `created_by_id`=actor امضاشده.
- SIG-02 golden vectorهای codec/payload علیه parser نصب‌شده در `catalog_security` بایت‌به‌بایت.
- SIG-03 دستکاری هر فیلد envelope (۱۸ فیلد) و امضا ⇒ رد؛ key_id ناشناخته؛ کلید دیگر؛ امضای ۶۳/۶۵ بایت.
- SIG-04 امضای غیرکانونی (S≥L)؛ کلید عمومی small-order/صفر با vector شناخته‌شده؛ نتیجهٔ واقعی pgsodium ثبت شود (هیچ فرضی).
- SIG-05 envelope منقضی؛ issued آینده > ۳۰ ثانیه؛ عمر > ۳۰۰ ثانیه.
- SIG-06 کلید PENDING / RETIRING بعد از `retired_at` / REVOKED / خارج `not_before..not_after`.
- SIG-07 هیچ مقدار parse‌شده‌ای قبل از verify اثر ندارد (envelope خراب با امضای نامعتبر ⇒ خطای امضا/ورودی، بدون اثر جانبی).

**KEY — مدیریت کلید (D-F1-8/9)**
- KEY-01 `register_public_key` فقط PENDING؛ ورودی ACTIVE/REVOKED ممکن نیست؛ طول ≠۳۲، صفر، key_id نامعتبر ⇒ رد.
- KEY-02 UPDATE/DELETE مستقیم جدول کلید با هر نقش (حتی key_admin) ⇒ رد؛ تغییر `public_key` ⇒ رد.
- KEY-03 گذارهای مجاز/ممنوع؛ هر گذار یک ردیف `key_audit_log` با session_user؛ نبود audit ⇒ rollback.
- KEY-04 runtime به `register_public_key`/`transition_key_status` دسترسی ندارد.
- KEY-05 rotation کامل: کلید جدید PENDING→ACTIVE، امضای جدید، قبلی RETIRING؛ envelope قدیمی تا انقضا معتبر و پس از `retired_at` برای issued بعدی رد.
- KEY-06 revoke اضطراری هم‌زمان با verify (دو connection): منتظر پایان verify، سپس رد.
- KEY-08 هر `REGISTER` و هر `TRANSITION` دقیقاً یک ردیف `key_audit_log` با همهٔ ستون‌های §۸.۴ می‌سازد؛ `operator_session_user` برابر login واقعی اپراتور حتی با `SET ROLE`؛ `occurred_at/old_status/new_status` DB-محور (نمی‌توان از ورودی جعل کرد).
- KEY-09 Atomicity: شکست تزریق‌شده پس از UPDATE کلید و پیش از درج audit (و برعکس) ⇒ نه تغییر کلید نه audit؛ تغییر `status` مستقیم (با نقش مالک/superuser در محیط تست، trigger فعال) بدون ردیف audit همان txid ⇒ commit شکست می‌خورد.
- KEY-10 UPDATE/DELETE/TRUNCATE روی `key_audit_log` با runtime، key_admin، verifier معمولی ⇒ رد؛ `SELECT` runtime/key_admin ⇒ `42501`.
- KEY-11 ثبت کلید فقط PENDING (تلاش با پارامتر status ممکن نیست)؛ Runtime به `register_public_key`/`transition_key_status` دسترسی ندارد.
- KEY-12 audit برای گذارهای غیرمجاز ثبت نمی‌شود (rollback)، و هیچ ردیفی بدون گذار واقعی ساخته نمی‌شود.
- KEY-07 نشت کلید: کلید خصوصی نه در `repr/str` signer، نه در پیام استثنا، نه در لاگ SQL/اپلیکیشن، نه در صفحهٔ debug (DEBUG=1)، نه در `pg_stat_statements`/پارامترهای query؛ کلید با فرمت نامعتبر ⇒ خطای بدون مقدار.

**IDM — Idempotency/Replay (D-F1-6، اصلاح A/B)**
- IDM-01 همان command_id دو بار ⇒ یک Product؛ دومی `was_replay=TRUE`.
- IDM-02 همان command_id، envelope دوباره‌امضاشده (nonce/زمان/key_id جدید) و همان digest ⇒ همان outcome.
- IDM-03 digest متفاوت (actor/target/payload/operation) ⇒ `23505` بدون اثر؛ digest مستقل از scope/nonce/timestamp/key_id (vector).
- IDM-04 digest golden vector و domain separation (`PMCATSEM`≠`PMCATSGN`)؛ `digest_version` نامعلوم ⇒ رد.
- IDM-05 replay با actor دیگر (امضای معتبر برای actor دیگر، همان command_id) ⇒ رد، بدون افشای نتیجه.
- IDM-06 replay با امضای نامعتبر/کلید نامعتبر/منقضی ⇒ رد؛ نتیجه هرگز بدون امضا (هیچ تابع بدون-امضا در ACL).
- IDM-07 **RP-2**: پس از commit، assignment لغو شود ⇒ replay با envelope تازه ⇒ `42501` عمومی، **outcome افشا نمی‌شود**، ledger/Product/history دست‌نخورده (قبل/بعد snapshot)؛ سپس assignment بازگردد ⇒ همان command_id همان outcome را می‌دهد (و Product جدید نمی‌سازد).
- IDM-07a replay با actor غیرفعال ⇒ `42501`؛ با actor دیگر ⇒ `42501` **با همان پیام** مجوز لغوشده (بدون oracle)؛ با scope عوض‌شده ولی authority معتبر ⇒ `scope_mismatch`، ledger دست‌نخورده، سپس امضای تازه ⇒ outcome.
- IDM-07b در مسیر Replay صفر INSERT/UPDATE/DELETE (شمارنده‌های `pg_stat_xact_user_tables` و `pg_locks` نشان دهد lockهای L1..L5 به همان ترتیب گرفته شده‌اند).
- IDM-07c مجوز روی Category هدف **ثبت‌شده در ledger** سنجیده می‌شود (Product بعد از commit منتقل شود؛ D-F1-21).
- IDM-08 اجرای اولیه با مجوز لغوشده ⇒ `42501`؛ بدون ردی در ledger.
- IDM-09 scope mismatch در اجرای اولیه: scope امضاشده با authority زنده نمی‌خواند ⇒ `scope_mismatch`؛ صفر ردیف ledger/nonce/outcome/Product؛ سپس همان command_id با امضای تازه و scope درست ⇒ موفق و یک Product.
- IDM-10 scope هرگز بی‌صدا تغییر نمی‌کند (آزمون: ردیف ایجادشده فقط با scope منطبق).
- IDM-11 nonce مصرف‌شده با command_id دیگر ⇒ `23505`.
- IDM-12 خطای مبهم: قطع connection پس از ارسال COMMIT (kill backend در نقاط مختلف) ⇒ retry با همان command_id ⇒ دقیقاً یک Product.
- IDM-13 اجرا در REPEATABLE READ/SERIALIZABLE ⇒ رد صریح.
- IDM-14 adapter: `command_id`/`correlation_id` پایدار در retry؛ بدون retry خودکار؛ `scope_mismatch` و `command_id_conflict` استثنای مجزا.

**RET — Retention (D-F1-7)**
- RET-01 DELETE/UPDATE/TRUNCATE روی ledger/nonce/outcome/audit کلید برای همهٔ نقش‌ها (حتی verifier/owner عادی) ⇒ رد.
- RET-02 هیچ job/ابزار پاک‌سازی در کد؛ grep ساختاری در CI.
- RET-03 پس از N Product Create، تعداد ردیف‌ها = N (و رشد monotonic).

**CON — دو connection مستقل** (هرکدام با `pg_stat_activity`/`pg_locks` ثابت کند connectionها واقعاً مستقل و منتظر هم‌اند)
- CON-01 دو درخواست هم‌زمان با یک command_id ⇒ یک Product.
- CON-02 دو command_id متفاوت با nonce یکسان ⇒ یکی رد.
- CON-03 ابطال assignment هم‌زمان با Product Create (هر دو ترتیب) ⇒ بدون deadlock؛ نتیجه سازگار با ترتیب commit.
- CON-04 revoke کلید هم‌زمان با verify.
- CON-05 `is_active` actor هم‌زمان.
- CON-06 دو Product Create هم‌زمان در یک Category ⇒ بدون deadlock.
- CON-07 فراخوانی مستقیم `consume` در برابر مسیر adapter (ترتیب lock یکسان؛ نبود چرخه) — G-17.
- CON-08 (با preflight قفل‌دار) تراکنش دیگری که تغییر authority می‌خواهد روی L3/L5 منتظر می‌ماند تا F1 commit کند؛ نتیجه سازگار با ترتیب commit و بدون `scope_mismatch`. (اگر D-F1-14 به preflight بدون lock تغییر کند: تغییر authority بین preflight و consume ⇒ `scope_mismatch`/`42501` سازگار.)

**RB — Rollback / مرحله‌بندی**
- RB-01 شکست تزریق‌شده پس از درج Product ⇒ نبود Product/INITIAL/ledger/nonce/outcome.
- RB-02 سلب INSERT Runtime ⇒ `42501` روی INSERT مستقیم Product/history؛ مسیر امضاشده سالم.
- RB-03 `restore_runtime_product_insert` round-trip (سلب→بازگردانی→ORM insert موفق).
- RB-04 kill switch R-c: بدون EXECUTE ⇒ مسیر جدید fail-closed، داده سالم.
- RB-05 با پرچم روشن و نصب ناقص ⇒ system check خطا.

## ۱۴. جدول Gap (Critical / High / Medium)

«طراحی»: **Closed** = در این سند به‌طور کامل طراحی شده؛ **Open** = طراحی ناقص. «پیاده‌سازی/اثبات» = وضعیت کد و تست (برای مرحلهٔ Provisioning/CI). **هیچ Gap طراحی Critical/High باز نمانده؛ Gapهای Implementation/Proof جدا ثبت شده‌اند.**

| ID | شدت | شرح | طراحی | پیاده‌سازی/اثبات |
|---|---|---|---|---|
| G-01 | **Critical** | `catalog_security` نصب‌شدنی نیست؛ adapter به schema ناموجود وصل است [سورس] | Closed (Installer §۵، §۱۰.۴) | باز |
| G-02 | **Critical** | منطق envelope فقط روی stub اثبات شده [سورس] | Closed (نگاشت §۲، §۱۰.۳) | باز |
| G-16 | **Critical** | بازیابی نتیجه بدون احراز هویت | Closed (RP-2، §۹.۴) | باز — اثبات‌نشده |
| G-03 | **High** | دو خانوادهٔ proof یکی نشده [سورس] | Closed | باز |
| G-04 | **High** | adapter retry ⇒ Product جدید؛ digest ناپایدار [سورس] | Closed (§۹) | باز |
| G-05 | **High** | trigger 0038 هنوز INVOKER [سورس] | Closed (§۱۰.۲) | باز |
| G-06 | **High** | نام نقش Runtime hard-code [سورس] | Closed (نام ثابت) | باز |
| G-07 | **High** | اسکریپت provisioning/assert production وجود ندارد [سورس] | Closed (§۵) | باز |
| G-17 | **High** | Global Lock Order رسمی | Closed (§۱۱.۲، §۱۱.۸ GLO) | باز — LCK-01..22 |
| **G-17b** | **High** | `revoke/grant_catalog_role`: self-revoke با PK هدف < PK authority ⇒ Deadlock ممکن با F1/publication/permission-helper [سورس] | **Closed** (قرارداد CL-1..CL-7، §۱۱.۸) | **باز — I-1:** اصلاح کد P3 (گیت پیش از پرچم) |
| G-19 | **High** | افتادن صفات امنیتی تابع trigger/drift؛ **انتقال مالکیت موقت حذف شد** | **Closed** (§۱۰.۴: Installer-owned evolution، P-/Q-/F- شرایط) | باز — MIG-01..14 |
| G-18 | Medium | privilege verifier برای triggerهای INSERT Product (بدنه‌ها خوانده شد) | Closed | اثبات‌نشده (TRG-06/06a/b/c) |
| G-25 | Medium | ستون‌های NOT NULL بدون default | **Closed** (§۱۰.۳ جدول؛ فقط `created_at`, `lifecycle_status` + CHECK `category_id`) | اثبات‌نشده (TRG-06/06d) |
| G-17c | Medium | publication: Revisionهای عضو قبل و سر رابطه بعد از Category؛ F2 نباید Revision را بعد از Category قفل کند | Closed (CL-7) | — (F2) |
| G-17d | Medium (خارج F1) | Transfer guards: User بعد از Assignment (SHARE)؛ bootstrap/stores: User(U) قبل از Assignment ⇒ چرخهٔ بالقوه | Closed (قید CL-6؛ اصلاح guard در F2) | — (F2) |
| G-27 | Medium (F2) | guardهای 0039/0041 برای TRANSFER `current_user = مالک جدول` می‌خواهند؛ مدل نقش F1 (`verifier` غیرمالک) برای F2 باید هماهنگ شود | Closed برای F1؛ طراحی F2 جداگانه | — |
| G-08 | Medium | وابستگی pgsodium؛ Managed نامشخص [سورس] | Closed (شرط D2) | باز |
| G-09 | Medium (پذیرفته، موقت) | کلید خصوصی در Runtime (T4) | Closed (D-F1-9) | باز |
| G-10 | Medium | system check نصب ناقص [سورس] | Closed (§۱۲) | باز |
| G-11 | Medium | `FOR UPDATE/SHARE` نیازمند UPDATE ستونی | Closed | اثبات‌نشده (ROLE-10) |
| G-12 | Medium | key_admin بدون privilege جدولی؛ توابع/audit کلید | Closed (§۸) | باز |
| G-13 | Medium | retention بدون حذف (D-F1-7) | Closed | — |
| G-15 | Medium | pgsodium روی امضای غیرکانونی/small-order | Closed (SIG-04) | اثبات‌نشده |
| G-20 | Medium | صحت replay وابسته به READ COMMITTED | Closed (§۹.۳) | اثبات‌نشده |
| G-21 | Medium | رشد نامحدود ledger | پذیرفته؛ پایش | — |
| G-22 | Medium | `key_audit_log` (D-F1-12 پذیرفته) | Closed (§۸.۴) | اثبات‌نشده (KEY-08..12) |
| G-23 | Medium | `.gitignore` فایل‌های `*.sql` را نادیده می‌گیرد [سورس] | Closed | باز |
| G-24 | Medium | TRUNCATE روی ledger/audit اثبات نشده | Closed | اثبات‌نشده |
| G-26 | Medium | lock در طول امضای Python؛ مقدار timeoutها | Closed (D-F1-22 پیش‌فرض/اندازه‌گیری) | — |
| G-14 | اطلاعی (خارج F1) | `stores.Product` قیمت/موجودی دارد | — | — |

**Gapهای Implementation/Proof برای مرحلهٔ Provisioning/CI (مانع Design Freeze نیستند):**
- **Critical:** G-01، G-02، G-16 (پیاده‌سازی Installer/`catalog_security`/RP-2 و اثبات روی PostgreSQL واقعی).
- **High:** G-03، G-04، G-05، G-06، G-07، G-19، G-17 (تست‌های LCK)، **G-17b (I-1: اصلاح کد P3 + LCK-07/15 — گیت پیش از پرچم)**.
- **Medium:** همهٔ بقیه.

## ۱۵. وضعیت اثبات هر ادعای امنیتی

وضعیت‌ها: **مستند** · **سورس** · **اثبات‌شده-proof** (فقط proof/stub؛ در این مرحله دوباره اجرا نشد) · **اثبات‌نشده**.

| # | ادعا | وضعیت |
|---|---|---|
| C-01 | wire format v1 canonical و بدون ابهام | سورس؛ اثبات‌شده-proof (codec/golden) |
| C-02 | parser SQL با golden vectorها هم‌خوان | اثبات‌شده-proof؛ **اثبات‌نشده** در `catalog_security` |
| C-03 | هیچ مقدار parse‌شده قبل از verify مصرف نمی‌شود | سورس (proof)؛ اثبات‌نشده روی نصب واقعی |
| C-04 | verify Ed25519 با pgsodium (معتبر/نامعتبر) | اثبات‌شده-proof |
| C-05 | رفتار روی S≥L و small-order | **اثبات‌نشده** |
| C-06 | چرخهٔ حیات کلید و `FOR SHARE` در برابر revoke هم‌زمان | سورس؛ اثبات‌شده-proof |
| C-07 | `register_public_key` فقط PENDING، `transition_key_status`، بدون privilege جدولی | **مستند** (وجود ندارد) |
| C-08 | key_admin NOLOGIN، عضویت M2 محدود | مستند |
| C-09 | کلید خصوصی هرگز در DB | سورس (adapter فقط envelope/signature می‌فرستد)؛ تست نشت **اثبات‌نشده** |
| C-10 | کلید در لاگ/خطا/debug نمی‌آید | **اثبات‌نشده** |
| C-11 | Rotation/Revocation روی نصب واقعی | **اثبات‌نشده** (فقط proof stub) |
| C-12 | مجموعهٔ عضویت‌ها فقط M1(+M2) | سورس (M1)؛ M2 مستند؛ assert **اثبات‌نشده** |
| C-13 | Runtime بدون دسترسی `catalog_security.*` جز EXECUTE دو تابع | مستند؛ اثبات‌نشده |
| C-14 | `session_user` تغییرناپذیر برای Runtime | مستند؛ اثبات‌نشده |
| C-15 | search_path امن SECURITY DEFINER | اثبات‌شده-proof (الگو)؛ اثبات‌نشده روی واقعی |
| C-16 | trigger 0038 فعلی INVOKER و Runtime بدون INSERT history ⇒ `42501` | سورس؛ اثبات‌شده (privilege proof روی migrationهای واقعی) |
| C-17 | تبدیل به definer با مالک `initial_history_writer` | اثبات‌شده-proof (P8)؛ **اثبات‌نشده** با Installer/schema واقعی |
| C-18 | trigger با `REVOKE EXECUTE FROM PUBLIC` فعال می‌شود | **اثبات‌نشده** |
| C-19 | triggerهای 0001/0027/0029 روی INSERT Create (pointer=NULL، ACTIVE) جدول دیگری نمی‌خوانند | **سورس** (بدنه‌ها خوانده شد)؛ اجرا **اثبات‌نشده** |
| C-20 | `FOR UPDATE/SHARE` نیازمند UPDATE ستونی | سورس (`run.sh`)؛ اثر روی triggerها اثبات‌نشده |
| C-21 | request_digest معنایی، بدون scope/nonce/زمان/key_id | مستند؛ اثبات‌نشده |
| C-22 | ledger فعلی با digest ناپایدار retry امضای تازه را رد می‌کند | سورس |
| C-23 | adapter فعلی در هر retry Product جدید می‌سازد | سورس |
| C-24 | Replay: بدون Product جدید و بدون هیچ نوشتن؛ امضا/کلید/هویت بررسی می‌شود | مستند؛ **اثبات‌نشده** |
| C-25 | **RP-2:** با لغو مجوز نتیجه افشا نمی‌شود؛ commit قبلی دست‌نخورده؛ بدون oracle | مستند (D-F1-10)؛ **اثبات‌نشده** |
| C-26 | scope mismatch در اجرای اولیه رد می‌شود، بی‌ردی، command_id قابل‌استفادهٔ مجدد | مستند؛ **اثبات‌نشده** |
| C-27 | یک command_id هم‌زمان = یک اثر | اثبات‌شده-proof (advisory)؛ اثبات‌نشده روی واقعی |
| C-28 | ترتیب lock مصوب command/nonce→Category→Actor→Assignments (PK) | سورس (proof)؛ **اثبات‌شده-proof** برای advisory عددی؛ روی واقعی اثبات‌نشده |
| C-29 | ledger append-only/بدون حذف | سورس (trigger proof)؛ TRUNCATE/DELETE روی ledger واقعی **اثبات‌نشده** |
| C-30 | تنها یک نقطهٔ ساخت Product در کد غیرتست | سورس |
| C-31 | سلب INSERT Runtime بدون شکستن مسیر امضاشده | **اثبات‌نشده** |
| C-32 | Installer idempotent، version/checksum، fail-closed | **مستند** (وجود ندارد) |
| C-33 | `catalog_security` در migrationهای فعلی نصب‌شده نیست | سورس |
| C-34 | صحت replay فقط تحت READ COMMITTED | مستند؛ اثبات‌نشده |
| C-35 | بین preflight و consume در proof وارونگی ترتیب lock نیست (advisory اول در هر دو) | **سورس** (`postgres_product_create_proof.sql`)؛ روی واقعی اثبات‌نشده |
| C-36 | L2 (ردیف کلید) پایانی/terminal-safe است | مستند؛ **اثبات‌نشده** (LCK-08/09) |
| C-37 | مسیرهای P2/P4/P5/P6/P8/P9 زیرمجموعهٔ ترتیب F1 یا مجزا هستند | **سورس** (خواندن کد؛ P7 خوانده نشد)؛ اجرا اثبات‌نشده |
| C-38 | **P3 ممکن است وارونگی با F1 بسازد (G-17b)** | **سورس** (خواندن کد)؛ اجرا **اثبات‌نشده** |
| C-39 | `40P01`/`55P03` بدون ردی rollback می‌شوند و adapter آن‌ها را مجزا گزارش می‌کند | مستند؛ **اثبات‌نشده** |
| C-40 | مالکیت تابع trigger توسط writer از `CREATE OR REPLACE` توسط migrator جلوگیری می‌کند | مستند (رفتار استاندارد PostgreSQL)؛ **اثبات‌نشده** (MIG-03) |
| C-41 | Installer `--verify` drift (prosecdef/proconfig/owner/ACL/hash/tgenabled/مجموعهٔ trigger) را تشخیص می‌دهد | **مستند** (وجود ندارد)؛ اثبات‌نشده (MIG-02..06) |
| C-42 | ترتیب Migration/Installer حالت A/B قابل‌آزمایش است | مستند؛ اثبات‌نشده (MIG-01/07) |
| C-43 | `key_audit_log`: Atomicity، DB-محور بودن هویت/زمان، ممنوعیت تغییر/حذف | **مستند**؛ اثبات‌نشده (KEY-08..12) |
| C-44 | `created_at`/`lifecycle_status` DB default ندارند | **سورس** (grep بی‌نتیجه در migrationهای catalog)؛ `\d` واقعی اثبات‌نشده |
| C-45 | `DATABASES['default']` با `search_path=public` وصل می‌شود | **سورس** (`settings.py:136`) |

| C-46 | **G-17b:** `revoke_catalog_role` با self-revoke و PK هدف < PK authority با F1/publication/permission-helper همان actor چرخه می‌سازد | **سورس** (خواندن `authorization.py`؛ registry فقط `CATALOG_ADMIN` دارای `permission_manage` از migrationها)؛ اجرا **اثبات‌نشده** (LCK-07) |
| C-47 | `_catalog_scope_authority(lock=True)` فقط یک ردیف (`.first()`، `FOR UPDATE OF self`) و فقط assignmentهای فعال را lock می‌کند؛ هدف جداگانه با `get(pk)` | **سورس** |
| C-48 | CL-1..CL-7 چرخهٔ Assignment را از بین می‌برند | **مستند**؛ اثبات‌نشده (LCK-15) |
| C-49 | `publication.py`: همهٔ lockها استخراج شد؛ با GLO **COMPATIBLE** است | **سورس** (خواندن کامل `create/publish`، `_validate_dependencies`)؛ اجرا اثبات‌نشده (LCK-17..19) |
| C-50 | Publication هیچ lock روی Scope/User/`catalog_security` نمی‌گیرد | **سورس** |
| C-51 | guardهای Transfer (0039/0041) Category→Product→Transfer→Assignment(SHARE)→User(SHARE) قفل می‌کنند | **سورس**؛ اجرا اثبات‌نشده (LCK-20) |
| C-52 | ناهمگونی User/Assignment بین Transfer و bootstrap/stores (G-17d) فقط با `FOR UPDATE` روی User چرخه می‌سازد | **مستند** (تحلیل)؛ اثبات‌نشده |
| C-53 | تابع guard history جاری = تعریف 0039؛ شاخهٔ INITIAL فقط `SELECT` ساده | **سورس** |
| C-54 | انتقال موقت مالکیت به `pinmarket_owner` شکاف است و حذف شد؛ تکامل فقط با Installer، مالک همیشه writer | **مستند** (تصمیم طراحی)؛ اثبات‌نشده (MIG-07/12/13) |
| C-55 | `CREATE OR REPLACE ... SECURITY DEFINER SET search_path` در یک دستور هیچ لحظهٔ INVOKER نمی‌سازد و مالک/ACL را حفظ می‌کند | **مستند** (رفتار PostgreSQL)؛ **اثبات‌نشده** (MIG-07) |
| C-56 | ستون‌های NOT NULL بدون default در `catalog_product` فقط `created_at` و `lifecycle_status`؛ `category_id` با CHECK الزامی | **سورس** (migrationها)؛ حذف default توسط Django و وضعیت واقعی DB **اثبات‌نشده** (TRG-06d) |
| C-57 | مدل نقش F1 با شاخهٔ TRANSFER guardهای 0039/0041 (`current_user = مالک جدول`) ناسازگار است (F2) | **سورس**؛ G-27 |

**جمع‌بندی صریح:** هیچ ادعایی روی «schema واقعی + envelope v1 + pgsodium + نقش‌های واقعی + adapter واقعی» اثبات نشده است؛ هیچ تستی در این مرحله اجرا نشد.

## ۱۶. تصمیم‌های باز و پیشنهادها

**تصمیم‌های بسته‌شده توسط معمار:** D-F1-5..9 (نسخه ۳)، **D-F1-10 (RP-2)**، **D-F1-12 (`key_audit_log` پذیرفته مشروط به §۸.۴)**.

**D-F1-13 — تابع trigger: فقط صفات یا بازنویسی بدنه** [پیشنهاد؛ قطعی نیست؛ وابسته به اجرا]
- پیشنهاد: Installer فقط صفات/مالک/ACL را روی تعریف جاری (0038 برای trigger، 0039 برای guard) اعمال کند؛ بدنه دست‌نخورده (hash = migration).
- پیامد امنیتی: بدنه نام‌ها را بدون schema حل می‌کند؛ صحت آن به `search_path = pg_catalog, public, pg_temp` و نبود shadowing در `public` تکیه دارد (assert Installer؛ اتصال Django با `search_path=public` [سورس: `settings.py:136`]). جایگزین بازنویسی با نام کامل است ولی دو منبع حقیقت می‌سازد. تکامل بعدی بدنه فقط با Installer (§۱۰.۴).
- وابسته به: TRG-02/TRG-04/MIG-02.

**D-F1-14 — preflight قفل‌دار یا فقط‌خواندنی** [پیشنهاد؛ قطعی نیست]
- پیشنهاد: حفظ preflight قفل‌دار (ترتیبش مطابق GLO است [سورس]).
- پیامد امنیتی: TOCTOU حذف می‌شود؛ هزینه: نگه‌داشتن R1..R10 در طول امضای Python (کنترل: `lock_timeout`، `idle_in_transaction_session_timeout`، LCK-11/14). جایگزین فقط‌خواندنی: ترتیب GLO تغییر نمی‌کند ولی `scope_mismatch` واقعی می‌شود.
- وابسته به اندازه‌گیری LCK-14.

**D-F1-15 — Migration/Installer و Drift** [پیشنهاد؛ نیازمند تأیید]
- **اصلاح در بازبینی ۴.۱:** «انتقال موقت مالکیت به `pinmarket_owner` (حالت B قبلی)» **حذف شد**. جایگزین: تکامل تابع فقط با نسخهٔ جدید Installer؛ مالک همیشه writer؛ migrationها حق لمس توابع محافظت‌شده را ندارند (دروازهٔ ایستا).
- پیامد امنیتی: بدون پنجرهٔ privilege بالا؛ بدون توقف ساخت Product؛ هزینه: فرایند انتشار Installer همراه هر تغییر تابع و نیاز به هماهنگی expand/contract.

**D-F1-23 — هم‌ترازی P3 با GLO** [قرارداد CL-1..CL-7 در §۱۱.۸ تعریف شد؛ **پیاده‌سازی کد = I-1، گیت پیش از پرچم**؛ تأیید معمار لازم]

**تصمیم‌های تازهٔ باز**
| ID | موضوع | پیش‌فرض این سند |
|---|---|---|
| D-F1-11 | نام/مالک حساب `pinmarket_key_operator`؛ dual control | یک اپراتور؛ بدون dual control |
| D-F1-16 | ارزیابی KMS/Signer مستقل؛ gate Secret Management | مرحلهٔ بعد |
| D-F1-17 | Archive/Partitioning ledger | مرحلهٔ مستقل |
| D-F1-18 | فایل Gap Analysis مستقل F1 | در همین سند |
| D-F1-20 | دسترسی خواندن `key_audit_log` | فقط ops |
| D-F1-21 | Replay: مجوز روی Category هدف ثبت‌شده یا Category فعلی Product | Category ثبت‌شده |
| D-F1-22 | مقدار `lock_timeout`/`idle_in_transaction_session_timeout` | بعد از LCK-14 |
| D-F1-24 | ممیزی ترتیب lock `attribute_values/media/gtin/relationships/variant_packages/brands` و مسیرهای F2 (Lock Graph audit) | پیش از F2 |
| D-F1-25 | ممنوع‌کردن self-revoke؟ | مجاز (با CL-1/2) |
| D-F1-26 | هماهنگی مدل نقش F1 با guardهای Transfer (G-27) و ترتیب User/Assignment در guardها (G-17d) | در طراحی F2 |

## ۱۷. محدودهٔ این مرحله
فقط همین سند ویرایش شد. هیچ کد، migration، SQL/Installer، نقش/grant/ownership/privilege، Feature Flag، تغییر Runtime، commit یا push انجام نشده است. هیچ تستی اجرا نشد. گزاره‌های «سورس» از خواندن فایل‌ها (در بازبینی ۴.۱: `authorization.py` کامل مسیر scope/grant/revoke/permission، `publication.py` (`create/publish`، `_validate_dependencies`، `_ordered_revisions`)، `review.py`، `lifecycle.py`، `revisions.py`، `category_transfer.py`، `bootstrap_catalog_admin.py`، migrationهای 0001/0027/0029/0036/0037/0038/0039/0041، `settings.py`، proofهای SQL) و گزاره‌های «اثبات‌شده-proof» از نتایج CI ثبت‌شده در گزارش baseline‌اند و دوباره اجرا نشدند.

## ۱۸. وضعیت Design Freeze (بازبینی ۴.۱)

| موضوع | وضعیت |
|---|---|
| G-17b | **Closed (طراحی)** — Deadlock ممکن بود؛ قرارداد CL-1..CL-7؛ اجرای کد P3 = I-1 (گیت پیش از پرچم) |
| Publication | **Compatible** (با GLO؛ تنها چرخه از P3 است) |
| G-19 | **Closed (طراحی)** — انتقال مالکیت حذف؛ Installer-owned evolution |
| G-25 | **Closed (طراحی)** — فقط `created_at` و `lifecycle_status` (+ CHECK `category_id`)؛ اثبات اجرایی باز |
| Critical design gaps | **0** |
| High design gaps | **0** |
| F1 Design Freeze | **YES — READY FOR DESIGN FREEZE** |

شرط‌های همراه Freeze (نه Gap طراحی): تأیید معمار برای پیش‌فرض‌های D-F1-13، D-F1-14، D-F1-15، D-F1-21، D-F1-22، D-F1-23، D-F1-25؛ Gapهای Implementation/Proof در §۱۴ برای مرحلهٔ Provisioning/CI ثبت شده‌اند (Critical: G-01، G-02، G-16؛ High: G-03..G-07، G-17، G-17b، G-19).
