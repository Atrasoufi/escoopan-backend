from django.db.models import Prefetch
from django.shortcuts import get_object_or_404
from rest_framework import generics, serializers
from rest_framework.pagination import PageNumberPagination
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle
from rest_framework.views import APIView

from apps.catalog.models import (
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
from apps.catalog.services import resolve_product_page
from apps.core.models import LanguageChoices, SiteSettings
from apps.reviews.models import Endorsement, EndorsementTranslation
from apps.support.models import SupportTicket
from .serializers import (
    CategorySummarySerializer,
    ProductCardSerializer,
    ProductDetailSerializer,
    SiteTranslationSerializer,
    SupportTicketCreateSerializer,
)


# Load each image's optional variant and localized alt text in the prefetch query set.
def _product_image_prefetch():
    return Prefetch(
        "images",
        queryset=ProductImage.objects.select_related("variant").prefetch_related("translations"),
    )


# Return translated text only when the requested language has a published row.
def _translated_category(category, language):
    translation = next((row for row in category.translations.all() if row.language == language), None)
    if translation is not None:
        category.localized_translation = translation
        category.api_translation = translation
    return translation


# Attach already-loaded localized relationships so serializers do not issue per-row queries.
def _prepare_product(product, language, *, include_related=False):
    translations = list(product.translations.all())
    product.localized_translation = next((row for row in translations if row.language == language), None)
    product.api_languages = translations
    category_translation = _translated_category(product.category, language)
    product.category.api_translation = category_translation

    images = [image for image in product.images.all() if image.variant_id is None or image.variant.is_active]
    for image in images:
        image.api_translations = list(image.translations.all())
    product.api_images = images

    variants = [variant for variant in product.variants.all() if variant.is_active]
    variants.sort(key=lambda variant: (not variant.is_default, variant.display_order, variant.id))
    for variant in variants:
        variant.api_translations = list(variant.translations.all())
        if not include_related:
            variant.api_attribute_values = []
            continue
        values = []
        for value in variant.attribute_values.all():
            attribute_translation = next(
                (row for row in value.attribute.translations.all() if row.language == language),
                None,
            )
            if attribute_translation is None:
                continue
            value.attribute.api_translation = attribute_translation
            value.api_text_translations = list(value.translations.all())
            values.append(value)
        variant.api_attribute_values = values
    product.api_variants = variants

    if include_related:
        related = list(
            Product.objects.filter(category_id=product.category_id, is_active=True)
            .exclude(pk=product.pk)
            .select_related("category")
            .prefetch_related("translations", "category__translations", _product_image_prefetch())[:4]
        )
        product.api_related = [item for item in related if _translated_category(item.category, language) and _attach_translation(item, language)]


# Attach the translation required by a localized product-card serializer.
def _attach_translation(product, language):
    translations = list(product.translations.all())
    product.localized_translation = next((row for row in translations if row.language == language), None)
    return product.localized_translation is not None


# Provide a short page size with a hard upper bound only for the product list route.
class ProductPagination(PageNumberPagination):
    page_size = 12
    page_size_query_param = "page_size"
    max_page_size = 48


# Return translated site identity, active categories, and active endorsements for one locale.
# Allow anonymous reads because the frontend catalog is intentionally public.
class SiteAPIView(APIView):
    permission_classes = (AllowAny,)

    def get(self, request, lang):
        settings = SiteSettings.objects.prefetch_related("translations").first()
        site_translation = None
        available_languages = []
        if settings:
            translations = list(settings.translations.order_by("language"))
            site_translation = next((row for row in translations if row.language == lang), None)
            available_languages = SiteTranslationSerializer(translations, many=True).data

        category_rows = (
            Category.objects.filter(is_active=True)
            .prefetch_related("translations")
            .order_by("display_order", "id")
        )
        categories = []
        for category in category_rows:
            if _translated_category(category, lang):
                categories.append(CategorySummarySerializer(category).data)

        endorsement_rows = (
            Endorsement.objects.filter(is_active=True)
            .select_related()
            .prefetch_related("translations")
            .order_by("display_order", "id")
        )
        endorsements = []
        for endorsement in endorsement_rows:
            translated = next((row for row in endorsement.translations.all() if row.language == lang), None)
            if translated is None:
                continue
            avatar = None
            if endorsement.avatar:
                avatar = request.build_absolute_uri(endorsement.avatar.url)
            endorsements.append({
                "name": translated.full_name,
                "role": translated.role_or_title,
                "quote": translated.quote,
                "avatar": avatar,
            })

        selected = SiteTranslationSerializer(site_translation).data if site_translation else None
        return Response({
            "site_settings": {
                "name": site_translation.site_name if site_translation else "",
                "description": site_translation.meta_description if site_translation else "",
                "phone": settings.phone if settings else "",
                "whatsapp": settings.whatsapp_number if settings else "",
                "email": settings.email if settings else "",
                "address": (site_translation.office_address or site_translation.factory_address) if site_translation else "",
            },
            "translation": selected,
            "available_languages": available_languages,
            "categories": categories,
            "endorsements": endorsements,
        })


# Return active categories that have a translation in the requested locale.
# Allow anonymous reads while omitting inactive or untranslated category rows.
class CategoryListAPIView(APIView):
    permission_classes = (AllowAny,)

    def get(self, request, lang):
        categories = Category.objects.filter(is_active=True).prefetch_related("translations").order_by("display_order", "id")
        data = []
        for category in categories:
            if _translated_category(category, lang):
                data.append(CategorySummarySerializer(category).data)
        return Response(data)


# Return one active translated category and its active translated products.
# Allow anonymous reads and use a real 404 when the requested localized category is unavailable.
class CategoryDetailAPIView(APIView):
    permission_classes = (AllowAny,)

    def get(self, request, lang, slug):
        translation = get_object_or_404(
            CategoryTranslation.objects.select_related("category").prefetch_related("category__translations"),
            language=lang,
            slug=slug,
            category__is_active=True,
        )
        category = translation.category
        _translated_category(category, lang)
        category_languages = list(category.translations.order_by("language"))
        products = (
            Product.objects.filter(category=category, is_active=True, translations__language=lang)
            .select_related("category")
            .prefetch_related("translations", "category__translations", _product_image_prefetch(), "variants__translations")
            .order_by("display_order", "id")
            .distinct()
        )
        product_data = []
        for product in products:
            _prepare_product(product, lang)
            product_data.append(ProductCardSerializer(product, context={"request": request, "language": lang}).data)
        data = CategorySummarySerializer(category).data
        data["available_languages"] = [
            {"language": row.language, "name": row.name, "title": row.meta_title or row.name, "description": row.meta_description or row.description, "slug": row.slug}
            for row in category_languages
        ]
        data["products"] = product_data
        return Response(data)


# Return active product cards in a paginated list and filter by category code when supplied.
# Allow anonymous reads; this view alone applies the product-list pagination class.
class ProductListAPIView(generics.ListAPIView):
    permission_classes = (AllowAny,)
    pagination_class = ProductPagination
    serializer_class = ProductCardSerializer

    def get_queryset(self):
        language = self.kwargs["lang"]
        queryset = (
            Product.objects.filter(is_active=True, category__is_active=True, translations__language=language)
            .select_related("category")
            .prefetch_related(
                "translations", "category__translations", _product_image_prefetch(),
                "variants__translations",
            )
            .order_by("display_order", "id")
            .distinct()
        )
        category_code = self.request.query_params.get("category")
        if category_code:
            queryset = queryset.filter(category__code=category_code)
        return queryset

    def get_serializer_context(self):
        context = super().get_serializer_context()
        context["language"] = self.kwargs["lang"]
        return context

    def list(self, request, *args, **kwargs):
        page = self.paginate_queryset(self.get_queryset())
        for product in page:
            _prepare_product(product, self.kwargs["lang"])
        serializer = self.get_serializer(page, many=True)
        return self.get_paginated_response(serializer.data)


# Resolve current and historical Unicode product slugs through the existing catalog service.
# Allow anonymous reads and never expose inactive products or categories.
class ProductDetailAPIView(APIView):
    permission_classes = (AllowAny,)

    def get(self, request, lang, slug):
        result = resolve_product_page(lang, slug)
        if result is None or not result.translation.product.category.is_active:
            return Response({"detail": "Not found."}, status=404)
        if result.redirect_slug:
            return Response({"redirect_slug": result.redirect_slug})

        product = (
            Product.objects.filter(pk=result.translation.product_id, is_active=True, category__is_active=True)
            .select_related("category")
            .prefetch_related(
                "translations", "category__translations", _product_image_prefetch(),
                "variants__translations", "variants__attribute_values__attribute__translations",
                "variants__attribute_values__translations",
            )
            .first()
        )
        if product is None or not _attach_translation(product, lang):
            return Response({"detail": "Not found."}, status=404)
        _prepare_product(product, lang, include_related=True)
        settings = SiteSettings.objects.prefetch_related("translations").first()
        site_name = ""
        if settings:
            site_translation = next((row for row in settings.translations.all() if row.language == lang), None)
            site_name = site_translation.site_name if site_translation else ""
        serializer = ProductDetailSerializer(product, context={"request": request, "language": lang, "site_name": site_name})
        return Response(serializer.data)


# Create a support ticket and apply an endpoint-scoped request limit.
# Allow anonymous submissions while the scoped throttle limits only this create endpoint.
class SupportTicketCreateAPIView(generics.CreateAPIView):
    permission_classes = (AllowAny,)
    serializer_class = SupportTicketCreateSerializer
    throttle_classes = (ScopedRateThrottle,)
    throttle_scope = "support_ticket"

    def get_serializer_context(self):
        context = super().get_serializer_context()
        context["language"] = self.kwargs["lang"]
        return context


# List only active category and product translations for sitemap generation.
# Allow anonymous sitemap reads so crawlers can discover published localized URLs.
class SitemapAPIView(APIView):
    permission_classes = (AllowAny,)

    def get(self, request):
        rows = []
        categories = CategoryTranslation.objects.filter(category__is_active=True).order_by("updated_at", "id")
        products = ProductTranslation.objects.filter(product__is_active=True, product__category__is_active=True).order_by("updated_at", "id")
        rows.extend({"type": "category", "language": item.language, "slug": item.slug, "updated_at": item.updated_at} for item in categories)
        rows.extend({"type": "product", "language": item.language, "slug": item.slug, "updated_at": item.updated_at} for item in products)
        rows.sort(key=lambda item: item["updated_at"])
        return Response(rows)
