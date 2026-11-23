import csv
import json
from datetime import datetime, timezone
from pathlib import Path

from django.core.management.base import BaseCommand, CommandError
from django.db import connections, transaction
from django.db.models import Exists, OuterRef, F, Q

from catalog.models import (
    Category, CategoryRevision, Product, ProductModelRevision,
    ProductVariantRevision, VariantPackageRevision,
)


_VALID_REVISION_STATUSES = {"DRAFT", "PUBLISHED"}


def _category_identity_is_valid(category):
    if category is None:
        return False
    current = category.current_published_revision
    return bool(
        current is not None
        and current.category_id == category.pk
        and current.status == "PUBLISHED"
    )


def _revision_evidence(revision):
    category_revision = revision.category_revision
    category = category_revision.category
    current_category_revision = category.current_published_revision
    current_category_revision_id = (
        current_category_revision.pk if current_category_revision is not None else None
    )
    category_revision_is_current_published = bool(
        current_category_revision is not None
        and current_category_revision.pk == category_revision.pk
        and current_category_revision.category_id == category.pk
        and current_category_revision.status == "PUBLISHED"
        and category_revision.status == "PUBLISHED"
    )
    return {
        "product_revision_id": revision.pk,
        "product_revision_product_id": revision.product_id,
        "product_revision_status": revision.status,
        "category_revision_id": category_revision.pk,
        "category_revision_status": category_revision.status,
        "category_current_published_revision_id": current_category_revision_id,
        "category_revision_is_current_published": category_revision_is_current_published,
        "category_id": category_revision.category_id,
        "category_identity_valid": _category_identity_is_valid(category),
    }


def analyze_category_hierarchy(categories):
    """Validate current Category pointers, detect cycles, and identify parents."""
    malformed_reasons = {}
    current_parent_ids = set()
    parent_by_category = {}
    category_count = 0

    def mark(category_id, reason):
        malformed_reasons.setdefault(category_id, set()).add(reason)

    for category in categories:
        category_count += 1
        current = category.current_published_revision
        if current is None:
            if category.has_published_revision:
                mark(category.pk, "PUBLISHED_REVISIONS_WITHOUT_CURRENT_POINTER")
            continue
        if current.category_id != category.pk:
            mark(category.pk, "CURRENT_POINTER_OWNED_BY_ANOTHER_CATEGORY")
            continue
        if current.status != "PUBLISHED":
            mark(category.pk, "CURRENT_POINTER_NOT_PUBLISHED")
            continue
        if current.parent_revision_id:
            parent_revision = current.parent_revision
            if parent_revision.status != "PUBLISHED":
                mark(category.pk, "CURRENT_PARENT_REVISION_NOT_PUBLISHED")
                continue
            parent_id = parent_revision.category_id
            if parent_id == category.pk:
                mark(category.pk, "SELF_PARENT")
                continue
            current_parent_ids.add(parent_id)
            parent_by_category[category.pk] = parent_id

    # Iterative path tracking detects cycles without recursion-depth risk.
    globally_checked = set()
    cycle_ids = set()
    for start_id in parent_by_category:
        if start_id in globally_checked:
            continue
        path, positions = [], {}
        cursor = start_id
        while cursor in parent_by_category and cursor not in globally_checked:
            if cursor in positions:
                cycle_ids.update(path[positions[cursor]:])
                break
            positions[cursor] = len(path)
            path.append(cursor)
            cursor = parent_by_category[cursor]
        globally_checked.update(path)

    for category_id in cycle_ids:
        mark(category_id, "CURRENT_HIERARCHY_CYCLE")

    malformed_ids = sorted(malformed_reasons)
    return {
        "integrity_valid": not malformed_ids,
        "malformed_category_ids": malformed_ids,
        "malformed_category_reasons": [
            {"category_id": cid, "reasons": sorted(reasons)}
            for cid, reasons in sorted(malformed_reasons.items())
        ],
        "current_parent_category_ids": current_parent_ids,
        "category_count": category_count,
    }

def build_category_hierarchy_snapshot(*, database_alias="default"):
    """
    Read and validate every Category identity within the inventory snapshot.
    """
    categories = (
        Category.objects.using(database_alias)
        .annotate(
            has_published_revision=Exists(
                CategoryRevision.objects.using(database_alias).filter(
                    category_id=OuterRef("pk"),
                    status="PUBLISHED",
                )
            )
        )
        .select_related(
            "current_published_revision__parent_revision"
        )
        .order_by("pk")
    )
    return analyze_category_hierarchy(categories.iterator(chunk_size=500))


