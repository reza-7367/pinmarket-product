from django.core.exceptions import ObjectDoesNotExist, PermissionDenied, ValidationError
from django.db import transaction
from django.db.models import Case, IntegerField, Q, Value, When

from catalog.models import (
    CatalogRole, CatalogRoleAssignment, CatalogRolePermission, CatalogScope, CatalogScopeType, catalog_assignment_write, catalog_scope_write,
)


def _catalog_object_scope(obj):
    """Return (entity FK field, identity pk, direct category pk); unknown objects fail closed."""
    from catalog.models import (
        AttributeChoice, AttributeDefinition, Brand, Category, Product, ProductModel,
        ProductVariant, VariantPackage, ProductRelationship, ProductRelationshipRevision, CategoryRevision, ProductRevision,
        ProductModelRevision, ProductVariantRevision, AttributeChoiceRevision,
        AttributeDefinitionRevision, BrandRevision, VariantPackageRevision,
    )

    if isinstance(obj, Category):
        return "category", obj.pk, obj.pk
    if isinstance(obj, Product):
        return "product", obj.pk, obj.category_id
    if isinstance(obj, ProductModel):
        category_id = _safe_related_id(obj, "product", "category_id")
        return "product_model", obj.pk, category_id
    if isinstance(obj, ProductVariant):
        category_id = _safe_related_id(obj, "product", "category_id")
        return "product_variant", obj.pk, category_id
    if isinstance(obj, AttributeDefinition):
        return "attribute_definition", obj.pk, None
    if isinstance(obj, AttributeChoice):
        return "attribute_choice", obj.pk, None
    if isinstance(obj, Brand):
        return "brand", obj.pk, None
    if isinstance(obj, VariantPackage):
        category_id = _safe_related_id(
            obj,
            "product_variant",
            "product",
            "category_id",
        )
        return "variant_package", obj.pk, category_id
    if isinstance(obj, ProductRelationship):
        return "product_relationship", obj.pk, None
    if isinstance(obj, AttributeDefinitionRevision):
        return "attribute_definition", obj.attribute_definition_id, None
    if isinstance(obj, AttributeChoiceRevision):
        return "attribute_choice", obj.attribute_choice_id, None
    if isinstance(obj, BrandRevision):
        return "brand", obj.brand_id, None
    if isinstance(obj, VariantPackageRevision):
        category_id = _safe_related_id(
            obj,
            "variant_package",
            "product_variant",
            "product",
            "category_id",
        )
        return "variant_package", obj.variant_package_id, category_id
    if isinstance(obj, ProductRelationshipRevision):
        return "product_relationship", obj.relationship_id, None
    if isinstance(obj, CategoryRevision):
        return "category", obj.category_id, obj.category_id
    if isinstance(obj, ProductRevision):
        return "product", obj.product_id, obj.product.category_id
    if isinstance(obj, ProductModelRevision):
        return "product_model", obj.product_model_id, obj.product_model.product.category_id
    if isinstance(obj, ProductVariantRevision):
        return "product_variant", obj.product_variant_id, obj.product_variant.product.category_id
    return None, None, None


def _safe_related_id(obj, *path):
    current = obj
    try:
        for attribute in path:
            current = getattr(current, attribute)
        return current
    except (AttributeError, ObjectDoesNotExist):
        return None


def _scope_object(scope):
    if scope.scope_type == CatalogScopeType.GLOBAL:
        return None
    for field in (
        "category", "product", "product_model", "product_variant",
        "attribute_definition", "attribute_choice", "brand", "variant_package", "product_relationship",
    ):
        if getattr(scope, f"{field}_id") is not None:
            return getattr(scope, field)
    return None


