> **Snapshot note:** this is the Phase 0 report as delivered in chat, kept unchanged below. Its status statements ("no code changed", "branch not created", "no tests run") describe the moment it was written. For current status see `README_GEO.md`; for decisions see `GEO_DECISION_RECORD_v1.md`.

# PinMarket — زیرسیستم جغرافیایی: گزارش Phase 0 (Audit & Architecture) — v1

**وضعیت:** پیشنهاد معماری؛ هیچ کد، Migration یا دیتابیسی تغییر نکرده است.
**مبنای بررسی:** سورس و مستندات پیوست‌شده در همین گفتگو (snapshot). تست یا دستوری اجرا نشده است.
**شاخه پیشنهادی:** `feature/location-postgis` (هنوز ساخته نشده؛ پایه آن در بخش ۰ سؤال شده است)

---

## ۰. مغایرت‌هایی که باید پیش از شروع روشن شوند

1. **مخزن/شاخه پایه.** در پرامپت: `reza-bagheri66/PinMarket` و شاخه `backup/pre-permission-audit-20261114`. فایل‌های پیوست از مخزن `PM` و شاخه `architecture/reconciliation-v3.2` هستند (در `settings.py` اپ‌های `catalog`، `measurement`، `media_assets` ثبت شده‌اند). شاخه‌ی ایزوله `PM` را مبنا گرفتم، چون Migrationها و تست‌های جدیدتر در آن هستند. باید تأیید شود پایه‌ی `feature/location-postgis` کدام شاخه باشد.
2. **نسخه اسناد.** پرامپت `Technical-Baseline` نسخه 2.0 را ذکر کرده؛ نسخه‌ی پیوست 3.0 است. `DECISION_LOG_EN_final.md` می‌گوید شناسه آزاد بعدی DM-065 است، ولی `ARCHITECTURE_RECONCILIATION_v3.2.md` تا DM-077 را مصرف کرده است. شناسه‌های تصمیم‌های جغرافیایی را از **DM-078** به بعد پیشنهاد می‌کنم.
3. **محیط توسعه.** PostGIS به GDAL/GEOS/PROJ در سیستم‌عامل و `CREATE EXTENSION` (نیازمند superuser) نیاز دارد. محیط محلی کاربر باید در Phase 1 با یک Spike بررسی شود (بخش ۹).

---

## ۱. معماری فعلی (بر اساس کد واقعی)

### ۱.۱ داده
| موجودیت | فیلد | یادداشت |
|---|---|---|
| `Store` | `latitude`, `longitude` — `DecimalField(9,6)`، nullable | فروشگاه‌های قدیمی بدون مختصات مجازند. فروشگاه جدید باید مختصات داشته باشد (فرم و `create_store`) |
| `UserAddress` | همان دو فیلد، nullable، اختیاری | |
| `Order` | همان دو فیلد، nullable | نقطه تحویل؛ **Snapshot تاریخی**، نه داده زنده |
| session | `active_location = {lat,lng,label,source}` | GPS و نقطه نقشه فقط در سشن می‌ماند |
| `StoreEditRequest.changes` | JSON شامل `latitude`/`longitude` به‌صورت رشته | تغییر موقعیت فروشگاه **نیاز به تأیید ادمین** دارد (`review_services.py`) |

### ۱.۲ منطق
- `common/geo.py`: `haversine_km`، `in_iran` (جعبه 24–40°N و 43–64°E)، `format_distance`. ثابت `EARTH_RADIUS_KM = 6371.0088`.
- `stores/location.py`: انتخاب موقعیت فعال و `rank_stores()`. این تابع **تمام فروشگاه‌ها را در حافظه** می‌گیرد و در پایتون مرتب می‌کند: `(not is_open_now, out_of_range, distance is None, distance, name)`.
- `stores/location_views.py`: `store_map`، `nearby_json` (فیلتر bbox در DB، رتبه‌بندی در پایتون، سقف 300 بعد از رتبه‌بندی)، `set_location`، `clear_location`.
- `stores/delivery.py`: `compute_delivery()` با Haversine برای فاصله، `out_of_range`، `needs_location`، `far` و هزینه (`پایه + km×فاصله`، رُند به بالا تا 500).
- فرانت: `templates/common/_geo_js.html` (Leaflet، کامپوننت `.fm-geo-field`)، `store_map.html`، `_location_bar.html`، `store_register.html` (نسخه‌ی جداگانه و تکراری منطق نقشه).

