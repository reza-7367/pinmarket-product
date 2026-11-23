from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied, ValidationError
from django.http import Http404
from django.test import TestCase
from django.urls import reverse

from .models import StoreEditRequest, StoreWeeklyHours

from .models import Store, StoreCategory, StoreEditRequest, StoreMembership, StoreWeeklyHours, Vendor
from .services import create_store
from .permissions import (
    get_store_membership_or_404,
    get_user_store_or_404,
)


User = get_user_model()


def closed_weekly_hours():
    return [
        {
            "day_of_week": day,
            "status": StoreWeeklyHours.Status.CLOSED,
        }
        for day in range(7)
    ]


class CreateStoreServiceTests(TestCase):

    def setUp(self):
        self.user = User.objects.create_user(
            mobile="+989121234567",
            password="test-password",
        )

        self.vendor = Vendor.objects.create(
            user=self.user,
            name="فروشنده تستی",
        )
        self.category = StoreCategory.objects.create(
            name="صنف تست",
            slug="test-category",
        )

    def test_create_store_creates_owner_membership(self):
        store = create_store(
            actor=self.user,
            vendor=self.vendor,
            name="فروشگاه تستی",
            slug="test-store-service",
            latitude="35.6892",
            longitude="51.3890",
            categories=[self.category],
            primary_category=self.category,
            weekly_hours_data=closed_weekly_hours(),
        )

        self.assertIsNotNone(store.pk)

        membership = StoreMembership.objects.get(
            store=store,
            user=self.user,
        )

        self.assertEqual(
            membership.role,
            StoreMembership.Role.OWNER,
        )

        self.assertEqual(
            store.vendor,
            self.vendor,
        )

    def test_create_store_creates_exactly_one_membership(self):
        store = create_store(
            actor=self.user,
            vendor=self.vendor,
            name="فروشگاه تستی دوم",
            slug="test-store-service-2",
            latitude="35.6892",
            longitude="51.3890",
            categories=[self.category],
            primary_category=self.category,
            weekly_hours_data=closed_weekly_hours(),
        )

        self.assertEqual(
            store.memberships.count(),
            1,
        )

        self.assertEqual(
            store.memberships.filter(
                role=StoreMembership.Role.OWNER
            ).count(),
            1,
        )

    def test_create_store_requires_complete_weekly_schedule(self):
        with self.assertRaises(ValidationError):
            create_store(
                actor=self.user,
                vendor=self.vendor,
                name="فروشگاه بدون برنامه هفتگی",
                slug="store-without-weekly-schedule",
                latitude="35.6892",
                longitude="51.3890",
                categories=[self.category],
                primary_category=self.category,
            )

        self.assertFalse(
            Store.objects.filter(slug="store-without-weekly-schedule").exists()
        )

    def test_create_store_rejects_more_than_four_categories(self):
        categories = [self.category]
        for number in range(2, 6):
            categories.append(
                StoreCategory.objects.create(
                    name=f'صنف تست {number}',
                    slug=f'test-category-{number}',
                )
            )

        with self.assertRaises(ValidationError):
            create_store(
                actor=self.user,
                vendor=self.vendor,
                name='فروشگاه با پنج صنف',
                slug='store-five-categories',
                latitude="35.6892",
                longitude="51.3890",
                categories=categories,
                primary_category=self.category,
                weekly_hours_data=closed_weekly_hours(),
            )

        self.assertFalse(
            Store.objects.filter(slug='store-five-categories').exists()
        )

    def test_user_cannot_create_store_for_another_vendor(self):
        another_user = User.objects.create_user(
            mobile="+989121234568",
            password="test-password",
        )

        another_vendor = Vendor.objects.create(
            user=another_user,
            name="فروشنده دوم",
        )

        with self.assertRaises(PermissionDenied):
            create_store(
                actor=another_user,
                vendor=self.vendor,
                name="فروشگاه غیرمجاز",
                slug="unauthorized-store",
            )

        self.assertFalse(
            Store.objects.filter(
                slug="unauthorized-store"
            ).exists()
        )



