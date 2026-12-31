# This module contains catalog rules that are shared by the Admin and other callers.
# It works with models and returns data objects; it does not depend on HTTP requests or views.
# Atomic transactions keep related database changes together when a rule changes several rows.
# Admin forms validate user input first, then call these functions for important writes.
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from typing import Mapping

from django.core.exceptions import ValidationError
from django.core.validators import validate_unicode_slug
from django.db import transaction
from django.utils.text import Truncator

from apps.core.models import LanguageChoices
from apps.catalog.models import (
    Attribute,
    Product,
    ProductImage,
    ProductSlugRedirect,
    ProductTranslation,
    ProductVariant,
    VariantAttributeValue,
    VariantAttributeValueTranslation,
)


# This immutable result carries the matched translation and an optional old-slug redirect target.
@dataclass(frozen=True)
class ProductLookupResult:
    translation: ProductTranslation
    redirect_slug: str | None = None


# This immutable value object carries the final title and description for a page.
@dataclass(frozen=True)
class SeoMetadata:
    title: str
    description: str


@transaction.atomic
def update_product_slug(
    translation: ProductTranslation, new_slug: str
) -> ProductTranslation:
    # Normalize and validate the requested Unicode slug before touching database rows.
    """Rename a translated product slug and keep historical redirects.

    ``select_for_update()`` enforces row locking on PostgreSQL and is typically
    a no-op on SQLite.
    """
    cleaned_slug = new_slug.strip() if isinstance(new_slug, str) else ""
    if not cleaned_slug:
        raise ValidationError("نشانی نمی‌تواند خالی باشد.")
    validate_unicode_slug(cleaned_slug)
    max_length = ProductTranslation._meta.get_field("slug").max_length
    if len(cleaned_slug) > max_length:
        raise ValidationError("طول نشانی بیش از حد مجاز است.")

    # Lock this translation while changing it; PostgreSQL uses a row lock, SQLite does not.
    locked = ProductTranslation.objects.select_for_update().get(pk=translation.pk)
    if locked.slug == cleaned_slug:
        return locked

    # Look for the same slug in the same language, excluding this translation itself.
    if ProductTranslation.objects.filter(
        language=locked.language, slug=cleaned_slug
    ).exclude(pk=locked.pk).exists():
        raise ValidationError("این نشانی برای محصول دیگری استفاده شده است.")

    # Reusing this product's old slug removes its stale redirect and avoids an A-to-B-to-A loop.
    requested_redirect = ProductSlugRedirect.objects.filter(
        language=locked.language, old_slug=cleaned_slug
    ).first()
    if requested_redirect:
        if requested_redirect.product_id != locked.product_id:
            raise ValidationError("این نشانی به محصول دیگری تعلق دارد.")
        requested_redirect.delete()

    # Check that the old address is not already owned by another product before recording it.
    old_slug = locked.slug
    old_redirect = ProductSlugRedirect.objects.filter(
        language=locked.language, old_slug=old_slug
    ).first()
    if old_redirect and old_redirect.product_id != locked.product_id:
        raise ValidationError("نشانی قبلی به محصول دیگری تعلق دارد.")

    # Save the new address and record the old one as a redirect in the same transaction.
    locked.slug = cleaned_slug
    locked.save(update_fields=["slug", "updated_at"])
    ProductSlugRedirect.objects.update_or_create(
        language=locked.language,
        old_slug=old_slug,
        defaults={"product": locked.product},
    )
    return locked


@transaction.atomic
def set_default_variant(variant: ProductVariant) -> ProductVariant:
    """Select one active default variant, serializing switches per product."""
    # Lock the parent product so concurrent default switches for it are serialized.
    Product.objects.select_for_update().get(pk=variant.product_id)
    locked_variant = ProductVariant.objects.get(pk=variant.pk)
    if not locked_variant.is_active:
        raise ValidationError("تنوع غیرفعال نمی‌تواند پیش‌فرض باشد.")
    # Demote the current default before promoting the requested row to satisfy the partial unique rule.
    ProductVariant.objects.filter(
        product_id=locked_variant.product_id, is_default=True
    ).exclude(pk=locked_variant.pk).update(is_default=False)
    locked_variant.is_default = True
    locked_variant.save(update_fields=["is_default", "updated_at"])
    return locked_variant