### ۱.۳ یافته‌های Audit (به ترتیب اهمیت)
| # | یافته | شدت |
|---|---|---|
| G1 | **N+1:** `rank_stores` در کلید مرتب‌سازی `s.is_open_now` را صدا می‌زند و `_weekly_schedule()` برای هر فروشگاه `weekly_hours.all()` را دوباره Query می‌کند (کلاً بدون prefetch). همین در `cart` و قالب‌ها هم تکرار می‌شود (RISK-06 در Decision Log) | بالا |
| G2 | **چند منبع حقیقت برای محدوده ایران:** `common/geo.py`، `StoreRegisterForm.clean`، `stores/services.create_store`، `review_services._validate_and_normalize`، و دو کپی جاوااسکریپت (`_geo_js.html`، `store_register.html`) | متوسط |
| G3 | `store_list` همه‌ی فروشگاه‌های فعال را بدون صفحه‌بندی لود و رتبه‌بندی می‌کند؛ `nearby_json` سقف 300 دارد اما مرتب‌سازی پایتونی روی کل مجموعه‌ی bbox است | متوسط |
| G4 | `in_iran` یک مستطیل تقریبی است (بخش‌هایی از عراق، ترکیه، افغانستان، ترکمنستان و دریای خزر را هم می‌پذیرد) | کم (مستندسازی؛ مرز دقیق در Phase 6) |
| G5 | `nearby_json` برای ناشناس‌ها باز است و Rate limit ندارد؛ `parse_radius` تا 200km می‌پذیرد در حالی که UI فقط 1–10 دارد | کم |
| G6 | منطق نقشه (ساخت Leaflet، tile layer، `inIran`) در `store_register.html` از `_geo_js.html` جدا و تکراری است | کم |
| G7 | دو منطق «باز بودن» (property روی مدل با `weekly_hours`، و قاعده‌ی قدیمی `opening_time`) هنوز هم‌زیستی دارند؛ مستقیماً مربوط به ترتیب‌دهی است | اطلاعاتی |

نکته‌ی مثبت: نقاط مرتبط با XSS (Popup با `textContent`)، open-redirect در `_go_back`، و POST+CSRF برای تغییر موقعیت درست پیاده‌شده‌اند. باید حفظ شوند.

---

## ۲. معماری پیشنهادی

### ۲.۱ اصل‌های طراحی
1. **ساختار فعلی کافی است؛ اپ جدید ساخته نمی‌شود.** منطق خالص در `common/`، منطق وابسته به مدل در `stores/`.
2. **یک منبع حقیقت برای مختصات.** پیشنهاد در بخش ۳.
3. **PostGIS برای انتخاب، فیلتر، ترتیب‌دهی و Index؛ پایتون خالص برای فرمول‌های تجاری** (هزینه ارسال، `out_of_range` روی ردیف‌های نهایی). دلیل: قاعده‌ی هزینه‌ی ارسال تصمیم تجاری تأییدشده است و نباید با تغییر موتور محاسبه جابه‌جا شود.
4. **Orderها Decimal می‌مانند.** `Order.latitude/longitude` Snapshot تاریخی است (طبق `IMMUTABLE_ORDER_HISTORY...`) و به PostGIS تبدیل نمی‌شود.
5. **سرویس کاشی و سرویس مسیریابی دو وابستگی مستقل‌اند.**

