import datetime as dt

from django.conf import settings
from django.contrib.postgres.indexes import GistIndex
from django.db import models
from django.utils import timezone
from .storage import get_private_pending_logo_storage
from common.jalali import format_money, to_persian_digits
from common.spatial import generated_geography_point, validate_coordinate_pair

MAX_STORE_CATEGORIES = 4

class StoreCategory(models.Model):
    name = models.CharField(max_length=100, verbose_name="نام صنف")
    slug = models.SlugField(
        unique=True,
        allow_unicode=True,
        verbose_name="شناسه یکتا",
    )
    is_active = models.BooleanField(default=True, verbose_name="فعال")
    sort_order = models.PositiveIntegerField(
        default=0,
        verbose_name="ترتیب نمایش",
    )

    class Meta:
        verbose_name = "صنف فروشگاه"
        verbose_name_plural = "صنف‌های فروشگاه"
        ordering = ["sort_order", "name"]
        indexes = [
            models.Index(
                fields=["is_active", "sort_order"],
                name="storecat_active_sort_idx",
            ),
        ]

    def __str__(self):
        return self.name


class Vendor(models.Model):
    user = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="vendor",
        verbose_name="کاربر",
    )
    name = models.CharField(
        max_length=200,
        verbose_name="نام کسب‌وکار",
    )
    is_active = models.BooleanField(
        default=False,
        verbose_name="فعال",
    )
    created_at = models.DateTimeField(
        auto_now_add=True,
        verbose_name="تاریخ ثبت",
    )

    class Meta:
        verbose_name = "فروشنده"
        verbose_name_plural = "فروشندگان"

    def __str__(self):
        return self.user.get_full_name() or self.user.mobile