def has_catalog_permission(user, permission_code, *, obj=None, lock=False):
    """Deny-by-default authorization; locked checks use the narrowest authority."""
    if not getattr(user, "is_authenticated", False) or not getattr(user, "is_active", False):
        return False
    if not isinstance(permission_code, str) or not permission_code:
        return False

    if lock:
        # Match require_catalog_permissions(): lock every candidate Assignment
        # in PK order, then resolve ENTITY -> CATEGORY -> GLOBAL, PK tie-break.
        try:
            require_catalog_permissions(user, ((permission_code, obj),))
        except PermissionDenied:
            return False
        return True

    permitted_roles = CatalogRolePermission.objects.filter(
        permission__code=permission_code
    ).values("role")
    assignments = CatalogRoleAssignment.objects.filter(
        user_id=user.pk,
        is_active=True,
        role__in=permitted_roles,
    )

    if obj is None:
        return assignments.filter(scope__scope_type=CatalogScopeType.GLOBAL).exists()

    entity_field, entity_id, category_id = _catalog_object_scope(obj)
    if entity_field is None or entity_id is None:
        return False

    scope_match = Q(scope__scope_type=CatalogScopeType.GLOBAL)
    if category_id is not None:
        scope_match |= Q(scope__scope_type=CatalogScopeType.CATEGORY, scope__category_id=category_id)
    scope_match |= Q(**{"scope__scope_type": CatalogScopeType.ENTITY, f"scope__{entity_field}_id": entity_id})
    return assignments.filter(scope_match).exists()




def _permission_assignment_rank(assignment, permission_code, obj, permission_roles):
    """Resolve one permission against a pre-locked Assignment set."""
    if not assignment.is_active or assignment.role not in permission_roles.get(permission_code, set()):
        return None
    scope = assignment.scope
    if scope is None:
        return None
    entity_field, entity_id, category_id = _catalog_object_scope(obj) if obj is not None else (None, None, None)
    if obj is None:
        return 1 if scope.scope_type == CatalogScopeType.GLOBAL else None
    if entity_field is None or entity_id is None:
        return None
    if (
        scope.scope_type == CatalogScopeType.ENTITY
        and getattr(scope, f"{entity_field}_id", None) == entity_id
    ):
        return 1
    if (
        category_id is not None
        and scope.scope_type == CatalogScopeType.CATEGORY
        and scope.category_id == category_id
    ):
        return 2
    if scope.scope_type == CatalogScopeType.GLOBAL:
        return 3
    return None

def _select_narrowest_permission_assignment(assignments, permission_code, obj, permission_roles):
    """Choose ENTITY, then CATEGORY, then GLOBAL; use Assignment PK for ties."""
    ranked = []
    for assignment in assignments:
        rank = _permission_assignment_rank(assignment, permission_code, obj, permission_roles)
        if rank is not None:
            ranked.append((rank, assignment.pk, assignment))
    if not ranked:
        return None
    return min(ranked, key=lambda item: (item[0], item[1]))[2]


_SCOPE_TYPE_CODES = {
    CatalogScopeType.GLOBAL: 1,
    CatalogScopeType.CATEGORY: 2,
    CatalogScopeType.ENTITY: 3,
}


def resolve_product_create_authority(actor, category_id):
    """Read-only, lock-free hint: (scope_type_code, scope_id) of the narrowest edit_draft authority.

    It only tells the signer which Scope to claim. It is NOT an authorization decision: the
    database function ``consume_signed_command`` re-evaluates authority under the Global Lock
    Order and rejects a stale claim (PM001) or a missing authority (42501).
    """
    if not getattr(actor, "is_authenticated", False) or not getattr(actor, "is_active", False) \
            or not getattr(actor, "pk", None):
        return None
    permission_roles = {
        "catalog.edit_draft": set(
            CatalogRolePermission.objects.filter(permission__code="catalog.edit_draft")
            .values_list("role", flat=True)
        )
    }
    if not permission_roles["catalog.edit_draft"]:
        return None
    from catalog.models import Category

    category = Category(pk=category_id)
    entity_field, entity_id, scope_category_id = _catalog_object_scope(category)
    if entity_field is None or entity_id is None:
        return None
    scope_match = (
        Q(scope__scope_type=CatalogScopeType.GLOBAL)
        | Q(scope__scope_type=CatalogScopeType.ENTITY, **{f"scope__{entity_field}_id": entity_id})
        | Q(scope__scope_type=CatalogScopeType.CATEGORY, scope__category_id=scope_category_id)
    )
    candidates = list(
        CatalogRoleAssignment.objects.select_related("scope")
        .filter(user_id=actor.pk, is_active=True, role__in=permission_roles["catalog.edit_draft"])
        .filter(scope_match)
        .order_by("pk")
    )
    selected = _select_narrowest_permission_assignment(
        candidates, "catalog.edit_draft", category, permission_roles
    )
    if selected is None:
        return None
    return _SCOPE_TYPE_CODES[selected.scope.scope_type], selected.scope_id


