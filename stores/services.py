from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from decimal import Decimal, InvalidOperation

from accounts.validators import normalize_mobile_e164
from common.geo import in_iran

from .models import (
    Store, StoreCategory, StoreEditRequest, StoreMembership, StoreWeeklyHours, Vendor,
    MAX_STORE_CATEGORIES,
)


User = get_user_model()

MEMBER_ROLES = (
    StoreMembership.Role.MANAGER,
    StoreMembership.Role.STAFF,
)


def _lock_store(store):
    """
    قفل ردیف فروشگاه برای جلوگیری از اجرای هم‌زمان
    عملیات حساس روی یک فروشگاه.
    """
    return Store.objects.select_for_update().get(pk=store.pk)


def _require_owner(*, actor, store):
    """
    اطمینان از اینکه درخواست‌کننده مالک فعال و واقعی فروشگاه است.
    """
    membership = StoreMembership.objects.select_for_update().filter(
        store=store,
        user=actor,
        is_active=True,
        role=StoreMembership.Role.OWNER,
    ).first()

    if not membership or store.vendor.user_id != actor.pk:
        raise PermissionDenied(
            "فقط مالک فعلی فروشگاه اجازه این عملیات را دارد."
        )

    return membership


def _validate_member_role(role):
    if role not in MEMBER_ROLES:
        raise ValidationError(
            "نقش انتخاب‌شده برای عضو معتبر نیست."
        )


@transaction.atomic
def create_store(*, actor, vendor, weekly_hours_data=None, **store_data):
    """
    ایجاد فروشگاه، اتصال صنف‌های معتبر و ایجاد عضویت مالک.
    """
    if vendor.user_id != actor.id:
        raise PermissionDenied(
            "شما اجازه ایجاد فروشگاه برای این فروشنده را ندارید."
        )

    latitude = store_data.get("latitude")
    longitude = store_data.get("longitude")

    if latitude is None or longitude is None:
        raise ValidationError({
            "latitude": "انتخاب موقعیت فروشگاه روی نقشه الزامی است."
        })

    try:
        latitude = Decimal(str(latitude))
        longitude = Decimal(str(longitude))
    except (InvalidOperation, TypeError, ValueError):
        raise ValidationError({
            "latitude": "مختصات واردشده معتبر نیست."
        })

    if not latitude.is_finite() or not longitude.is_finite():
        raise ValidationError({
            "latitude": "مختصات واردشده معتبر نیست."
        })

    if not in_iran(latitude, longitude):
        raise ValidationError({
            "latitude": "موقعیت فروشگاه باید داخل محدوده ایران باشد."
        })

    store_data["latitude"] = latitude
    store_data["longitude"] = longitude

    selected_categories = store_data.pop("categories", None)
    primary_category = store_data.get("primary_category")

    if not selected_categories:
        raise ValidationError({
            "categories": "حداقل یک صنف برای فروشگاه انتخاب کنید."
        })

    category_ids = set()
    try:
        for category in selected_categories:
            category_id = getattr(category, "pk", category)
            if category_id is None:
                raise ValueError
            category_ids.add(int(category_id))
    except (TypeError, ValueError):
        raise ValidationError({
            "categories": "فهرست صنف‌های انتخاب‌شده معتبر نیست."
        })

    if not category_ids:
        raise ValidationError({
            "categories": "حداقل یک صنف برای فروشگاه انتخاب کنید."
        })

    if len(category_ids) > MAX_STORE_CATEGORIES:
        raise ValidationError({
            "categories": f"هر فروشگاه حداکثر می‌تواند {MAX_STORE_CATEGORIES} صنف داشته باشد."
        })

    valid_categories = list(
        StoreCategory.objects.filter(
            pk__in=category_ids,
            is_active=True,
        )
    )

    if len(valid_categories) != len(category_ids):
        raise ValidationError({
            "categories": "یک یا چند صنف انتخاب‌شده نامعتبر یا غیرفعال هستند."
        })

    primary_id = getattr(primary_category, "pk", primary_category)
    try:
        primary_id = int(primary_id)
    except (TypeError, ValueError):
        raise ValidationError({
            "primary_category": "انتخاب صنف اصلی الزامی است."
        })

    if primary_id not in category_ids:
        raise ValidationError({
            "primary_category": "صنف اصلی باید یکی از صنف‌های انتخاب‌شده باشد."
        })

    primary_category = next(
        (category for category in valid_categories if category.pk == primary_id),
        None,
    )
    if primary_category is None:
        raise ValidationError({
            "primary_category": "صنف اصلی نامعتبر یا غیرفعال است."
        })

    store_data["primary_category"] = primary_category

    store = Store.objects.create(
        vendor=vendor,
        **store_data,
    )
    store.categories.set(valid_categories)

    StoreMembership.objects.create(
        store=store,
        user=actor,
        role=StoreMembership.Role.OWNER,
    )

    if weekly_hours_data is None or len(weekly_hours_data) != 7:
        raise ValidationError(
            "تنظیم ساعات کاری هر هفت روز هفته الزامی است."
        )

    days = {item["day_of_week"] for item in weekly_hours_data}
    if days != set(range(7)):
        raise ValidationError(
            "روزهای هفته باید دقیقاً یک‌بار تعریف شده باشند."
        )

    weekly_rows = []
    for item in weekly_hours_data:
        row = StoreWeeklyHours(store=store, **item)
        row.clean()
        weekly_rows.append(row)

    StoreWeeklyHours.objects.bulk_create(weekly_rows)

    return store


