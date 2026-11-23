from django.conf import settings
from django.contrib.auth.models import AbstractBaseUser, PermissionsMixin
from django.db import models
from django.utils import timezone

from common.spatial import generated_geography_point, validate_coordinate_pair

from .managers import UserManager
from .validators import national_from_e164, normalize_mobile_e164, validate_e164_mobile


class User(AbstractBaseUser, PermissionsMixin):
    """
    کاربر پروژه. شناسه‌ی ورود = شماره موبایل در قالب E.164 (فعلاً فقط ایران: +989XXXXXXXXX).
    max_length=16 یعنی حداکثر طول E.164 (+ و ۱۵ رقم) تا بعداً برای شماره‌های خارجی migration لازم نشود.
    """
    mobile = models.CharField(
        max_length=16, unique=True, validators=[validate_e164_mobile],
        verbose_name='شماره موبایل',
        error_messages={'unique': 'این شماره قبلاً ثبت‌نام کرده است.'},
    )
    first_name = models.CharField(max_length=150, blank=True, verbose_name='نام')
    last_name = models.CharField(max_length=150, blank=True, verbose_name='نام خانوادگی')
    email = models.EmailField(blank=True, verbose_name='ایمیل')

    is_active = models.BooleanField(default=True, verbose_name='فعال')
    is_staff = models.BooleanField(default=False, verbose_name='کارمند (دسترسی به پنل ادمین)')
    date_joined = models.DateTimeField(default=timezone.now, verbose_name='تاریخ عضویت')

    objects = UserManager()

    USERNAME_FIELD = 'mobile'
    EMAIL_FIELD = 'email'
    REQUIRED_FIELDS = []          # createsuperuser فقط mobile و password می‌پرسد

    class Meta:
        verbose_name = 'کاربر'
        verbose_name_plural = 'کاربران'

    def __str__(self):
        return self.mobile

    def clean(self):
        super().clean()
        if self.mobile:
            self.mobile = normalize_mobile_e164(self.mobile)

    def save(self, *args, **kwargs):
        if self.mobile:
            self.mobile = normalize_mobile_e164(self.mobile)
        super().save(*args, **kwargs)

    def get_full_name(self):
        return f'{self.first_name} {self.last_name}'.strip()

    def get_short_name(self):
        return self.first_name

    @property
    def national_mobile(self):
        """۰۹۱۲… برای نمایش."""
        return national_from_e164(self.mobile)

    @property
    def username(self):
        """
        لایه‌ی سازگاری موقت: قالب‌ها/ادمین/تست‌های قدیمی `user.username` را به‌عنوان «موبایل» می‌خوانند.
        فقط خواندنی است و قالب ملی (09…) برمی‌گرداند؛ برای کوئری از `mobile` استفاده کنید.
        """
        return self.national_mobile


class UserAddress(models.Model):
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='addresses', verbose_name='کاربر')
    title = models.CharField(max_length=100, verbose_name='عنوان آدرس (مثلاً منزل، محل کار)')
    full_name = models.CharField(max_length=100, verbose_name='نام تحویل‌گیرنده')
    phone_number = models.CharField(max_length=15, verbose_name='شماره تماس گیرنده')
    province = models.CharField(max_length=50, verbose_name='استان')
    city = models.CharField(max_length=50, verbose_name='شهر')
    address = models.TextField(verbose_name='آدرس پستی دقیق')
    postal_code = models.CharField(max_length=10, blank=True, default='', verbose_name='کد پستی')
    # موقعیت روی نقشه (اختیاری) برای نمایش فروشگاه‌های نزدیک
    latitude = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True, verbose_name='عرض جغرافیایی')
    longitude = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True, verbose_name='طول جغرافیایی')
    # مشتق‌شده از latitude/longitude (فقط‌خواندنی)؛ ایندکس GiST عمداً ندارد چون روی آدرس‌ها جست‌وجوی مکانی نداریم.
    location = generated_geography_point('longitude', 'latitude')
    is_default = models.BooleanField(default=False, verbose_name='آدرس پیش‌فرض')
    created_at = models.DateTimeField(auto_now_add=True, verbose_name='تاریخ ثبت')

    def clean(self):
        super().clean()
        validate_coordinate_pair(self.latitude, self.longitude)

    def __str__(self):
        return f"{self.user.mobile} - {self.title} ({self.city})"