def build_product_revision_integrity_snapshot(*, database_alias="default"):
    """
    Detect broken parent-identity chains that would make a Product category
    migration unsafe. These checks are diagnostic only and run in the same
    read-only snapshot as the category inventory.
    """
    model_mismatches = list(
        ProductModelRevision.objects.using(database_alias)
        .exclude(product_model__product_id=F("product_revision__product_id"))
        .order_by("pk")
        .values(
            "pk", "product_model_id", "product_model__product_id",
            "product_revision_id", "product_revision__product_id",
        )
    )

    variant_mismatch_filter = (
        ~Q(product_variant__product_id=F("product_revision__product_id"))
        | Q(product_variant__product_model_id__isnull=True, product_model_revision__isnull=False)
        | Q(product_variant__product_model_id__isnull=False, product_model_revision__isnull=True)
        | (
            Q(product_model_revision__isnull=False)
            & (
                ~Q(product_variant__product_model_id=F("product_model_revision__product_model_id"))
                | ~Q(product_revision_id=F("product_model_revision__product_revision_id"))
            )
        )
    )
    variant_mismatches = list(
        ProductVariantRevision.objects.using(database_alias)
        .filter(variant_mismatch_filter)
        .order_by("pk")
        .values(
            "pk", "product_variant_id", "product_variant__product_id",
            "product_revision_id", "product_revision__product_id",
            "product_model_revision_id", "product_variant__product_model_id",
            "product_model_revision__product_model_id",
            "product_model_revision__product_revision_id",
        )
    )

    package_mismatches = list(
        VariantPackageRevision.objects.using(database_alias)
        .filter(
            ~Q(variant_package__product_variant_id=F("product_variant_revision__product_variant_id"))
            | ~Q(
                variant_package__product_variant__product_id=
                F("product_variant_revision__product_revision__product_id")
            )
        )
        .order_by("pk")
        .values(
            "pk", "variant_package_id", "variant_package__product_variant_id",
            "product_variant_revision_id",
            "product_variant_revision__product_variant_id",
            "variant_package__product_variant__product_id",
            "product_variant_revision__product_revision__product_id",
        )
    )

    affected = {}

    def block(product_id, reason):
        if product_id is not None:
            affected.setdefault(product_id, set()).add(reason)

    for row in model_mismatches:
        block(row["product_model__product_id"], "PRODUCT_MODEL_REVISION_PARENT_MISMATCH")
        block(row["product_revision__product_id"], "PRODUCT_MODEL_REVISION_PARENT_MISMATCH")

    for row in variant_mismatches:
        block(row["product_variant__product_id"], "PRODUCT_VARIANT_REVISION_PARENT_MISMATCH")
        block(row["product_revision__product_id"], "PRODUCT_VARIANT_REVISION_PARENT_MISMATCH")

    for row in package_mismatches:
        block(row["variant_package__product_variant__product_id"], "VARIANT_PACKAGE_REVISION_CHAIN_MISMATCH")
        block(row["product_variant_revision__product_revision__product_id"], "VARIANT_PACKAGE_REVISION_CHAIN_MISMATCH")

    return {
        "integrity_valid": not (model_mismatches or variant_mismatches or package_mismatches),
        "product_model_revision_parent_mismatches": model_mismatches,
        "product_variant_revision_parent_mismatches": variant_mismatches,
        "variant_package_revision_chain_mismatches": package_mismatches,
        "affected_products": [
            {"product_id": product_id, "reasons": sorted(reasons)}
            for product_id, reasons in sorted(affected.items())
        ],
        "affected_product_reasons": {
            product_id: sorted(reasons) for product_id, reasons in affected.items()
        },
    }


def _product_category_diagnostics(*, candidate_category_id, evidence, hierarchy, backfill_block_reasons=()):
    evidence_category_ids = sorted({
        item["category_id"] for item in evidence if item["category_id"] is not None
    })
    pinned_category_revision_ids = sorted({
        item["category_revision_id"] for item in evidence
        if item["category_revision_id"] is not None
    })
    stale_category_revision_ids = sorted({
        item["category_revision_id"] for item in evidence
        if item["category_revision_id"] is not None
        and not item["category_revision_is_current_published"]
    })
    disagreement = (
        candidate_category_id is not None
        and any(category_id != candidate_category_id for category_id in evidence_category_ids)
    )
    hierarchy_valid = hierarchy["integrity_valid"]
    is_leaf = None
    if candidate_category_id is not None and hierarchy_valid:
        is_leaf = candidate_category_id not in hierarchy["current_parent_category_ids"]
    return {
        "revision_category_ids": evidence_category_ids,
        "revision_category_disagreement": len(evidence_category_ids) > 1,
        "pinned_category_revision_ids": pinned_category_revision_ids,
        "stale_or_noncurrent_category_revision_ids": stale_category_revision_ids,
        "category_revision_version_mismatch_count": sum(
            not item["category_revision_is_current_published"] for item in evidence
        ),
        "revision_category_disagrees_with_authoritative_candidate": disagreement,
        "category_hierarchy_integrity_valid": hierarchy_valid,
        "category_hierarchy_malformed_ids": hierarchy["malformed_category_ids"],
        "category_hierarchy_malformed_reasons": hierarchy.get("malformed_category_reasons", []),
        "candidate_category_is_current_leaf": is_leaf,
        "backfill_block_reasons": sorted(set(backfill_block_reasons)),
        "backfill_eligible": bool(
            candidate_category_id is not None and is_leaf and not backfill_block_reasons
        ),
    }