class StoreMembershipManagementViewTests(TestCase):

    def setUp(self):
        self.owner = User.objects.create_user(
            mobile="+989121234567",
            password="test-password",
        )
        self.vendor = Vendor.objects.create(
            user=self.owner,
            name="فروشنده تست",
        )
        self.category = StoreCategory.objects.create(
            name="صنف تست",
            slug="test-category",
        )
        self.store = create_store(
            actor=self.owner,
            vendor=self.vendor,
            name="فروشگاه مدیریت اعضا",
            slug="membership-management-test",
            latitude="35.6892",
            longitude="51.3890",
            categories=[self.category],
            primary_category=self.category,
            weekly_hours_data=closed_weekly_hours(),
        )
        self.client.force_login(self.owner)

    def member_url(self):
        return reverse("stores:store_members") + f"?store={self.store.slug}"

    def test_owner_can_open_member_management(self):
        response = self.client.get(self.member_url())
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "انتقال مالکیت فروشگاه")

    def test_manager_cannot_open_member_management(self):
        manager = User.objects.create_user(
            mobile="+989121234568",
            password="test-password",
        )
        StoreMembership.objects.create(
            store=self.store,
            user=manager,
            role=StoreMembership.Role.MANAGER,
        )

        self.client.force_login(manager)
        response = self.client.get(self.member_url())
        self.assertEqual(response.status_code, 404)

    def test_owner_can_add_registered_member(self):
        member = User.objects.create_user(
            mobile="+989121234569",
            password="test-password",
        )

        response = self.client.post(
            reverse("stores:store_member_add"),
            {
                "store": self.store.slug,
                "mobile": member.mobile,
                "role": "STAFF",
            },
        )

        self.assertEqual(response.status_code, 302)
        membership = StoreMembership.objects.get(
            store=self.store,
            user=member,
        )
        self.assertEqual(membership.role, StoreMembership.Role.STAFF)
        self.assertTrue(membership.is_active)

    def test_owner_can_change_member_role(self):
        member = User.objects.create_user(
            mobile="+989121234570",
            password="test-password",
        )
        StoreMembership.objects.create(
            store=self.store,
            user=member,
            role=StoreMembership.Role.MANAGER,
        )

        response = self.client.post(
            reverse("stores:store_member_role", args=[member.pk]),
            {
                "store": self.store.slug,
                "role": "STAFF",
            },
        )

        self.assertEqual(response.status_code, 302)
        membership = StoreMembership.objects.get(
            store=self.store,
            user=member,
        )
        self.assertEqual(membership.role, StoreMembership.Role.STAFF)

    def test_owner_can_deactivate_member_without_deleting_history(self):
        member = User.objects.create_user(
            mobile="+989121234571",
            password="test-password",
        )
        membership = StoreMembership.objects.create(
            store=self.store,
            user=member,
            role=StoreMembership.Role.STAFF,
        )

        response = self.client.post(
            reverse("stores:store_member_deactivate", args=[member.pk]),
            {"store": self.store.slug},
        )

        self.assertEqual(response.status_code, 302)
        membership.refresh_from_db()
        self.assertFalse(membership.is_active)
        self.assertTrue(
            StoreMembership.objects.filter(pk=membership.pk).exists()
        )

    def test_transfer_changes_only_selected_store_ownership(self):
        another_store = create_store(
            actor=self.owner,
            vendor=self.vendor,
            name="فروشگاه دوم",
            slug="membership-management-test-2",
            latitude="35.6892",
            longitude="51.3890",
            categories=[self.category],
            primary_category=self.category,
            weekly_hours_data=closed_weekly_hours(),
        )
        new_owner = User.objects.create_user(
            mobile="+989121234572",
            password="test-password",
        )

        response = self.client.post(
            reverse("stores:store_transfer_ownership"),
            {
                "store": self.store.slug,
                "mobile": new_owner.mobile,
            },
        )

        self.assertEqual(response.status_code, 302)

        self.store.refresh_from_db()
        another_store.refresh_from_db()

        self.assertEqual(self.store.vendor.user_id, new_owner.pk)
        self.assertEqual(another_store.vendor.user_id, self.owner.pk)

        old_membership = StoreMembership.objects.get(
            store=self.store,
            user=self.owner,
        )
        new_membership = StoreMembership.objects.get(
            store=self.store,
            user=new_owner,
        )

        self.assertFalse(old_membership.is_active)
        self.assertEqual(new_membership.role, StoreMembership.Role.OWNER)
        self.assertTrue(new_membership.is_active)


    # MEMBERSHIP_BOUNDARY_TESTS_V1

    def test_owner_can_reactivate_existing_inactive_member(self):
        member = User.objects.create_user(
            mobile="+989121234573",
            password="test-password",
        )
        membership = StoreMembership.objects.create(
            store=self.store,
            user=member,
            role=StoreMembership.Role.STAFF,
            is_active=False,
        )

        # فرم افزودن عضو نباید عضویت قبلی را فعال کند.
        add_response = self.client.post(
            reverse("stores:store_member_add"),
            {
                "store": self.store.slug,
                "mobile": member.mobile,
                "role": "MANAGER",
            },
        )
        self.assertEqual(add_response.status_code, 302)
        membership.refresh_from_db()
        self.assertFalse(membership.is_active)
        self.assertEqual(membership.role, StoreMembership.Role.STAFF)

        # فعال‌سازی مجدد باید نقش قبلی را حفظ کند.
        response = self.client.post(
            reverse(
                "stores:store_member_reactivate",
                args=[member.pk],
            ),
            {"store": self.store.slug},
        )

        self.assertEqual(response.status_code, 302)
        membership.refresh_from_db()
        self.assertTrue(membership.is_active)
        self.assertEqual(membership.role, StoreMembership.Role.STAFF)
        self.assertEqual(
            StoreMembership.objects.filter(
                store=self.store, user=member
            ).count(),
            1,
        )

    def test_cannot_reactivate_membership_of_inactive_account(self):
        member = User.objects.create_user(
            mobile="+989121234578",
            password="test-password",
        )
        membership = StoreMembership.objects.create(
            store=self.store,
            user=member,
            role=StoreMembership.Role.STAFF,
            is_active=False,
        )
        member.is_active = False
        member.save(update_fields=["is_active"])

        response = self.client.post(
            reverse(
                "stores:store_member_reactivate",
                args=[member.pk],
            ),
            {"store": self.store.slug},
        )

        self.assertEqual(response.status_code, 302)
        membership.refresh_from_db()
        self.assertFalse(membership.is_active)

    def test_manager_cannot_reactivate_member(self):
        manager = User.objects.create_user(
            mobile="+989121234579",
            password="test-password",
        )
        member = User.objects.create_user(
            mobile="+989121234580",
            password="test-password",
        )
        StoreMembership.objects.create(
            store=self.store,
            user=manager,
            role=StoreMembership.Role.MANAGER,
        )
        membership = StoreMembership.objects.create(
            store=self.store,
            user=member,
            role=StoreMembership.Role.STAFF,
            is_active=False,
        )

        self.client.force_login(manager)
        response = self.client.post(
            reverse(
                "stores:store_member_reactivate",
                args=[member.pk],
            ),
            {"store": self.store.slug},
        )

        self.assertEqual(response.status_code, 404)
        membership.refresh_from_db()
        self.assertFalse(membership.is_active)

    def test_owner_cannot_add_unregistered_user(self):
        response = self.client.post(
            reverse("stores:store_member_add"),
            {
                "store": self.store.slug,
                "mobile": "+989121234574",
                "role": "STAFF",
            },
        )

        self.assertEqual(response.status_code, 302)
        self.assertFalse(
            StoreMembership.objects.filter(
                store=self.store,
                user__mobile="+989121234574",
            ).exists()
        )

    def test_manager_cannot_change_another_member_role(self):
        manager = User.objects.create_user(
            mobile="+989121234575",
            password="test-password",
        )
        member = User.objects.create_user(
            mobile="+989121234576",
            password="test-password",
        )
        StoreMembership.objects.create(
            store=self.store,
            user=manager,
            role=StoreMembership.Role.MANAGER,
        )
        membership = StoreMembership.objects.create(
            store=self.store,
            user=member,
            role=StoreMembership.Role.STAFF,
        )

        self.client.force_login(manager)
        response = self.client.post(
            reverse("stores:store_member_role", args=[member.pk]),
            {
                "store": self.store.slug,
                "role": "MANAGER",
            },
        )

        self.assertEqual(response.status_code, 404)
        membership.refresh_from_db()
        self.assertEqual(membership.role, StoreMembership.Role.STAFF)

    def test_owner_can_transfer_to_existing_member(self):
        new_owner = User.objects.create_user(
            mobile="+989121234577",
            password="test-password",
        )
        membership = StoreMembership.objects.create(
            store=self.store,
            user=new_owner,
            role=StoreMembership.Role.MANAGER,
            is_active=True,
        )

        response = self.client.post(
            reverse("stores:store_transfer_ownership"),
            {
                "store": self.store.slug,
                "mobile": new_owner.mobile,
            },
        )

        self.assertEqual(response.status_code, 302)
        self.store.refresh_from_db()
        membership.refresh_from_db()

        self.assertEqual(self.store.vendor.user_id, new_owner.pk)
        self.assertEqual(membership.role, StoreMembership.Role.OWNER)
        self.assertTrue(membership.is_active)
        self.assertEqual(
            StoreMembership.objects.filter(
                store=self.store,
                user=new_owner,
            ).count(),
            1,
        )

    def test_owner_cannot_deactivate_own_membership(self):
        response = self.client.post(
            reverse("stores:store_member_deactivate", args=[self.owner.pk]),
            {"store": self.store.slug},
        )

        self.assertEqual(response.status_code, 302)
        owner_membership = StoreMembership.objects.get(
            store=self.store,
            user=self.owner,
        )
        self.assertTrue(owner_membership.is_active)
        self.assertEqual(owner_membership.role, StoreMembership.Role.OWNER)


