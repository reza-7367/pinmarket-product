from django.core.exceptions import ValidationError

from catalog.models import AttributeChoiceRevision, CategoryAttribute, CategoryRevision


def _category_revision_chain(category_revision):
    chain, seen = [], set()
    cursor = category_revision
    while cursor is not None:
        if cursor.pk in seen:
            raise ValidationError("چرخه در زنجیره نسخه‌های دسته‌بندی شناسایی شد.")
        seen.add(cursor.pk)
        chain.append(cursor)
        cursor = cursor.parent_revision
    return list(reversed(chain))


def validate_category_attribute_inheritance(
    *, category_revision_id, attribute_definition_id, is_enabled, is_required,
    allowed_choice_mode="ALL", allowed_choice_ids=None
):
    category_revision = CategoryRevision.objects.select_related("parent_revision").get(
        pk=category_revision_id
    )
    if category_revision.parent_revision_id is None:
        return
    for ancestor in reversed(_category_revision_chain(category_revision.parent_revision)):
        inherited = CategoryAttribute.objects.filter(
            category_revision=ancestor,
            attribute_definition_id=attribute_definition_id,
        ).first()
        if inherited is None:
            continue
        if inherited.is_enabled and inherited.is_required:
            if not is_enabled:
                raise ValidationError({"is_enabled": "ویژگی اجباریِ به‌ارث‌رسیده را نمی‌توان غیرفعال کرد."})
            if not is_required:
                raise ValidationError({"is_required": "الزام ویژگی اجباریِ به‌ارث‌رسیده را نمی‌توان تضعیف کرد."})
        if inherited.allowed_choice_mode == "RESTRICTED":
            if allowed_choice_mode != "RESTRICTED":
                raise ValidationError({"allowed_choice_mode": "محدودیت گزینه‌های والد را نمی‌توان حذف کرد."})
            if allowed_choice_ids is not None:
                parent_ids = set(inherited.allowed_choices.values_list(
                    "choice_revision__attribute_choice_id", flat=True
                ))
                if not set(allowed_choice_ids).issubset(parent_ids):
                    raise ValidationError({"allowed_choice_revision_ids": "گزینه‌های زیر‌دسته باید زیرمجموعه گزینه‌های والد باشند."})
        break


def get_effective_category_attributes(*, category_revision_id, include_disabled=False):
    category_revision = CategoryRevision.objects.select_related("parent_revision").get(
        pk=category_revision_id
    )
    effective = {}
    for revision in _category_revision_chain(category_revision):
        configs = CategoryAttribute.objects.filter(category_revision=revision).select_related(
            "attribute_definition", "attribute_definition_revision"
        ).prefetch_related("allowed_choices__choice_revision")
        for config in configs:
            effective[config.attribute_definition_id] = config
    configs = list(effective.values())
    return configs if include_disabled else [c for c in configs if c.is_enabled]


def validate_category_attribute_choice_set(*, category_attribute, choice_revision_ids):
    ids = list(choice_revision_ids)
    if len(ids) != len(set(ids)):
        raise ValidationError("گزینه تکراری مجاز نیست.")
    revisions = list(AttributeChoiceRevision.objects.select_related(
        "attribute_choice", "attribute_choice__attribute_definition"
    ).filter(pk__in=ids))
    if len(revisions) != len(ids):
        raise ValidationError("یک یا چند نسخه گزینه یافت نشد.")
    for revision in revisions:
        if (
            revision.status != "PUBLISHED"
            or not revision.is_active
            or revision.attribute_choice.attribute_definition_id != category_attribute.attribute_definition_id
        ):
            raise ValidationError("گزینه باید فعال، منتشرشده و متعلق به همان تعریف ویژگی باشد.")
    validate_category_attribute_inheritance(
        category_revision_id=category_attribute.category_revision_id,
        attribute_definition_id=category_attribute.attribute_definition_id,
        is_enabled=category_attribute.is_enabled,
        is_required=category_attribute.is_required,
        allowed_choice_mode=category_attribute.allowed_choice_mode,
        allowed_choice_ids=[r.attribute_choice_id for r in revisions],
    )
    return revisions
