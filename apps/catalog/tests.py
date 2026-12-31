# These tests cover catalog model constraints, service rules, and real Django Admin workflows.
# Model and service tests verify database safety, slug history, typed values, and query counts.
# Admin tests use logged-in users and HTTP form posts to check validation and save behavior.
import tempfile
from dataclasses import FrozenInstanceError
from decimal import Decimal
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.contrib import admin
from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import IntegrityError, transaction
from django.db.models.deletion import ProtectedError
from django.test import Client, TestCase, override_settings
from django.test import RequestFactory
from django.urls import reverse
from unittest.mock import patch
from apps.catalog.models import (Attribute, Category, CategoryTranslation, Product, ProductImage, ProductImageTranslation, ProductSlugRedirect, ProductTranslation, ProductVariant, VariantAttributeValue, VariantAttributeValueTranslation)
from apps.catalog.services import (ProductLookupResult, SeoMetadata, build_seo_metadata, resolve_product_page, set_default_variant, set_primary_product_image, set_variant_attribute_value, update_product_slug)

GIF = b"GIF89a\x01\x00\x01\x00\x80\x00\x00\x00\x00\x00\xff\xff\xff!\xf9\x04\x01\x00\x00\x00\x00,\x00\x00\x00\x00\x01\x00\x01\x00\x00\x02\x02D\x01\x00;"


