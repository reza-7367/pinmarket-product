import re

from django.core.exceptions import ValidationError

_DIGITS = str.maketrans('۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩', '01234567890123456789')


def normalize_mobile(value):
    """ارقام فارسی/عربی را لاتین می‌کند و +98 یا 0098 را به 0 تبدیل می‌کند."""
    v = (value or '').translate(_DIGITS).strip().replace(' ', '').replace('-', '')
    if v.startswith('+98'):
        v = '0' + v[3:]
    elif v.startswith('0098'):
        v = '0' + v[4:]
    elif v.startswith('98') and len(v) == 12:
        v = '0' + v[2:]
    return v


def validate_iran_mobile(value):
    """شماره را نرمال می‌کند و اگر موبایل معتبر ایران نبود خطا می‌دهد."""
    v = normalize_mobile(value)
    if not re.fullmatch(r'09\d{9}', v):
        raise ValidationError('شماره موبایل معتبر نیست (مثال: 09123456789).')
    return v


def validate_iran_phone(value):
    """موبایل یا تلفن ثابت با پیش‌شماره (۱۱ رقم، شروع با ۰). مثال: 09123456789 یا 02112345678"""
    v = normalize_mobile(value)
    if not re.fullmatch(r'0\d{10}', v):
        raise ValidationError('شماره تماس معتبر نیست؛ ۱۱ رقم با پیش‌شماره وارد کنید (مثال: 02112345678 یا 09123456789).')
    return v


def normalize_digits(value):
    """فقط ارقام فارسی/عربی را لاتین می‌کند (بدون دست‌زدن به بقیه‌ی نویسه‌ها)."""
    return (value or '').translate(_DIGITS).strip()


def normalize_mobile_e164(value):
    """شماره موبایل ایران را به قالب E.164 تبدیل می‌کند: +989XXXXXXXXX."""
    v = validate_iran_mobile(value)
    return '+98' + v[1:]


def validate_e164_mobile(value):
    """شماره موبایل ایران را در قالب E.164 اعتبارسنجی می‌کند."""
    v = (value or '').strip()
    if not re.fullmatch(r'\+989\d{9}', v):
        raise ValidationError('شماره موبایل باید در قالب E.164 ایران باشد (مثال: +989123456789).')
    return v


def national_from_e164(value):
    """شماره E.164 ایران را برای نمایش به قالب ملی 09... تبدیل می‌کند."""
    v = (value or '').strip()
    if v.startswith('+98'):
        return '0' + v[3:]
    return v