def require_catalog_permissions(actor, checks):
    """Lock all Assignment candidates once in PK order, then resolve every check fail-closed."""
    if not getattr(actor, "is_authenticated", False) or not getattr(actor, "is_active", False):
        raise PermissionDenied("کاربر احراز هویت‌شده و فعال لازم است.")
    checks = tuple(checks or ())
    if not checks:
        raise ValidationError("حداقل یک بررسی مجوز لازم است.")

    permission_codes = {permission_code for permission_code, _ in checks}
    if any(not isinstance(permission_code, str) or not permission_code for permission_code in permission_codes):
        raise ValidationError("کد مجوز معتبر نیست.")

    permission_roles = {
        code: set(
            CatalogRolePermission.objects.filter(permission__code=code)
            .values_list("role", flat=True)
        )
        for code in permission_codes
    }
    permitted_roles = set().union(*permission_roles.values())
    if not permitted_roles:
        raise PermissionDenied("مجوز درخواستی در رجیستری نقش‌ها تعریف نشده است.")

    candidate_scope_match = Q(scope__scope_type=CatalogScopeType.GLOBAL)
    for permission_code, obj in checks:
        if obj is None:
            continue
        entity_field, entity_id, category_id = _catalog_object_scope(obj)
        if entity_field is None or entity_id is None:
            raise PermissionDenied("هدف مجوز معتبر نیست.")
        candidate_scope_match |= Q(
            scope__scope_type=CatalogScopeType.ENTITY,
            **{f"scope__{entity_field}_id": entity_id},
        )
        if category_id is not None:
            candidate_scope_match |= Q(
                scope__scope_type=CatalogScopeType.CATEGORY,
                scope__category_id=category_id,
            )

    # Include inactive candidates: a concurrent revoke/reactivation must not
    # change the selected Assignment after the lock set has been established.
    locked_assignments = list(
        CatalogRoleAssignment.objects.select_related("scope")
        .filter(user_id=actor.pk, role__in=permitted_roles)
        .filter(candidate_scope_match)
        .select_for_update(of=("self",))
        .order_by("pk")
    )
    by_check = []
    for permission_code, obj in checks:
        selected = _select_narrowest_permission_assignment(
            locked_assignments, permission_code, obj, permission_roles
        )
        if selected is None:
            raise PermissionDenied("مجوز درخواستی وجود ندارد.")
        by_check.append(selected)

    # Return the actor unchanged; callers may use the helper only as a
    # fail-closed authorization barrier while retaining existing APIs.
    return actor


def _catalog_scope_authority(user, target_scope, *, lock=False):
    """Return the narrowest active assignment that currently grants scope management."""
    assignments = _catalog_scope_authority_candidates(user, target_scope)
    if assignments is None:
        return None
    if lock:
        assignments = assignments.select_for_update(of=("self",))
    return assignments.first()


