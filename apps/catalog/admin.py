# This file connects catalog models and forms to Django's Admin screens.
# List helpers use prefetched translations to avoid one query per displayed row.
# Custom save hooks call catalog services for slug, default, image, and typed-value changes.
# Inline formsets validate related rows before the Admin writes them.
# format_html escapes inserted values so previews do not trust database text as HTML.
from django.contrib import admin, messages
# Django Admin provides registration, messages, and model form/formset hooks.
from django.core.exceptions import ValidationError
# ValidationError returns readable form errors, while transaction.atomic groups related writes.
from django.db import transaction
# format_html safely escapes values included in HTML previews.
from django.utils.html import format_html

# Shared helpers and forms keep language display and validation consistent across Admin screens.
from apps.core.admin import localized_translation_label
from apps.core.models import LanguageChoices
from apps.catalog.forms import (
    AttributeAdminForm,
    CategoryTranslationForm,
    ProductImageForm,
    ProductTranslationForm,
    ProductVariantForm,
    VariantAttributeValueAdminForm,
)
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
# These services own multi-row business rules; Admin hooks delegate sensitive writes to them.
from apps.catalog.services import (
    build_seo_metadata,
    set_default_variant,
    set_primary_product_image,
    set_variant_attribute_value,
    update_product_slug,
)


def language_list(obj, related_name="translations"):
    # Read related language rows and return supported codes in the project's fixed order.
    codes = {item.language for item in getattr(obj, related_name).all()}
    return "، ".join(code for code in LanguageChoices.values if code in codes) or "—"


# This inline edits category translations on the category page.
class CategoryTranslationInline(admin.StackedInline):
    model = CategoryTranslation
    form = CategoryTranslationForm
    extra = 0
    max_num = 3


class ProductTranslationInlineFormSet(admin.options.BaseInlineFormSet):
    # Validate the submitted translation rows as one group before saving them.
    def clean(self):
        # Stop if individual forms already failed, because their cleaned data may be incomplete.
        super().clean()
        if any(self.errors):
            return
        seen_languages = set()
        seen_slugs = set()
        # Ignore deleted forms and detect repeated languages or slugs in the remaining rows.
        for form in self.forms:
            if not hasattr(form, "cleaned_data") or form.cleaned_data.get("DELETE"):
                continue
            language = form.cleaned_data.get("language")
            slug = form.cleaned_data.get("slug")
            if not language or not slug:
                continue
            if language in seen_languages:
                form.add_error("language", "برای هر زبان فقط یک ترجمه ثبت کنید.")
            if (language, slug) in seen_slugs:
                form.add_error("slug", "این نشانی در ترجمه‌های همین محصول تکراری است.")
            seen_languages.add(language)
            seen_slugs.add((language, slug))


# This inline edits product text and shows generated SEO details for saved translations.
class ProductTranslationInline(admin.StackedInline):
    model = ProductTranslation
    form = ProductTranslationForm
    formset = ProductTranslationInlineFormSet
    extra = 0
    max_num = 3
    fields = (
        "language",
        "name",
        "slug",
        "badge_text",
        "short_description",
        "full_description",
        "meta_title",
        "meta_description",
        "seo_preview",
    )
    readonly_fields = ("seo_preview",)

    @admin.display(description="پیش‌نمایش سئو")
    def seo_preview(self, obj):
        # New rows have no final preview; saved rows use the shared SEO metadata builder.
        if not obj or not obj.pk:
            return "پس از ذخیره نمایش داده می‌شود."
        metadata = build_seo_metadata(obj)
        return format_html(
            "<strong>{}</strong><br>{}<br><small>{} / {}</small>",
            metadata.title,
            metadata.description,
            len(metadata.title),
            len(metadata.description),
        )


