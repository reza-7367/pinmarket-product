"""توابع جغرافیایی (بدون وابستگی به Django تا جداگانه قابل تست باشد)."""
import math

from .jalali import to_persian_digits

EARTH_RADIUS_KM = 6371.0088
IRAN_BOUNDS = (24.0, 40.0, 43.0, 64.0)   # جنوب، شمال، غرب، شرق (تقریبی)


def haversine_km(lat1, lng1, lat2, lng2):
    """فاصله‌ی خط مستقیم روی کره‌ی زمین بر حسب کیلومتر."""
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dphi = p2 - p1
    dlmb = math.radians(lng2 - lng1)
    a = math.sin(dphi / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dlmb / 2) ** 2
    return 2 * EARTH_RADIUS_KM * math.asin(min(1.0, math.sqrt(a)))


def lat_in_iran(lat):
    """بررسی عرض جغرافیایی؛ float و Decimal هر دو پذیرفته می‌شوند."""
    return IRAN_BOUNDS[0] <= lat <= IRAN_BOUNDS[1]


def lng_in_iran(lng):
    """بررسی طول جغرافیایی؛ float و Decimal هر دو پذیرفته می‌شوند."""
    return IRAN_BOUNDS[2] <= lng <= IRAN_BOUNDS[3]


def in_iran(lat, lng):
    return lat_in_iran(lat) and lng_in_iran(lng)


def format_distance(km):
    """۴۵۰ متر / ۱٫۲ کیلومتر / ۱۴ کیلومتر (با ارقام فارسی)."""
    if km is None:
        return ''
    if km < 1:
        meters = max(10, int(round(km * 100)) * 10)
        if meters >= 1000:
            return to_persian_digits('1٫0 کیلومتر')
        return to_persian_digits(f'{meters} متر')
    if km < 10:
        return to_persian_digits(f'{km:.1f}'.replace('.', '٫') + ' کیلومتر')
    return to_persian_digits(f'{int(round(km))} کیلومتر')


if __name__ == '__main__':
    # میدان آزادی تا میدان انقلاب تهران ≈ ۴٫۸ کیلومتر (تقریب مسطح: ۰٫۰۵۳° طول × ۱۱۱٫۲ × cos 35.7°)
    d = haversine_km(35.6997, 51.3380, 35.7010, 51.3910)
    assert 4.5 < d < 5.2, d
    assert haversine_km(35.0, 51.0, 35.0, 51.0) == 0
    # یک درجه‌ی عرض جغرافیایی ≈ ۱۱۱٫۲ کیلومتر
    assert abs(haversine_km(35.0, 51.0, 36.0, 51.0) - 111.19) < 0.2
    assert in_iran(35.69, 51.39) and not in_iran(48.85, 2.35)
    assert format_distance(0.456) == '۴۶۰ متر', format_distance(0.456)
    assert format_distance(0.004) == '۱۰ متر'
    assert format_distance(1.234) == '۱٫۲ کیلومتر'
    assert format_distance(14.4) == '۱۴ کیلومتر'
    assert format_distance(0.9996) == '۱٫۰ کیلومتر'
    assert format_distance(None) == ''
    print('geo OK')