@transaction.atomic
def submit_store_edit_request(
    *,
    actor,
    store,
    cleaned_data,
    changed_fields,
):
    """
    ثبت تغییرات نیازمند تأیید ادمین.
    is_open و ساعات هفتگی خارج از این چرخه هستند.
    """
    store = _lock_store(store)

    membership = StoreMembership.objects.filter(
        store=store,
        user=actor,
        is_active=True,
        role__in=(
            StoreMembership.Role.OWNER,
            StoreMembership.Role.MANAGER,
        ),
    ).first()

    if not membership:
        raise PermissionDenied(
            "شما اجازه ویرایش این فروشگاه را ندارید."
        )

    if (
        membership.role == StoreMembership.Role.OWNER
        and store.vendor.user_id != actor.pk
    ):
        raise PermissionDenied("مالکیت فروشگاه معتبر نیست.")

    changed_fields = set(changed_fields)

    allowed_fields = (
        "name",
        "neighborhood",
        "address",
        "latitude",
        "longitude",
        "phone_number",
        "min_order_amount",
        "delivery_mode",
        "delivery_radius_km",
        "delivery_base_fee",
        "delivery_fee_per_km",
        "free_delivery_threshold",
    )

    changes = {}

    for field in allowed_fields:
        if field in changed_fields:
            value = cleaned_data.get(field)
            if isinstance(value, Decimal):
                value = str(value)
            changes[field] = value

    if "categories" in changed_fields:
        changes["categories"] = sorted(
            int(category.pk)
            for category in cleaned_data["categories"]
        )

    if "primary_category" in changed_fields:
        primary_category = cleaned_data.get("primary_category")
        changes["primary_category"] = (
            int(primary_category.pk) if primary_category else None
        )

    pending_logo = None

    if "logo" in changed_fields:
        pending_logo = cleaned_data.get("logo")
        if not pending_logo:
            changes["remove_logo"] = True

    # تغییرات عملیاتی یا فرم بدون تغییر، درخواست تأیید نمی‌سازند.
    if not changes and not pending_logo:
        return None

    # فقط وقتی تغییر نیازمند تأیید وجود دارد، درخواست قبلی بررسی می‌شود.
    if StoreEditRequest.objects.filter(
        store=store,
        status=StoreEditRequest.Status.PENDING,
    ).exists():
        raise ValidationError(
            "برای این فروشگاه یک درخواست ویرایش در انتظار بررسی وجود دارد."
        )

    return StoreEditRequest.objects.create(
        store=store,
        submitted_by=actor,
        changes=changes,
        pending_logo=pending_logo,
    )


