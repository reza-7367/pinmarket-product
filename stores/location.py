"""موقعیت فعال مشتری (نقطه‌ی تحویل) و رتبه‌بندی فروشگاه‌ها بر اساس فاصله."""
from django.db.models import prefetch_related_objects

from common.geo import format_distance, haversine_km

SESSION_KEY = 'active_location'


def store_point(store):
    if store.latitude is None or store.longitude is None:
        return None
    return float(store.latitude), float(store.longitude)


def get_active_location(request):
    """
    موقعیت فعال: اول چیزی که مشتری در همین نشست انتخاب کرده؛
    وگرنه آدرس پیش‌فرضِ دارای موقعیتِ او. (موقعیت لحظه‌ای فقط در سشن می‌ماند.)
    """
    data = request.session.get(SESSION_KEY)
    if data and 'lat' in data and 'lng' in data:
        return data
    user = getattr(request, 'user', None)
    if user is not None and user.is_authenticated:
        address = (
            user.addresses.filter(latitude__isnull=False, longitude__isnull=False)
            .order_by('-is_default', '-created_at')
            .first()
        )
        if address:
            return {
                'lat': float(address.latitude), 'lng': float(address.longitude),
                'label': address.title, 'source': 'address',
            }
    return None


def set_active_location(request, lat, lng, label, source):
    request.session[SESSION_KEY] = {
        'lat': float(lat), 'lng': float(lng), 'label': label[:60], 'source': source,
    }


def clear_active_location(request):
    request.session.pop(SESSION_KEY, None)


def rank_stores(stores, location=None, radius_km=None):
    """
    فروشگاه‌ها را با فاصله از موقعیت فعال علامت می‌زند و مرتب می‌کند:
    اول بازها، بعد آن‌هایی که به موقعیت مشتری ارسال می‌کنند، بعد نزدیک‌ترین‌ها؛ فروشگاه‌های بدون موقعیت آخرِ هر گروه.
    اگر radius_km داده شود، فقط فروشگاه‌های داخل آن شعاع می‌مانند.
    بدون موقعیت فعال، ترتیب ورودی دست‌نخورده می‌ماند.
    """
    stores = list(stores)
    for store in stores:
        store.distance_km = None
        store.distance_text = ''
        store.out_of_range = False
    if not location:
        return stores
    # فقط مسیر مرتب‌سازی is_open_now را برای همه‌ی فروشگاه‌ها صدا می‌زند؛ یک کوئری گروهی به‌جای N کوئری.
    # (بدون موقعیت چیزی prefetch نمی‌شود تا هزینه‌ی آن مسیر نسبت به قبل بیشتر نشود.)
    prefetch_related_objects(stores, 'weekly_hours')

    for store in stores:
        point = store_point(store)
        if point:
            store.distance_km = haversine_km(location['lat'], location['lng'], point[0], point[1])
            store.distance_text = format_distance(store.distance_km)
            # فروشگاهی که با شعاع ارسالش به موقعیت مشتری نمی‌رسد
            store.out_of_range = bool(
                store.delivery_radius_km and store.distance_km > float(store.delivery_radius_km)
            )

    if radius_km:
        stores = [s for s in stores if s.distance_km is not None and s.distance_km <= radius_km]

    stores.sort(key=lambda s: (
        not s.is_open_now,
        s.out_of_range,
        s.distance_km is None,
        s.distance_km if s.distance_km is not None else 0,
        s.name,
    ))
    return stores
