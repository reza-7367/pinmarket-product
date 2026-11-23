from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from catalog.models import CatalogRole, CatalogRoleAssignment, CatalogScope, CatalogScopeType
from catalog.models.governance import catalog_assignment_write, catalog_scope_write


class Command(BaseCommand):
    help = "Bootstrap the first global Catalog administrator for an active Django superuser."

    def add_arguments(self, parser):
        parser.add_argument("--user-id", type=int, required=True)

    @transaction.atomic
    def handle(self, *args, **options):
        User = get_user_model()
        try:
            user = User.objects.select_for_update().get(pk=options["user_id"])
        except User.DoesNotExist as exc:
            raise CommandError("کاربر موردنظر پیدا نشد.") from exc

        if not user.is_active or not user.is_superuser:
            raise CommandError("برای راه‌اندازی اولیه، کاربر باید فعال و ابرکاربر باشد.")

        # The unique GLOBAL scope row is the serialization point for concurrent
        # bootstrap attempts. Create/get it first, then lock it before checking
        # for an existing administrator or inserting the first assignment.
        with catalog_scope_write():
            scope, _ = CatalogScope.objects.get_or_create(scope_type=CatalogScopeType.GLOBAL)
        scope = CatalogScope.objects.select_for_update().get(pk=scope.pk)

        if CatalogRoleAssignment.objects.filter(
            role=CatalogRole.ADMIN,
            scope=scope,
            is_active=True,
        ).exists():
            raise CommandError("مدیر سراسری کاتالوگ از قبل وجود دارد؛ راه‌اندازی اولیه فقط یک‌بار مجاز است.")

        with catalog_assignment_write():
            assignment = CatalogRoleAssignment.objects.create(
                user=user,
                role=CatalogRole.ADMIN,
                scope=scope,
                created_by=user,
            )
        from catalog.services.audit import record_catalog_event
        record_catalog_event(
            actor=user,
            action="CATALOG_ADMIN_BOOTSTRAPPED",
            entity=scope,
            event_type="catalog.governance.admin_bootstrapped.v1",
            payload={"assignment_id": assignment.pk, "user_id": user.pk},
            after_state={"assignment_id": assignment.pk, "user_id": user.pk, "role": CatalogRole.ADMIN},
            reason="Explicit first Catalog administrator bootstrap",
        )
        self.stdout.write(self.style.SUCCESS(
            f"Global Catalog Admin assigned to user id={user.pk}; assignment id={assignment.pk}."
        ))