class StorePermissionHelperTests(TestCase):

    def setUp(self):
        self.owner = User.objects.create_user(
            mobile="+989121234567",
            password="test-password",
        )
        self.vendor = Vendor.objects.create(
            user=self.owner,
            name="فروشنده تست مجوز",
        )
        self.category = StoreCategory.objects.create(
            name="صنف تست",
            slug="test-category",
        )
        self.store = create_store(
            actor=self.owner,
            vendor=self.vendor,
            name="فروشگاه تست مجوز",
            slug="permission-helper-test",
            latitude="35.6892",
            longitude="51.3890",
            categories=[self.category],
            primary_category=self.category,
            weekly_hours_data=closed_weekly_hours(),
        )

    def create_member(self, mobile, role, is_active=True):
        user = User.objects.create_user(
            mobile=mobile,
            password="test-password",
        )
        membership = StoreMembership.objects.create(
            store=self.store,
            user=user,
            role=role,
            is_active=is_active,
        )
        return user, membership

    def test_valid_owner_can_resolve_store_and_membership(self):
        store = get_user_store_or_404(
            self.owner, self.store.slug
        )
        membership = get_store_membership_or_404(
            self.owner, self.store
        )

        self.assertEqual(store.pk, self.store.pk)
        self.assertEqual(membership.role, StoreMembership.Role.OWNER)

    def test_owner_membership_is_denied_when_vendor_owner_differs(self):
        another_user = User.objects.create_user(
            mobile="+989121234568",
            password="test-password",
        )
        another_vendor = Vendor.objects.create(
            user=another_user,
            name="فروشنده دیگر",
        )

        self.store.vendor = another_vendor
        self.store.save(update_fields=["vendor"])

        with self.assertRaises(Http404):
            get_user_store_or_404(
                self.owner, self.store.slug
            )

        with self.assertRaises(Http404):
            get_store_membership_or_404(
                self.owner, self.store
            )

    def test_manager_can_resolve_store_and_membership(self):
        manager, _ = self.create_member(
            "+989121234569",
            StoreMembership.Role.MANAGER,
        )

        store = get_user_store_or_404(
            manager, self.store.slug
        )
        membership = get_store_membership_or_404(
            manager, self.store
        )

        self.assertEqual(store.pk, self.store.pk)
        self.assertEqual(membership.role, StoreMembership.Role.MANAGER)

    def test_staff_can_resolve_store_and_membership(self):
        staff, _ = self.create_member(
            "+989121234570",
            StoreMembership.Role.STAFF,
        )

        store = get_user_store_or_404(
            staff, self.store.slug
        )
        membership = get_store_membership_or_404(
            staff, self.store
        )

        self.assertEqual(store.pk, self.store.pk)
        self.assertEqual(membership.role, StoreMembership.Role.STAFF)

    def test_inactive_membership_is_denied(self):
        inactive_user, _ = self.create_member(
            "+989121234571",
            StoreMembership.Role.STAFF,
            is_active=False,
        )

        with self.assertRaises(Http404):
            get_user_store_or_404(
                inactive_user, self.store.slug
            )

        with self.assertRaises(Http404):
            get_store_membership_or_404(
                inactive_user, self.store
            )

    def test_role_restrictions_are_enforced(self):
        staff, _ = self.create_member(
            "+989121234572",
            StoreMembership.Role.STAFF,
        )

        with self.assertRaises(Http404):
            get_user_store_or_404(
                staff,
                self.store.slug,
                roles=(StoreMembership.Role.OWNER, StoreMembership.Role.MANAGER),
            )

        with self.assertRaises(Http404):
            get_store_membership_or_404(
                staff,
                self.store,
                roles=(StoreMembership.Role.OWNER, StoreMembership.Role.MANAGER),
            )

    def test_unknown_roles_deny_access(self):
        with self.assertRaises(Http404):
            get_user_store_or_404(
                self.owner,
                self.store.slug,
                roles=("UNKNOWN",),
            )

        with self.assertRaises(Http404):
            get_store_membership_or_404(
                self.owner,
                self.store,
                roles=("UNKNOWN",),
            )

    def test_unknown_membership_role_is_denied(self):
        unknown_user, _ = self.create_member(
            "+989121234573",
            "UNKNOWN",
        )

        invalid_role_combination = (
            StoreMembership.Role.MANAGER,
            "UNKNOWN",
        )

        with self.assertRaises(Http404):
            get_user_store_or_404(
                unknown_user,
                self.store.slug,
                roles=invalid_role_combination,
            )

        with self.assertRaises(Http404):
            get_store_membership_or_404(
                unknown_user,
                self.store,
                roles=invalid_role_combination,
            )

    def test_empty_roles_deny_access(self):
        with self.assertRaises(Http404):
            get_user_store_or_404(
                self.owner, self.store.slug, roles=()
            )

        with self.assertRaises(Http404):
            get_store_membership_or_404(
                self.owner, self.store, roles=()
            )

