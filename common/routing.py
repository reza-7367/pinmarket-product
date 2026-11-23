"""
رابط مسیریابی (فقط قرارداد؛ هنوز به delivery.py یا هیچ view وصل نیست).

قانون هزینه‌ی ارسال همچنان فاصله‌ی خط مستقیم است (DM-045/DM-082). هر موتور جاده‌ای (OSRM، Valhalla،
GraphHopper) باید در آینده همین قرارداد را پیاده کند و استفاده از آن برای هزینه‌ی ارسال
تصمیم جداگانه‌ی مالک است. نقطه‌ها همه (lat, lng) هستند، مثل stores.location.store_point.
"""
import math
from dataclasses import dataclass
from typing import Optional, Protocol, Tuple

from common.geo import haversine_km, in_iran

LatLng = Tuple[float, float]


class RoutingError(Exception):
    """خطای عمومی مسیریابی."""


class RoutingUnavailable(RoutingError):
    """موتور مسیریابی در دسترس نیست یا زمان‌بر شد؛ فراخوان باید به fallback خط مستقیم برگردد."""


@dataclass(frozen=True)
class RouteResult:
    distance_km: float
    duration_min: Optional[float]   # خط مستقیم زمان ندارد
    source: str                     # 'straight_line' | نام موتور جاده‌ای


class RoutingProvider(Protocol):
    name: str

    def route(self, origin: LatLng, destination: LatLng) -> RouteResult:
        """فاصله (و در صورت امکان زمان) بین دو نقطه. در خطا RoutingError یا RoutingUnavailable."""
        ...


def _validate(point: LatLng, label: str) -> None:
    lat, lng = point
    if not (math.isfinite(lat) and math.isfinite(lng)) or not in_iran(lat, lng):
        raise ValueError(f'{label} باید یک نقطه‌ی معتبر داخل محدوده‌ی ایران باشد: {point!r}')


class StraightLineProvider:
    """پیاده‌سازی فعلی/مرجع: همان haversine_km که هزینه‌ی ارسال از آن استفاده می‌کند."""
    name = 'straight_line'

    def route(self, origin: LatLng, destination: LatLng) -> RouteResult:
        _validate(origin, 'origin')
        _validate(destination, 'destination')
        return RouteResult(
            distance_km=haversine_km(*origin, *destination), duration_min=None, source=self.name,
        )