class ProductVariantInlineFormSet(admin.options.BaseInlineFormSet):
    # Check all variant rows together so at most one can be the submitted default.
    def clean(self):
        # Existing field errors should be fixed before comparing rows as a group.
        super().clean()
        if any(self.errors):
            return
        # Exclude rows marked for deletion, then collect forms requesting the default flag.
        defaults = [
            form
            for form in self.forms
            if hasattr(form, "cleaned_data")
            and not form.cleaned_data.get("DELETE")
            and form.cleaned_data.get("is_default")
        ]
        if len(defaults) > 1:
            raise ValidationError("برای هر محصول فقط یک تنوع پیش‌فرض انتخاب کنید.")


# This compact inline edits variants and links to the full variant editor.
class ProductVariantInline(admin.TabularInline):
    model = ProductVariant
    form = ProductVariantForm
    formset = ProductVariantInlineFormSet
    extra = 0
    show_change_link = True


class ProductImageInlineFormSet(admin.options.BaseInlineFormSet):
    # Check primary-image selection across all image rows for one product.
    def clean(self):
        # Skip the group check when an individual image form already has errors.
        super().clean()
        if any(self.errors):
            return
        # Ignore deleted forms and collect the remaining rows marked as primary.
        primary = [
            form
            for form in self.forms
            if hasattr(form, "cleaned_data")
            and not form.cleaned_data.get("DELETE")
            and form.cleaned_data.get("is_primary")
        ]
        if len(primary) > 1:
            raise ValidationError("برای هر محصول فقط یک تصویر اصلی انتخاب کنید.")


# This inline edits product images and safely displays small image previews.
class ProductImageInline(admin.TabularInline):
    model = ProductImage
    form = ProductImageForm
    formset = ProductImageInlineFormSet
    extra = 0
    show_change_link = True
    fields = ("image", "thumbnail_preview", "variant", "is_primary", "display_order")
    readonly_fields = ("thumbnail_preview",)

    def formfield_for_foreignkey(self, db_field, request, **kwargs):
        # A new product has no variants yet, so do not offer unrelated variant choices.
        if db_field.name == "variant":
            from apps.catalog.models import ProductVariant

            kwargs["queryset"] = ProductVariant.objects.none()
        return super().formfield_for_foreignkey(db_field, request, **kwargs)

    @admin.display(description="پیش‌نمایش")
    def thumbnail_preview(self, obj):
        # Missing files can raise while reading .url; show a dash instead of breaking the page.
        try:
            url = obj.image.url if obj and obj.image else None
        except (ValueError, AttributeError):
            url = None
        return format_html('<img src="{}" alt="" style="max-height:64px;max-width:96px">', url) if url else "—"


# Historical redirects are visible here but cannot be changed from the product page.
class ProductSlugRedirectInline(admin.TabularInline):
    model = ProductSlugRedirect
    extra = 0
    can_delete = False
    fields = ("language", "old_slug", "created_at")
    readonly_fields = fields

    def has_add_permission(self, request, obj=None):
        # Redirects are created by the slug service rather than by manual inline entry.
        return False

    def has_change_permission(self, request, obj=None):
        # Prevent edits that could point an old address to the wrong product.
        return False

    def has_delete_permission(self, request, obj=None):
        # Keep redirect history intact from this inline.
        return False


@admin.register(Category)
class CategoryAdmin(admin.ModelAdmin):
    # This screen edits category records and their translations together.
    inlines = [CategoryTranslationInline]
    list_display = ("code", "localized_name", "languages_display", "is_active", "display_order", "updated_at")
    list_editable = ("is_active", "display_order")
    list_filter = ("is_active",)
    search_fields = ("code", "translations__name", "translations__slug")

    def get_queryset(self, request):
        # Prefetch translations so localized list columns do not cause one query per category.
        return super().get_queryset(request).prefetch_related("translations")

    @admin.display(description="نام")
    def localized_name(self, obj):
        # Use the shared language fallback and finally the stable category code.
        return localized_translation_label(obj, "name", obj.code)

    @admin.display(description="زبان‌ها")
    def languages_display(self, obj):
        # Show which translations exist without fetching them one row at a time.
        return language_list(obj)


