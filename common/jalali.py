"""تبدیل تاریخ میلادی به شمسی (بدون وابستگی خارجی)."""
import datetime

PERSIAN_DIGITS = str.maketrans('0123456789', '۰۱۲۳۴۵۶۷۸۹')

JALALI_MONTHS = [
    'فروردین', 'اردیبهشت', 'خرداد', 'تیر', 'مرداد', 'شهریور',
    'مهر', 'آبان', 'آذر', 'دی', 'بهمن', 'اسفند',
]


def gregorian_to_jalali(gy, gm, gd):
    g_d_m = [0, 31, 59, 90, 120, 151, 181, 212, 243, 273, 304, 334]
    if gy > 1600:
        jy = 979
        gy -= 1600
    else:
        jy = 0
        gy -= 621
    gy2 = gy + 1 if gm > 2 else gy
    days = (365 * gy + (gy2 + 3) // 4 - (gy2 + 99) // 100 + (gy2 + 399) // 400
            - 80 + gd + g_d_m[gm - 1])
    jy += 33 * (days // 12053)
    days %= 12053
    jy += 4 * (days // 1461)
    days %= 1461
    if days > 365:
        jy += (days - 1) // 365
        days = (days - 1) % 365
    if days < 186:
        jm = 1 + days // 31
        jd = 1 + days % 31
    else:
        jm = 7 + (days - 186) // 30
        jd = 1 + (days - 186) % 30
    return jy, jm, jd


def to_persian_digits(text):
    return str(text).translate(PERSIAN_DIGITS)


def format_money(value):
    """۲۵٬۰۰۰ — عدد با جداکننده‌ی هزارگان و ارقام فارسی؛ تنها قالب نمایش مبلغ در کل سایت."""
    return to_persian_digits(f"{int(round(float(value))):,}".replace(",", "٬"))


def format_jalali(value, with_time=False, long_month=False):
    """value: date یا datetime (اگر timezone-aware باشد، به زمان محلی تبدیل می‌شود)."""
    if value is None or value == '':
        return ''
    if isinstance(value, datetime.datetime):
        if value.tzinfo is not None:
            try:
                from django.utils import timezone
                from django.core.exceptions import ImproperlyConfigured
                try:
                    value = timezone.localtime(value)
                except ImproperlyConfigured:
                    pass
            except ImportError:
                pass
    jy, jm, jd = gregorian_to_jalali(value.year, value.month, value.day)
    if long_month:
        out = f'{jd} {JALALI_MONTHS[jm - 1]} {jy}'
    else:
        out = f'{jy:04d}/{jm:02d}/{jd:02d}'
    if with_time and isinstance(value, datetime.datetime):
        out += f' - {value.hour:02d}:{value.minute:02d}'
    return to_persian_digits(out)


if __name__ == '__main__':
    # آزمون‌های مرجع (روزهای شناخته‌شده‌ی نوروز و تاریخ‌های دیگر)
    cases = {
        (2025, 3, 21): (1404, 1, 1),
        (2024, 3, 20): (1403, 1, 1),
        (2026, 3, 21): (1405, 1, 1),
        (2026, 10, 30): (1405, 8, 8),
        (2025, 3, 20): (1403, 12, 30),   # 1403 کبیسه بود
        (2024, 12, 31): (1403, 10, 11),
        (2000, 1, 1): (1378, 10, 11),
    }
    for g, j in cases.items():
        got = gregorian_to_jalali(*g)
        assert got == j, (g, got, j)
    assert format_jalali(datetime.datetime(2026, 10, 30, 14, 5), True) == '۱۴۰۵/۰۸/۰۸ - ۱۴:۰۵'
    print('jalali OK')