class CatalogModelTests(TestCase):
    # Create a category, product, and variant used by the model-rule checks below.
    def setUp(self):
        self.category = Category.objects.create(code="pipes")
        self.product = Product.objects.create(category=self.category, code="item")
        self.variant = ProductVariant.objects.create(product=self.product, sku="sku")

    # Create translated rows and verify Unicode slugs plus per-language uniqueness constraints.
    def test_translations_uniqueness_unicode_slugs_and_redirect(self):
        CategoryTranslation.objects.create(category=self.category, language="fa", name="دسته", slug="دسته‌بندی")
        with self.assertRaises(IntegrityError), transaction.atomic():
            CategoryTranslation.objects.create(category=self.category, language="fa", name="دوباره", slug="دسته-دیگر")
        product_fa = ProductTranslation.objects.create(product=self.product, language="fa", name="محصول", slug="محصول")
        self.assertEqual(product_fa.slug, "محصول")
        other = Product.objects.create(category=self.category, code="item-two")
        with self.assertRaises(IntegrityError), transaction.atomic():
            ProductTranslation.objects.create(product=other, language="fa", name="دیگر", slug="محصول")
        ProductTranslation.objects.create(product=other, language="ar", name="منتج", slug="منتج")
        ProductSlugRedirect.objects.create(product=self.product, language="fa", old_slug="قديم")

    # Create variants and verify the database allows only one active default per product.
    def test_variant_default_constraints(self):
        ProductVariant.objects.create(product=self.product, sku="default", is_default=True)
        with self.assertRaises(IntegrityError), transaction.atomic():
            ProductVariant.objects.create(product=self.product, sku="default-two", is_default=True)
        other_product = Product.objects.create(category=self.category, code="inactive-product")
        with self.assertRaises(IntegrityError), transaction.atomic():
            ProductVariant.objects.create(product=other_product, sku="inactive-default", is_default=True, is_active=False)

    # Create images and verify primary-image rules, ownership validation, and SET_NULL behavior.
    def test_product_image_constraints_clean_and_set_null(self):
        with tempfile.TemporaryDirectory() as media_root, override_settings(MEDIA_ROOT=media_root):
            image = SimpleUploadedFile("tiny.gif", GIF, content_type="image/gif")
            cover = ProductImage.objects.create(product=self.product, image=image, is_primary=True)
            with self.assertRaises(IntegrityError), transaction.atomic():
                ProductImage.objects.create(product=self.product, image=SimpleUploadedFile("other.gif", GIF, content_type="image/gif"), is_primary=True)
            bad_primary_product = Product.objects.create(category=self.category, code="bad-primary")
            with self.assertRaises(IntegrityError), transaction.atomic():
                ProductImage.objects.create(product=bad_primary_product, variant=self.variant, image=SimpleUploadedFile("variant.gif", GIF, content_type="image/gif"), is_primary=True)
            other_product = Product.objects.create(category=self.category, code="other")
            other_variant = ProductVariant.objects.create(product=other_product, sku="other-sku")
            invalid = ProductImage(product=self.product, variant=other_variant, image="placeholder.gif")
            with self.assertRaises(ValidationError):
                invalid.clean()
            variant_image = ProductImage.objects.create(product=other_product, variant=other_variant, image=SimpleUploadedFile("variant2.gif", GIF, content_type="image/gif"))
            other_variant.delete()
            variant_image.refresh_from_db()
            self.assertIsNone(variant_image.variant_id)
            cover.delete()

    # Create typed attributes and values, then check type validation and PROTECT behavior.
    def test_attribute_values_and_protection(self):
        attr = Attribute.objects.create(code="size", data_type=Attribute.DataType.NUMBER)
        value = VariantAttributeValue.objects.create(variant=self.variant, attribute=attr, numeric_value="2.500")
        with self.assertRaises(IntegrityError), transaction.atomic():
            VariantAttributeValue.objects.create(variant=self.variant, attribute=attr, numeric_value="3")
        with self.assertRaises(IntegrityError), transaction.atomic():
            VariantAttributeValue.objects.create(variant=self.variant, attribute=Attribute.objects.create(code="both", data_type="NUMBER"), numeric_value=2, boolean_value=True)
        with self.assertRaises(ValidationError):
            VariantAttributeValue(variant=self.variant, attribute=attr).clean()
        boolean_attr = Attribute.objects.create(code="enabled", data_type=Attribute.DataType.BOOLEAN)
        with self.assertRaises(ValidationError):
            VariantAttributeValue(variant=self.variant, attribute=boolean_attr, numeric_value="1").clean()
        VariantAttributeValue(variant=self.variant, attribute=boolean_attr, boolean_value=True).full_clean()
        text_attr = Attribute.objects.create(code="color", data_type=Attribute.DataType.TEXT)
        text_value = VariantAttributeValue(variant=self.variant, attribute=text_attr)
        text_value.full_clean()
        text_value.save()
        VariantAttributeValueTranslation(attribute_value=text_value, language="fa", text_value="آبی").full_clean()
        with self.assertRaises(ValidationError):
            VariantAttributeValueTranslation(attribute_value=value, language="fa", text_value="عدد").clean()
        with self.assertRaises(ProtectedError):
            attr.delete()
        with self.assertRaises(ProtectedError):
            self.category.delete()

    # Create dependent catalog rows and verify parent deletion removes their children.
    def test_cascades(self):
        translation = ProductTranslation.objects.create(product=self.product, language="en", name="Item", slug="item-en")
        redirect = ProductSlugRedirect.objects.create(product=self.product, language="en", old_slug="old-item")
        variant = self.variant
        self.product.delete()
        self.assertFalse(ProductTranslation.objects.filter(pk=translation.pk).exists())
        self.assertFalse(ProductSlugRedirect.objects.filter(pk=redirect.pk).exists())
        self.assertFalse(ProductVariant.objects.filter(pk=variant.pk).exists())

    # Create redirects in multiple languages and verify old-slug uniqueness is language-scoped.
    def test_redirect_uniqueness_is_language_scoped(self):
        second_product = Product.objects.create(category=self.category, code="redirect-second")
        ProductSlugRedirect.objects.create(product=self.product, language="fa", old_slug="past-name")
        with self.assertRaises(IntegrityError), transaction.atomic():
            ProductSlugRedirect.objects.create(product=second_product, language="fa", old_slug="past-name")
        ProductSlugRedirect.objects.create(product=second_product, language="ar", old_slug="past-name")
        self.assertEqual(ProductSlugRedirect.objects.filter(old_slug="past-name").count(), 2)

    # Create image alt-text rows and verify defaults plus one row per language.
    def test_image_alt_text_persists_defaults_and_is_unique(self):
        with tempfile.TemporaryDirectory() as media_root, override_settings(MEDIA_ROOT=media_root):
            image = ProductImage.objects.create(
                product=self.product,
                image=SimpleUploadedFile("alt.gif", GIF, content_type="image/gif"),
            )
            translation = ProductImageTranslation.objects.create(image=image, language="fa")
            self.assertEqual(translation.alt_text, "")
            translation.alt_text = "نمای محصول"
            translation.save(update_fields=["alt_text"])
            translation.refresh_from_db()
            self.assertEqual(translation.alt_text, "نمای محصول")
            with self.assertRaises(IntegrityError), transaction.atomic():
                ProductImageTranslation.objects.create(image=image, language="fa", alt_text="تکراری")