@transaction.atomic
def set_primary_product_image(image: ProductImage) -> ProductImage:
    """Select a product-level cover image, serializing changes per product."""
    # Lock the product so only one request at a time can switch its primary image.
    Product.objects.select_for_update().get(pk=image.product_id)
    locked_image = ProductImage.objects.get(pk=image.pk)
    if locked_image.variant_id is not None:
        raise ValidationError("تصویر اصلی باید در سطح محصول باشد.")
    # Clear the previous primary first, then save this image as primary.
    ProductImage.objects.filter(
        product_id=locked_image.product_id, is_primary=True
    ).exclude(pk=locked_image.pk).update(is_primary=False)
    locked_image.is_primary = True
    locked_image.save(update_fields=["is_primary", "updated_at"])
    return locked_image


@transaction.atomic
def set_variant_attribute_value(
    variant: ProductVariant,
    attribute: Attribute,
    *,
    numeric_value: Decimal | int | str | None = None,
    boolean_value: bool | None = None,
    text_translations: Mapping[str, str] | None = None,
) -> VariantAttributeValue:
    """Validate and upsert a typed attribute value.

    Text translations use partial-upsert semantics: provided languages are
    inserted or updated, while unmentioned existing languages are retained.
    """
    # Lock both referenced rows and load the current attribute type before validating the value.
    locked_variant = ProductVariant.objects.select_for_update().get(pk=variant.pk)
    locked_attribute = Attribute.objects.select_for_update().get(pk=attribute.pk)
    kind = locked_attribute.data_type

    # Reuse the existing value row or create one when this pair is new.
    value, _ = VariantAttributeValue.objects.get_or_create(
        variant=locked_variant, attribute=locked_attribute
    )

    if kind == Attribute.DataType.NUMBER:
        # Reject bool and float: bool is an integer subtype, and float may lose decimal precision.
        if boolean_value is not None or text_translations:
            raise ValidationError("ورودی‌های عددی با هم سازگار نیستند.")
        if numeric_value is None or isinstance(numeric_value, (bool, float)):
            raise ValidationError("مقدار عددی معتبر وارد کنید.")
        if not isinstance(numeric_value, (Decimal, int, str)):
            raise ValidationError("مقدار عددی معتبر وارد کنید.")
        try:
            parsed_value = Decimal(numeric_value)
        except (InvalidOperation, TypeError, ValueError):
            raise ValidationError("مقدار عددی معتبر وارد کنید.") from None
        value.numeric_value = parsed_value
        value.boolean_value = None
        # Full model validation also checks existing translated rows before changing the scalar type.
        value.full_clean()
        value.save()
        return value

    if kind == Attribute.DataType.BOOLEAN:
        # Boolean attributes accept only a real bool and clear the other scalar column.
        if numeric_value is not None or text_translations:
            raise ValidationError("ورودی‌های بولی با هم سازگار نیستند.")
        if not isinstance(boolean_value, bool):
            raise ValidationError("مقدار بولی معتبر وارد کنید.")
        value.numeric_value = None
        value.boolean_value = boolean_value
        value.full_clean()
        value.save()
        return value

    if kind == Attribute.DataType.TEXT:
        # Text values use separate translation rows and keep unmentioned languages unchanged.
        if numeric_value is not None or boolean_value is not None:
            raise ValidationError("ویژگی متنی مقدار عددی یا بولی نمی‌پذیرد.")
        if not text_translations:
            raise ValidationError("حداقل یک ترجمه متنی لازم است.")
        max_length = VariantAttributeValueTranslation._meta.get_field(
            "text_value"
        ).max_length
        cleaned_translations = {}
        # Validate and trim each supplied language before writing any translated value.
        for language, text in text_translations.items():
            if language not in LanguageChoices.values:
                raise ValidationError("زبان ترجمه معتبر نیست.")
            if not isinstance(text, str):
                raise ValidationError("مقدار ترجمه باید متن باشد.")
            cleaned_text = text.strip()
            if not cleaned_text:
                raise ValidationError("مقدار ترجمه نمی‌تواند خالی باشد.")
            if len(cleaned_text) > max_length:
                raise ValidationError("طول ترجمه بیش از حد مجاز است.")
            cleaned_translations[language] = cleaned_text

        value.numeric_value = None
        value.boolean_value = None
        value.full_clean()
        value.save()
        # Upsert supplied languages only; callers may deliberately remove a language in the Admin.
        for language, text in cleaned_translations.items():
            translation, _ = VariantAttributeValueTranslation.objects.get_or_create(
                attribute_value=value, language=language, defaults={"text_value": text}
            )
            translation.text_value = text
            translation.full_clean()
            translation.save()
        return value

    raise ValidationError("نوع ویژگی پشتیبانی نمی‌شود.")