@transaction.atomic
def add_store_member(*, actor, store, mobile, role):
    """
    افزودن مدیر یا کارمند جدید.

    فقط کاربران ثبت‌نام‌شده و فعال بدون سابقه عضویت پذیرفته می‌شوند.
    """
    store = _lock_store(store)
    _require_owner(actor=actor, store=store)
    _validate_member_role(role)

    normalized_mobile = normalize_mobile_e164(mobile)

    target_user = User.objects.select_for_update().filter(
        mobile=normalized_mobile,
        is_active=True,
    ).first()

    if target_user is None:
        raise ValidationError(
            "کاربر فعالی با این شماره موبایل در پین‌مارکت ثبت‌نام نکرده است."
        )

    if target_user.pk == actor.pk:
        raise ValidationError(
            "مالک فروشگاه نمی‌تواند خودش را به‌عنوان عضو اضافه کند."
        )

    if target_user.pk == store.vendor.user_id:
        raise ValidationError(
            "مالک فروشگاه نمی‌تواند عضو عادی همان فروشگاه باشد."
        )

    membership = StoreMembership.objects.select_for_update().filter(
        store=store,
        user=target_user,
    ).first()

    if membership:
        if membership.is_active:
            raise ValidationError(
                "این کاربر از قبل عضو فعال فروشگاه است؛ برای تغییر نقش او "
                "از بخش تغییر نقش استفاده کنید."
            )

        raise ValidationError(
            "این کاربر سابقه عضویت غیرفعال دارد؛ برای بازگرداندن دسترسی "
            "از دکمه فعال‌سازی مجدد استفاده کنید."
        )

    return StoreMembership.objects.create(
        store=store,
        user=target_user,
        role=role,
        is_active=True,
    )


@transaction.atomic
def reactivate_store_member(*, actor, store, member_user):
    """
    فعال‌سازی مجدد عضویت قبلی بدون تغییر نقش و بدون ایجاد رکورد جدید.
    فقط مالک فعلی فروشگاه مجاز است.
    """
    store = _lock_store(store)
    _require_owner(actor=actor, store=store)

    target_user = User.objects.select_for_update().filter(
        pk=member_user.pk,
        is_active=True,
    ).first()

    if target_user is None:
        raise ValidationError(
            "حساب کاربری این شخص فعال نیست؛ امکان فعال‌سازی عضویت وجود ندارد."
        )

    if target_user.pk == store.vendor.user_id:
        raise ValidationError(
            "مالک فعلی فروشگاه نیازی به فعال‌سازی عضویت ندارد."
        )

    membership = StoreMembership.objects.select_for_update().filter(
        store=store,
        user=target_user,
    ).first()

    if membership is None:
        raise ValidationError(
            "سابقه عضویتی برای این کاربر در فروشگاه پیدا نشد."
        )

    if membership.is_active:
        raise ValidationError(
            "عضویت این کاربر از قبل فعال است."
        )

    if membership.role == StoreMembership.Role.OWNER:
        raise ValidationError(
            "فعال‌سازی سابقه مالکیت از این مسیر مجاز نیست؛ "
            "برای واگذاری مالکیت از مسیر انتقال مالکیت استفاده کنید."
        )

    membership.is_active = True
    membership.save(update_fields=["is_active"])
    return membership


@transaction.atomic
def update_store_member_role(*, actor, store, member_user, role):
    """
    تغییر نقش مدیر یا کارمند.

    تغییر نقش مالک از این مسیر مجاز نیست.
    """
    store = _lock_store(store)
    _require_owner(actor=actor, store=store)
    _validate_member_role(role)

    if member_user.pk == store.vendor.user_id:
        raise ValidationError(
            "نقش مالک فقط از مسیر انتقال مالکیت قابل تغییر است."
        )

    membership = StoreMembership.objects.select_for_update().filter(
        store=store,
        user=member_user,
        is_active=True,
    ).first()

    if membership is None:
        raise ValidationError(
            "عضویت فعال این کاربر در فروشگاه پیدا نشد."
        )

    if membership.role == StoreMembership.Role.OWNER:
        raise ValidationError(
            "تغییر نقش مالک از این مسیر مجاز نیست."
        )

    membership.role = role
    membership.save(update_fields=["role"])

    return membership


