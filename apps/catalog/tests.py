import tempfile
from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import IntegrityError, transaction
from django.db.models.deletion import ProtectedError
from django.test import TestCase, override_settings
from apps.catalog.models import (Attribute, Category, CategoryTranslation, Product, ProductImage, ProductImageTranslation, ProductSlugRedirect, ProductTranslation, ProductVariant, VariantAttributeValue, VariantAttributeValueTranslation)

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
