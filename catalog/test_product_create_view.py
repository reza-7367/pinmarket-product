import uuid
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.urls import reverse

from catalog.models import Category, Product


class CatalogProductCreateViewTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user(mobile="09129990001", password="test-only")
        self.category = Category.objects.create()
        self.other_category = Category.objects.create()
        self.client.force_login(self.user)

    @override_settings(CATALOG_SIGNED_PRODUCT_CREATE_ENABLED=True)
    def test_get_creates_and_refresh_reuses_server_side_command_id(self):
        url = reverse("catalog:product_create")
        first = self.client.get(url)
        first_id = first.context["form"]["command_id"].value()
        self.assertTrue(first_id)
        second = self.client.get(url)
        self.assertEqual(second.context["form"]["command_id"].value(), first_id)
        self.assertEqual(self.client.session["catalog_product_create_intents"][str(first_id)]["actor_id"], self.user.pk)

    @override_settings(CATALOG_SIGNED_PRODUCT_CREATE_ENABLED=True)
    @patch("catalog.views.create_product")
    def test_first_post_binds_payload_and_retry_reuses_same_command_id(self, create):
        create.return_value = Product(pk=123, category=self.category)
        url = reverse("catalog:product_create")
        get = self.client.get(url)
        command_id = str(get.context["form"]["command_id"].value())
        payload = {"category": str(self.category.pk), "command_id": command_id}

        first = self.client.post(url, payload)
        self.assertEqual(first.status_code, 200)
        self.assertEqual(first.context["product"].pk, 123)
        self.assertEqual(self.client.session["catalog_product_create_intents"][command_id]["category_id"], self.category.pk)

        replay = self.client.post(url, payload)
        self.assertEqual(replay.status_code, 200)
        self.assertEqual(create.call_count, 2)
        self.assertEqual(create.call_args.kwargs["command_id"], uuid.UUID(command_id))
        self.assertEqual(create.call_args.kwargs["category_id"], self.category.pk)

    @override_settings(CATALOG_SIGNED_PRODUCT_CREATE_ENABLED=True)
    @patch("catalog.views.create_product")
    def test_same_command_id_cannot_be_repurposed_for_another_category(self, create):
        url = reverse("catalog:product_create")
        get = self.client.get(url)
        command_id = str(get.context["form"]["command_id"].value())
        first = self.client.post(url, {"category": self.category.pk, "command_id": command_id})
        self.assertEqual(first.status_code, 200)
        changed = self.client.post(url, {"category": self.other_category.pk, "command_id": command_id})
        self.assertEqual(changed.status_code, 409)
        create.assert_called_once()

    @override_settings(CATALOG_SIGNED_PRODUCT_CREATE_ENABLED=True)
    @patch("catalog.views.create_product")
    def test_missing_or_foreign_intent_is_rejected_before_service_call(self, create):
        response = self.client.post(
            reverse("catalog:product_create"),
            {"category": self.category.pk, "command_id": str(uuid.uuid4())},
        )
        self.assertEqual(response.status_code, 400)
        create.assert_not_called()

    @override_settings(CATALOG_SIGNED_PRODUCT_CREATE_ENABLED=True)
    def test_multiple_form_intents_remain_independent_in_one_session(self):
        url = reverse("catalog:product_create")
        first = self.client.get(url)
        first_id = str(first.context["form"]["command_id"].value())
        second = self.client.get(url + "?new=1")
        second_id = str(second.context["form"]["command_id"].value())
        self.assertNotEqual(first_id, second_id)
        refreshed_first = self.client.get(url + "?intent=" + first_id)
        self.assertEqual(str(refreshed_first.context["form"]["command_id"].value()), first_id)
        self.assertIn(first_id, self.client.session["catalog_product_create_intents"])
        self.assertIn(second_id, self.client.session["catalog_product_create_intents"])

    @override_settings(CATALOG_SIGNED_PRODUCT_CREATE_ENABLED=False)
    def test_route_fails_closed_while_feature_flag_is_off(self):
        response = self.client.get(reverse("catalog:product_create"))
        self.assertEqual(response.status_code, 503)