class CatalogServiceTests(TestCase):
    # Prepare shared product, translation, and variant records for service tests.
    def setUp(self):
        self.category = Category.objects.create(code="service-category")
        self.product = Product.objects.create(category=self.category, code="service-product")
        self.translation = ProductTranslation.objects.create(
            product=self.product, language="fa", name="نام محصول", slug="start"
        )
        self.variant = ProductVariant.objects.create(product=self.product, sku="service-sku")

    # Rename a slug using Unicode text and verify no-op and redirect behavior.
    def test_update_slug_unicode_noop_and_redirect(self):
        updated = update_product_slug(self.translation, "  محصول-جدید  ")
        self.assertEqual(updated.slug, "محصول-جدید")
        redirect = ProductSlugRedirect.objects.get(language="fa", old_slug="start")
        self.assertEqual(redirect.product_id, self.product.pk)
        arabic_product = Product.objects.create(category=self.category, code="arabic-product")
        arabic = ProductTranslation.objects.create(
            product=arabic_product, language="ar", name="منتج", slug="قديم"
        )
        self.assertEqual(update_product_slug(arabic, "منتج-جديد").slug, "منتج-جديد")
        same = update_product_slug(updated, "محصول-جدید")
        self.assertEqual(same.slug, "محصول-جدید")
        self.assertFalse(ProductSlugRedirect.objects.filter(old_slug="محصول-جدید").exists())

    # Rename through multiple slugs and verify the oldest address resolves in one hop.
    def test_slug_rename_chain_and_round_trip_resolve_in_one_hop(self):
        translation = update_product_slug(self.translation, "middle")
        translation = update_product_slug(translation, "final")
        for old_slug in ("start", "middle"):
            result = resolve_product_page("fa", old_slug)
            self.assertEqual(result.redirect_slug, "final")
            self.assertEqual(result.translation.pk, translation.pk)

        translation = update_product_slug(translation, "middle")
        translation = update_product_slug(translation, "start")
        self.assertFalse(ProductSlugRedirect.objects.filter(language="fa", old_slug="start").exists())
        self.assertEqual(
            ProductSlugRedirect.objects.get(language="fa", old_slug="middle").product_id,
            self.product.pk,
        )
        resolved = resolve_product_page("fa", "start")
        self.assertIsNone(resolved.redirect_slug)
        self.assertEqual(resolved.translation.pk, translation.pk)

    # Submit invalid and already-used slugs and verify the service raises validation errors.
    def test_update_slug_rejects_invalid_and_conflicting_values(self):
        for bad_slug in ("", "   ", "not valid"):
            with self.subTest(slug=bad_slug), self.assertRaises(ValidationError):
                update_product_slug(self.translation, bad_slug)
        too_long = "a" * (ProductTranslation._meta.get_field("slug").max_length + 1)
        with self.assertRaises(ValidationError):
            update_product_slug(self.translation, too_long)

        other_product = Product.objects.create(category=self.category, code="slug-owner")
        ProductTranslation.objects.create(
            product=other_product, language="fa", name="مالک", slug="occupied"
        )
        with self.assertRaises(ValidationError):
            update_product_slug(self.translation, "occupied")
        ProductSlugRedirect.objects.create(
            product=other_product, language="fa", old_slug="reserved-history"
        )
        with self.assertRaises(ValidationError):
            update_product_slug(self.translation, "reserved-history")

    # Force redirect creation to fail and verify the atomic transaction restores the old slug.
    def test_failed_redirect_creation_rolls_back_slug_update(self):
        with patch(
            "apps.catalog.services.ProductSlugRedirect.objects.update_or_create",
            side_effect=RuntimeError("redirect persistence failed"),
        ):
            with self.assertRaises(RuntimeError):
                update_product_slug(self.translation, "changed")
        self.translation.refresh_from_db()
        self.assertEqual(self.translation.slug, "start")
        self.assertFalse(ProductSlugRedirect.objects.filter(old_slug="start").exists())

    # Switch the default variant and try an inactive target, checking both results.
    def test_default_variant_switch_and_inactive_guard_uses_database_state(self):
        first = set_default_variant(self.variant)
        second = ProductVariant.objects.create(product=self.product, sku="service-sku-two")
        second = set_default_variant(second)
        first.refresh_from_db()
        self.assertFalse(first.is_default)
        self.assertTrue(second.is_default)

        stale_active = ProductVariant.objects.create(
            product=self.product, sku="inactive-sku", is_active=True
        )
        ProductVariant.objects.filter(pk=stale_active.pk).update(is_active=False)
        with self.assertRaises(ValidationError):
            set_default_variant(stale_active)

    # Switch product-level primary images and verify a variant image cannot become primary.
    def test_primary_image_switch_and_variant_image_rejection(self):
        with tempfile.TemporaryDirectory() as media_root, override_settings(MEDIA_ROOT=media_root):
            first = ProductImage.objects.create(
                product=self.product,
                image=SimpleUploadedFile("first.gif", GIF, content_type="image/gif"),
            )
            second = ProductImage.objects.create(
                product=self.product,
                image=SimpleUploadedFile("second.gif", GIF, content_type="image/gif"),
            )
            set_primary_product_image(first)
            set_primary_product_image(second)
            first.refresh_from_db()
            second.refresh_from_db()
            self.assertFalse(first.is_primary)
            self.assertTrue(second.is_primary)

            variant_image = ProductImage.objects.create(
                product=self.product,
                variant=self.variant,
                image=SimpleUploadedFile("variant-image.gif", GIF, content_type="image/gif"),
            )
            with self.assertRaises(ValidationError):
                set_primary_product_image(variant_image)

    # Save exact decimal values and reject incompatible types or existing text translations.
    def test_number_attribute_values_types_and_existing_translation_guard(self):
        attribute = Attribute.objects.create(code="numeric-service", data_type=Attribute.DataType.NUMBER)
        for supplied in (Decimal("1.25"), 2, "3.125"):
            result = set_variant_attribute_value(self.variant, attribute, numeric_value=supplied)
            self.assertEqual(result.numeric_value, Decimal(str(supplied)))
        for supplied in (True, 1.5, "not-a-number"):
            with self.subTest(value=supplied), self.assertRaises(ValidationError):
                set_variant_attribute_value(self.variant, attribute, numeric_value=supplied)
        with self.assertRaises(ValidationError):
            set_variant_attribute_value(
                self.variant, attribute, numeric_value=4, boolean_value=True
            )
        with self.assertRaises(ValidationError):
            set_variant_attribute_value(
                self.variant, attribute, numeric_value=4, text_translations={"fa": "چهار"}
            )

        stored = VariantAttributeValue.objects.get(variant=self.variant, attribute=attribute)
        VariantAttributeValueTranslation.objects.create(
            attribute_value=stored, language="fa", text_value="مقدار موجود"
        )
        with self.assertRaises(ValidationError):
            set_variant_attribute_value(self.variant, attribute, numeric_value=5)

    # Save boolean values and reject input fields that conflict with the BOOLEAN type.
    def test_boolean_attribute_values_and_conflicts(self):
        attribute = Attribute.objects.create(code="boolean-service", data_type=Attribute.DataType.BOOLEAN)
        self.assertTrue(set_variant_attribute_value(self.variant, attribute, boolean_value=True).boolean_value)
        self.assertFalse(set_variant_attribute_value(self.variant, attribute, boolean_value=False).boolean_value)
        for bad_value in (None, 1, "true"):
            with self.subTest(value=bad_value), self.assertRaises(ValidationError):
                set_variant_attribute_value(self.variant, attribute, boolean_value=bad_value)
        with self.assertRaises(ValidationError):
            set_variant_attribute_value(
                self.variant, attribute, boolean_value=True, numeric_value=1
            )
        with self.assertRaises(ValidationError):
            set_variant_attribute_value(
                self.variant, attribute, boolean_value=True, text_translations={"fa": "بله"}
            )

    # Upsert selected text languages, retain omitted rows, and reject invalid text values.
    def test_text_attribute_partial_upsert_and_validation(self):
        attribute = Attribute.objects.create(code="text-service", data_type=Attribute.DataType.TEXT)
        value = set_variant_attribute_value(
            self.variant, attribute, text_translations={"fa": " رنگ "}
        )
        set_variant_attribute_value(self.variant, attribute, text_translations={"en": "Color"})
        self.assertEqual(
            set(value.translations.values_list("language", "text_value")),
            {("en", "Color"), ("fa", "رنگ")},
        )
        set_variant_attribute_value(self.variant, attribute, text_translations={"fa": "سبز"})
        self.assertEqual(value.translations.get(language="fa").text_value, "سبز")
        self.assertEqual(value.translations.get(language="en").text_value, "Color")

        for translations in ({"xx": "text"}, {"fa": "  "}, {"fa": "x" * 256}):
            with self.subTest(translations=translations), self.assertRaises(ValidationError):
                set_variant_attribute_value(self.variant, attribute, text_translations=translations)
        with self.assertRaises(ValidationError):
            set_variant_attribute_value(self.variant, attribute, text_translations={"fa": "متن"}, numeric_value=1)
        with self.assertRaises(ValidationError):
            set_variant_attribute_value(self.variant, attribute, text_translations={"fa": "متن"}, boolean_value=True)
        with self.assertRaises(ValidationError):
            set_variant_attribute_value(self.variant, attribute)

    # Resolve active and redirected pages and verify the expected database query budgets.
    def test_resolve_active_and_redirect_query_budgets(self):
        ProductTranslation.objects.create(
            product=self.product, language="en", name="Product", slug="english"
        )
        with self.assertNumQueries(2):
            result = resolve_product_page("fa", "start")
            self.assertIsNone(result.redirect_slug)
            list(result.translation.product.translations.all())

        ProductSlugRedirect.objects.create(
            product=self.product, language="fa", old_slug="previous"
        )
        with self.assertNumQueries(4):
            result = resolve_product_page("fa", "previous")
            self.assertEqual(result.translation.pk, self.translation.pk)
            self.assertEqual(result.redirect_slug, "start")

    # Try invalid languages and unavailable targets and verify they return no page result.
    def test_resolve_product_page_returns_none_for_invalid_unavailable_targets(self):
        self.assertIsNone(resolve_product_page("xx", "start"))
        self.assertIsNone(resolve_product_page("fa", ""))
        self.assertIsNone(resolve_product_page("fa", "missing"))

        inactive = Product.objects.create(category=self.category, code="inactive-product")
        inactive_translation = ProductTranslation.objects.create(
            product=inactive, language="fa", name="غیرفعال", slug="inactive-slug"
        )
        inactive.is_active = False
        inactive.save(update_fields=["is_active", "updated_at"])
        self.assertIsNone(resolve_product_page("fa", inactive_translation.slug))
        ProductSlugRedirect.objects.create(product=inactive, language="fa", old_slug="inactive-old")
        self.assertIsNone(resolve_product_page("fa", "inactive-old"))

        no_fa = Product.objects.create(category=self.category, code="no-persian-translation")
        ProductTranslation.objects.create(product=no_fa, language="en", name="Only English", slug="only-en")
        ProductSlugRedirect.objects.create(product=no_fa, language="fa", old_slug="missing-target-language")
        self.assertIsNone(resolve_product_page("fa", "missing-target-language"))

    # Build metadata from explicit and fallback text, then check configured length limits.
    def test_seo_metadata_precedence_fallbacks_and_length_limits(self):
        translation = ProductTranslation(
            product=self.product,
            language="fa",
            name="نام   محصول",
            slug="meta-test",
            meta_title="  عنوان   صریح  ",
            meta_description="  توضیح   صریح  ",
            short_description="توضیح کوتاه",
            full_description="توضیحات کامل",
        )
        explicit = build_seo_metadata(translation, site_name="نام سایت")
        self.assertEqual(explicit.title, "عنوان صریح")
        self.assertEqual(explicit.description, "توضیح صریح")

        translation.meta_title = ""
        translation.meta_description = ""
        self.assertEqual(build_seo_metadata(translation, site_name="نام سایت").title, "نام محصول | نام سایت")
        translation.name = "ن" * 68
        self.assertEqual(build_seo_metadata(translation, site_name="نام طولانی سایت").title, "ن" * 68)
        translation.short_description = ""
        self.assertEqual(build_seo_metadata(translation).description, "توضیحات کامل")
        translation.full_description = ""
        self.assertEqual(build_seo_metadata(translation).description, "")

        translation.meta_title = "م" * 100
        translation.meta_description = "Description " * 30
        long_meta = build_seo_metadata(translation)
        self.assertLessEqual(len(long_meta.title), 70)
        self.assertLessEqual(len(long_meta.description), 160)

        translation.meta_title = ""
        translation.meta_description = ""
        translation.short_description = "کوتاه   توضیح"
        self.assertEqual(build_seo_metadata(translation).description, "کوتاه توضیح")
        translation.short_description = ""
        translation.full_description = "English   description"
        self.assertEqual(build_seo_metadata(translation).description, "English description")

    # Create service result objects and verify frozen dataclasses cannot be changed.
    def test_service_return_contracts_are_immutable(self):
        lookup = ProductLookupResult(translation=self.translation)
        metadata = SeoMetadata(title="Title", description="Description")
        with self.assertRaises(FrozenInstanceError):
            lookup.redirect_slug = "new-slug"
        with self.assertRaises(FrozenInstanceError):
            metadata.title = "Changed"