def _catalog_scope_authority_candidates(user, target_scope):
    """Ranked queryset of every assignment that could grant scope management (or None)."""
    if not getattr(user, "is_authenticated", False) or not getattr(user, "is_active", False):
        return None

    permitted_roles = CatalogRolePermission.objects.filter(
        permission__code="catalog.permission_manage"
    ).values("role")
    assignments = CatalogRoleAssignment.objects.filter(
        user_id=user.pk, is_active=True, role__in=permitted_roles
    )

    global_match = Q(scope__scope_type=CatalogScopeType.GLOBAL)
    if target_scope.scope_type == CatalogScopeType.GLOBAL:
        scope_match = global_match
        rank = Case(
            When(scope__scope_type=CatalogScopeType.GLOBAL, then=Value(1)),
            default=Value(2),
            output_field=IntegerField(),
        )
    elif target_scope.scope_type == CatalogScopeType.CATEGORY:
        category_match = Q(
            scope__scope_type=CatalogScopeType.CATEGORY,
            scope__category_id=target_scope.category_id,
        )
        scope_match = global_match | category_match
        rank = Case(
            When(category_match, then=Value(1)),
            When(scope__scope_type=CatalogScopeType.GLOBAL, then=Value(2)),
            default=Value(3),
            output_field=IntegerField(),
        )
    elif target_scope.scope_type == CatalogScopeType.ENTITY:
        target = _scope_object(target_scope)
        entity_field, entity_id, category_id = _catalog_object_scope(target)
        if entity_field is None or entity_id is None:
            return None
        exact_match = Q(
            **{
                "scope__scope_type": CatalogScopeType.ENTITY,
                f"scope__{entity_field}_id": entity_id,
            }
        )
        scope_match = global_match | exact_match
        rank_cases = [When(exact_match, then=Value(1))]
        if category_id is not None:
            category_match = Q(
                scope__scope_type=CatalogScopeType.CATEGORY,
                scope__category_id=category_id,
            )
            scope_match |= category_match
            rank_cases.append(When(category_match, then=Value(2)))
        rank_cases.append(When(scope__scope_type=CatalogScopeType.GLOBAL, then=Value(3)))
        rank = Case(*rank_cases, default=Value(4), output_field=IntegerField())
    else:
        return None

    assignments = assignments.filter(scope_match).annotate(
        _authority_rank=rank
    ).order_by("_authority_rank", "pk")
    return assignments


def _has_catalog_scope_permission(user, target_scope, *, lock=False):
    return _catalog_scope_authority(user, target_scope, lock=lock) is not None



