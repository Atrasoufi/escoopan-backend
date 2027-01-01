from rest_framework import serializers

from apps.catalog.models import (
    Attribute,
    Category,
    CategoryTranslation,
    Product,
    ProductImage,
    ProductImageTranslation,
    ProductTranslation,
    ProductVariant,
    ProductVariantTranslation,
    VariantAttributeValue,
)
from apps.catalog.services import build_seo_metadata
from apps.core.models import SiteSettings, SiteSettingsTranslation
from apps.reviews.models import Endorsement, EndorsementTranslation
from apps.support.models import SupportTicket


# Return only localized translated rows that exist for the requested language.
def translation_data(row, *, language, name=None, title=None, description=None, slug=None):
    return {
        "language": language,
        "name": name,
        "title": title,
        "description": description,
        **({"slug": slug} if slug is not None else {}),
    }


# Serialize one language-specific category for navigation and alternate URLs.
class CategoryLanguageSerializer(serializers.ModelSerializer):
    name = serializers.CharField()
    title = serializers.SerializerMethodField()
    description = serializers.CharField()
    slug = serializers.CharField()

    class Meta:
        model = CategoryTranslation
        fields = ("language", "name", "title", "description", "slug")

    def get_title(self, obj):
        return obj.meta_title or obj.name


# Expose only published category fields for localized lists and category details.
class CategorySummarySerializer(serializers.ModelSerializer):
    name = serializers.CharField(source="localized_translation.name")
    slug = serializers.CharField(source="localized_translation.slug")
    description = serializers.CharField(source="localized_translation.description")

    class Meta:
        model = Category
        fields = ("code", "name", "slug", "description")


# Serialize translated product cards with public image URLs and the active default option.
class ProductCardSerializer(serializers.ModelSerializer):
    name = serializers.CharField(source="localized_translation.name")
    slug = serializers.CharField(source="localized_translation.slug")
    summary = serializers.CharField(source="localized_translation.short_description")
    primary_image = serializers.SerializerMethodField()
    default_variant = serializers.SerializerMethodField()
    category = serializers.SerializerMethodField()

    class Meta:
        model = Product
        fields = ("code", "name", "slug", "summary", "primary_image", "default_variant", "category")

    def _absolute_image(self, image):
        if not image or not image.image:
            return None
        request = self.context.get("request")
        url = image.image.url
        return request.build_absolute_uri(url) if request else url

    def get_primary_image(self, obj):
        image = next((item for item in obj.api_images if item.is_primary and item.variant_id is None), None)
        if image is None:
            return None
        localized = next((row for row in image.api_translations if row.language == self.context["language"]), None)
        return {"url": self._absolute_image(image), "alt_text": localized.alt_text if localized else ""}

    def get_default_variant(self, obj):
        variant = next((item for item in obj.api_variants if item.is_default and item.is_active), None)
        if variant is None:
            return None
        label = next((row.label for row in variant.api_translations if row.language == self.context["language"]), "")
        return {"sku": variant.sku, "name": label or variant.sku}

    def get_category(self, obj):
        translation = obj.category.api_translation
        if translation is None:
            return None
        return {"code": obj.category.code, "name": translation.name, "slug": translation.slug}


# Serialize a localized value while keeping text out of numeric and boolean base rows.
class AttributeValueSerializer(serializers.ModelSerializer):
    name = serializers.CharField(source="attribute.api_translation.name")
    data_type = serializers.CharField(source="attribute.data_type")
    unit_label = serializers.CharField(source="attribute.api_translation.unit_label")
    text_value = serializers.SerializerMethodField()

    class Meta:
        model = VariantAttributeValue
        fields = ("name", "data_type", "numeric_value", "boolean_value", "text_value", "unit_label")

    def to_representation(self, instance):
        data = super().to_representation(instance)
        if instance.attribute.data_type != Attribute.DataType.TEXT:
            data.pop("text_value", None)
        return data

    def get_text_value(self, obj):
        if obj.attribute.data_type != Attribute.DataType.TEXT:
            return None
        row = next((item for item in obj.api_text_translations if item.language == self.context["language"]), None)
        return row.text_value if row else None


# Return active variants with localized labels and the requested language's specifications.
class ProductVariantSerializer(serializers.ModelSerializer):
    name = serializers.SerializerMethodField()
    attributes = serializers.SerializerMethodField()

    class Meta:
        model = ProductVariant
        fields = ("sku", "name", "attributes")

    def get_name(self, obj):
        row = next((item for item in obj.api_translations if item.language == self.context["language"]), None)
        return (row.label or obj.sku) if row else obj.sku

    def get_attributes(self, obj):
        return AttributeValueSerializer(obj.api_attribute_values, many=True, context=self.context).data