@admin.action(description="فعال‌سازی محصولات انتخاب‌شده")
def activate_products(modeladmin, request, queryset):
    # Update all selected products in one query and report the result in the Admin.
    queryset.update(is_active=True)
    modeladmin.message_user(request, "محصولات انتخاب‌شده فعال شدند.", messages.SUCCESS)


@admin.action(description="غیرفعال‌سازی محصولات انتخاب‌شده")
def deactivate_products(modeladmin, request, queryset):
    # Turn off the active flag for selected products and show a success message.
    queryset.update(is_active=False)
    modeladmin.message_user(request, "محصولات انتخاب‌شده غیرفعال شدند.", messages.SUCCESS)


@admin.register(Product)
class ProductAdmin(admin.ModelAdmin):
    # This is the main product editor for translations, variants, images, and redirect history.
    inlines = [ProductTranslationInline, ProductVariantInline, ProductImageInline, ProductSlugRedirectInline]
    list_display = ("code", "localized_name", "category", "languages_display", "default_sku_display", "is_featured", "is_active", "display_order", "updated_at")
    list_editable = ("is_featured", "is_active", "display_order")
    list_filter = ("is_active", "is_featured", "category")
    search_fields = ("code", "translations__name", "translations__slug", "variants__sku")
    autocomplete_fields = ("category",)
    actions = (activate_products, deactivate_products)

    def get_queryset(self, request):
        # Join single related rows and prefetch collections to keep list views efficient.
        return super().get_queryset(request).select_related("category").prefetch_related(
            "translations", "variants", "category__translations"
        )

    @admin.display(description="نام")
    def localized_name(self, obj):
        # Display the first available translated name using the shared language fallback.
        return localized_translation_label(obj, "name", obj.code)

    @admin.display(description="زبان‌ها")
    def languages_display(self, obj):
        # Summarize the languages already stored for this product.
        return language_list(obj)

    @admin.display(description="شناسه تنوع پیش‌فرض")
    def default_sku_display(self, obj):
        # Use prefetched variants to display the default SKU, or a dash when none is set.
        return next((variant.sku for variant in obj.variants.all() if variant.is_default), "—")

    def save_formset(self, request, form, formset, change):
        # Route rule-heavy inline saves through explicit sequences and catalog services.
        model = formset.model
        if model not in (ProductTranslation, ProductVariant, ProductImage):
            return super().save_formset(request, form, formset, change)
        with transaction.atomic():
            # Initialize Admin change-log lists because this hook saves forms manually.
            formset.new_objects = []
            formset.changed_objects = []
            formset.deleted_objects = []
            # Delete first so a partial unique slot is free before another row is promoted.
            deleted_forms = list(formset.deleted_forms)
            for child_form in deleted_forms:
                obj = child_form.instance
                formset.deleted_objects.append(obj)
                obj.delete()

            if model is ProductTranslation:
                # Translation slug changes need the redirect-aware service.
                self._save_translation_formset(formset, deleted_forms)
            elif model is ProductVariant:
                # Variant defaults are promoted only after ordinary row saves finish.
                self._save_variant_formset(formset, deleted_forms)
            else:
                # Primary image changes use the same safe delayed-promotion pattern.
                self._save_image_formset(formset, deleted_forms)

    def _save_translation_formset(self, formset, deleted_forms):
        # Save normal translation fields and route slug changes through update_product_slug.
        for child_form in formset.forms:
            if child_form in deleted_forms or not child_form.has_changed():
                continue
            obj = child_form.save(commit=False)
            obj.product = formset.instance
            changed_fields = list(child_form.changed_data)
            # Keep the stored slug unchanged until the service creates its redirect.
            if obj.pk and "slug" in changed_fields:
                new_slug = child_form.cleaned_data["slug"]
                stored_slug = ProductTranslation.objects.get(pk=obj.pk).slug
                obj.slug = stored_slug
                # Save changed non-slug fields only, so the old slug remains available to the service.
                update_fields = [
                    field
                    for field in changed_fields
                    if field != "slug" and field in {item.name for item in obj._meta.fields}
                ]
                if update_fields:
                    update_fields.append("updated_at")
                    obj.save(update_fields=update_fields)
                # The service checks conflicts and atomically saves the new slug and old-slug redirect.
                obj = update_product_slug(obj, new_slug)
                child_form.instance = obj
            elif obj.pk:
                obj.save()
            else:
                # Remove this product's stale redirect before reusing its old address.
                ProductSlugRedirect.objects.filter(
                    product=obj.product, language=obj.language, old_slug=obj.slug
                ).delete()
                obj.save()
                child_form.instance = obj
                formset.new_objects.append(obj)
            if changed_fields and obj.pk and obj not in formset.new_objects:
                formset.changed_objects.append((obj, changed_fields))

    def _save_variant_formset(self, formset, deleted_forms):
        # Save edited rows first with default=False, then promote the requested default through a service.
        default_target = None
        for child_form in formset.forms:
            if child_form in deleted_forms or not child_form.has_changed():
                continue
            obj = child_form.save(commit=False)
            obj.product = formset.instance
            # Remember the submitted choice while temporarily freeing the unique default slot.
            is_default = bool(obj.is_default)
            if is_default:
                obj.is_default = False
            obj.save()
            child_form.instance = obj
            if is_default:
                default_target = obj
            if child_form.instance.pk and child_form.has_changed():
                if child_form.initial.get("id") is None:
                    formset.new_objects.append(obj)
                else:
                    formset.changed_objects.append((obj, list(child_form.changed_data)))
        # The service demotes any previous default before promoting this target.
        if default_target is not None:
            set_default_variant(default_target)

    def _save_image_formset(self, formset, deleted_forms):
        # Save changed images with primary=False first, then promote a selected image through a service.
        primary_target = None
        for child_form in formset.forms:
            if child_form in deleted_forms or not child_form.has_changed():
                continue
            obj = child_form.save(commit=False)
            obj.product = formset.instance
            # Keep the requested state in memory while freeing the partial unique primary slot.
            is_primary = bool(obj.is_primary)
            if is_primary:
                obj.is_primary = False
            obj.save()
            child_form.instance = obj
            if is_primary:
                primary_target = obj
            if child_form.initial.get("id") is None:
                formset.new_objects.append(obj)
            else:
                formset.changed_objects.append((obj, list(child_form.changed_data)))
        # The service clears the old primary image before setting this target.
        if primary_target is not None:
            set_primary_product_image(primary_target)