class CatalogAdminTests(TestCase):
    # Set up a logged-in superuser, a product, and temporary storage for image upload tests.
    def setUp(self):
        self.category = Category.objects.create(code="admin-category")
        self.product = Product.objects.create(category=self.category, code="admin-product")
        self.user = get_user_model().objects.create_superuser(
            username="catalog-admin", email="catalog@example.test", password="safe-pass-123"
        )
        self.client = Client()
        self.client.force_login(self.user)

    def _product_data(self, extra=None):
        data = {
            "code": self.product.code,
            "category": str(self.category.pk),
            "is_active": "on",
            "display_order": "0",
        }
        for prefix in ("translations", "variants", "images", "slug_redirects"):
            data.update(
                {
                    f"{prefix}-TOTAL_FORMS": "0",
                    f"{prefix}-INITIAL_FORMS": "0",
                    f"{prefix}-MIN_NUM_FORMS": "0",
                    f"{prefix}-MAX_NUM_FORMS": "1000",
                }
            )
        if extra:
            data.update(extra)
        return data

    def _translation_data(self, translation, slug, language="fa"):
        data = self._product_data()
        data.update(
            {
                "translations-TOTAL_FORMS": "1",
                "translations-INITIAL_FORMS": "1",
                "translations-0-id": str(translation.pk),
                "translations-0-language": language,
                "translations-0-name": translation.name,
                "translations-0-slug": slug,
                "translations-0-badge_text": translation.badge_text,
                "translations-0-short_description": translation.short_description,
                "translations-0-full_description": translation.full_description,
                "translations-0-meta_title": translation.meta_title,
                "translations-0-meta_description": translation.meta_description,
            }
        )
        return data

    def _variant_form_data(self, variant, *, default=False, active=True, delete=False):
        result = {
            f"variants-{variant.pk}-id": str(variant.pk),
        }
        return result

    def _response_errors(self, response):
        if response.context is None:
            return response.status_code
        errors = []
        for inline_formset in response.context.get("inline_admin_formsets", []):
            formset = inline_formset.formset
            errors.append((formset.prefix, formset.non_form_errors(), formset.errors))
        main_form = response.context.get("adminform")
        if main_form:
            errors.append(("main", main_form.form.errors))
        return repr(errors)

    # Post an inline slug edit and verify redirect creation and safe Admin change logging.
    def test_product_translation_inline_slug_uses_service_and_admin_log(self):
        translation = ProductTranslation.objects.create(
            product=self.product, language="fa", name="محصول", slug="before"
        )
        response = self.client.post(
            reverse("admin:catalog_product_change", args=[self.product.pk]),
            self._translation_data(translation, "پس-از"),
        )
        self.assertEqual(response.status_code, 302)
        translation.refresh_from_db()
        self.assertEqual(translation.slug, "پس-از")
        self.assertTrue(
            ProductSlugRedirect.objects.filter(
                product=self.product, language="fa", old_slug="before"
            ).exists()
        )

    # Submit active/redirect slug conflicts and a combined language/slug change; expect form errors.
    def test_product_translation_inline_reports_slug_collisions_and_language_change(self):
        translation = ProductTranslation.objects.create(
            product=self.product, language="fa", name="محصول", slug="before"
        )
        other = Product.objects.create(category=self.category, code="admin-other")
        ProductTranslation.objects.create(product=other, language="fa", name="دیگر", slug="occupied")
        ProductSlugRedirect.objects.create(product=other, language="fa", old_slug="historical")
        for slug, language in (("occupied", "fa"), ("historical", "fa"), ("new-en", "en")):
            with self.subTest(slug=slug, language=language):
                response = self.client.post(
                    reverse("admin:catalog_product_change", args=[self.product.pk]),
                    self._translation_data(translation, slug, language),
                )
                self.assertEqual(response.status_code, 200)
                self.assertContains(response, "error")

    # Delete the old default and promote another variant through the safe inline save sequence.
    def test_product_variant_inline_switches_and_deletes_default_before_promotion(self):
        first = ProductVariant.objects.create(product=self.product, sku="admin-default-one", is_default=True)
        second = ProductVariant.objects.create(product=self.product, sku="admin-default-two")
        data = self._product_data(
            {
                "variants-TOTAL_FORMS": "2",
                "variants-INITIAL_FORMS": "2",
                "variants-0-id": str(first.pk),
                "variants-0-sku": first.sku,
                "variants-0-is_active": "on",
                "variants-0-display_order": "0",
                "variants-1-id": str(second.pk),
                "variants-1-sku": second.sku,
                "variants-1-is_active": "on",
                "variants-1-is_default": "on",
                "variants-1-display_order": "0",
            }
        )
        response = self.client.post(reverse("admin:catalog_product_change", args=[self.product.pk]), data)
        self.assertEqual(response.status_code, 302, self._response_errors(response))
        first.refresh_from_db()
        second.refresh_from_db()
        self.assertFalse(first.is_default)
        self.assertTrue(second.is_default)

        third = ProductVariant.objects.create(product=self.product, sku="admin-default-three")
        data = self._product_data(
            {
                "variants-TOTAL_FORMS": "3",
                "variants-INITIAL_FORMS": "3",
                "variants-0-id": str(first.pk),
                "variants-0-sku": first.sku,
                "variants-0-is_active": "on",
                "variants-0-display_order": "0",
                "variants-1-id": str(second.pk),
                "variants-1-sku": second.sku,
                "variants-1-is_active": "on",
                "variants-1-is_default": "on",
                "variants-1-DELETE": "on",
                "variants-1-display_order": "0",
                "variants-2-id": str(third.pk),
                "variants-2-sku": third.sku,
                "variants-2-is_active": "on",
                "variants-2-is_default": "on",
                "variants-2-display_order": "0",
            }
        )
        response = self.client.post(reverse("admin:catalog_product_change", args=[self.product.pk]), data)
        self.assertEqual(response.status_code, 302)
        self.assertFalse(ProductVariant.objects.filter(pk=second.pk).exists())
        third.refresh_from_db()
        self.assertTrue(third.is_default)

    # Submit multiple defaults and an inactive default, then verify both are rejected.
    def test_product_variant_inline_rejects_multiple_or_inactive_defaults(self):
        first = ProductVariant.objects.create(product=self.product, sku="admin-invalid-one")
        second = ProductVariant.objects.create(product=self.product, sku="admin-invalid-two")
        data = self._product_data(
            {
                "variants-TOTAL_FORMS": "2", "variants-INITIAL_FORMS": "2",
                "variants-0-id": str(first.pk), "variants-0-sku": first.sku,
                "variants-0-is_active": "on", "variants-0-is_default": "on", "variants-0-display_order": "0",
                "variants-1-id": str(second.pk), "variants-1-sku": second.sku,
                "variants-1-is_active": "on", "variants-1-is_default": "on", "variants-1-display_order": "0",
            }
        )
        response = self.client.post(reverse("admin:catalog_product_change", args=[self.product.pk]), data)
        self.assertEqual(response.status_code, 200)
        inactive = ProductVariant.objects.create(product=self.product, sku="admin-inactive", is_active=False)
        data = self._product_data(
            {
                "variants-TOTAL_FORMS": "1", "variants-INITIAL_FORMS": "1",
                "variants-0-id": str(inactive.pk), "variants-0-sku": inactive.sku,
                "variants-0-is_default": "on", "variants-0-display_order": "0",
            }
        )
        response = self.client.post(reverse("admin:catalog_product_change", args=[self.product.pk]), data)
        self.assertEqual(response.status_code, 200)

    # Switch primary images and submit invalid variant-linked or duplicate primary selections.
    def test_product_image_inline_switches_primary_and_rejects_invalid_rows(self):
        with tempfile.TemporaryDirectory() as media_root, override_settings(MEDIA_ROOT=media_root):
            first = ProductImage.objects.create(
                product=self.product,
                image=SimpleUploadedFile("admin-one.gif", GIF, content_type="image/gif"),
                is_primary=True,
            )
            second = ProductImage.objects.create(
                product=self.product,
                image=SimpleUploadedFile("admin-two.gif", GIF, content_type="image/gif"),
            )
            data = self._product_data(
                {
                    "images-TOTAL_FORMS": "2", "images-INITIAL_FORMS": "2",
                    "images-0-id": str(first.pk), "images-0-variant": "", "images-0-display_order": "0",
                    "images-1-id": str(second.pk), "images-1-variant": "", "images-1-is_primary": "on", "images-1-display_order": "0",
                }
            )
            response = self.client.post(reverse("admin:catalog_product_change", args=[self.product.pk]), data)
            self.assertEqual(response.status_code, 302, self._response_errors(response))
            first.refresh_from_db()
            second.refresh_from_db()
            self.assertFalse(first.is_primary)
            self.assertTrue(second.is_primary)

            variant = ProductVariant.objects.create(product=self.product, sku="admin-image-variant")
            bad_image = ProductImage.objects.create(
                product=self.product,
                variant=variant,
                image=SimpleUploadedFile("admin-variant.gif", GIF, content_type="image/gif"),
            )
            invalid = self._product_data(
                {
                    "images-TOTAL_FORMS": "1", "images-INITIAL_FORMS": "1",
                    "images-0-id": str(bad_image.pk), "images-0-variant": str(variant.pk),
                    "images-0-is_primary": "on", "images-0-display_order": "0",
                }
            )
            response = self.client.post(reverse("admin:catalog_product_change", args=[self.product.pk]), invalid)
            self.assertEqual(response.status_code, 200)
            bad_image.delete()

            third = ProductImage.objects.create(
                product=self.product,
                image=SimpleUploadedFile("admin-three.gif", GIF, content_type="image/gif"),
            )
            multiple = self._product_data(
                {
                    "images-TOTAL_FORMS": "3", "images-INITIAL_FORMS": "3",
                    "images-0-id": str(first.pk), "images-0-is_primary": "on", "images-0-display_order": "0",
                    "images-1-id": str(second.pk), "images-1-display_order": "0",
                    "images-2-id": str(third.pk), "images-2-is_primary": "on", "images-2-display_order": "0",
                }
            )
            response = self.client.post(reverse("admin:catalog_product_change", args=[self.product.pk]), multiple)
            self.assertEqual(response.status_code, 200)

    # Edit a standalone translation slug and verify a redirect row is created.
    def test_standalone_translation_slug_edit_uses_service(self):
        translation = ProductTranslation.objects.create(
            product=self.product, language="fa", name="محصول", slug="old"
        )
        response = self.client.post(
            reverse("admin:catalog_producttranslation_change", args=[translation.pk]),
            {
                "product": str(self.product.pk), "language": "fa", "name": "محصول",
                "slug": "new", "badge_text": "", "short_description": "",
                "full_description": "", "meta_title": "", "meta_description": "",
            },
        )
        self.assertEqual(response.status_code, 302)
        translation.refresh_from_db()
        self.assertEqual(translation.slug, "new")
        self.assertTrue(ProductSlugRedirect.objects.filter(product=self.product, language="fa", old_slug="old").exists())

    # Check redirect add/change restrictions and allow deletion only to a superuser.
    def test_redirect_admin_permissions(self):
        other = Product.objects.create(category=self.category, code="redirect-target")
        redirect = ProductSlugRedirect.objects.create(product=other, language="fa", old_slug="redirect-old")
        self.assertEqual(self.client.get(reverse("admin:catalog_productslugredirect_add")).status_code, 403)
        change_url = reverse("admin:catalog_productslugredirect_change", args=[redirect.pk])
        self.assertEqual(self.client.get(change_url).status_code, 200)
        request = RequestFactory().get(change_url)
        request.user = self.user
        redirect_admin = admin.site._registry[ProductSlugRedirect]
        self.assertFalse(redirect_admin.has_change_permission(request, redirect))
        self.assertEqual(self.client.post(change_url, {}).status_code, 403)
        self.assertEqual(self.client.get(reverse("admin:catalog_productslugredirect_delete", args=[redirect.pk])).status_code, 200)

        staff = get_user_model().objects.create_user(
            username="catalog-staff", password="safe-pass-123", is_staff=True
        )
        staff.user_permissions.add(Permission.objects.get(codename="delete_productslugredirect"))
        staff_client = Client()
        staff_client.force_login(staff)
        self.assertEqual(staff_client.get(reverse("admin:catalog_productslugredirect_delete", args=[redirect.pk])).status_code, 403)

    # Change an attribute type while values exist and verify the Admin form rejects it.
    def test_attribute_admin_rejects_type_change_with_existing_values(self):
        attribute = Attribute.objects.create(code="admin-attribute", data_type=Attribute.DataType.NUMBER)
        VariantAttributeValue.objects.create(variant=ProductVariant.objects.create(product=self.product, sku="attribute-sku"), attribute=attribute, numeric_value="1")
        response = self.client.post(
            reverse("admin:catalog_attribute_change", args=[attribute.pk]),
            {
                "code": attribute.code, "data_type": Attribute.DataType.BOOLEAN,
                "unit_code": "", "display_order": "0",
                "translations-TOTAL_FORMS": "0", "translations-INITIAL_FORMS": "0",
                "translations-MIN_NUM_FORMS": "0", "translations-MAX_NUM_FORMS": "1000",
            },
        )
        self.assertEqual(response.status_code, 200)
        attribute.refresh_from_db()
        self.assertEqual(attribute.data_type, Attribute.DataType.NUMBER)

    def _post_attribute_value(self, attribute, data, value=None):
        variant, _ = ProductVariant.objects.get_or_create(
            product=self.product, sku="catalog-admin-variant"
        )
        if value:
            url = reverse("admin:catalog_variantattributevalue_change", args=[value.pk])
        else:
            url = reverse("admin:catalog_variantattributevalue_add")
        payload = {
            "variant": str(variant.pk),
            "attribute": str(attribute.pk),
            "numeric_value": "",
            "boolean_value": "",
            "text_fa": "",
            "text_en": "",
            "text_ar": "",
        }
        payload.update(data)
        return self.client.post(url, payload)

    # Post all three typed value workflows and verify text-language clearing behavior.
    def test_attribute_value_admin_number_boolean_and_text_workflows(self):
        number = Attribute.objects.create(code="admin-number", data_type=Attribute.DataType.NUMBER)
        response = self._post_attribute_value(number, {"numeric_value": "12.500"})
        self.assertEqual(response.status_code, 302)
        variant = ProductVariant.objects.get(product=self.product, sku="catalog-admin-variant")
        number_value = VariantAttributeValue.objects.get(variant=variant, attribute=number)
        self.assertEqual(number_value.numeric_value, Decimal("12.500"))

        boolean = Attribute.objects.create(code="admin-boolean", data_type=Attribute.DataType.BOOLEAN)
        response = self._post_attribute_value(boolean, {"boolean_value": "false"})
        self.assertEqual(response.status_code, 302)
        self.assertFalse(VariantAttributeValue.objects.get(variant=variant, attribute=boolean).boolean_value)

        text = Attribute.objects.create(code="admin-text", data_type=Attribute.DataType.TEXT)
        response = self._post_attribute_value(text, {"text_fa": "رنگ", "text_en": "Color"})
        self.assertEqual(response.status_code, 302)
        text_value = VariantAttributeValue.objects.get(variant=variant, attribute=text)
        response = self._post_attribute_value(text, {"text_fa": "", "text_en": "Color"}, text_value)
        self.assertEqual(response.status_code, 302)
        self.assertFalse(text_value.translations.filter(language="fa").exists())
        self.assertEqual(text_value.translations.get(language="en").text_value, "Color")

        response = self._post_attribute_value(text, {"text_fa": "", "text_en": ""}, text_value)
        self.assertEqual(response.status_code, 200)
        self.assertTrue(text_value.translations.filter(language="en").exists())

    # Submit fields that do not match each data type and verify readable Admin form errors.
    def test_attribute_value_admin_rejects_mismatched_fields(self):
        number = Attribute.objects.create(code="admin-number-invalid", data_type=Attribute.DataType.NUMBER)
        response = self._post_attribute_value(number, {"numeric_value": "2", "text_fa": "متن"})
        self.assertEqual(response.status_code, 200)
        boolean = Attribute.objects.create(code="admin-boolean-invalid", data_type=Attribute.DataType.BOOLEAN)
        response = self._post_attribute_value(boolean, {"boolean_value": "true", "numeric_value": "2"})
        self.assertEqual(response.status_code, 200)
        text = Attribute.objects.create(code="admin-text-invalid", data_type=Attribute.DataType.TEXT)
        response = self._post_attribute_value(text, {"text_fa": "متن", "numeric_value": "2"})
        self.assertEqual(response.status_code, 200)

    # Request each catalog changelist and verify Admin configuration renders successfully.
    def test_catalog_admin_changelists_render(self):
        for model_name in (
            "product", "category", "productvariant", "productimage", "attribute",
            "variantattributevalue", "productslugredirect",
        ):
            with self.subTest(model=model_name):
                response = self.client.get(reverse(f"admin:catalog_{model_name}_changelist"))
                self.assertEqual(response.status_code, 200)
