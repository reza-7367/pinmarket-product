"""Read-only Category transfer validation primitives.

These helpers deliberately do not mutate Product.category. A future transfer
service must acquire both endpoint Category identity locks in ascending PK
order, then the Product lock, before calling the leaf validator.
"""

from django.core.exceptions import ValidationError
from django.db.models import F, Q

from catalog.models import Category


def lock_category_transfer_endpoints(*, source_category_id, target_category_id):
    """Lock source and target Category identities in stable order.

    Returns a mapping keyed by Category PK. The caller must acquire the
    Product lock only after this function returns, preserving the global
    Category -> Product -> transfer aggregate -> authority Assignment order.
    """
    if source_category_id == target_category_id:
        raise ValidationError("دسته مبدأ و مقصد انتقال باید متفاوت باشند.")
    category_ids = sorted({source_category_id, target_category_id})
    categories = list(
        Category.objects.select_for_update().filter(pk__in=category_ids).order_by("pk")
    )
    by_id = {category.pk: category for category in categories}
    if set(by_id) != set(category_ids):
        raise ValidationError("دسته مبدأ یا مقصد انتقال وجود ندارد.")
    return by_id


def validate_published_leaf_category(*, category_id):
    """Return a valid current published leaf Category, failing closed.

    Call only after the caller has locked the target Category identity. All
    hierarchy writers lock the parent identity too, so that lock serializes
    this predicate against child-edge creation and publication.
    """
    try:
        category = Category.objects.select_related("current_published_revision").get(pk=category_id)
    except Category.DoesNotExist as exc:
        raise ValidationError("دسته مقصد وجود ندارد.") from exc

    current = category.current_published_revision
    if (
        current is None
        or current.category_id != category.pk
        or current.status != "PUBLISHED"
    ):
        raise ValidationError("دسته مقصد باید نسخه جاری معتبر و منتشرشده داشته باشد.")

    malformed_current_pointer = Category.objects.filter(
        current_published_revision__isnull=False
    ).filter(
        Q(current_published_revision__status__isnull=True)
        | ~Q(current_published_revision__status="PUBLISHED")
        | ~Q(current_published_revision__category_id=F("pk"))
    ).exists()
    if malformed_current_pointer:
        raise ValidationError("وضعیت جاری ساختار دسته‌بندی معتبر نیست؛ انتقال متوقف شد.")

    published_without_pointer = Category.objects.filter(
        current_published_revision__isnull=True,
        revisions__status="PUBLISHED",
    ).exists()
    if published_without_pointer:
        raise ValidationError("یک دسته منتشرشده فاقد اشاره‌گر نسخه جاری است؛ انتقال متوقف شد.")

    has_current_child = Category.objects.filter(
        current_published_revision__parent_revision__category_id=category.pk,
    ).exclude(pk=category.pk).exists()
    if has_current_child:
        raise ValidationError("دسته مقصد برگ دارد و نمی‌تواند مقصد انتقال محصول باشد.")

    return category