class Store(models.Model):
  # فروشنده/کسب‌وکار صاحب فروشگاه
  vendor = models.ForeignKey(
    "Vendor",
    on_delete=models.PROTECT,
    related_name="stores",
    verbose_name="فروشنده",
  )
  categories = models.ManyToManyField(
      "StoreCategory",
      blank=True,
      related_name="stores",
      verbose_name="صنف‌ها",
  )
  primary_category = models.ForeignKey(
      "StoreCategory",
      on_delete=models.SET_NULL,
      null=True,
      blank=True,
      related_name="primary_stores",
      verbose_name="صنف اصلی",
  )

  # اطلاعات اصلی فروشگاه
  name = models.CharField(max_length=200, verbose_name="نام فروشگاه")
  slug = models.SlugField(unique=True, verbose_name="شناسه یکتا (Slug)")
  neighborhood = models.CharField(max_length=100, verbose_name="محله")
  address = models.TextField(verbose_name="آدرس دقیق")
  phone_number = models.CharField(max_length=15, verbose_name="شماره تماس")

  is_active = models.BooleanField(
      default=False, verbose_name="تایید شده توسط ادمین"
  )  # این فیلد برای تایید فروشگاه است

  # تصاویر و وضعیت‌ها
  logo = models.ImageField(
      upload_to="stores/logos/",
      blank=True,
      null=True,
      verbose_name="لوگوی فروشگاه",
  )
  is_open = models.BooleanField(default=True, verbose_name="وضعیت (باز / بسته)")

  # ساعت کاری روزانه (اگر خالی باشد یعنی ۲۴ ساعته). ساعت بسته‌شدن می‌تواند بعد از نیمه‌شب باشد (مثلاً ۱۸:۰۰ تا ۰۲:۰۰)
  opening_time = models.TimeField(null=True, blank=True, verbose_name="ساعت بازگشایی")
  closing_time = models.TimeField(null=True, blank=True, verbose_name="ساعت بسته شدن")
  # شیفت دوم (اختیاری)؛ مثلاً ۰۸–۱۳ و ۱۶–۲۲ برای فروشگاهی که ظهر تعطیل می‌کند
  opening_time2 = models.TimeField(null=True, blank=True, verbose_name="ساعت بازگشایی شیفت دوم")
  closing_time2 = models.TimeField(null=True, blank=True, verbose_name="ساعت بسته شدن شیفت دوم")

  # ---- تنظیمات ارسال (پیک) ----
  DELIVERY_FREE = 'free'
  DELIVERY_PAID = 'paid'
  DELIVERY_MODE_CHOICES = [
      (DELIVERY_FREE, 'ارسال رایگان برای همه‌ی سفارش‌ها'),
      (DELIVERY_PAID, 'ارسال با هزینه (پیک)'),
  ]
  # «رایگان» فقط وقتی نمایش داده می‌شود که فروشنده همین را صراحتاً انتخاب کرده باشد
  delivery_mode = models.CharField(
      max_length=10, choices=DELIVERY_MODE_CHOICES, default=DELIVERY_FREE, verbose_name="نوع ارسال"
  )
  # شعاع ارسال به کیلومتر؛ خالی = بدون محدودیت
  delivery_radius_km = models.DecimalField(
      max_digits=4, decimal_places=1, null=True, blank=True, verbose_name="شعاع ارسال (کیلومتر)"
  )
  delivery_base_fee = models.DecimalField(
      max_digits=10, decimal_places=0, default=0, verbose_name="هزینه‌ی پایه‌ی ارسال (تومان)"
  )
  delivery_fee_per_km = models.DecimalField(
      max_digits=10, decimal_places=0, default=0, verbose_name="هزینه‌ی هر کیلومتر (تومان)"
  )
  # خالی = ارسال رایگان ندارد
  free_delivery_threshold = models.DecimalField(
      max_digits=10, decimal_places=0, null=True, blank=True, verbose_name="ارسال رایگان برای خرید بالاتر از (تومان)"
  )

  # nullable فقط برای سازگاری با رکوردهای قدیمی؛ مسیر ایجاد فروشگاه مختصات را اجباری می‌کند.
  latitude = models.DecimalField(
      max_digits=9, decimal_places=6, null=True, blank=True, verbose_name="عرض جغرافیایی"
  )
  longitude = models.DecimalField(
      max_digits=9, decimal_places=6, null=True, blank=True, verbose_name="طول جغرافیایی"
  )
  # مشتق‌شده از latitude/longitude (فقط‌خواندنی)؛ برای جست‌وجوی مکانی با PostGIS.
  location = generated_geography_point("longitude", "latitude")

  # شرایط خرید و ارسال
  min_order_amount = models.DecimalField(
      max_digits=10,
      decimal_places=0,
      default=0,
      verbose_name="حداقل مبلغ سفارش (تومان)",
  )

  # تاریخ ایجاد
  created_at = models.DateTimeField(auto_now_add=True, verbose_name="تاریخ ثبت")



  class Meta:  # <--- این بخش اضافه شد تا نام انگلیسی Store در پنل ادمین فارسی شود
    verbose_name = "فروشگاه"
    verbose_name_plural = "فروشگاه‌ها"
    indexes = [GistIndex(fields=["location"], name="stores_store_location_gist")]

  def clean(self):
    super().clean()
    validate_coordinate_pair(self.latitude, self.longitude)

  def __str__(self):
    return f"{self.name} ({self.neighborhood})"

  # ---------- ساعت کاری ----------
  @property
  def shifts(self):
    """شیفت‌های معتبر قدیمی؛ برای سازگاری تا پایان مهاجرت."""
    result = []
    for opening, closing in (
        (self.opening_time, self.closing_time),
        (self.opening_time2, self.closing_time2),
    ):
      if opening is not None and closing is not None and opening != closing:
        result.append((opening, closing))
    return result

  @property
  def has_hours(self):
    return bool(self.shifts)

  def _weekly_schedule(self):
    """برنامه هفتگی فقط وقتی معتبر است که هر هفت روز ثبت شده باشند."""
    rows = list(self.weekly_hours.all())
    if len(rows) != 7 or {row.day_of_week for row in rows} != set(range(7)):
      return None
    return {row.day_of_week: row for row in rows}

  @staticmethod
  def _local_datetime(value=None):
    value = value or timezone.localtime()
    if timezone.is_naive(value):
      value = timezone.make_aware(value, timezone.get_current_timezone())
    return timezone.localtime(value)

  @staticmethod
  def _weekday_index(date):
    # Python: Monday=0; برنامه فروشگاه: Saturday=0
    return (date.weekday() + 2) % 7

  def _weekly_intervals(self, date):
    """بازه‌های زمانی متعلق به روز شروع شیفت را برمی‌گرداند."""
    schedule = self._weekly_schedule()
    if schedule is None:
      return None

    row = schedule[self._weekday_index(date)]
    if row.status == StoreWeeklyHours.Status.CLOSED:
      return []
    if row.status == StoreWeeklyHours.Status.OPEN_24H:
      return [(
          dt.datetime.combine(date, dt.time.min),
          dt.datetime.combine(date + dt.timedelta(days=1), dt.time.min),
      )]

    intervals = []
    for opening, closing in (
        (row.opening_time, row.closing_time),
        (row.opening_time2, row.closing_time2),
    ):
      if opening is None or closing is None:
        continue
      start = dt.datetime.combine(date, opening)
      end_date = date + dt.timedelta(days=1) if closing < opening else date
      end = dt.datetime.combine(end_date, closing)
      intervals.append((start, end))
    return intervals

  def is_within_hours(self, now=None):
    """بررسی ساعات کاری با درنظرگرفتن روز جاری و شیفت عبوری از روز قبل."""
    current = self._local_datetime(now)
    schedule = self._weekly_schedule()

    if schedule is None:
      if not self.has_hours:
        return True
      t = current.time().replace(second=0, microsecond=0)
      for opening, closing in self.shifts:
        if opening < closing:
          if opening <= t < closing:
            return True
        elif t >= opening or t < closing:
          return True
      return False

    for start_date in (
        current.date() - dt.timedelta(days=1),
        current.date(),
    ):
      for start, end in self._weekly_intervals(start_date):
        start = timezone.make_aware(start, current.tzinfo)
        end = timezone.make_aware(end, current.tzinfo)
        if start <= current < end:
          return True
    return False

  @property
  def is_open_now(self):
    """وضعیت نهایی نمایش؛ مستقل از منطق پذیرش سفارش."""
    return self.is_open and self.is_within_hours()

  @property
  def hours_text(self):
    schedule = self._weekly_schedule()
    if schedule is None:
      if not self.has_hours:
        return "۲۴ ساعته"
      return to_persian_digits(
          " و ".join(f"{o:%H:%M} تا {c:%H:%M}" for o, c in self.shifts)
      )

    labels = ("شنبه", "یکشنبه", "دوشنبه", "سه‌شنبه", "چهارشنبه", "پنجشنبه", "جمعه")
    parts = []
    for day, label in enumerate(labels):
      row = schedule[day]
      if row.status == StoreWeeklyHours.Status.CLOSED:
        value = "تعطیل"
      elif row.status == StoreWeeklyHours.Status.OPEN_24H:
        value = "۲۴ ساعته"
      else:
        shifts = [
            f"{o:%H:%M} تا {c:%H:%M}"
            for o, c in (
                (row.opening_time, row.closing_time),
                (row.opening_time2, row.closing_time2),
            )
            if o is not None and c is not None
        ]
        value = " و ".join(shifts)
      parts.append(f"{label}: {value}")
    return to_persian_digits(" | ".join(parts))

  def next_opening_datetime(self, now=None):
    """نزدیک‌ترین زمان شروع فعالیت در هفت روز آینده."""
    current = self._local_datetime(now)
    schedule = self._weekly_schedule()

    if schedule is None:
      if not self.has_hours:
        return None
      starts = sorted(o for o, _ in self.shifts)
      for offset in range(8):
        date = current.date() + dt.timedelta(days=offset)
        for opening in starts:
          candidate = timezone.make_aware(
              dt.datetime.combine(date, opening), current.tzinfo
          )
          if candidate > current:
            return candidate
      return None

    candidates = []
    for offset in range(8):
      date = current.date() + dt.timedelta(days=offset)
      row = schedule[self._weekday_index(date)]

      if row.status == StoreWeeklyHours.Status.OPEN_24H:
        candidate = timezone.make_aware(
            dt.datetime.combine(date, dt.time.min), current.tzinfo
        )
        if candidate > current:
          candidates.append(candidate)
        continue

      if row.status != StoreWeeklyHours.Status.REGULAR:
        continue

      for opening in (row.opening_time, row.opening_time2):
        if opening is None:
          continue
        candidate = timezone.make_aware(
            dt.datetime.combine(date, opening), current.tzinfo
        )
        if candidate > current:
          candidates.append(candidate)

    return min(candidates) if candidates else None

  def next_opening_time(self, now=None):
    """ساعت شروع بعدی؛ برای سازگاری با کدهای قبلی."""
    result = self.next_opening_datetime(now)
    return result.time() if result else None

  @property
  def has_delivery_limits(self):
    """آیا ارسال این فروشگاه به فاصله بستگی دارد (شعاع یا هزینه‌ی کیلومتری)؟"""
    return bool(self.delivery_radius_km) or (self.delivery_mode == self.DELIVERY_PAID and bool(self.delivery_fee_per_km))

  @property
  def delivery_text(self):
    """خلاصه‌ی کامل شرایط ارسال (برای صفحه‌های جزئیات مثل تسویه و پنل)."""
    base, per_km = int(self.delivery_base_fee or 0), int(self.delivery_fee_per_km or 0)
    if self.delivery_mode == self.DELIVERY_FREE:
      text = "ارسال رایگان"
    elif not base and not per_km:
      text = "هزینه‌ی ارسال: تعیین نشده"      # نباید پیش بیاید (فرم جلوی آن را می‌گیرد)
    else:
      text = f"هزینه‌ی ارسال از {format_money(base)} تومان"
      if per_km:
        text += f" + هر کیلومتر {format_money(per_km)} تومان"
      if self.free_delivery_threshold:
        text += f" (رایگان برای خرید بالای {format_money(self.free_delivery_threshold)} تومان)"
    if self.delivery_radius_km:
      text += f" — شعاع ارسال {self.radius_text} کیلومتر"
    return text

  @property
  def radius_text(self):
    if not self.delivery_radius_km:
      return ""
    return to_persian_digits(f"{float(self.delivery_radius_km):g}".replace(".", "٫"))

  @property
  def delivery_chips(self):
    """شرایط ارسال به‌صورت چند نشان کوتاه (برای کارت فروشگاه و سربرگ صفحه‌ی فروشگاه)."""
    chips = []
    base, per_km = int(self.delivery_base_fee or 0), int(self.delivery_fee_per_km or 0)
    if self.delivery_mode == self.DELIVERY_FREE:
      chips.append({"icon": "bi-truck", "text": "ارسال رایگان", "kind": "accent", "title": ""})
    else:
      if base:
        text = f"ارسال از {format_money(base)} تومان" if per_km else f"ارسال {format_money(base)} تومان"
        chips.append({
            "icon": "bi-truck", "text": text, "kind": "",
            "title": f"به‌علاوه‌ی هر کیلومتر {format_money(per_km)} تومان" if per_km else "",
        })
      elif per_km:
        chips.append({"icon": "bi-truck", "text": f"ارسال: هر کیلومتر {format_money(per_km)} تومان", "kind": "", "title": ""})
      if self.free_delivery_threshold:
        chips.append({
            "icon": "bi-gift", "text": f"رایگان بالای {format_money(self.free_delivery_threshold)}",
            "kind": "accent", "title": "برای خرید بالاتر از این مبلغ هزینه‌ی ارسال گرفته نمی‌شود",
        })
    if self.delivery_radius_km:
      chips.append({"icon": "bi-geo-alt", "text": f"شعاع {self.radius_text} کیلومتر", "kind": "", "title": "فقط به مشتریان داخل این شعاع ارسال می‌شود"})
    return chips

  @property
  def opening_text(self):
    """زمان شروع بعدی برای نمایش به مشتری."""
    nxt = self.next_opening_datetime()
    if not nxt:
      return ""

    # حفظ قالب قبلی تا زمانی که برنامه هفتگی برای فروشگاه فعال نشده است.
    if self._weekly_schedule() is None:
      return to_persian_digits(f"{nxt:%H:%M}")

    current = self._local_datetime()
    if nxt.date() == current.date():
      label = f"{nxt:%H:%M}"
    else:
      labels = ("دوشنبه", "سه‌شنبه", "چهارشنبه", "پنجشنبه", "جمعه", "شنبه", "یکشنبه")
      label = f"{labels[nxt.weekday()]} {nxt:%H:%M}"
    return to_persian_digits(label)