### ۲.۲ ماژول‌ها و مسئولیت‌ها
```
common/geo.py            ← توابع خالص بدون Django: مرز، Haversine، فرمت، normalize مختصات
        │                   (تنها منبع حقیقت برای IRAN_BOUNDS؛ به JS از طریق context پاس می‌شود)
        ▼
stores/spatial.py (جدید) ← Selectorهای PostGIS: nearby_stores(point, radius, bbox, category, limit)
        │                   فقط QuerySet برمی‌گرداند؛ بدون HTTP و بدون session
        ▼
stores/location.py       ← موقعیت فعال (session/آدرس پیش‌فرض) + رتبه‌بندی نهایی روی مجموعه‌ی کراندار
stores/delivery.py       ← بدون تغییر قانون؛ فقط استفاده از تابع مشترک فاصله
stores/location_views.py ← لایه‌ی نازک HTTP/API؛ اعتبارسنجی پارامتر
common/routing.py (بعداً)← Protocol `RoutingProvider` (route → distance_m, duration_s, geometry)
```

```
Store ──(lat,lng Decimal: منبع حقیقت)──► location (generated geography(Point,4326)) + GiST
UserAddress ──همین الگو──► location + GiST   (برای تطبیق آینده؛ اولویت کمتر)
Order ── فقط Decimal (Snapshot)
[آینده] Province ◄── City ◄── Neighborhood   (MultiPolygon/geography + GiST)
Store ──► city (نتیجه‌ی point-in-polygon؛ نه ورودی متنی)
```

### ۲.۳ طراحی رتبه‌بندی با PostGIS (نکته‌ی کلیدی)
قاعده‌ی فعلی «بازها اول، بعد داخل محدوده‌ی ارسال، بعد نزدیک‌تر» شامل «باز بودن» است که از برنامه هفتگی (دو شیفت، عبور از نیمه‌شب، منطقه زمانی تهران) محاسبه می‌شود و تبدیل آن به SQL پیچیده و پرریسک است. پیشنهاد دو مرحله‌ای:

1. **SQL:** فروشگاه‌های فعال دارای مختصات داخل شعاع/bbox با ترتیب فاصله، و سقف `N` (پیش‌فرض 300)، همراه `Prefetch('weekly_hours')`.
2. **پایتون:** `is_open_now`، `out_of_range` و مرتب‌سازی نهایی با همان کلید فعلی، فقط روی همین مجموعه‌ی کراندار؛ سپس صفحه‌بندی.

معایب: اگر فروشگاه باز و دور از `N` نزدیک‌تر بسته‌ها بیرون بماند، رتبه‌ی دقیق با حالت فعلی (که روی همه‌ی فروشگاه‌ها کار می‌کند) فرق می‌کند. در مقیاس فعلی (۷ فروشگاه) و حتی چند هزار فروشگاه شهری بی‌اثر است؛ برای مقیاس بزرگ در Phase 8 می‌توان «باز بودن» را به‌صورت جدول/ستون محاسبه‌شده‌ی دوره‌ای به SQL برد. **این یک تغییر رفتاری بالقوه است و به تأیید شما نیاز دارد** (بخش ۸، تصمیم D3).

---

## ۳. مدل ذخیره‌سازی مختصات (Store و UserAddress)

### گزینه‌ها
| گزینه | مزیت | عیب |
|---|---|---|
| **A. `GeneratedField` پایگاه‌داده (پیشنهادی):** `lat/lng` Decimal منبع حقیقت؛ `location = ST_SetSRID(ST_MakePoint(lng, lat), 4326)::geography` به‌صورت stored generated column | **غیرممکن بودن ناسازگاری**؛ فرم‌ها، `StoreEditRequest`، `create_store`، `review_services` و JS بدون تغییر کار می‌کنند؛ Backfill خودکار | وابسته به پشتیبانی `GeneratedField` از خروجی GIS در Django 6.1/PostGIS (باید در Spike تأیید شود)؛ نوشتن مستقیم روی `location` ممکن نیست |
| B. `PointField` منبع حقیقت، حذف `lat/lng` | معماری «خالص» | باید همه‌ی فرم‌ها، `StoreEditRequest.changes`، JS، سرویس‌ها و تست‌ها (از جمله تست‌های همکار) تغییر کنند؛ Migration خطرناک‌تر |
| C. دو فیلد مستقل با همگام‌سازی در `save()` | ساده | دقیقاً همان «دو منبع حقیقت» که ممنوع شده؛ `bulk`/`update()` آن را می‌شکند |
| D. همگام‌سازی با Trigger PostgreSQL | سازگار با ORM bulk | پیچیدگی عملیاتی؛ بدیل A اگر Generated Field عملی نبود |