@transaction.atomic
def deactivate_store_member(*, actor, store, member_user):
    """
    غیرفعال‌کردن عضویت مدیر یا کارمند بدون حذف سابقه.
    """
    store = _lock_store(store)
    _require_owner(actor=actor, store=store)

    if member_user.pk == store.vendor.user_id:
        raise ValidationError(
            "غیرفعال‌کردن مالک از این مسیر مجاز نیست."
        )

    membership = StoreMembership.objects.select_for_update().filter(
        store=store,
        user=member_user,
        is_active=True,
    ).first()

    if membership is None:
        raise ValidationError(
            "عضویت فعال این کاربر در فروشگاه پیدا نشد."
        )

    if membership.role == StoreMembership.Role.OWNER:
        raise ValidationError(
            "مالک را نمی‌توان از مسیر مدیریت اعضا غیرفعال کرد."
        )

    membership.is_active = False
    membership.save(update_fields=["is_active"])

    return membership


@transaction.atomic
def transfer_store_ownership(*, actor, store, new_owner):
    """
    انتقال مالکیت یک فروشگاه به یک کاربر ثبت‌نام‌شده و فعال.

    فروشگاه‌های دیگر مالک قبلی تحت تأثیر قرار نمی‌گیرند.
    عضویت مالک قبلی برای حفظ سابقه باقی می‌ماند.
    """
    store = _lock_store(store)
    old_membership = _require_owner(actor=actor, store=store)

    if new_owner.pk == actor.pk:
        raise ValidationError(
            "مالک فعلی و مالک جدید نمی‌توانند یک نفر باشند."
        )

    # شیء کاربر ورودی ممکن است قدیمی باشد؛ وضعیت حساب را
    # داخل همین تراکنش و با قفل دیتابیس دوباره بررسی می‌کنیم.
    try:
        new_owner = User.objects.select_for_update().get(
            pk=new_owner.pk,
            is_active=True,
        )
    except User.DoesNotExist:
        raise ValidationError(
            "حساب کاربر مقصد وجود ندارد یا غیرفعال است."
        )

    active_owners = list(
        StoreMembership.objects.select_for_update().filter(
            store=store,
            role=StoreMembership.Role.OWNER,
            is_active=True,
        )
    )

    if (
        len(active_owners) != 1
        or active_owners[0].user_id != store.vendor.user_id
        or old_membership.user_id != store.vendor.user_id
    ):
        raise ValidationError(
            "وضعیت مالکیت فروشگاه ناسازگار است؛ انتقال متوقف شد."
        )

    target_membership = StoreMembership.objects.select_for_update().filter(
        store=store,
        user=new_owner,
    ).first()

    if (
        target_membership
        and target_membership.is_active
        and target_membership.role == StoreMembership.Role.OWNER
    ):
        raise ValidationError(
            "کاربر مقصد از قبل مالک فعال این فروشگاه است."
        )

    vendor_name = new_owner.get_full_name() or new_owner.mobile

    new_vendor, _ = Vendor.objects.get_or_create(
        user=new_owner,
        defaults={"name": vendor_name},
    )

    # ابتدا مالک قبلی غیرفعال می‌شود.
    old_membership.is_active = False
    old_membership.save(update_fields=["is_active"])

    # عضویت قبلی مالک جدید را فعال و ارتقا می‌دهیم،
    # یا در صورت نبود عضویت، یک عضویت جدید ایجاد می‌کنیم.
    if target_membership:
        target_membership.role = StoreMembership.Role.OWNER
        target_membership.is_active = True
        target_membership.save(
            update_fields=["role", "is_active"]
        )
    else:
        StoreMembership.objects.create(
            store=store,
            user=new_owner,
            role=StoreMembership.Role.OWNER,
            is_active=True,
        )

    store.vendor = new_vendor
    store.save(update_fields=["vendor"])

    return store
