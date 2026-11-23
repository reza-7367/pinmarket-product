"""محاسبه‌ی هزینه و شرایط ارسال هر فروشگاه تا نقطه‌ی تحویل."""
from decimal import Decimal, ROUND_CEILING

from common.geo import format_distance, haversine_km

from .location import store_point

FAR_WARNING_KM = 5          # بالاتر از این فاصله فقط هشدار «ارسال ممکن است دیرتر شود» داده می‌شود
FEE_ROUND_STEP = Decimal(500)


def round_up(value, step=FEE_ROUND_STEP):
    return (Decimal(value) / step).to_integral_value(rounding=ROUND_CEILING) * step


def compute_delivery(store, subtotal, point):
    """
    store: فروشگاه، subtotal: جمع کالاهای این فروشگاه در سفارش، point: (lat, lng) مقصد یا None.

    خروجی (دیکشنری):
      distance_km / distance_text  فاصله‌ی خط مستقیم (یا None اگر یکی از دو موقعیت معلوم نباشد)
      fee                          هزینه‌ی ارسال (Decimal، صحیح)
      free                         ارسال به‌خاطر رسیدن به سقف خرید رایگان است
      out_of_range                 مقصد خارج از شعاع ارسال فروشگاه است
      needs_location               فروشگاه به فاصله وابسته است ولی مقصد معلوم نیست
      far                          فاصله زیاد است (هشدار، نه ممنوعیت)
    """
    subtotal = Decimal(subtotal)
    distance = None
    origin = store_point(store)
    if point and origin:
        distance = haversine_km(point[0], point[1], origin[0], origin[1])

    out_of_range = bool(
        store.delivery_radius_km and distance is not None
        and distance > float(store.delivery_radius_km)
    )
    needs_location = bool(store.has_delivery_limits and origin is not None and point is None)

    paid_mode = store.delivery_mode == store.DELIVERY_PAID
    free = bool(paid_mode and store.free_delivery_threshold and subtotal >= store.free_delivery_threshold)
    if free or not paid_mode:
        fee = Decimal(0)           # ارسال رایگان (همیشه، یا به‌خاطر رسیدن به سقف خرید)
    else:
        fee = Decimal(store.delivery_base_fee or 0)
        if store.delivery_fee_per_km and distance is not None:
            fee = round_up(fee + Decimal(store.delivery_fee_per_km) * Decimal(str(round(distance, 2))))

    return {
        'distance_km': distance,
        'distance_text': format_distance(distance),
        'fee': fee.quantize(Decimal(1)),
        'free': free,
        'out_of_range': out_of_range,
        'needs_location': needs_location,
        'far': distance is not None and distance > FAR_WARNING_KM and not out_of_range,
    }