**پیشنهاد:** A؛ و اگر Spike نشان داد ناممکن است، D. بعد از پایدار شدن، حذف فیلدهای Decimal فقط با تصمیم جداگانه (Contract phase).

### Geography یا Geometry؟
| | `geography(Point,4326)` | `geometry(Point,4326)` |
|---|---|---|
| فاصله | متر، کروی/بیضوی، مستقیم | واحد درجه؛ برای متر باید cast یا تبدیل مسقط شود |
| `ST_DWithin` + GiST | پشتیبانی کامل | روی درجه سریع‌تر، ولی نتیجه‌ی متریک نیست |
| Django | فقط زیرمجموعه‌ای از lookupها (باید در Spike تأیید شود: `dwithin`، `distance_*`، bbox/`intersects`) | همه‌ی lookupها |
| مناسبت | **نیاز ما (شعاع‌های متری شهری و کشوری)** | وقتی lookup خاصی لازم باشد |

**پیشنهاد:** `geography` برای `Store.location`. اگر bbox روی geography در Django دردسر داشت، `ST_MakeEnvelope` با `RawSQL`/`Func` یا یک Index روی cast هندسه.

### هم‌خوانی فاصله با فرمول فعلی
`ST_Distance(..., use_spheroid=false)` از شعاع کره‌ی میانگین (≈6371008.77 m) استفاده می‌کند که تقریباً برابر `EARTH_RADIUS_KM=6371.0088` است. حالت پیش‌فرض بیضوی تا حدود ~0.3٪ فرق دارد و می‌تواند هزینه‌ی رُندشده‌ی پیک را تغییر دهد. بنابراین:
- هزینه ارسال و `out_of_range` نهایی با **Haversine پایتون** می‌ماند (و روی `VendorOrder.delivery_fee` ثبت می‌شود).
- PostGIS فقط برای انتخاب/ترتیب. در تست، **تست توافق** (Haversine در برابر PostGIS) با تلورانس مشخص نوشته می‌شود.
- هر تغییر قانون هزینه (مثلاً مسافت جاده‌ای) = تصمیم تجاری جدا.

---

## ۴. برنامه‌ی Migration
| # | اپ | کار | بازگشت‌پذیر |
|---|---|---|---|
| M1 | stores (یا `common`/`stores`) | `CreateExtension('postgis')` (`django.contrib.postgres`/`gis` operation) | بله (DROP EXTENSION فقط اگر وابستگی نباشد) |
| M2 | stores | `Store.location` (Generated, nullable) + GiST | بله |
| M3 | accounts | `UserAddress.location` (همان الگو) + GiST | بله |
| M4 | tests | بررسی: تعداد Store با lat/lng و location غیرتهی برابر است؛ ترتیب (lng,lat) صحیح؛ ردیف‌های بدون مختصات `NULL` می‌مانند | — |
| M5 (آینده) | stores | `Province/City/Neighborhood` + ارتباط | — |

اصول: Expand-only؛ فیلدهای فعلی دست‌نخورده؛ هیچ Backfill دستی؛ Migration از روی دیتابیس بازیابی‌شده با داده‌ی فعلی (۷ فروشگاه) روی کلون یک‌بارمصرف تست شود؛ `CREATE EXTENSION` نیاز به نقش مجاز دارد، یعنی با هویت Migration نه هویت Runtime (هماهنگ با `POSTGRES_RUNTIME_PRIVILEGE_BOUNDARY_DESIGN_v1.md`).

---

## ۵. معماری سرویس فاصله و مسیریابی