@admin.register(ProductTranslation)
class ProductTranslationAdmin(admin.ModelAdmin):
    # This standalone screen gives editors a focused way to manage product SEO and slugs.
    form = ProductTranslationForm
    list_display = ("name", "product", "language", "slug", "has_meta_title", "has_meta_description", "updated_at")
    list_filter = ("language", "product__is_active")
    search_fields = ("name", "slug", "product__code")
    autocomplete_fields = ("product",)
    readonly_fields = ("seo_preview",)
    fieldsets = (
        ("مشخصات ترجمه", {"fields": ("product", "language", "name", "slug", "badge_text", "short_description", "full_description")}),
        ("بهینه‌سازی", {"fields": ("meta_title", "meta_description", "seo_preview")}),
    )

    @admin.display(boolean=True, description="عنوان سئو")
    def has_meta_title(self, obj):
        # Display a boolean icon showing whether an explicit SEO title exists.
        return bool(obj.meta_title)

    @admin.display(boolean=True, description="توضیحات سئو")
    def has_meta_description(self, obj):
        # Display a boolean icon showing whether an explicit SEO description exists.
        return bool(obj.meta_description)

    @admin.display(description="پیش‌نمایش سئو")
    def seo_preview(self, obj):
        # Show the same generated metadata used by the product inline.
        if not obj or not obj.pk:
            return "پس از ذخیره نمایش داده می‌شود."
        metadata = build_seo_metadata(obj)
        return format_html("<strong>{}</strong><br>{}", metadata.title, metadata.description)

    @transaction.atomic
    def save_model(self, request, obj, form, change):
        # Route edited slugs through the service and remove stale same-product redirects on creation.
        if change and "slug" in form.changed_data:
            # Preserve the database's old slug while saving other fields, then let the service rename it.
            new_slug = form.cleaned_data["slug"]
            stored = ProductTranslation.objects.get(pk=obj.pk)
            obj.slug = stored.slug
            update_fields = [
                field
                for field in form.changed_data
                if field != "slug" and field in {item.name for item in obj._meta.fields}
            ]
            if update_fields:
                update_fields.append("updated_at")
                obj.save(update_fields=update_fields)
            obj = update_product_slug(obj, new_slug)
            form.instance = obj
        else:
            if not change:
                # A recreated address should not still redirect away from its own product.
                ProductSlugRedirect.objects.filter(
                    product=obj.product, language=obj.language, old_slug=obj.slug
                ).delete()
            super().save_model(request, obj, form, change)