def classify_product(*, product_id, current_revision, revisions, hierarchy=None, backfill_block_reasons=()):
    """Classify persisted evidence conservatively; never infer or choose arbitrarily."""
    evidence = [_revision_evidence(item) for item in revisions]
    pointer_id = current_revision.pk if current_revision is not None else None
    hierarchy = hierarchy or {
        "integrity_valid": True,
        "malformed_category_ids": [],
        "current_parent_category_ids": set(),
        "category_count": None,
    }

    if current_revision is not None:
        pointer_valid = (
            current_revision.product_id == product_id
            and current_revision.status == "PUBLISHED"
            and current_revision.category_revision.status == "PUBLISHED"
            and current_revision.category_revision.category_id is not None
        )
        if pointer_valid:
            category_revision = current_revision.category_revision
            category = category_revision.category
            if _category_identity_is_valid(category):
                candidate = category_revision.category_id
                result = {
                    "product_id": product_id,
                    "classification": "A",
                    "reason": "VALID_CURRENT_PUBLISHED_PRODUCT_REVISION",
                    "candidate_category_id": candidate,
                    "current_published_revision_id": pointer_id,
                    "evidence": evidence,
                }
                result.update(_product_category_diagnostics(
                    candidate_category_id=candidate, evidence=evidence, hierarchy=hierarchy,
                    backfill_block_reasons=backfill_block_reasons,
                ))
                return result
            reason = "PRODUCT_CATEGORY_IDENTITY_HAS_NO_VALID_CURRENT_PUBLISHED_REVISION"
        else:
            reason = "INVALID_CURRENT_PUBLISHED_REVISION_POINTER"
        result = {
            "product_id": product_id,
            "classification": "C",
            "reason": reason,
            "candidate_category_id": None,
            "current_published_revision_id": pointer_id,
            "evidence": evidence,
        }
        result.update(_product_category_diagnostics(
            candidate_category_id=None, evidence=evidence, hierarchy=hierarchy,
            backfill_block_reasons=backfill_block_reasons,
        ))
        return result

    # A missing Product pointer can be backfilled only when every revision
    # belongs to this Product and resolves to one valid Category identity.
    if not evidence:
        reason = "NO_PRODUCT_REVISION_EVIDENCE"
        candidate = None
    elif any(
        item["product_revision_product_id"] != product_id
        or item["product_revision_status"] not in _VALID_REVISION_STATUSES
        or item["category_revision_status"] not in _VALID_REVISION_STATUSES
        or item["category_id"] is None
        or not item["category_identity_valid"]
        for item in evidence
    ):
        reason = "INVALID_PRODUCT_OR_CATEGORY_REVISION_EVIDENCE"
        candidate = None
    else:
        category_ids = {item["category_id"] for item in evidence}
        if len(category_ids) != 1:
            reason = "MULTIPLE_CATEGORY_IDENTITIES_ACROSS_PRODUCT_REVISIONS"
            candidate = None
        else:
            reason = "UNAMBIGUOUS_CATEGORY_IDENTITY_ACROSS_ALL_PRODUCT_REVISIONS"
            candidate = next(iter(category_ids))

    result = {
        "product_id": product_id,
        "classification": "B" if candidate is not None else "C",
        "reason": reason,
        "candidate_category_id": candidate,
        "current_published_revision_id": None,
        "evidence": evidence,
    }
    result.update(_product_category_diagnostics(
        candidate_category_id=candidate, evidence=evidence, hierarchy=hierarchy,
        backfill_block_reasons=backfill_block_reasons,
    ))
    return result