- **فاصله‌ی مستقیم:** یک تابع خالص (`common/geo.py`) برای هزینه/ارسال؛ Selectorهای PostGIS برای جستجو. هر دو با تست توافق.
- **مسیریابی (آینده، Phase 7):** فقط Interface:
  `RoutingProvider.route(origin, dest) -> RouteResult(distance_m, duration_s, geometry|None)` با `NullProvider` پیش‌فرض و کش اختیاری. بدون اتصال به سرویس خارجی.

| موتور | نکات (نیازمند راستی‌آزمایی در Spike زیرساخت) |
|---|---|
| OSRM | بسیار سریع، پروفایل‌های ثابت، نیازمند پیش‌پردازش داده‌ی OSM (برای ایران چند ده GB موقت RAM/دیسک)، بدون ترافیک زنده |
| Valhalla | Costing پویا، tiles، حافظه‌ی کمتر در اجرا، پشتیبانی Matrix/Isochrone؛ تنظیم پیچیده‌تر |
| GraphHopper | مدل‌های سفارشی قوی، Java؛ برخی قابلیت‌ها فقط نسخه‌ی تجاری |

سرور عمومی/Demo هیچ‌کدام برای تولید مناسب نیست. کیفیت داده‌ی OSM ایران (خیابان‌های یک‌طرفه، محدودیت‌ها) باید روی چند مسیر واقعی سنجیده شود. نتیجه فقط به‌عنوان تصمیم پیشنهادی ثبت می‌شود (Phase 7).

---

## ۶. API و فرانت
- **حفظ سازگاری `/api/nearby/`:** کلیدهای فعلی (`center`, `count`, `stores[...]`) بدون تغییر؛ فیلدهای جدید فقط افزوده شوند.
- اعتبارسنجی پارامتر با تابع مشترک؛ `r` محدود به بازه‌ی تعریف‌شده؛ bbox باید `south<north` و اندازه‌ی محدود داشته باشد؛ Rate limit سبک (Phase 8).
- Leaflet می‌ماند. `_geo_js.html` تنها محل منطق نقشه می‌شود و `store_register.html` به آن مهاجرت می‌کند (کاهش تکرار).
- `moveend` فعلی با debounce 350ms است؛ افزودن `AbortController` برای لغو درخواست‌های قبلی و عدم بازسازی Markerهای بدون تغییر.
- RTL، موبایل، حریم GPS (فقط سشن) حفظ شود.

---

## ۷. تست و CI
- همه‌ی تست‌های جغرافیایی روی **PostgreSQL+PostGIS واقعی** (نه SQLite).
- موارد: مختصات مرزی ایران، `lat/lng` برعکس، `NULL`، فاصله‌ی صفر، شعاع/bbox، فروشگاه غیرفعال، تطابق `ST` با Haversine (تلورانس)، سازگاری Migration از داده‌ی قدیمی، `assertNumQueries` برای رتبه‌بندی، EXPLAIN (استفاده از GiST در حجم بالا با داده‌ی مصنوعی ≥100k)، عدم افشای PII در API.
- CI: GitHub Actions با سرویس `postgis/postgis` و نصب `libgdal-dev` (در پیوست‌ها `.github/workflows` دیده نشد؛ باید بررسی شود در مخزن موجود است یا خیر). تست‌های موجود `orders/tests.py` و `stores/tests.py` باید بدون تغییر رفتار سبز بمانند (به‌جز خطاهای قدیمی شناخته‌شده).

---

## ۸. تصمیم‌هایی که تأیید شما لازم دارند
| ID | تصمیم | پیشنهاد |
|---|---|---|
| D1 | پایه‌ی شاخه (PM/`architecture/reconciliation-v3.2` یا PinMarket/`backup/...`) | PM |
| D2 | منبع حقیقت مختصات: Generated column (A) | A، با Spike و fallback D |
| D3 | رتبه‌بندی دو مرحله‌ای با سقف N | بله، با مستندسازی تفاوت |
| D4 | Geography به‌جای Geometry | Geography |
| D5 | افزودن `django.contrib.gis` و تغییر `ENGINE` در `settings.py` (فایل مشترک) | بله، در PR جداگانه‌ی کوچک |
| D6 | دیتاست مرز استان/شهر | **هنوز انتخاب نمی‌شود**. GADM مجوز غیرتجاری دارد؛ OSM مجوز ODbL (الزام ذکر منبع و قواعد پایگاه‌داده‌ی مشتق)؛ منابع رسمی ایران مجوزشان نامشخص است |