@admin.register(ProductSlugRedirect)
class ProductSlugRedirectAdmin(admin.ModelAdmin):
    # This history list is read-only except that superusers may delete a redirect row.
    list_display = ("old_slug", "language", "product", "created_at")
    list_filter = ("language",)
    search_fields = ("old_slug", "product__code", "product__translations__name")

    def has_add_permission(self, request):
        # Redirects are created automatically during a slug change.
        return False

    def has_change_permission(self, request, obj=None):
        # Keep historical destinations from being edited by hand.
        return False

    def has_delete_permission(self, request, obj=None):
        # Only a superuser may remove redirect history, and Django's normal permission still applies.
        return request.user.is_superuser and super().has_delete_permission(request, obj)


# This inline stores a variant's translated label in each supported language.
class ProductVariantTranslationInline(admin.TabularInline):
    model = ProductVariantTranslation
    extra = 0
    max_num = 3


# This inline summarizes values and sends full edits to the dedicated typed-value form.
class VariantAttributeValueSummaryInline(admin.TabularInline):
    model = VariantAttributeValue
    extra = 0
    max_num = 0
    show_change_link = True
    can_delete = True
    fields = ("attribute", "formatted_value", "admin_hint")
    readonly_fields = fields

    def get_queryset(self, request):
        # Join the attribute and prefetch its names and value translations for summary display.
        return super().get_queryset(request).select_related("attribute").prefetch_related(
            "attribute__translations", "translations"
        )

    @admin.display(description="مقدار")
    def formatted_value(self, obj):
        # Select the correct scalar or localized text based on the attribute's declared type.
        if obj.attribute.data_type == Attribute.DataType.NUMBER:
            value = obj.numeric_value
        elif obj.attribute.data_type == Attribute.DataType.BOOLEAN:
            value = "بله" if obj.boolean_value else "خیر"
        else:
            value = localized_translation_label(obj, "text_value", "—")
        unit = obj.attribute.unit_code
        return f"{value}{f' {unit}' if value is not None and unit else ''}"

    @admin.display(description="راهنما")
    def admin_hint(self, obj):
        # Direct editors to the single form that validates and saves every value type consistently.
        return "برای افزودن یا ویرایش، از فرم اختصاصی مقدار ویژگی استفاده کنید."


