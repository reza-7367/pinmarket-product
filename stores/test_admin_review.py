from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from io import BytesIO

from PIL import Image
from django.urls import reverse

from .models import (
    Store,
    StoreCategory,
    StoreEditRequest,
    Vendor,
)
from .services import create_store
from .tests import closed_weekly_hours
from .review_services import review_store_edit_request


User = get_user_model()


class StoreEditRequestReviewTests(TestCase):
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
            slug="review-test-category",
        )
        self.store = create_store(
            actor=self.owner,
            vendor=self.vendor,
            name="فروشگاه اولیه",
            slug="review-test-store",
            latitude="35.6892",
            longitude="51.3890",
            categories=[self.category],
            primary_category=self.category,
            weekly_hours_data=closed_weekly_hours(),
        )

        self.reviewer = User.objects.create_user(
            mobile="+989121234568",
            password="test-password",
        )
        self.reviewer.is_staff = True
        self.reviewer.save(update_fields=["is_staff"])

        permission = Permission.objects.get(
            content_type__app_label="stores",
            codename="change_storeeditrequest",
        )
        self.reviewer.user_permissions.add(permission)

    def make_request(self, changes=None):
        return StoreEditRequest.objects.create(
            store=self.store,
            submitted_by=self.owner,
            changes=changes or {"name": "نام پیشنهادی"},
        )

    def test_approve_applies_changes_and_records_reviewer(self):
        edit_request = self.make_request({
            "name": "نام تأییدشده",
        })

        result = review_store_edit_request(
            actor=self.reviewer,
            request_id=edit_request.pk,
            decision="approve",
        )

        self.store.refresh_from_db()
        edit_request.refresh_from_db()

        self.assertEqual(self.store.name, "نام تأییدشده")
        self.assertEqual(
            edit_request.status,
            StoreEditRequest.Status.APPROVED,
        )
        self.assertEqual(edit_request.reviewed_by, self.reviewer)
        self.assertIsNotNone(edit_request.reviewed_at)
        self.assertEqual(result.pk, edit_request.pk)

    def test_reject_keeps_live_store_unchanged_and_records_reason(self):
        edit_request = self.make_request({
            "name": "نام ردشده",
        })

        review_store_edit_request(
            actor=self.reviewer,
            request_id=edit_request.pk,
            decision="reject",
            rejection_reason="اطلاعات کافی نیست",
        )

        self.store.refresh_from_db()
        edit_request.refresh_from_db()

        self.assertEqual(self.store.name, "فروشگاه اولیه")
        self.assertEqual(
            edit_request.status,
            StoreEditRequest.Status.REJECTED,
        )
        self.assertEqual(
            edit_request.rejection_reason,
            "اطلاعات کافی نیست",
        )
        self.assertEqual(edit_request.reviewed_by, self.reviewer)
        self.assertIsNotNone(edit_request.reviewed_at)

    def test_reject_requires_reason(self):
        edit_request = self.make_request()

        with self.assertRaises(ValidationError):
            review_store_edit_request(
                actor=self.reviewer,
                request_id=edit_request.pk,
                decision="reject",
                rejection_reason="   ",
            )

        edit_request.refresh_from_db()
        self.assertEqual(
            edit_request.status,
            StoreEditRequest.Status.PENDING,
        )

    def test_user_without_permission_cannot_review(self):
        edit_request = self.make_request()

        with self.assertRaises(PermissionDenied):
            review_store_edit_request(
                actor=self.owner,
                request_id=edit_request.pk,
                decision="approve",
            )

        edit_request.refresh_from_db()
        self.assertEqual(
            edit_request.status,
            StoreEditRequest.Status.PENDING,
        )

    def test_reviewed_request_cannot_be_reviewed_again(self):
        edit_request = self.make_request()

        review_store_edit_request(
            actor=self.reviewer,
            request_id=edit_request.pk,
            decision="approve",
        )

        with self.assertRaises(ValidationError):
            review_store_edit_request(
                actor=self.reviewer,
                request_id=edit_request.pk,
                decision="reject",
                rejection_reason="تغییر تصمیم",
            )

    def test_invalid_phone_is_rejected_during_approval(self):
        edit_request = self.make_request({
            "phone_number": "123",
        })

        with self.assertRaises(ValidationError):
            review_store_edit_request(
                actor=self.reviewer,
                request_id=edit_request.pk,
                decision="approve",
            )

        self.store.refresh_from_db()
        edit_request.refresh_from_db()

        self.assertNotEqual(self.store.phone_number, "123")
        self.assertEqual(
            edit_request.status,
            StoreEditRequest.Status.PENDING,
        )

    def test_switching_to_free_delivery_clears_old_fees(self):
        self.store.delivery_mode = Store.DELIVERY_PAID
        self.store.delivery_base_fee = 12000
        self.store.delivery_fee_per_km = 3000
        self.store.free_delivery_threshold = 500000
        self.store.save(update_fields=[
            "delivery_mode",
            "delivery_base_fee",
            "delivery_fee_per_km",
            "free_delivery_threshold",
        ])

        edit_request = self.make_request({
            "delivery_mode": Store.DELIVERY_FREE,
        })

        review_store_edit_request(
            actor=self.reviewer,
            request_id=edit_request.pk,
            decision="approve",
        )

        self.store.refresh_from_db()
        self.assertEqual(self.store.delivery_mode, Store.DELIVERY_FREE)
        self.assertEqual(self.store.delivery_base_fee, 0)
        self.assertEqual(self.store.delivery_fee_per_km, 0)
        self.assertIsNone(self.store.free_delivery_threshold)

    def test_admin_review_page_and_post_approval(self):
        edit_request = self.make_request({
            "name": "نام از پنل ادمین",
        })
        self.client.force_login(self.reviewer)

        url = reverse(
            "admin:stores_storeeditrequest_review",
            args=[edit_request.pk],
        )

        response = self.client.get(url)
        self.assertEqual(response.status_code, 200)

        response = self.client.post(url, {
            "decision": "approve",
        })

        self.assertEqual(response.status_code, 302)
        self.store.refresh_from_db()
        edit_request.refresh_from_db()

        self.assertEqual(self.store.name, "نام از پنل ادمین")
        self.assertEqual(
            edit_request.status,
            StoreEditRequest.Status.APPROVED,
        )

    def attach_pending_logo(self, edit_request):
        image_data = BytesIO()
        Image.new("RGB", (2, 2), "red").save(image_data, format="PNG")
        upload = SimpleUploadedFile(
            "pending.png",
            image_data.getvalue(),
            content_type="image/png",
        )
        edit_request.pending_logo.save("pending.png", upload, save=True)

        storage = edit_request.pending_logo.storage
        name = edit_request.pending_logo.name
        self.addCleanup(lambda: storage.delete(name))
        return storage, name

    def test_approval_promotes_logo_and_deletes_private_file(self):
        edit_request = self.make_request()
        private_storage, private_name = self.attach_pending_logo(edit_request)

        with self.captureOnCommitCallbacks(execute=True):
            review_store_edit_request(
                actor=self.reviewer,
                request_id=edit_request.pk,
                decision="approve",
            )

        self.store.refresh_from_db()
        edit_request.refresh_from_db()

        self.assertEqual(
            edit_request.status,
            StoreEditRequest.Status.APPROVED,
        )
        self.assertFalse(private_storage.exists(private_name))
        self.assertTrue(self.store.logo.name)

        public_storage = self.store.logo.storage
        public_name = self.store.logo.name
        self.assertTrue(public_storage.exists(public_name))
        self.addCleanup(lambda: public_storage.delete(public_name))

    def test_rejection_deletes_private_file_and_preserves_live_logo(self):
        image_data = BytesIO()
        Image.new("RGB", (2, 2), "blue").save(image_data, format="PNG")
        self.store.logo.save(
            "existing.png",
            SimpleUploadedFile(
                "existing.png",
                image_data.getvalue(),
                content_type="image/png",
            ),
            save=True,
        )

        old_logo_name = self.store.logo.name
        public_storage = self.store.logo.storage
        self.addCleanup(lambda: public_storage.delete(old_logo_name))

        edit_request = self.make_request()
        private_storage, private_name = self.attach_pending_logo(edit_request)

        with self.captureOnCommitCallbacks(execute=True):
            review_store_edit_request(
                actor=self.reviewer,
                request_id=edit_request.pk,
                decision="reject",
                rejection_reason="تأیید نشد",
            )

        self.store.refresh_from_db()
        edit_request.refresh_from_db()

        self.assertEqual(
            edit_request.status,
            StoreEditRequest.Status.REJECTED,
        )
        self.assertFalse(private_storage.exists(private_name))
        self.assertEqual(self.store.logo.name, old_logo_name)
        self.assertTrue(public_storage.exists(old_logo_name))

    def test_admin_can_preview_private_pending_logo(self):
        edit_request = self.make_request()
        self.attach_pending_logo(edit_request)
        self.client.force_login(self.reviewer)

        url = reverse(
            "admin:stores_storeeditrequest_preview_logo",
            args=[edit_request.pk],
        )
        response = self.client.get(url)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["Content-Type"], "image/png")
        self.assertIn("inline", response["Content-Disposition"])
        self.assertEqual(
            response["X-Content-Type-Options"],
            "nosniff",
        )
        self.assertIn("no-store", response["Cache-Control"])
        content = b"".join(response.streaming_content)
        self.assertTrue(content.startswith(b"\x89PNG\r\n\x1a\n"))

    def test_staff_without_permission_cannot_preview_private_logo(self):
        edit_request = self.make_request()
        self.attach_pending_logo(edit_request)

        staff_user = User.objects.create_user(
            mobile="+989121234569",
            password="test-password",
            is_staff=True,
        )
        self.client.force_login(staff_user)

        url = reverse(
            "admin:stores_storeeditrequest_preview_logo",
            args=[edit_request.pk],
        )
        response = self.client.get(url)

        self.assertEqual(response.status_code, 403)

    def test_regular_user_cannot_preview_private_logo(self):
        edit_request = self.make_request()
        self.attach_pending_logo(edit_request)
        self.client.force_login(self.owner)

        url = reverse(
            "admin:stores_storeeditrequest_preview_logo",
            args=[edit_request.pk],
        )
        response = self.client.get(url)

        self.assertNotEqual(response.status_code, 200)

    def test_private_storage_does_not_expose_public_url(self):
        storage = StoreEditRequest._meta.get_field("pending_logo").storage

        with self.assertRaises(ValueError):
            storage.url("stores/pending-edits/logos/pending.png")