بدون تأیید **تغییر نمی‌کنند:** قانون هزینه‌ی ارسال، سرویس خارجی/پولی، دیتاست بزرگ، حذف فیلدهای Decimal.

---

## ۹. نقشه‌ی راه و PRهای کوچک
| PR | محتوا | Migration | فایل‌های اصلی |
|---|---|---|---|
| PR-0 | این سند + ثبت DM-078… | — | docs |
| PR-1 | یکپارچه‌سازی اعتبارسنجی مختصات (یک `IRAN_BOUNDS`، JS از context) | — | `common/geo.py`، `stores/forms.py`، `stores/services.py`، `stores/review_services.py`، `_geo_js.html`، `store_register.html` |
| PR-2 | رفع N+1: `prefetch_related('weekly_hours')` در رتبه‌بندی + تست `assertNumQueries` | — | `stores/location.py`، `stores/location_views.py`، `stores/views.py` |
| PR-3 | PostGIS Foundation: Spike محیط، `ENGINE`، `INSTALLED_APPS`، `CreateExtension`، CI | M1 | `FreshMarket/settings.py`، `.github/workflows/*`، README |
| PR-4 | `Store.location` + GiST + تست توافق | M2 | `stores/models.py`، migration |
| PR-5 | `UserAddress.location` | M3 | `accounts/models.py`، migration |
| PR-6 | Selectorهای مکانی `stores/spatial.py` و اتصال `store_list`/`nearby_json` | — | `stores/spatial.py`، `stores/location.py`، `stores/views.py`، `location_views.py` |
| PR-7 | API: اعتبارسنجی، محدودیت‌ها، سازگاری عقب‌رو | — | `location_views.py`، تست |
| PR-8 | فرانت: AbortController، یکپارچه‌سازی منطق نقشه | — | `_geo_js.html`، `store_map.html`، `store_register.html` |
| PR-9..10 | موجودیت جغرافیایی، Interface مسیریابی، عملکرد/امنیت | آینده | — |

PR-1 و PR-2 مستقل از PostGIS هستند و بی‌ریسک‌ترین شروع محسوب می‌شوند.

## ۱۰. ریسک تداخل با توسعه‌ی موازی محصولات
- **settings.py:** هر دو شاخه آن را تغییر می‌دهند (فهرست اپ‌ها، ENGINE). هر PR فقط خطوط لازم را عوض کند و پیش از ادغام Rebase شود.
- **stores/models.py و migrationهای `stores`:** افزودن `Store.location` با شماره‌ی Migration هم‌زمان با همکار تداخل پیدا می‌کند؛ پیش از ادغام Migration Graph هر دو شاخه (`showmigrations --plan`، `makemigrations --check`) بررسی و شماره/وابستگی اصلاح شود. معماری هدف (Commerce `StoreProduct`) در اپ جدید `commerce` است، پس تداخل مدل کم است.
- `orders/tests.py` تست‌های جغرافیایی را هم دارد؛ تست‌های جدید در فایل‌های مجزا (`stores/test_geo_*.py`) نوشته شوند.
- **GDAL** به همه‌ی توسعه‌دهنده‌ها و CI تحمیل می‌شود؛ باید پیش از PR-3 هماهنگ شود.

## ۱۱. وضعیت صادقانه
| مورد | وضعیت |
|---|---|
| Audit سورس پیوست | انجام‌شده (از روی متن فایل‌ها) |
| اجرای تست/مهاجرت/Spike PostGIS | **انجام نشده** |
| معماری و PRهای بالا | پیشنهادی |