class StoreWeeklyHours(models.Model):
    class Status(models.TextChoices):
        CLOSED = "CLOSED", "تعطیل"
        OPEN_24H = "OPEN_24H", "۲۴ ساعته"
        REGULAR = "REGULAR", "دارای ساعت کاری"

    DAY_CHOICES = [
        (0, "شنبه"), (1, "یکشنبه"), (2, "دوشنبه"),
        (3, "سه‌شنبه"), (4, "چهارشنبه"), (5, "پنجشنبه"),
        (6, "جمعه"),
    ]

    store = models.ForeignKey(
        Store,
        on_delete=models.CASCADE,
        related_name="weekly_hours",
        verbose_name="فروشگاه",
    )
    day_of_week = models.PositiveSmallIntegerField(
        choices=DAY_CHOICES,
        verbose_name="روز هفته",
    )
    status = models.CharField(
        max_length=10,
        choices=Status.choices,
        default=Status.REGULAR,
        verbose_name="وضعیت روز",
    )
    opening_time = models.TimeField(null=True, blank=True, verbose_name="شروع شیفت اول")
    closing_time = models.TimeField(null=True, blank=True, verbose_name="پایان شیفت اول")
    opening_time2 = models.TimeField(null=True, blank=True, verbose_name="شروع شیفت دوم")
    closing_time2 = models.TimeField(null=True, blank=True, verbose_name="پایان شیفت دوم")

    class Meta:
        verbose_name = "ساعت کاری هفتگی"
        verbose_name_plural = "ساعات کاری هفتگی"
        ordering = ["day_of_week"]
        constraints = [
            models.UniqueConstraint(
                fields=["store", "day_of_week"],
                name="unique_store_weekday_hours",
            ),
            models.CheckConstraint(
                condition=models.Q(day_of_week__gte=0, day_of_week__lte=6),
                name="store_weekday_hours_valid_day",
            ),
        ]

    def clean(self):
        from django.core.exceptions import ValidationError

        super().clean()
        fields = (
            self.opening_time, self.closing_time,
            self.opening_time2, self.closing_time2,
        )

        if self.status != self.Status.REGULAR:
            if any(value is not None for value in fields):
                raise ValidationError("برای روز تعطیل یا ۲۴ ساعته نباید ساعت شیفت ثبت شود.")
            return

        first = (self.opening_time, self.closing_time)
        second = (self.opening_time2, self.closing_time2)

        if (first[0] is None) != (first[1] is None):
            raise ValidationError({"closing_time": "شروع و پایان شیفت اول باید با هم تکمیل شوند."})
        if first[0] is None:
            raise ValidationError({"opening_time": "حداقل یک شیفت باید تعریف شود."})
        if first[0] == first[1]:
            raise ValidationError({"closing_time": "شروع و پایان شیفت نمی‌توانند برابر باشند."})

        if (second[0] is None) != (second[1] is None):
            raise ValidationError({"closing_time2": "شروع و پایان شیفت دوم باید با هم تکمیل شوند."})
        if second[0] is not None:
            if second[0] == second[1]:
                raise ValidationError({"closing_time2": "شروع و پایان شیفت دوم نمی‌توانند برابر باشند."})

            base = dt.date(2024, 1, 1)
            intervals = []
            for opening, closing in (first, second):
                start = dt.datetime.combine(base, opening)
                end_date = base + dt.timedelta(days=1) if closing < opening else base
                end = dt.datetime.combine(end_date, closing)
                intervals.append((start, end))

            a, b = intervals
            # بازه‌ها را با نسخه‌های روز قبل/بعد نیز مقایسه می‌کنیم
            for shift in (a, b):
                other = b if shift is a else a
                for offset in (-1, 0, 1):
                    shifted = (
                        other[0] + dt.timedelta(days=offset),
                        other[1] + dt.timedelta(days=offset),
                    )
                    if max(shift[0], shifted[0]) <= min(shift[1], shifted[1]):
                        raise ValidationError({
                            "closing_time2": "دو شیفت نباید هم‌پوشانی یا تماس زمانی داشته باشند."
                        })

    def __str__(self):
        return f"{self.store} - {self.get_day_of_week_display()}"