class Command(BaseCommand):
    help = (
        "Generate a read-only Product category backfill inventory. "
        "This command never changes application data or schema."
    )

    def add_arguments(self, parser):
        parser.add_argument("--database", default="default")
        parser.add_argument("--format", choices=("json", "csv"), default="json")
        parser.add_argument("--output", help="Optional local output file; defaults to stdout.")

    def handle(self, *args, **options):
        alias = options["database"]
        if alias not in connections:
            raise CommandError(f"Unknown database alias: {alias}")

        db = connections[alias]
        if db.vendor != "postgresql":
            raise CommandError("Product category inventory is PostgreSQL-only; refusing to run.")
        if db.in_atomic_block:
            raise CommandError(
                "Run this command outside any existing transaction so READ ONLY is the first transaction statement."
            )

        snapshot_at = datetime.now(timezone.utc).isoformat()
        try:
            with transaction.atomic(using=alias):
                with db.cursor() as cursor:
                    # Must be the first SQL statement after BEGIN.
                    cursor.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")

                products = (
                    Product.objects.using(alias)
                    .select_related(
                        "current_published_revision__category_revision__category__current_published_revision"
                    )
                    .prefetch_related(
                        "revisions__category_revision__category__current_published_revision"
                    )
                    .order_by("pk")
                )

                hierarchy = build_category_hierarchy_snapshot(database_alias=alias)
                relationship_integrity = build_product_revision_integrity_snapshot(
                    database_alias=alias
                )
                rows = []
                for product in products.iterator(chunk_size=500):
                    revisions = list(product.revisions.all())
                    rows.append(
                        classify_product(
                            product_id=product.pk,
                            current_revision=product.current_published_revision,
                            revisions=revisions,
                            hierarchy=hierarchy,
                            backfill_block_reasons=relationship_integrity[
                                "affected_product_reasons"
                            ].get(product.pk, []),
                        )
                    )
        except Exception as exc:
            # Database exceptions can include connection details. Never echo
            # raw exception text (which may contain a DSN or credentials).
            raise CommandError(
                f"Read-only inventory failed ({type(exc).__name__}); no database changes were requested."
            ) from exc

        payload = {
            "schema_version": 4,
            "report_type": "product_category_backfill_inventory",
            "snapshot_at": snapshot_at,
            "database": {"alias": alias, "vendor": db.vendor},
            "summary": {
                "total_products": len(rows),
                "class_a": sum(row["classification"] == "A" for row in rows),
                "class_b": sum(row["classification"] == "B" for row in rows),
                "class_c": sum(row["classification"] == "C" for row in rows),
                "backfill_eligible": sum(row["backfill_eligible"] for row in rows),
                "category_hierarchy_integrity_valid": hierarchy["integrity_valid"],
                "category_count": hierarchy["category_count"],
                "malformed_category_ids": hierarchy["malformed_category_ids"],
                "malformed_category_reasons": hierarchy["malformed_category_reasons"],
                "product_revision_relationship_integrity": {
                    key: value for key, value in relationship_integrity.items()
                    if key != "affected_product_reasons"
                },
            },
            "products": rows,
        }

        output = options.get("output")
        if options["format"] == "json":
            rendered = json.dumps(payload, ensure_ascii=False, indent=2) + "\n"
        else:
            from io import StringIO
            stream = StringIO()
            fields = (
                "record_type", "schema_version", "snapshot_at", "database_alias",
                "database_vendor", "total_products", "class_a", "class_b", "class_c",
                "backfill_eligible", "category_hierarchy_integrity_valid",
                "category_count", "malformed_category_ids", "malformed_category_reasons",
                "product_id", "classification", "reason", "candidate_category_id",
                "current_published_revision_id", "revision_category_ids",
                "pinned_category_revision_ids", "stale_or_noncurrent_category_revision_ids",
                "category_revision_version_mismatch_count", "revision_category_disagreement",
                "revision_category_disagrees_with_authoritative_candidate",
                "category_hierarchy_malformed_ids", "category_hierarchy_malformed_reasons",
                "candidate_category_is_current_leaf", "backfill_block_reasons",
                "product_revision_relationship_integrity", "evidence",
            )
            writer = csv.DictWriter(stream, fieldnames=fields)
            writer.writeheader()

            def csv_safe_row(values):
                safe = {}
                for key, value in values.items():
                    if isinstance(value, set):
                        value = sorted(value)
                    if isinstance(value, (dict, list, tuple, set)):
                        value = json.dumps(
                            value, ensure_ascii=False, sort_keys=True, separators=(",", ":")
                        )
                    safe[key] = value
                return safe

            writer.writerow(csv_safe_row({
                "record_type": "metadata",
                "schema_version": payload["schema_version"],
                "snapshot_at": snapshot_at,
                "database_alias": alias,
                "database_vendor": db.vendor,
                **payload["summary"],
            }))
            for row in rows:
                writer.writerow(csv_safe_row({
                    "record_type": "product",
                    **row,
                }))
            rendered = stream.getvalue()

        if output:
            path = Path(output).expanduser()
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(rendered, encoding="utf-8")
            self.stdout.write(self.style.SUCCESS(f"Inventory written to {path}"))
        else:
            self.stdout.write(rendered, ending="")
