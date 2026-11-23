from django.core.exceptions import ValidationError

from catalog.models import Product, ProductModel, ProductVariant


def lock_identity_set(identities, *, lock=True):
    """Lock all identities and ancestors in global Product -> Model -> Variant order."""
    product_ids = set()
    model_ids = set()
    variant_ids = set()

    for identity in identities:
        if not getattr(identity, "pk", None):
            raise ValidationError("هویت ثبت‌شده برای کنترل چرخه عمر لازم است.")
        if isinstance(identity, Product):
            product_ids.add(identity.pk)
        elif isinstance(identity, ProductModel):
            row = ProductModel.objects.only("product_id").get(pk=identity.pk)
            product_ids.add(row.product_id)
            model_ids.add(identity.pk)
        elif isinstance(identity, ProductVariant):
            row = ProductVariant.objects.only("product_id", "product_model_id").get(pk=identity.pk)
            product_ids.add(row.product_id)
            if row.product_model_id is not None:
                model_ids.add(row.product_model_id)
            variant_ids.add(identity.pk)
        else:
            raise ValidationError("نوع هویت برای کنترل چرخه عمر پشتیبانی نمی‌شود.")

    product_qs = Product.objects.filter(pk__in=sorted(product_ids)).order_by("pk")
    model_qs = ProductModel.objects.filter(pk__in=sorted(model_ids)).order_by("pk")
    variant_qs = ProductVariant.objects.filter(pk__in=sorted(variant_ids)).order_by("pk")
    if lock:
        product_qs = product_qs.select_for_update()
        model_qs = model_qs.select_for_update()
        variant_qs = variant_qs.select_for_update()
    products = {row.pk: row for row in product_qs}
    models = {row.pk: row for row in model_qs}
    variants = {row.pk: row for row in variant_qs}
    return {
        **{("product", pk): row for pk, row in products.items()},
        **{("product_model", pk): row for pk, row in models.items()},
        **{("product_variant", pk): row for pk, row in variants.items()},
    }


def _identity_key(identity):
    if isinstance(identity, Product):
        return "product", identity.pk
    if isinstance(identity, ProductModel):
        return "product_model", identity.pk
    if isinstance(identity, ProductVariant):
        return "product_variant", identity.pk
    raise ValidationError("نوع هویت برای کنترل چرخه عمر پشتیبانی نمی‌شود.")


def lock_identity_chain(identity):
    locked = lock_identity_set([identity])
    return locked[_identity_key(identity)]


def _is_effectively_active(identity, locked):
    if identity.lifecycle_status != "ACTIVE":
        return False
    if isinstance(identity, Product):
        return True
    if isinstance(identity, ProductModel):
        parent = locked.get(("product", identity.product_id))
        if parent is None:
            parent = Product.objects.get(pk=identity.product_id)
        return parent.lifecycle_status == "ACTIVE"
    if isinstance(identity, ProductVariant):
        product = locked.get(("product", identity.product_id))
        if product is None:
            product = Product.objects.get(pk=identity.product_id)
        if product.lifecycle_status != "ACTIVE":
            return False
        if identity.product_model_id is None:
            return True
        model = locked.get(("product_model", identity.product_model_id))
        if model is None:
            model = ProductModel.objects.get(pk=identity.product_model_id)
        return model.lifecycle_status == "ACTIVE"
    return False


def identity_chain_is_active(identity, *, lock=False):
    locked = lock_identity_set([identity], lock=lock)
    identity = locked[_identity_key(identity)]
    return _is_effectively_active(identity, locked)


def require_effectively_active(identity, *, lock=False):
    if not identity_chain_is_active(identity, lock=lock):
        raise ValidationError(
            "هویت یا یکی از والدهای آن بازنشسته است و برای عملیات جدید قابل استفاده نیست."
        )
    return identity


def require_identity_set_effectively_active(identities):
    identities = list(identities)
    locked = lock_identity_set(identities)
    for identity in identities:
        current = locked[_identity_key(identity)]
        if not _is_effectively_active(current, locked):
            raise ValidationError(
                "هویت یا یکی از والدهای آن بازنشسته است و برای عملیات جدید قابل استفاده نیست."
            )
    return locked