class StoreEditRequest(models.Model):
    class Status(models.TextChoices):
        PENDING = "PENDING", "در انتظار بررسی"
        APPROVED = "APPROVED", "تأیید شده"
        REJECTED = "REJECTED", "رد شده"

    store = models.ForeignKey(
        "Store",
        on_delete=models.CASCADE,
        related_name="edit_requests",
        verbose_name="فروشگاه",
    )
    submitted_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="submitted_store_edit_requests",
        verbose_name="ثبت‌کننده",
    )
    status = models.CharField(
        max_length=20,
        choices=Status.choices,
        default=Status.PENDING,
        verbose_name="وضعیت",
    )
    changes = models.JSONField(
        verbose_name="تغییرات پیشنهادی",
    )
    pending_logo = models.ImageField(
        upload_to="stores/pending-edits/logos/",
        storage=get_private_pending_logo_storage,
        blank=True,
        null=True,
        verbose_name="لوگوی پیشنهادی",
    )
    submitted_at = models.DateTimeField(
        auto_now_add=True,
        verbose_name="زمان ثبت",
    )
    reviewed_at = models.DateTimeField(
        null=True,
        blank=True,
        verbose_name="زمان بررسی",
    )
    reviewed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="reviewed_store_edit_requests",
        verbose_name="بررسی‌کننده",
    )
    rejection_reason = models.TextField(
        blank=True,
        verbose_name="دلیل رد",
    )

    class Meta:
        verbose_name = "درخواست ویرایش فروشگاه"
        verbose_name_plural = "درخواست‌های ویرایش فروشگاه"
        ordering = ["-submitted_at"]
        constraints = [
            models.UniqueConstraint(
                fields=["store"],
                condition=models.Q(status="PENDING"),
                name="unique_pending_store_edit_request",
            ),
        ]

    def __str__(self):
        return f"{self.store} - {self.get_status_display()}"


