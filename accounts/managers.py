from django.contrib.auth.base_user import BaseUserManager
from django.core.exceptions import ValidationError

from .validators import normalize_mobile_e164


class UserManager(BaseUserManager):
    use_in_migrations = True

    def _create_user(self, mobile, password, **extra_fields):
        if not mobile:
            raise ValueError('شماره موبایل الزامی است.')
        mobile = normalize_mobile_e164(mobile)          # ValidationError اگر نامعتبر باشد
        user = self.model(mobile=mobile, **extra_fields)
        user.set_password(password)                     # password=None ← رمز غیرقابل‌استفاده
        user.save(using=self._db)
        return user

    def create_user(self, mobile, password=None, **extra_fields):
        extra_fields.setdefault('is_staff', False)
        extra_fields.setdefault('is_superuser', False)
        return self._create_user(mobile, password, **extra_fields)

    def create_superuser(self, mobile, password=None, **extra_fields):
        extra_fields.setdefault('is_staff', True)
        extra_fields.setdefault('is_superuser', True)
        if extra_fields.get('is_staff') is not True:
            raise ValueError('ابرکاربر باید is_staff=True داشته باشد.')
        if extra_fields.get('is_superuser') is not True:
            raise ValueError('ابرکاربر باید is_superuser=True داشته باشد.')
        return self._create_user(mobile, password, **extra_fields)

    def get_by_natural_key(self, mobile):
        """ورود با 0912…، +98912… یا ارقام فارسی هم کار می‌کند (ModelBackend از همین استفاده می‌کند)."""
        try:
            mobile = normalize_mobile_e164(mobile)
        except ValidationError:
            pass                                         # مقدار خام → DoesNotExist طبیعی
        return self.get(**{self.model.USERNAME_FIELD: mobile})