def resolve_product_page(language: str, slug: str) -> ProductLookupResult | None:
    """Resolve an active translated product before considering old slugs."""
    # Invalid language codes and empty slugs cannot resolve to a product page.
    if language not in LanguageChoices.values or not slug:
        return None

    # Search current active slugs first so an old redirect can never redirect a URL to itself.
    active_translation = (
        ProductTranslation.objects.select_related("product__category")
        .prefetch_related("product__translations")
        .filter(language=language, slug=slug, product__is_active=True)
        .first()
    )
    if active_translation:
        return ProductLookupResult(translation=active_translation)

    # Only after the active-slug search fails do we look for a historical address.
    redirect = (
        ProductSlugRedirect.objects.select_related("product")
        .filter(language=language, old_slug=slug, product__is_active=True)
        .first()
    )
    if redirect is None:
        return None

    # Fetch the product's current translation and category for the redirect destination.
    current = (
        ProductTranslation.objects.select_related("product__category")
        .prefetch_related("product__translations")
        .filter(product=redirect.product, language=language)
        .first()
    )
    if current is None:
        return None
    if current.slug == slug:
        return ProductLookupResult(translation=current)
    return ProductLookupResult(translation=current, redirect_slug=current.slug)


def build_seo_metadata(
    translation: ProductTranslation, *, site_name: str = ""
) -> SeoMetadata:
    """Build compact localized metadata from translation fields and fallbacks."""
    # Read field limits from the model so generated metadata stays within database limits.
    max_title_len = ProductTranslation._meta.get_field("meta_title").max_length
    max_desc_len = ProductTranslation._meta.get_field("meta_description").max_length

    def collapse(value: str) -> str:
        return " ".join(value.split())

    # Prefer the editor's title; otherwise combine the translated name and site name when it fits.
    explicit_title = translation.meta_title.strip()
    if explicit_title:
        title = Truncator(collapse(explicit_title)).chars(max_title_len)
    else:
        name = collapse(translation.name)
        clean_site_name = collapse(site_name.strip())
        combined = f"{name} | {clean_site_name}" if clean_site_name else name
        title = (
            combined
            if len(combined) <= max_title_len
            else Truncator(name).chars(max_title_len)
        )

    # Use the first non-empty description in SEO, short, then full-description order.
    description_source = next(
        (
            value.strip()
            for value in (
                translation.meta_description,
                translation.short_description,
                translation.full_description,
            )
            if value.strip()
        ),
        "",
    )
    description = collapse(description_source)
    if len(description) > max_desc_len:
        description = Truncator(description).chars(max_desc_len)
    return SeoMetadata(title=title, description=description)