class StoreMembership(models.Model):
    class Role(models.TextChoices):
        OWNER = "OWNER", "مالک"
        MANAGER = "MANAGER", "مدیر"
        STAFF = "STAFF", "کارمند"

    store = models.ForeignKey(
        "Store",
        on_delete=models.CASCADE,
        related_name="memberships",
        verbose_name="فروشگاه",
    )
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="store_memberships",
        verbose_name="کاربر",
    )
    role = models.CharField(
        max_length=20,
        choices=Role.choices,
        verbose_name="نقش",
    )
    is_active = models.BooleanField(
        default=True,
        verbose_name="فعال",
    )
    created_at = models.DateTimeField(
        auto_now_add=True,
        verbose_name="تاریخ عضویت",
    )

    class Meta:
        verbose_name = "عضویت فروشگاه"
        verbose_name_plural = "عضویت‌های فروشگاه"
        constraints = [
            models.UniqueConstraint(
                fields=["store", "user"],
                name="unique_store_membership",
            ),
            models.UniqueConstraint(
                fields=["store"],
                condition=models.Q(role="OWNER", is_active=True),
                name="unique_store_owner",
            ),
        ]

    def __str__(self):
        return f"{self.user} - {self.store} - {self.get_role_display()}"


UNIT_CHOICES = [
    ("عدد", "عدد"),
    ("کیلوگرم", "کیلوگرم"),
    ("گرم", "گرم"),
    ("لیتر", "لیتر"),
    ("بسته", "بسته"),
    ("جعبه", "جعبه"),
    ("بطری", "بطری"),
    ("متر", "متر"),
]


