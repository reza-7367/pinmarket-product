from catalog.test_helpers import publish_revision_for_test as publish_fixture_revision, _fixture_governance_actors
from django.core.exceptions import ValidationError
from django.db import DatabaseError, connection, transaction
from django.test import TestCase

from catalog.models import BrandAlias
from catalog.services import (
    create_brand, create_brand_alias, create_brand_revision,
    normalize_brand_alias)


class BrandCatalogTests(TestCase):
    def setUp(self):
        self.editor, self.reviewer, self.publisher = _fixture_governance_actors()
        self.brand = create_brand(actor=self.editor)

    def test_brand_revision_publish_and_current_pointer(self):
        revision = create_brand_revision(brand_id=self.brand.pk, canonical_name="  Acme  ", actor=self.editor)
        self.assertEqual(revision.canonical_name, "Acme")
        publish_fixture_revision(revision)
        self.brand.refresh_from_db()
        self.assertEqual(self.brand.current_published_revision_id, revision.pk)

    def test_published_brand_revision_is_immutable(self):
        revision = create_brand_revision(brand_id=self.brand.pk, canonical_name="Acme", actor=self.editor)
        publish_fixture_revision(revision)
        revision.canonical_name = "Changed"
        with self.assertRaises(ValidationError):
            revision.save()

    def test_alias_normalization_uses_unicode_nfkc_casefold_and_whitespace(self):
        self.assertEqual(normalize_brand_alias("  ＡＣＭＥ   Corp  "), "acme corp")

    def test_alias_is_unique_within_namespace(self):
        create_brand_alias(brand_id=self.brand.pk, alias="ACME  Corp", actor=self.editor)
        another = create_brand(actor=self.editor)
        with self.assertRaises(ValidationError):
            with transaction.atomic():
                create_brand_alias(brand_id=another.pk, alias=" acme corp ", actor=self.editor)

    def test_same_alias_can_exist_in_another_namespace(self):
        create_brand_alias(brand_id=self.brand.pk, alias="Acme", namespace=BrandAlias.Namespace.GLOBAL, actor=self.editor)
        another = create_brand(actor=self.editor)
        alias = create_brand_alias(brand_id=another.pk, alias="Acme", namespace=BrandAlias.Namespace.LOCAL, actor=self.editor)
        self.assertEqual(alias.namespace, BrandAlias.Namespace.LOCAL)

    def test_alias_requires_nonempty_value(self):
        with self.assertRaises(ValidationError):
            create_brand_alias(brand_id=self.brand.pk, alias="   ", actor=self.editor)

    def test_brand_revision_number_is_sequential(self):
        first = create_brand_revision(brand_id=self.brand.pk, canonical_name="Acme", actor=self.editor)
        second = create_brand_revision(brand_id=self.brand.pk, canonical_name="Acme International", actor=self.editor)
        self.assertEqual((first.revision_number, second.revision_number), (1, 2))



class BrandAliasDatabaseNormalizationTests(TestCase):
    def setUp(self):
        self.editor, self.reviewer, self.publisher = _fixture_governance_actors()
        self.brand = create_brand(actor=self.editor)

    def _postgres_only(self):
        if connection.vendor != "postgresql":
            self.skipTest("BrandAlias normalization trigger is PostgreSQL-specific")

    def test_database_normalization_matches_python_unicode_whitespace_contract(self):
        self._postgres_only()
        samples = [
            "\u001cA\u001dB\u001eC\u001f",
            "A\u00a0B\u2003C",
            "A\u0085B\u2028C",
            "  ＡＣＭＥ   Straße  ",
        ]
        with connection.cursor() as cursor:
            for value in samples:
                expected = normalize_brand_alias(value)
                cursor.execute(
                    "SELECT catalog_normalize_brand_alias_fn(%s)",
                    [value],
                )
                self.assertEqual(cursor.fetchone()[0], expected)

    def test_direct_alias_update_recomputes_normalized_alias(self):
        self._postgres_only()
        alias = create_brand_alias(brand_id=self.brand.pk, alias="Initial", actor=self.editor)
        raw_alias = "  Ｓｔｒａße\u0085Corp  "
        with connection.cursor() as cursor:
            cursor.execute(
                "UPDATE catalog_brandalias SET alias = %s WHERE id = %s",
                [raw_alias, alias.pk],
            )
        alias.refresh_from_db()
        self.assertEqual(alias.normalized_alias, normalize_brand_alias(raw_alias))

    def test_direct_normalized_alias_forgery_is_overwritten(self):
        self._postgres_only()
        alias = create_brand_alias(brand_id=self.brand.pk, alias="Straße Corp", actor=self.editor)
        with connection.cursor() as cursor:
            cursor.execute(
                "UPDATE catalog_brandalias SET normalized_alias = %s WHERE id = %s",
                ["forged-value", alias.pk],
            )
        alias.refresh_from_db()
        self.assertEqual(alias.normalized_alias, "strasse corp")

    def test_database_unique_constraint_uses_recomputed_canonical_value(self):
        self._postgres_only()
        create_brand_alias(brand_id=self.brand.pk, alias="Straße Corp", actor=self.editor)
        other_brand = create_brand(actor=self.editor)
        other = create_brand_alias(brand_id=other_brand.pk, alias="Different", actor=self.editor)
        with self.assertRaises(DatabaseError):
            with transaction.atomic():
                with connection.cursor() as cursor:
                    cursor.execute(
                        "UPDATE catalog_brandalias SET alias = %s WHERE id = %s",
                        ["STRASSE   CORP", other.pk],
                    )

    def test_database_rejects_empty_and_overlength_normalized_aliases(self):
        self._postgres_only()
        alias = create_brand_alias(brand_id=self.brand.pk, alias="Valid", actor=self.editor)
        for invalid in ("\u001c\u001d\u001e\u001f", "x" * 201):
            with self.subTest(value=repr(invalid)):
                with self.assertRaises(DatabaseError):
                    with transaction.atomic():
                        with connection.cursor() as cursor:
                            cursor.execute(
                                "UPDATE catalog_brandalias SET alias = %s WHERE id = %s",
                                [invalid, alias.pk],
                            )