# Serialize localized image alt text and an absolute media URL, or a null URL when empty.
class ProductImageSerializer(serializers.ModelSerializer):
    url = serializers.SerializerMethodField()
    alt_text = serializers.SerializerMethodField()

    class Meta:
        model = ProductImage
        fields = ("url", "alt_text", "display_order")

    def get_url(self, obj):
        if not obj.image:
            return None
        request = self.context.get("request")
        return request.build_absolute_uri(obj.image.url) if request else obj.image.url

    def get_alt_text(self, obj):
        row = next((item for item in obj.api_translations if item.language == self.context["language"]), None)
        return row.alt_text if row else ""


# Return a compact card for related products without recursively nesting related products.
class RelatedProductSerializer(serializers.ModelSerializer):
    name = serializers.CharField(source="localized_translation.name")
    slug = serializers.CharField(source="localized_translation.slug")
    summary = serializers.CharField(source="localized_translation.short_description")

    class Meta:
        model = Product
        fields = ("code", "name", "slug", "summary")


# Return the complete public product detail expected by the SSR product page.
class ProductDetailSerializer(serializers.ModelSerializer):
    name = serializers.CharField(source="localized_translation.name")
    slug = serializers.CharField(source="localized_translation.slug")
    summary = serializers.CharField(source="localized_translation.short_description")
    full_description = serializers.CharField(source="localized_translation.full_description")
    primary_image = serializers.SerializerMethodField()
    images = serializers.SerializerMethodField()
    variants = serializers.SerializerMethodField()
    related_products = serializers.SerializerMethodField()
    available_languages = serializers.SerializerMethodField()
    seo = serializers.SerializerMethodField()
    category = serializers.SerializerMethodField()

    class Meta:
        model = Product
        fields = ("code", "name", "slug", "summary", "full_description", "primary_image", "images", "variants", "related_products", "available_languages", "seo", "category")

    def _child_context(self):
        return {**self.context, "language": self.context["language"]}

    def get_primary_image(self, obj):
        image = next((item for item in obj.api_images if item.is_primary and item.variant_id is None), None)
        return ProductImageSerializer(image, context=self._child_context()).data if image else None

    def get_images(self, obj):
        return ProductImageSerializer(obj.api_images, many=True, context=self._child_context()).data

    def get_variants(self, obj):
        active = [variant for variant in obj.api_variants if variant.is_active]
        return ProductVariantSerializer(active, many=True, context=self._child_context()).data

    def get_related_products(self, obj):
        products = [item for item in obj.api_related if hasattr(item, "localized_translation")]
        return RelatedProductSerializer(products, many=True, context=self.context).data

    def get_available_languages(self, obj):
        return [translation_data(row, language=row.language, name=row.name, title=row.meta_title or row.name, description=row.meta_description or row.short_description, slug=row.slug) for row in obj.api_languages]

    def get_seo(self, obj):
        metadata = build_seo_metadata(obj.localized_translation, site_name=self.context.get("site_name", ""))
        return {"title": metadata.title, "description": metadata.description}

    def get_category(self, obj):
        translation = obj.category.api_translation
        return {"code": obj.category.code, "name": translation.name, "slug": translation.slug} if translation else None


# Serialize the localized site identity and public contact settings.
class SiteTranslationSerializer(serializers.ModelSerializer):
    name = serializers.CharField(source="site_name")
    title = serializers.SerializerMethodField()
    description = serializers.CharField(source="meta_description")

    class Meta:
        model = SiteSettingsTranslation
        fields = ("language", "name", "title", "description")

    def get_title(self, obj):
        return obj.meta_title or obj.site_name


# Accept only public ticket fields and reject a filled honeypot field.
class SupportTicketCreateSerializer(serializers.ModelSerializer):
    website = serializers.CharField(required=False, allow_blank=True, write_only=True, trim_whitespace=True)

    class Meta:
        model = SupportTicket
        fields = ("full_name", "phone", "city_or_project", "message", "website")
        extra_kwargs = {
            "full_name": {"max_length": 120},
            "phone": {"max_length": 24},
            "city_or_project": {"required": False, "allow_blank": True, "max_length": 160},
            "message": {"trim_whitespace": True},
        }

    def validate_website(self, value):
        if value:
            raise serializers.ValidationError("This request could not be accepted.")
        return value

    def create(self, validated_data):
        validated_data.pop("website", None)
        return SupportTicket.objects.create(language=self.context["language"], **validated_data)