@admin.register(ProductVariant)
class ProductVariantAdmin(admin.ModelAdmin):
    # This full variant screen edits labels and summarizes linked attribute values.
    form = ProductVariantForm
    list_display = ("sku", "product", "localized_label", "is_default", "is_active", "display_order")
    list_filter = ("is_active", "is_default", "product")
    search_fields = ("sku", "product__code", "translations__label")
    autocomplete_fields = ("product",)
    inlines = [ProductVariantTranslationInline, VariantAttributeValueSummaryInline]

    def get_queryset(self, request):
        # Load product and translation data up front for the list display.
        return super().get_queryset(request).select_related("product").prefetch_related("translations")

    @admin.display(description="برچسب")
    def localized_label(self, obj):
        # Use a translated label when available and the SKU as the fallback.
        return localized_translation_label(obj, "label", obj.sku)

    @transaction.atomic
    def save_model(self, request, obj, form, change):
        # Save a requested default as non-default first, then promote it through the service.
        if obj.is_default:
            obj.is_default = False
            super().save_model(request, obj, form, change)
            set_default_variant(obj)
        else:
            super().save_model(request, obj, form, change)


class ProductImageTranslationInline(admin.TabularInline):
    model = ProductImageTranslation
    extra = 0
    max_num = 3


@admin.register(ProductImage)
class ProductImageAdmin(admin.ModelAdmin):
    # This screen edits image metadata and translated alt text.
    form = ProductImageForm
    list_display = ("thumbnail_preview", "product", "variant", "is_primary", "display_order", "alt_languages_display")
    list_filter = ("is_primary", "product")
    search_fields = ("product__code", "variant__sku", "translations__alt_text")
    autocomplete_fields = ("product", "variant")
    inlines = [ProductImageTranslationInline]

    def get_queryset(self, request):
        # Join product/variant and prefetch alt-text translations for list columns.
        return super().get_queryset(request).select_related("product", "variant").prefetch_related("translations")

    @admin.display(description="تصویر")
    def thumbnail_preview(self, obj):
        # Build an escaped image element when a file URL exists; otherwise show a dash.
        try:
            url = obj.image.url if obj.image else None
        except (ValueError, AttributeError):
            url = None
        return format_html('<img src="{}" alt="" style="max-height:64px;max-width:96px">', url) if url else "—"

    @admin.display(description="زبان‌های متن جایگزین")
    def alt_languages_display(self, obj):
        # Show which languages have an alt-text translation.
        return language_list(obj)

    @transaction.atomic
    def save_model(self, request, obj, form, change):
        # Save a requested primary image temporarily as non-primary, then promote it through the service.
        if obj.is_primary:
            obj.is_primary = False
            super().save_model(request, obj, form, change)
            set_primary_product_image(obj)
        else:
            super().save_model(request, obj, form, change)


# This inline edits translated attribute names and unit labels.
class AttributeTranslationInline(admin.TabularInline):
    model = AttributeTranslation
    extra = 0
    max_num = 3


@admin.register(Attribute)
class AttributeAdmin(admin.ModelAdmin):
    # This screen manages shared attribute definitions and their translated labels.
    form = AttributeAdminForm
    inlines = [AttributeTranslationInline]
    list_display = ("code", "localized_name", "data_type", "unit_code", "display_order")
    list_filter = ("data_type",)
    search_fields = ("code", "translations__name")

    def get_queryset(self, request):
        # Prefetch translations so localized_name does not issue extra queries per attribute.
        return super().get_queryset(request).prefetch_related("translations")

    @admin.display(description="نام")
    def localized_name(self, obj):
        # Show the first available translated name and fall back to the attribute code.
        return localized_translation_label(obj, "name", obj.code)


