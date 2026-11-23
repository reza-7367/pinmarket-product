"""ابزارهای مشترک ستون‌های مکانی (فقط تعریف؛ مایگریشن‌ها عمداً نسخهٔ خودشان را inline دارند)."""
from decimal import Decimal, InvalidOperation

from django.contrib.gis.db.models import PointField
from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import Case, Func, Q, Value, When
from django.db.models.functions import Cast

# بازهٔ معتبر WGS84 (DM-090). خارج از این بازه PostGIS مختصات را «می‌پیچاند» (۹۵ → ۸۵) و نقطهٔ اشتباه می‌سازد.
LATITUDE_RANGE = (-90, 90)
LONGITUDE_RANGE = (-180, 180)


def coordinates_in_range_q(longitude_field, latitude_field):
    """
    شرط «هر دو مختصات موجود و در بازهٔ معتبر». اگر هر کدام NULL باشد نتیجهٔ شرط NULL است
    و CASE به شاخهٔ ELSE (NULL) می‌رود. NaN در numeric پستگرس بزرگ‌تر از همهٔ مقادیر است و رد می‌شود.
    """
    return Q(**{
        f'{latitude_field}__gte': LATITUDE_RANGE[0],
        f'{latitude_field}__lte': LATITUDE_RANGE[1],
        f'{longitude_field}__gte': LONGITUDE_RANGE[0],
        f'{longitude_field}__lte': LONGITUDE_RANGE[1],
    })


def validate_coordinate_pair(latitude, longitude):
    """
    اعتبارسنجی لایهٔ مدل (WGS84): جفت‌بودن، متناهی‌بودن و بازهٔ معتبر.
    محدودهٔ «داخل ایران» قاعدهٔ کسب‌وکار است و در فرم‌ها/سرویس‌ها (common.geo.in_iran) می‌ماند.
    خطا عمداً غیرفیلدی است تا در ModelFormهایی که فیلد را ندارند ValueError ندهد.
    """
    if latitude is None and longitude is None:
        return
    if latitude is None or longitude is None:
        raise ValidationError('موقعیت ناقص است؛ عرض و طول جغرافیایی باید با هم ثبت شوند.')
    try:
        lat, lng = Decimal(str(latitude)), Decimal(str(longitude))
    except (InvalidOperation, ValueError):
        raise ValidationError('مختصات واردشده معتبر نیست.')
    if not lat.is_finite() or not lng.is_finite():
        raise ValidationError('مختصات واردشده معتبر نیست.')
    if not (LATITUDE_RANGE[0] <= lat <= LATITUDE_RANGE[1]) or not (LONGITUDE_RANGE[0] <= lng <= LONGITUDE_RANGE[1]):
        raise ValidationError('مختصات خارج از بازهٔ معتبر جغرافیایی است.')


def geography_point_from(longitude_field, latitude_field):
    """
    ترتیب PostGIS برای ST_MakePoint «طول، عرض» (x=lng, y=lat) است.
    نتیجه: geography(Point,4326)؛ اگر هر کدام NULL یا خارج از بازهٔ معتبر (lat ∈ [-90,90]، lng ∈ [-180,180])
    باشد، NULL (نه نقطهٔ پیچانده‌شده). داده‌ی Decimal اصلی هرگز تغییر نمی‌کند.
    """
    point_field = PointField(geography=True, srid=4326, spatial_index=False)
    return Case(
        When(
            coordinates_in_range_q(longitude_field, latitude_field),
            then=Cast(
                Func(
                    Func(
                        Cast(longitude_field, models.FloatField()),
                        Cast(latitude_field, models.FloatField()),
                        function='ST_MakePoint',
                    ),
                    Value(4326),
                    function='ST_SetSRID',
                ),
                output_field=point_field,
            ),
        ),
        default=Value(None),
        output_field=point_field,
    )


def generated_geography_point(longitude_field, latitude_field):
    """GeneratedField ذخیره‌شده (STORED) از روی دو فیلد lng/lat؛ منبع حقیقت همان دو فیلد است."""
    return models.GeneratedField(
        expression=geography_point_from(longitude_field, latitude_field),
        output_field=PointField(geography=True, srid=4326, null=True, spatial_index=False),
        db_persist=True,
        verbose_name="موقعیت مکانی (مشتق‌شده)",
    )
