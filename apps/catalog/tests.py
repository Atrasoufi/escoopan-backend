import tempfile
from dataclasses import FrozenInstanceError
from decimal import Decimal
from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import IntegrityError, transaction
from django.db.models.deletion import ProtectedError
from django.test import TestCase, override_settings
from unittest.mock import patch
from apps.catalog.models import (Attribute, Category, CategoryTranslation, Product, ProductImage, ProductImageTranslation, ProductSlugRedirect, ProductTranslation, ProductVariant, VariantAttributeValue, VariantAttributeValueTranslation)
from apps.catalog.services import (ProductLookupResult, SeoMetadata, build_seo_metadata, resolve_product_page, set_default_variant, set_primary_product_image, set_variant_attribute_value, update_product_slug)

GIF = b"GIF89a\x01\x00\x01\x00\x80\x00\x00\x00\x00\x00\xff\xff\xff!\xf9\x04\x01\x00\x00\x00\x00,\x00\x00\x00\x00\x01\x00\x01\x00\x00\x02\x02D\x01\x00;"


class CatalogModelTests(TestCase):
    def setUp(self):
        self.category = Category.objects.create(code="pipes")
        self.product = Product.objects.create(category=self.category, code="item")
        self.variant = ProductVariant.objects.create(product=self.product, sku="sku")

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

    def test_variant_default_constraints(self):
        ProductVariant.objects.create(product=self.product, sku="default", is_default=True)
        with self.assertRaises(IntegrityError), transaction.atomic():
            ProductVariant.objects.create(product=self.product, sku="default-two", is_default=True)
        other_product = Product.objects.create(category=self.category, code="inactive-product")
        with self.assertRaises(IntegrityError), transaction.atomic():
            ProductVariant.objects.create(product=other_product, sku="inactive-default", is_default=True, is_active=False)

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

    def test_cascades(self):
        translation = ProductTranslation.objects.create(product=self.product, language="en", name="Item", slug="item-en")
        redirect = ProductSlugRedirect.objects.create(product=self.product, language="en", old_slug="old-item")
        variant = self.variant
        self.product.delete()
        self.assertFalse(ProductTranslation.objects.filter(pk=translation.pk).exists())
        self.assertFalse(ProductSlugRedirect.objects.filter(pk=redirect.pk).exists())
        self.assertFalse(ProductVariant.objects.filter(pk=variant.pk).exists())

    def test_redirect_uniqueness_is_language_scoped(self):
        second_product = Product.objects.create(category=self.category, code="redirect-second")
        ProductSlugRedirect.objects.create(product=self.product, language="fa", old_slug="past-name")
        with self.assertRaises(IntegrityError), transaction.atomic():
            ProductSlugRedirect.objects.create(product=second_product, language="fa", old_slug="past-name")
        ProductSlugRedirect.objects.create(product=second_product, language="ar", old_slug="past-name")
        self.assertEqual(ProductSlugRedirect.objects.filter(old_slug="past-name").count(), 2)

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
    def setUp(self):
        self.category = Category.objects.create(code="service-category")
        self.product = Product.objects.create(category=self.category, code="service-product")
        self.translation = ProductTranslation.objects.create(
            product=self.product, language="fa", name="نام محصول", slug="start"
        )
        self.variant = ProductVariant.objects.create(product=self.product, sku="service-sku")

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

    def test_service_return_contracts_are_immutable(self):
        lookup = ProductLookupResult(translation=self.translation)
        metadata = SeoMetadata(title="Title", description="Description")
        with self.assertRaises(FrozenInstanceError):
            lookup.redirect_slug = "new-slug"
        with self.assertRaises(FrozenInstanceError):
            metadata.title = "Changed"
