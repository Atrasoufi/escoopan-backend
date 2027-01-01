import base64
import tempfile

from django.core.cache import cache
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.test import TestCase, override_settings
from rest_framework.test import APIClient

from apps.catalog.models import (
    Attribute,
    AttributeTranslation,
    Category,
    CategoryTranslation,
    Product,
    ProductImage,
    ProductImageTranslation,
    ProductSlugRedirect,
    ProductTranslation,
    ProductVariant,
    ProductVariantTranslation,
    VariantAttributeValue,
    VariantAttributeValueTranslation,
)
from apps.core.models import SiteSettings, SiteSettingsTranslation
from apps.reviews.models import Endorsement, EndorsementTranslation
from apps.support.models import SupportTicket


# Clear the shared throttle cache before and after each API test.
class PublicApiTests(TestCase):
    def setUp(self):
        cache.clear()
        self.client = APIClient()
        self.category = Category.objects.create(code="connectors", display_order=1)
        self.category_fa = CategoryTranslation.objects.create(
            category=self.category, language="fa", name="اتصالات نما", slug="اتصالات-نما", description="توضیح فارسی"
        )
        self.category_en = CategoryTranslation.objects.create(
            category=self.category, language="en", name="Facade connections", slug="facade-connections"
        )
        self.product = Product.objects.create(category=self.category, code="CONNECTOR-A", is_active=True, is_featured=True)
        self.product_fa = ProductTranslation.objects.create(
            product=self.product,
            language="fa",
            name="اتصال نمونه",
            slug="اتصال-نمونه",
            short_description="شرح کوتاه",
            full_description="شرح کامل فارسی",
            meta_title="عنوان سئو",
            meta_description="توضیحات سئو",
        )
        self.product_en = ProductTranslation.objects.create(
            product=self.product, language="en", name="Sample connector", slug="sample-connector", short_description="Short copy"
        )
        self.default_variant = ProductVariant.objects.create(
            product=self.product, sku="CONNECTOR-A-ONE", is_active=True, is_default=True, display_order=1
        )
        ProductVariantTranslation.objects.create(variant=self.default_variant, language="fa", label="نسخه پایه")
        self.inactive_variant = ProductVariant.objects.create(
            product=self.product, sku="CONNECTOR-A-HIDDEN", is_active=False, is_default=False
        )
        self.numeric_attribute = Attribute.objects.create(code="length", data_type=Attribute.DataType.NUMBER)
        AttributeTranslation.objects.create(attribute=self.numeric_attribute, language="fa", name="طول", unit_label="میلی‌متر")
        value = VariantAttributeValue.objects.create(variant=self.default_variant, attribute=self.numeric_attribute, numeric_value="12.500")
        self.text_attribute = Attribute.objects.create(code="finish", data_type=Attribute.DataType.TEXT)
        AttributeTranslation.objects.create(attribute=self.text_attribute, language="fa", name="پرداخت")
        text_value = VariantAttributeValue.objects.create(variant=self.default_variant, attribute=self.text_attribute)
        VariantAttributeValueTranslation.objects.create(attribute_value=text_value, language="fa", text_value="نمونه")
        self.boolean_attribute = Attribute.objects.create(code="adjustable", data_type=Attribute.DataType.BOOLEAN)
        AttributeTranslation.objects.create(attribute=self.boolean_attribute, language="fa", name="قابل تنظیم")
        VariantAttributeValue.objects.create(variant=self.default_variant, attribute=self.boolean_attribute, boolean_value=True)
        self.inactive_product = Product.objects.create(category=self.category, code="CONNECTOR-HIDDEN", is_active=False)
        ProductTranslation.objects.create(product=self.inactive_product, language="fa", name="محصول مخفی", slug="محصول-مخفی")

    def tearDown(self):
        cache.clear()
        super().tearDown()

    def test_site_lists_only_active_localized_content_and_absolute_avatar(self):
        settings = SiteSettings.objects.create(phone="+989000000000", whatsapp_number="989000000000", email="hello@example.test")
        SiteSettingsTranslation.objects.create(
            settings=settings, language="fa", site_name="اسکوپان", office_address="نشانی دفتر", factory_address="نشانی کارخانه", meta_title="عنوان سایت", meta_description="شرح سایت"
        )
        SiteSettingsTranslation.objects.create(settings=settings, language="en", site_name="ESCOOPAN", office_address="Office")
        endorsement = Endorsement.objects.create(is_active=True)
        EndorsementTranslation.objects.create(endorsement=endorsement, language="fa", full_name="نام نمونه", role_or_title="مجری", quote="دیدگاه محلی")
        Endorsement.objects.create(is_active=False)

        response = self.client.get("/api/v1/fa/site/")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(set(response.data), {"site_settings", "translation", "available_languages", "categories", "endorsements"})
        self.assertEqual(response.data["translation"]["title"], "عنوان سایت")
        self.assertEqual(response.data["site_settings"]["address"], "نشانی دفتر")
        self.assertEqual({row["language"] for row in response.data["available_languages"]}, {"fa", "en"})
        self.assertEqual(len(response.data["categories"]), 1)
        self.assertEqual(response.data["endorsements"][0]["avatar"], None)

    def test_category_list_detail_unicode_routing_and_inactive_filtering(self):
        response = self.client.get("/api/v1/fa/categories/")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data[0]["slug"], "اتصالات-نما")
        detail = self.client.get("/api/v1/fa/categories/اتصالات-نما/")
        self.assertEqual(detail.status_code, 200)
        self.assertEqual(detail.data["code"], "connectors")
        self.assertEqual(detail.data["products"][0]["slug"], "اتصال-نمونه")
        self.assertEqual(self.client.get("/api/v1/de/categories/unknown/").status_code, 404)

        self.category.is_active = False
        self.category.save(update_fields=["is_active"])
        self.assertEqual(self.client.get("/api/v1/fa/categories/اتصالات-نما/").status_code, 404)

    def test_product_list_detail_contract_and_hidden_variant_filtering(self):
        response = self.client.get("/api/v1/fa/products/?page=1")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(set(response.data), {"count", "next", "previous", "results"})
        self.assertEqual(response.data["count"], 1)
        self.assertEqual(response.data["results"][0]["default_variant"]["sku"], self.default_variant.sku)

        detail = self.client.get("/api/v1/fa/products/اتصال-نمونه/")
        self.assertEqual(detail.status_code, 200)
        self.assertEqual(detail.data["full_description"], "شرح کامل فارسی")
        self.assertEqual(detail.data["seo"], {"title": "عنوان سئو", "description": "توضیحات سئو"})
        self.assertEqual([item["sku"] for item in detail.data["variants"]], [self.default_variant.sku])
        attributes = detail.data["variants"][0]["attributes"]
        numeric = next(item for item in attributes if item["data_type"] == "NUMBER")
        text = next(item for item in attributes if item["data_type"] == "TEXT")
        boolean = next(item for item in attributes if item["data_type"] == "BOOLEAN")
        self.assertNotIn("text_value", numeric)
        self.assertEqual(numeric["numeric_value"], "12.500")
        self.assertEqual(text["text_value"], "نمونه")
        self.assertNotIn("text_value", boolean)
        self.assertTrue(boolean["boolean_value"])
        self.assertNotIn("slug", detail.data["variants"][0])
        english = next(item for item in detail.data["available_languages"] if item["language"] == "en")
        self.assertEqual(english["slug"], "sample-connector")

    def test_default_variant_is_first_even_when_another_variant_has_earlier_display_order(self):
        self.default_variant.display_order = 5
        self.default_variant.save(update_fields=["display_order"])
        earlier_variant = ProductVariant.objects.create(
            product=self.product, sku="CONNECTOR-A-EARLIER", is_active=True, is_default=False, display_order=1
        )
        ProductVariantTranslation.objects.create(variant=earlier_variant, language="fa", label="گزینه دیگر")

        response = self.client.get("/api/v1/fa/products/اتصال-نمونه/")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["variants"][0]["sku"], self.default_variant.sku)
        self.assertEqual(response.data["variants"][1]["sku"], earlier_variant.sku)

    def _create_variant_image(self, product, variant, filename):
        # Each linked image exercises the product image to variant relationship lookup.
        png = base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII=")
        return ProductImage.objects.create(
            product=product,
            variant=variant,
            image=SimpleUploadedFile(filename, png, content_type="image/png"),
            is_primary=False,
        )

    def test_product_list_query_count_stays_fixed_with_variant_linked_images(self):
        with tempfile.TemporaryDirectory() as media_root, override_settings(MEDIA_ROOT=media_root):
            self._create_variant_image(self.product, self.default_variant, "list-one.png")
            with CaptureQueriesContext(connection) as small_result_queries:
                small_result = self.client.get("/api/v1/fa/products/")
            self.assertEqual(small_result.status_code, 200)
            baseline_count = len(small_result_queries)
            self.assertEqual(baseline_count, 8)

            for index in range(3):
                product = Product.objects.create(category=self.category, code=f"CONNECTOR-LIST-{index}", is_active=True)
                ProductTranslation.objects.create(
                    product=product, language="fa", name=f"محصول فهرست {index}", slug=f"محصول-فهرست-{index}"
                )
                variant = ProductVariant.objects.create(
                    product=product, sku=f"CONNECTOR-LIST-{index}-SKU", is_active=True, is_default=True
                )
                self._create_variant_image(product, variant, f"list-{index + 2}.png")

            with self.assertNumQueries(baseline_count):
                expanded_result = self.client.get("/api/v1/fa/products/")

        self.assertEqual(expanded_result.status_code, 200)
        self.assertEqual(expanded_result.data["count"], 4)

    def test_product_detail_query_count_stays_fixed_with_variant_linked_images(self):
        with tempfile.TemporaryDirectory() as media_root, override_settings(MEDIA_ROOT=media_root):
            self._create_variant_image(self.product, self.default_variant, "detail-one.png")
            with CaptureQueriesContext(connection) as small_result_queries:
                small_result = self.client.get("/api/v1/fa/products/اتصال-نمونه/")
            self.assertEqual(small_result.status_code, 200)
            baseline_count = len(small_result_queries)
            self.assertEqual(baseline_count, 15)

            for index in range(3):
                self._create_variant_image(self.product, self.default_variant, f"detail-{index + 2}.png")

            with self.assertNumQueries(baseline_count):
                expanded_result = self.client.get("/api/v1/fa/products/اتصال-نمونه/")

        self.assertEqual(expanded_result.status_code, 200)
        self.assertEqual(len(expanded_result.data["images"]), 4)

    def test_historical_product_slug_returns_redirect_only_and_missing_is_404(self):
        ProductSlugRedirect.objects.create(product=self.product, language="fa", old_slug="نشانی-قدیمی")
        redirected = self.client.get("/api/v1/fa/products/نشانی-قدیمی/")
        self.assertEqual(redirected.status_code, 200)
        self.assertEqual(redirected.data, {"redirect_slug": "اتصال-نمونه"})
        self.assertEqual(self.client.get("/api/v1/fa/products/وجود-ندارد/").status_code, 404)
        self.assertEqual(self.client.get("/api/v1/de/products/unknown/").status_code, 404)

    def test_product_images_use_absolute_urls_and_localized_alt_text(self):
        png = base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII=")
        with tempfile.TemporaryDirectory() as media_root, override_settings(MEDIA_ROOT=media_root):
            image = ProductImage.objects.create(
                product=self.product,
                image=SimpleUploadedFile("cover.png", png, content_type="image/png"),
                is_primary=True,
            )
            ProductImageTranslation.objects.create(image=image, language="fa", alt_text="تصویر محصول")
            response = self.client.get("/api/v1/fa/products/اتصال-نمونه/")
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.data["primary_image"]["url"].startswith("http://testserver/media/catalog/products/"))
        self.assertEqual(response.data["primary_image"]["alt_text"], "تصویر محصول")

    def test_sitemap_contains_only_active_translations(self):
        response = self.client.get("/api/v1/sitemap/")
        self.assertEqual(response.status_code, 200)
        self.assertEqual({(row["type"], row["language"], row["slug"]) for row in response.data}, {
            ("category", "fa", "اتصالات-نما"),
            ("category", "en", "facade-connections"),
            ("product", "fa", "اتصال-نمونه"),
            ("product", "en", "sample-connector"),
        })

    def test_support_ticket_creation_honeypot_and_endpoint_throttle(self):
        payload = {"full_name": "نام آزمایشی", "phone": "+989000000000", "city_or_project": "پروژه", "message": "درخواست نمونه", "website": ""}
        created = self.client.post("/api/v1/fa/support/tickets/", payload, format="json")
        self.assertEqual(created.status_code, 201)
        self.assertEqual(SupportTicket.objects.get().language, "fa")
        self.assertNotIn("website", created.data)

        rejected = self.client.post("/api/v1/en/support/tickets/", {**payload, "website": "filled"}, format="json")
        self.assertEqual(rejected.status_code, 400)

        # Use the configured scoped limit and clear its cache after this isolated sequence.
        cache.clear()
        last_status = None
        for index in range(11):
            last_status = self.client.post(
                "/api/v1/en/support/tickets/",
                {**payload, "website": "", "full_name": f"Visitor {index}"},
                format="json",
            ).status_code
        self.assertEqual(last_status, 429)

    @override_settings(CORS_ALLOWED_ORIGINS=["https://web.example.test"])
    def test_cors_middleware_is_configured_without_wildcard_access(self):
        response = self.client.options(
            "/api/v1/fa/site/",
            HTTP_ORIGIN="https://web.example.test",
            HTTP_ACCESS_CONTROL_REQUEST_METHOD="GET",
        )
        self.assertEqual(response["Access-Control-Allow-Origin"], "https://web.example.test")
