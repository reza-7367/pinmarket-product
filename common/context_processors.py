import json

from django.conf import settings

from common.geo import IRAN_BOUNDS

from stores.models import StoreMembership


def nav(request):
    """وضعیت فروشگاه‌های متعلق به کاربر برای نوار ناوبری."""
    user = getattr(request, "user", None)

    memberships = StoreMembership.objects.none()

    if user is not None and user.is_authenticated:
        memberships = StoreMembership.objects.filter(
            user=user,
            is_active=True,
            role=StoreMembership.Role.OWNER,
        )

    return {
        "nav_store_exists": memberships.exists(),
        "nav_store_pending": memberships.filter(
            store__is_active=False
        ).exists(),
        "nav_store_approved": memberships.filter(
            store__is_active=True
        ).exists(),
    }


def maps(request):
    """آدرس و نشان‌نویسی کاشی‌های نقشه."""
    return {
        "map_tile_url": settings.MAP_TILE_URL,
        "map_tile_attribution": settings.MAP_TILE_ATTRIBUTION,
        # [جنوب، شمال، غرب، شرق]؛ منبع واحد: common.geo.IRAN_BOUNDS (جاوااسکریپت از همین می‌خواند)
        "iran_bounds_json": json.dumps(list(IRAN_BOUNDS)),
    }