class StoreViewMembershipResolutionTests(TestCase):

    def setUp(self):
        self.owner = User.objects.create_user(
            mobile="+989121234580",
            password="test-password",
        )
        self.vendor = Vendor.objects.create(
            user=self.owner,
            name="فروشنده تست داشبورد",
        )
        self.category = StoreCategory.objects.create(
            name="صنف تست",
            slug="test-category",
        )
        self.store = create_store(
            actor=self.owner,
            vendor=self.vendor,
            name="فروشگاه تست داشبورد",
            slug="dashboard-membership-test",
            latitude="35.6892",
            longitude="51.3890",
            categories=[self.category],
            primary_category=self.category,
            weekly_hours_data=closed_weekly_hours(),
        )

    def test_invalid_owner_membership_cannot_auto_select_store(self):
        another_user = User.objects.create_user(
            mobile="+989121234581",
            password="test-password",
        )
        another_vendor = Vendor.objects.create(
            user=another_user,
            name="مالک واقعی دیگر",
        )

        self.store.vendor = another_vendor
        self.store.save(update_fields=["vendor"])

        self.client.force_login(self.owner)

        dashboard_response = self.client.get(
            reverse("stores:vendor_dashboard")
        )
        self.assertRedirects(
            dashboard_response,
            reverse("accounts:profile"),
            fetch_redirect_response=False,
        )

        edit_response = self.client.get(
            reverse("stores:store_edit")
        )
        self.assertRedirects(
            edit_response,
            reverse("accounts:profile"),
            fetch_redirect_response=False,
        )

    def test_staff_can_view_dashboard_without_management_access(self):
        staff = User.objects.create_user(
            mobile="+989121234582",
            password="test-password",
        )
        StoreMembership.objects.create(
            store=self.store,
            user=staff,
            role=StoreMembership.Role.STAFF,
            is_active=True,
        )

        self.client.force_login(staff)
        response = self.client.get(
            reverse("stores:vendor_dashboard"),
            {"store": self.store.slug},
        )

        self.assertEqual(response.status_code, 200)
        self.assertFalse(response.context["can_manage_store"])
        self.assertEqual(
            response.context["current_membership"].role,
            StoreMembership.Role.STAFF,
        )

    def test_staff_cannot_use_managed_store_resolver(self):
        staff = User.objects.create_user(
            mobile="+989121234583",
            password="test-password",
        )
        StoreMembership.objects.create(
            store=self.store,
            user=staff,
            role=StoreMembership.Role.STAFF,
            is_active=True,
        )

        self.client.force_login(staff)
        response = self.client.get(
            reverse("stores:store_edit"),
            {"store": self.store.slug},
        )

        self.assertRedirects(
            response,
            reverse("accounts:profile"),
            fetch_redirect_response=False,
        )