class Category(models.Model):
  name = models.CharField(max_length=100, verbose_name="نام دسته‌بندی")
  slug = models.SlugField(
      unique=True, allow_unicode=True, verbose_name="اسلاگ / نام لاتین یا یکتا"
  )
  image = models.ImageField(
      upload_to="categories/", blank=True, null=True, verbose_name="تصویر دسته‌بندی"
  )
  # واحد فروش همه‌ی محصولات این دسته (قیمت، موجودی و تعدادِ سفارش بر اساس همین واحد است)
  unit = models.CharField(
      max_length=20, choices=UNIT_CHOICES, default="عدد", verbose_name="واحد"
  )

  class Meta:
    verbose_name = "دسته‌بندی"
    verbose_name_plural = "دسته‌بندی‌ها"

  def __str__(self):
    return self.name


class Product(models.Model):
  store = models.ForeignKey(
      Store,
      on_delete=models.CASCADE,
      related_name="products",
      verbose_name="فروشگاه",
  )
  category = models.ForeignKey(
      Category,
      on_delete=models.SET_NULL,
      null=True,
      related_name="products",
      verbose_name="دسته‌بندی",
  )
  name = models.CharField(max_length=200, verbose_name="نام محصول")
  description = models.TextField(blank=True, verbose_name="توضیحات محصول")
  price = models.DecimalField(
      max_digits=10, decimal_places=0, verbose_name="قیمت (تومان)"
  )
  stock = models.PositiveIntegerField(default=0, verbose_name="موجودی")
  image = models.ImageField(
      upload_to="products/", blank=True, null=True, verbose_name="تصویر محصول"
  )
  is_active = models.BooleanField(default=True, verbose_name="فعال / موجود")
  created_at = models.DateTimeField(auto_now_add=True, verbose_name="تاریخ ثبت")

  @property
  def unit(self):
    """واحد فروش محصول (از دسته‌بندی؛ بدون دسته‌بندی = عدد)."""
    return self.category.unit if self.category_id else "عدد"

  class Meta:
    verbose_name = "محصول"
    verbose_name_plural = "محصولات"

  def __str__(self):
    return f"{self.name} - {self.store.name}"