@admin.register(VariantAttributeValue)
class VariantAttributeValueAdmin(admin.ModelAdmin):
    # This unified editor handles number, boolean, and multilingual text values.
    form = VariantAttributeValueAdminForm
    list_display = ("variant", "attribute", "formatted_value", "updated_at")
    list_filter = ("attribute", "attribute__data_type")
    search_fields = ("variant__sku", "attribute__code", "attribute__translations__name", "translations__text_value")
    autocomplete_fields = ("variant", "attribute")

    def get_queryset(self, request):
        # Join the variant/product and attribute, then prefetch text translations for display.
        return super().get_queryset(request).select_related("variant__product", "attribute").prefetch_related("translations")

    @admin.display(description="مقدار")
    def formatted_value(self, obj):
        # Format the stored scalar or localized text and append a unit when one is defined.
        if obj.attribute.data_type == Attribute.DataType.NUMBER:
            value = obj.numeric_value
        elif obj.attribute.data_type == Attribute.DataType.BOOLEAN:
            value = "بله" if obj.boolean_value else "خیر"
        else:
            value = localized_translation_label(obj, "text_value", "—")
        return f"{value}{f' {obj.attribute.unit_code}' if value is not None and obj.attribute.unit_code else ''}"

    @transaction.atomic
    def save_model(self, request, obj, form, change):
        # Convert virtual language fields to service inputs and save all types through one service.
        attribute = form.cleaned_data["attribute"]
        # Scalar types have no text translations; text types collect only non-empty language inputs.
        if attribute.data_type == Attribute.DataType.NUMBER:
            text_translations = None
        elif attribute.data_type == Attribute.DataType.BOOLEAN:
            text_translations = None
        else:
            text_translations = {
                language: (form.cleaned_data.get(f"text_{language}") or "").strip()
                for language in LanguageChoices.values
                if (form.cleaned_data.get(f"text_{language}") or "").strip()
            }

        # Remember existing text languages so deliberately cleared inputs can remove their old rows.
        previous_languages = set()
        if obj.pk and attribute.data_type == Attribute.DataType.TEXT:
            previous_languages = set(
                VariantAttributeValueTranslation.objects.filter(
                    attribute_value_id=obj.pk
                ).values_list("language", flat=True)
            )
        # The service validates the typed value and upserts numeric, boolean, or text data.
        saved = set_variant_attribute_value(
            form.cleaned_data["variant"],
            attribute,
            numeric_value=form.cleaned_data.get("numeric_value"),
            boolean_value=form.cleaned_data.get("boolean_value"),
            text_translations=text_translations,
        )
        if attribute.data_type == Attribute.DataType.TEXT:
            # Delete only languages that were present before and explicitly submitted as blank.
            for language in previous_languages - set(text_translations):
                field_name = f"text_{language}"
                if field_name in form.fields and field_name in request.POST:
                    VariantAttributeValueTranslation.objects.filter(
                        attribute_value=saved, language=language
                    ).delete()
        form.instance = saved
        obj.pk = saved.pk
        obj.updated_at = saved.updated_at


@admin.register(VariantAttributeValueTranslation)
class VariantAttributeValueTranslationAdmin(admin.ModelAdmin):
    # Translation rows are visible for search but are edited through the unified parent form.
    list_display = ("attribute_value", "language", "text_value")
    search_fields = ("text_value", "attribute_value__variant__sku", "attribute_value__attribute__code")
    autocomplete_fields = ("attribute_value",)

    def has_add_permission(self, request):
        # Prevent bypassing typed-value validation by creating translation rows directly.
        return False

    def has_change_permission(self, request, obj=None):
        # Route edits through the parent value form so scalar and text fields stay consistent.
        return False

    def has_delete_permission(self, request, obj=None):
        # Prevent direct deletion outside the parent value editing workflow.
        return False


@admin.register(ProductVariantTranslation)
class ProductVariantTranslationAdmin(admin.ModelAdmin):
    # This registration provides searchable access to variant label translations.
    list_display = ("variant", "language", "label")
    search_fields = ("variant__sku", "label")
    autocomplete_fields = ("variant",)


@admin.register(ProductImageTranslation)
class ProductImageTranslationAdmin(admin.ModelAdmin):
    # This registration provides searchable access to translated image alt text.
    list_display = ("image", "language", "alt_text")
    search_fields = ("image__product__code", "alt_text")
    autocomplete_fields = ("image",)

