import math

from django.contrib import messages
from django.db.models import prefetch_related_objects
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.http import require_GET, require_POST

from accounts.models import UserAddress
from common.geo import in_iran

from .location import (
    clear_active_location, get_active_location, rank_stores, set_active_location, store_point,
)
from .models import Store, StoreCategory
from .spatial import nearest_stores

RADIUS_OPTIONS = [1, 2, 3, 5, 10]
MAX_API_STORES = 300


def _float(raw):
    try:
        value = float(raw)
    except (TypeError, ValueError):
        return None
    return value if math.isfinite(value) else None


def _valid_point(lat, lng):
    """بازه‌ی معتبر WGS84 (نه فقط ایران: مشتری ممکن است بیرون از ایران باشد)."""
    return -90 <= lat <= 90 and -180 <= lng <= 180


def _clamp(value, low, high):
    return max(low, min(high, value))


def parse_radius(raw):
    value = _float(raw)
    if value is None or value <= 0 or value > 200:
        return None
    return int(value) if value == int(value) else value


def location_context(request):
    """زمینه‌ی مشترک نوار «موقعیت تحویل» برای صفحه‌ی لیست و نقشه."""
    addresses = list(request.user.addresses.all()) if request.user.is_authenticated else []
    return {
        'active_location': get_active_location(request),
        'picker_addresses': addresses,
        'radius_options': RADIUS_OPTIONS,
    }


def _go_back(request):
    target = request.POST.get('next')
    if target and url_has_allowed_host_and_scheme(
        target, allowed_hosts={request.get_host()}, require_https=request.is_secure()
    ):
        return redirect(target)
    return redirect('stores:store_list')


@require_POST
def set_location(request):
    """انتخاب موقعیت فعال: از آدرس ذخیره‌شده، یا نقطه‌ای روی نقشه / موقعیت لحظه‌ای."""
    address_id = request.POST.get('address_id')
    if address_id:
        if not request.user.is_authenticated:
            messages.error(request, 'برای استفاده از آدرس‌های ذخیره‌شده ابتدا وارد شوید.')
            return _go_back(request)
        if not address_id.isdigit():
            messages.error(request, 'آدرس نامعتبر است.')
            return _go_back(request)
        address = get_object_or_404(UserAddress, id=int(address_id), user=request.user)
        if address.latitude is None or address.longitude is None:
            messages.error(request, 'این آدرس موقعیت روی نقشه ندارد؛ آن را در «حساب کاربری من» ویرایش کنید یا نقطه را روی نقشه انتخاب کنید.')
            return _go_back(request)
        set_active_location(request, address.latitude, address.longitude, address.title, 'address')
        return _go_back(request)

    lat, lng = _float(request.POST.get('lat')), _float(request.POST.get('lng'))
    if lat is None or lng is None or not in_iran(lat, lng):
        messages.error(request, 'موقعیت انتخاب‌شده معتبر نیست یا خارج از محدوده‌ی ایران است.')
        return _go_back(request)
    gps = request.POST.get('source') == 'gps'
    set_active_location(
        request, lat, lng,
        'موقعیت فعلی من' if gps else 'نقطه‌ی انتخابی روی نقشه',
        'gps' if gps else 'map',
    )
    return _go_back(request)


@require_POST
def clear_location(request):
    clear_active_location(request)
    return _go_back(request)


def store_map(request):
    context = location_context(request)
    radius = parse_radius(request.GET.get('r'))
    selected_category = request.GET.get('category', '').strip()
    loc = context['active_location']
    context.update({
        'radius': radius,
        'categories': StoreCategory.objects.filter(is_active=True),
        'selected_category': selected_category,
        'map_config': {
            'api': reverse('stores:nearby_json'),
            'center': {'lat': loc['lat'], 'lng': loc['lng'], 'label': loc.get('label', '')} if loc else None,
            'radius': radius if loc else None,
            'category': selected_category,
        },
    })
    return render(request, 'stores/store_map.html', context)


@require_GET
def nearby_json(request):
    """
    فروشگاه‌های دارای موقعیت، مرتب‌شده بر اساس «بازبودن» و فاصله.
    پارامترهای اختیاری: lat,lng (وگرنه موقعیت فعال)، r (شعاع کیلومتر)،
    south,west,north,east (محدوده‌ی قابل‌مشاهده‌ی نقشه).
    """
    raw_lat, raw_lng = request.GET.get('lat'), request.GET.get('lng')
    if raw_lat or raw_lng:
        lat, lng = _float(raw_lat), _float(raw_lng)
        if lat is None or lng is None or not _valid_point(lat, lng):
            return JsonResponse({'error': 'lat/lng نامعتبر است.'}, status=400)
        location = {'lat': lat, 'lng': lng, 'label': ''}
    else:
        location = get_active_location(request)

    stores = Store.objects.filter(
        is_active=True,
        latitude__isnull=False,
        longitude__isnull=False,
    )

    selected_category = request.GET.get('category', '').strip()
    if selected_category:
        stores = stores.filter(
            categories__slug=selected_category,
            categories__is_active=True,
        ).distinct()

    bbox_keys = ('south', 'west', 'north', 'east')
    if any(k in request.GET for k in bbox_keys):
        values = [_float(request.GET.get(k)) for k in bbox_keys]
        if None in values:
            return JsonResponse({'error': 'محدوده‌ی نقشه نامعتبر است.'}, status=400)
        south, west, north, east = values
        if south > north or west > east:
            return JsonResponse({'error': 'محدوده‌ی نقشه نامعتبر است.'}, status=400)
        # Leaflet روی کپی‌های جهانی نقشه طول‌های بیرون از ±۱۸۰ می‌دهد؛ به‌جای رد کردن، به بازه‌ی معتبر می‌بریم
        south, north = _clamp(south, -90, 90), _clamp(north, -90, 90)
        west, east = _clamp(west, -180, 180), _clamp(east, -180, 180)
        stores = stores.filter(
            latitude__gte=south, latitude__lte=north, longitude__gte=west, longitude__lte=east
        )

    radius = parse_radius(request.GET.get('r'))
    if location:
        # انتخاب مرحله‌ی اول با PostGIS (نزدیک‌ترین N)؛ مرتب‌سازی نهایی در rank_stores
        stores = nearest_stores(stores, location['lat'], location['lng'], radius, MAX_API_STORES)
    ranked = rank_stores(stores, location, radius)[:MAX_API_STORES]
    # is_open_now در ساخت پاسخ برای هر ردیف خوانده می‌شود؛ فقط برای همین ردیف‌ها (نه همه‌ی فروشگاه‌ها)
    prefetch_related_objects(ranked, 'weekly_hours')
    rows = []
    for store in ranked:
        lat, lng = store_point(store)
        rows.append({
            'id': store.id,
            'name': store.name,
            'neighborhood': store.neighborhood,
            'lat': lat,
            'lng': lng,
            'open': store.is_open_now,
            'accepting': store.is_open,
            'out_of_range': store.out_of_range,
            'delivery_text': store.delivery_text,
            'hours': store.hours_text,
            'distance_km': round(store.distance_km, 3) if store.distance_km is not None else None,
            'distance_text': store.distance_text,
            'url': reverse('stores:store_detail', args=[store.slug]),
        })
    return JsonResponse({'center': location, 'count': len(rows), 'stores': rows})