def _lock_scope_target_identity(target):
    """Lock the target identity chain before Scope and authority rows.

    Product category transfers lock Category endpoints before Product-family
    identities. Scope creation follows that same prefix and re-reads the
    locked chain so a stale discovery read cannot authorize a moved target.
    """
    from catalog.models import (
        AttributeChoice, AttributeDefinition, Brand, Category, Product,
        ProductModel, ProductRelationship, ProductVariant, VariantPackage,
    )

    if isinstance(target, Category):
        return Category.objects.select_for_update().get(pk=target.pk)

    if isinstance(target, (Product, ProductModel, ProductVariant, VariantPackage)):
        from catalog.services.lifecycle import lock_identity_set

        variant_id = None
        if isinstance(target, Product):
            product_id = target.pk
        elif isinstance(target, ProductModel):
            product_id = ProductModel.objects.values_list(
                "product_id", flat=True
            ).get(pk=target.pk)
        elif isinstance(target, ProductVariant):
            variant_row = ProductVariant.objects.only(
                "product_id", "product_model_id"
            ).get(pk=target.pk)
            product_id = variant_row.product_id
            discovered_model_id = variant_row.product_model_id
        else:
            variant_id = VariantPackage.objects.values_list(
                "product_variant_id", flat=True
            ).get(pk=target.pk)
            variant_row = ProductVariant.objects.only(
                "product_id", "product_model_id"
            ).get(pk=variant_id)
            product_id = variant_row.product_id
            discovered_model_id = variant_row.product_model_id

        discovered_category_id = Product.objects.values_list(
            "category_id", flat=True
        ).get(pk=product_id)
        if discovered_category_id is not None:
            Category.objects.select_for_update().get(pk=discovered_category_id)

        if isinstance(target, VariantPackage):
            variant = ProductVariant.objects.get(pk=variant_id)
            locked = lock_identity_set([variant])
            locked_variant = locked[("product_variant", variant_id)]
            locked_target = VariantPackage.objects.select_for_update().get(pk=target.pk)
            if (
                locked_variant.product_id != product_id
                or locked_variant.product_model_id != discovered_model_id
                or locked_target.product_variant_id != locked_variant.pk
            ):
                raise ValidationError(
                    "زنجیره هویت بسته هم‌زمان تغییر کرده است؛ عملیات را از ابتدا تکرار کنید."
                )
        else:
            locked = lock_identity_set([target])
            if isinstance(target, Product):
                locked_target = locked[("product", target.pk)]
            elif isinstance(target, ProductModel):
                locked_target = locked[("product_model", target.pk)]
                if locked_target.product_id != product_id:
                    raise ValidationError(
                        "والد مدل هم‌زمان تغییر کرده است؛ عملیات را از ابتدا تکرار کنید."
                    )
            else:
                locked_target = locked[("product_variant", target.pk)]
                if (
                    locked_target.product_id != product_id
                    or locked_target.product_model_id != discovered_model_id
                ):
                    raise ValidationError(
                        "والد گونه هم‌زمان تغییر کرده است؛ عملیات را از ابتدا تکرار کنید."
                    )

        locked_product = locked[("product", product_id)]
        if locked_product.category_id != discovered_category_id:
            raise ValidationError(
                "دسته‌بندی محصول هم‌زمان تغییر کرده است؛ عملیات را از ابتدا تکرار کنید."
            )
        return locked_target

    if isinstance(target, (AttributeDefinition, AttributeChoice, Brand, ProductRelationship)):
        return target.__class__.objects.select_for_update().get(pk=target.pk)

    raise ValidationError("نوع هویت برای ایجاد دامنه کاتالوگ پشتیبانی نمی‌شود.")

def _catalog_role_permission_codes(role):
    return frozenset(
        CatalogRolePermission.objects.filter(role=role).values_list(
            "permission__code", flat=True
        )
    )


