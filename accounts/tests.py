from django.test import TestCase

# Create your tests here.


from django.contrib.auth import get_user_model
from django.urls import reverse

from stores.models import Store, StoreMembership, Vendor


User = get_user_model()


class ProfileStoreMembershipTests(TestCase):
    def test_staff_store_is_visible_in_profile(self):
        owner = User.objects.create_user("09120000111", password="pass12345!")
        staff = User.objects.create_user("09120000112", password="pass12345!")
        vendor = Vendor.objects.create(user=owner, name=owner.mobile)
        store = Store.objects.create(
            vendor=vendor,
            name="فروشگاه کارمند",
            slug="staff-store",
            neighborhood="محله تست",
            address="آدرس تست",
            phone_number="02112345678",
            is_active=True,
        )
        StoreMembership.objects.create(
            store=store,
            user=staff,
            role=StoreMembership.Role.STAFF,
            is_active=True,
        )

        self.client.force_login(staff)
        response = self.client.get(reverse("accounts:profile"))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "فروشگاه کارمند")
        self.assertContains(response, "?store=staff-store")

class ProfileInvalidOwnerMembershipTests(TestCase):

    def test_invalid_owner_membership_is_not_shown_as_owned_store(self):
        owner = User.objects.create_user(
            "09120000113",
            password="pass12345!",
        )
        actual_owner = User.objects.create_user(
            "09120000114",
            password="pass12345!",
        )
        vendor = Vendor.objects.create(
            user=owner,
            name=owner.mobile,
        )
        actual_vendor = Vendor.objects.create(
            user=actual_owner,
            name=actual_owner.mobile,
        )
        store = Store.objects.create(
            vendor=vendor,
            name="فروشگاه مالکیت ناسازگار",
            slug="invalid-owner-profile-store",
            neighborhood="محله تست",
            address="آدرس تست",
            phone_number="02112345678",
            is_active=True,
        )
        StoreMembership.objects.create(
            store=store,
            user=owner,
            role=StoreMembership.Role.OWNER,
            is_active=True,
        )

        store.vendor = actual_vendor
        store.save(update_fields=["vendor"])

        self.client.force_login(owner)
        response = self.client.get(reverse("accounts:profile"))

        self.assertEqual(response.status_code, 200)
        self.assertNotContains(response, "فروشگاه مالکیت ناسازگار")
        self.assertFalse(response.context["has_approved_store"])
        self.assertFalse(response.context["has_pending_store"])
