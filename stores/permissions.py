from django.db.models import Q
from django.shortcuts import get_object_or_404

from .models import Store, StoreMembership


ALL_ROLES = (
    StoreMembership.Role.OWNER,
    StoreMembership.Role.MANAGER,
    StoreMembership.Role.STAFF,
)

MANAGER_ROLES = (
    StoreMembership.Role.OWNER,
    StoreMembership.Role.MANAGER,
)


def _normalize_roles(roles):
    """تبدیل نقش‌های مجاز به tuple؛ نقش نامعتبر باعث رد کامل دسترسی می‌شود."""
    if roles is None:
        return ()

    if isinstance(roles, str):
        roles = (roles,)
    else:
        roles = tuple(roles)

    if any(role not in ALL_ROLES for role in roles):
        return ()

    return roles


def _membership_access_filter(user, roles):
    """
    ساخت شرط دسترسی عضویت.

    OWNER فقط وقتی معتبر است که مالک Vendor همان کاربر باشد.
    سایر نقش‌ها صرفاً بر اساس عضویت فعال و نقش مجاز ارزیابی می‌شوند.
    """
    non_owner_roles = tuple(
        role for role in roles
        if role != StoreMembership.Role.OWNER
    )

    access_filter = Q(pk__in=[])

    if non_owner_roles:
        access_filter |= Q(memberships__role__in=non_owner_roles)

    if StoreMembership.Role.OWNER in roles:
        access_filter |= Q(
            memberships__role=StoreMembership.Role.OWNER,
            vendor__user_id=user.pk,
        )

    return access_filter


def get_user_store_or_404(user, slug, roles=ALL_ROLES):
    """
    دریافت فروشگاه بر اساس عضویت فعال و نقش مجاز کاربر.

    OWNER باید با مالک واقعی Vendor منطبق باشد.
    تأیید عمومی فروشگاه (Store.is_active) شرط دسترسی مدیریتی نیست.
    """
    roles = _normalize_roles(roles)

    stores = Store.objects.filter(
        memberships__user=user,
        memberships__is_active=True,
    )

    if not roles:
        stores = stores.none()
    else:
        stores = stores.filter(
            _membership_access_filter(user, roles)
        ).distinct()

    return get_object_or_404(stores, slug=slug)


def get_store_membership_or_404(user, store, roles=ALL_ROLES):
    """
    دریافت عضویت فعال کاربر با نقش مجاز و مالکیت معتبر در نقش OWNER.
    """
    roles = _normalize_roles(roles)

    memberships = StoreMembership.objects.select_related(
        "store", "user", "store__vendor"
    ).filter(
        user=user,
        store=store,
        is_active=True,
    )

    if not roles:
        memberships = memberships.none()
    else:
        access_filter = Q(role__in=tuple(
            role for role in roles
            if role != StoreMembership.Role.OWNER
        ))

        if StoreMembership.Role.OWNER in roles:
            access_filter |= Q(
                role=StoreMembership.Role.OWNER,
                store__vendor__user_id=user.pk,
            )

        memberships = memberships.filter(access_filter)

    return get_object_or_404(memberships)