@transaction.atomic
def get_or_create_catalog_scope(*, actor, scope_type, target=None):
    from catalog.models import (
        AttributeChoice, AttributeDefinition, Brand, Category, Product, ProductModel,
        ProductVariant, VariantPackage, ProductRelationship,
    )
    if scope_type == CatalogScopeType.GLOBAL:
        raise ValidationError("دامنه GLOBAL فقط از فرمان راه‌اندازی اولیه ایجاد می‌شود.")
    if scope_type == CatalogScopeType.CATEGORY:
        if not isinstance(target, Category) or target.pk is None:
            raise ValidationError({"target": "برای دامنه CATEGORY یک دسته‌بندی ثبت‌شده لازم است."})
        field = "category"
    elif scope_type == CatalogScopeType.ENTITY:
        target_fields = (
            (Category, "category"), (Product, "product"), (ProductModel, "product_model"),
            (ProductVariant, "product_variant"), (ProductRelationship, "product_relationship"), (AttributeDefinition, "attribute_definition"),
            (AttributeChoice, "attribute_choice"), (Brand, "brand"), (VariantPackage, "variant_package"),
        )
        field = next((name for cls, name in target_fields if isinstance(target, cls)), None)
        if field is None or getattr(target, "pk", None) is None:
            raise ValidationError({"target": "دامنه ENTITY باید یک هویت کاتالوگ ثبت‌شده داشته باشد."})
    else:
        raise ValidationError({"scope_type": "نوع دامنه معتبر نیست."})

    # Lock and re-read the target before touching Scope or authority rows.
    # This preserves Category -> Product-family -> target -> Scope -> Assignment.
    target = _lock_scope_target_identity(target)
    candidate_scope = CatalogScope(scope_type=scope_type, **{f"{field}_id": target.pk})
    filters = {"scope_type": scope_type, f"{field}_id": target.pk}
    # Existing-scope operations follow the same lock order as grant/revoke:
    # scope row first, then the actor's role-assignment row(s). Checking the
    # assignment first here could deadlock with a concurrent grant/revoke that
    # already holds this scope and is waiting for the same assignment.
    existing = CatalogScope.objects.select_for_update().filter(**filters).first()
    if existing:
        if not _has_catalog_scope_permission(actor, existing, lock=True):
            raise PermissionDenied("مجوز مدیریت دامنه‌های کاتالوگ در این محدوده وجود ندارد.")
        return existing, False
    # No scope row exists to lock yet. Authorize before creating it; a racing
    # creator is serialized by the unique scope constraint/get_or_create.
    if not _has_catalog_scope_permission(actor, candidate_scope, lock=True):
        raise PermissionDenied("مجوز مدیریت دامنه‌های کاتالوگ در این محدوده وجود ندارد.")
    with catalog_scope_write():
        scope, created = CatalogScope.objects.get_or_create(**filters)
    if created:
        from .audit import record_catalog_event
        record_catalog_event(
            actor=actor,
            action="CATALOG_SCOPE_CREATED",
            entity=scope,
            event_type="catalog.governance.scope_created.v1",
            payload={"scope_id": scope.pk, "scope_type": scope.scope_type},
            after_state={"scope_id": scope.pk, "scope_type": scope.scope_type},
            reason="Catalog authorization scope created",
        )
    return scope, created


@transaction.atomic
def grant_catalog_role(*, actor, user, role, scope):
    if role not in CatalogRole.values:
        raise ValidationError({"role": "نقش کاتالوگ معتبر نیست."})
    if not isinstance(scope, CatalogScope) or scope.pk is None:
        raise ValidationError({"scope": "دامنه ثبت‌شده کاتالوگ لازم است."})
    if getattr(user, "pk", None) is None or not getattr(user, "is_active", False):
        raise ValidationError("انتساب نقش به کاربر غیرفعال مجاز نیست.")
    if getattr(actor, "pk", None) == user.pk:
        raise PermissionDenied("اعطای نقش کاتالوگ به خود مجاز نیست.")
    scope = CatalogScope.objects.select_for_update().get(pk=scope.pk)
    authority = _catalog_scope_authority(actor, scope, lock=True)
    if authority is None:
        raise PermissionDenied("مجوز مدیریت نقش‌های کاتالوگ در این دامنه وجود ندارد.")
    requested_permissions = _catalog_role_permission_codes(role)
    authority_permissions = _catalog_role_permission_codes(authority.role)
    if not requested_permissions.issubset(authority_permissions):
        raise PermissionDenied("نقش درخواستی شامل مجوزهایی خارج از اختیار اعطاکننده است.")
    existing = CatalogRoleAssignment.objects.select_for_update().filter(
        user=user, role=role, scope=scope, is_active=True
    ).first()
    if existing:
        return existing
    with catalog_assignment_write():
        assignment = CatalogRoleAssignment.objects.create(
            user=user, role=role, scope=scope, created_by=actor
        )
    from .audit import record_catalog_event
    record_catalog_event(
        actor=actor,
        action="CATALOG_ROLE_GRANTED",
        entity=scope,
        event_type="catalog.governance.role_granted.v1",
        payload={
            "assignment_id": assignment.pk,
            "user_id": user.pk,
            "role": role,
            "scope_id": scope.pk,
            "grantor_user_id": actor.pk,
            "grantor_role": authority.role,
            "authority_assignment_id": authority.pk,
            "authority_scope_id": authority.scope_id,
        },
        after_state={
            "assignment_id": assignment.pk,
            "user_id": user.pk,
            "role": role,
            "is_active": True,
        },
        reason="Catalog role grant",
    )
    return assignment