class StoreEditPendingRequestTransactionTests(TestCase):
    def setUp(self):
        self.owner = User.objects.create_user(
            mobile="+989121234590",
            password="test-password",
        )
        self.vendor = Vendor.objects.create(
            user=self.owner,
            name="فروشنده تست ویرایش",
        )
        self.category = StoreCategory.objects.create(
            name="صنف تست ویرایش",
            slug="store-edit-transaction-category",
        )
        self.store = create_store(
            actor=self.owner,
            vendor=self.vendor,
            name="فروشگاه تراکنش",
            slug="store-edit-transaction-test",
            latitude="35.6892",
            longitude="51.3890",
            categories=[self.category],
            primary_category=self.category,
            weekly_hours_data=closed_weekly_hours(),
        )
        self.store.is_open = True
        self.store.neighborhood = "گلشهر"
        self.store.address = "خیابان ولیعصر، کوچه آزمایش، پلاک ۱۲"
        self.store.phone_number = "02112345678"
        self.store.delivery_base_fee = 10000
        self.store.delivery_fee_per_km = 0
        self.store.free_delivery_threshold = None
        self.store.save()
        self.client.force_login(self.owner)

    def _post_data(self, change_name=True):
        data = {
            "name": "نام پیشنهادی جدید" if change_name else self.store.name,
            "neighborhood": self.store.neighborhood or "گلشهر",
            "address": "خیابان ولیعصر، کوچه آزمایش، پلاک ۱۲",
            "latitude": str(self.store.latitude),
            "longitude": str(self.store.longitude),
            "categories": [str(self.category.pk)],
            "primary_category": str(self.category.pk),
            "phone_number": self.store.phone_number or "02112345678",
            "is_open": "",
            "min_order_amount": str(self.store.min_order_amount or 0),
            "delivery_mode": self.store.delivery_mode,
            "delivery_radius_km": (
                str(self.store.delivery_radius_km)
                if self.store.delivery_radius_km is not None else ""
            ),
            "delivery_base_fee": "10000",
            "delivery_fee_per_km": "0",
            "free_delivery_threshold": "",
        }

        for day in range(7):
            prefix = f"weekly_{day}_"
            data[prefix + "status"] = "CLOSED"
            data[prefix + "shift_count"] = "1"

        return data

    def _create_pending_request(self):
        return StoreEditRequest.objects.create(
            store=self.store,
            submitted_by=self.owner,
            status=StoreEditRequest.Status.PENDING,
            changes={"name": "درخواست قبلی"},
        )

    def test_operational_changes_commit_when_pending_request_blocks_edit(self):
        pending = self._create_pending_request()

        response = self.client.post(
            reverse("stores:store_edit"),
            self._post_data(change_name=True),
        )

        self.assertEqual(response.status_code, 200)

        self.store.refresh_from_db()
        self.assertFalse(self.store.is_open)
        self.assertEqual(self.store.name, "فروشگاه تراکنش")

        weekly_rows = list(self.store.weekly_hours.order_by("day_of_week"))
        self.assertEqual(len(weekly_rows), 7)
        self.assertTrue(
            all(row.status == StoreWeeklyHours.Status.CLOSED
                for row in weekly_rows)
        )

        self.assertEqual(
            StoreEditRequest.objects.filter(
                store=self.store,
                status=StoreEditRequest.Status.PENDING,
            ).count(),
            1,
        )
        self.assertEqual(
            StoreEditRequest.objects.get(pk=pending.pk).status,
            StoreEditRequest.Status.PENDING,
        )
        self.assertTrue(response.context["form"].non_field_errors())

    def test_operational_only_changes_work_with_existing_pending_request(self):
        self._create_pending_request()

        response = self.client.post(
            reverse("stores:store_edit"),
            self._post_data(change_name=False),
        )

        self.assertEqual(response.status_code, 302)

        self.store.refresh_from_db()
        self.assertFalse(self.store.is_open)
        self.assertEqual(
            self.store.weekly_hours.count(),
            7,
        )
        self.assertEqual(
            StoreEditRequest.objects.filter(
                store=self.store,
                status=StoreEditRequest.Status.PENDING,
            ).count(),
            1,
        )