def _lock_authority_and_target_assignments(actor, scope, target_pk):
    """CL-1/CL-2: lock every authority candidate and the target in ONE ascending-pk statement.

    Returns the authority re-selected from rows that are already locked (or None).
    A candidate that appears between the discovery read and the lock is handled by
    repeating the whole step, so no assignment is ever locked out of pk order.
    """
    for _ in range(5):
        candidates = _catalog_scope_authority_candidates(actor, scope)
        ids = {target_pk}
        if candidates is not None:
            ids.update(candidates.values_list("pk", flat=True))
        locked = set(
            CatalogRoleAssignment.objects.select_for_update(of=("self",))
            .filter(pk__in=ids)
            .order_by("pk")
            .values_list("pk", flat=True)
        )
        authority = _catalog_scope_authority(actor, scope, lock=False)
        if authority is None or authority.pk in locked:
            return authority
    raise PermissionDenied("مجوز مدیریت نقش‌های کاتالوگ در این دامنه وجود ندارد.")


@transaction.atomic
def revoke_catalog_role(*, actor, assignment):
    scope_id = CatalogRoleAssignment.objects.values_list("scope_id", flat=True).get(pk=assignment.pk)
    # CL-4: Scope first, never after an assignment.
    scope = CatalogScope.objects.select_for_update().get(pk=scope_id)
    # CL-1..CL-3: all assignments in one ascending-pk statement, authority re-selected from locked rows.
    authority = _lock_authority_and_target_assignments(actor, scope, assignment.pk)
    if authority is None:
        raise PermissionDenied("مجوز مدیریت نقش‌های کاتالوگ در این دامنه وجود ندارد.")
    assignment = CatalogRoleAssignment.objects.select_for_update().get(pk=assignment.pk)
    assignment.scope = scope
    if not assignment.is_active:
        return False
    if assignment.role == CatalogRole.ADMIN and assignment.scope.scope_type == CatalogScopeType.GLOBAL:
        remaining = CatalogRoleAssignment.objects.filter(
            role=CatalogRole.ADMIN, scope=assignment.scope, is_active=True
        ).exclude(pk=assignment.pk).count()
        if remaining == 0:
            raise ValidationError("آخرین مدیر سراسری کاتالوگ را نمی‌توان لغو کرد.")
    with catalog_assignment_write():
        revoked = assignment.revoke(actor=actor)
    if revoked:
        from .audit import record_catalog_event
        record_catalog_event(
            actor=actor,
            action="CATALOG_ROLE_REVOKED",
            entity=scope,
            event_type="catalog.governance.role_revoked.v1",
            payload={
                "assignment_id": assignment.pk,
                "user_id": assignment.user_id,
                "role": assignment.role,
                "scope_id": scope.pk,
                "revoker_user_id": actor.pk,
                "revoker_role": authority.role,
                "authority_assignment_id": authority.pk,
                "authority_scope_id": authority.scope_id,
            },
            before_state={
                "assignment_id": assignment.pk,
                "user_id": assignment.user_id,
                "role": assignment.role,
                "is_active": True,
            },
            after_state={
                "assignment_id": assignment.pk,
                "user_id": assignment.user_id,
                "role": assignment.role,
                "is_active": False,
            },
            reason="Catalog role revocation",
        )
    return revoked


def require_catalog_permission(actor, permission_code, *, obj=None, lock=True):
    """Enforce a catalog permission at the service boundary; deny by default.

    Callers may perform an unlocked preflight before domain locks, but must
    repeat the check with the default locked mode before committing a mutation.
    """
    if not has_catalog_permission(actor, permission_code, obj=obj, lock=lock):
        raise PermissionDenied("مجوز لازم برای این عملیات کاتالوگ وجود ندارد.")
    return actor
