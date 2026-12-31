from django.contrib import admin, messages
from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils.html import format_html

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
from apps.catalog.services import (
    build_seo_metadata,
    set_default_variant,
    set_primary_product_image,
    set_variant_attribute_value,
    update_product_slug,
)


def language_list(obj, related_name="translations"):
    codes = {item.language for item in getattr(obj, related_name).all()}
    return "، ".join(code for code in LanguageChoices.values if code in codes) or "—"


class CategoryTranslationInline(admin.StackedInline):
    model = CategoryTranslation
    form = CategoryTranslationForm
    extra = 0
    max_num = 3


class ProductTranslationInlineFormSet(admin.options.BaseInlineFormSet):
    def clean(self):
        super().clean()
        if any(self.errors):
            return
        seen_languages = set()
        seen_slugs = set()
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
    def clean(self):
        super().clean()
        if any(self.errors):
            return
        defaults = [
            form
            for form in self.forms
            if hasattr(form, "cleaned_data")
            and not form.cleaned_data.get("DELETE")
            and form.cleaned_data.get("is_default")
        ]
        if len(defaults) > 1:
            raise ValidationError("برای هر محصول فقط یک تنوع پیش‌فرض انتخاب کنید.")


class ProductVariantInline(admin.TabularInline):
    model = ProductVariant
    form = ProductVariantForm
    formset = ProductVariantInlineFormSet
    extra = 0
    show_change_link = True


class ProductImageInlineFormSet(admin.options.BaseInlineFormSet):
    def clean(self):
        super().clean()
        if any(self.errors):
            return
        primary = [
            form
            for form in self.forms
            if hasattr(form, "cleaned_data")
            and not form.cleaned_data.get("DELETE")
            and form.cleaned_data.get("is_primary")
        ]
        if len(primary) > 1:
            raise ValidationError("برای هر محصول فقط یک تصویر اصلی انتخاب کنید.")


class ProductImageInline(admin.TabularInline):
    model = ProductImage
    form = ProductImageForm
    formset = ProductImageInlineFormSet
    extra = 0
    show_change_link = True
    fields = ("image", "thumbnail_preview", "variant", "is_primary", "display_order")
    readonly_fields = ("thumbnail_preview",)

    def formfield_for_foreignkey(self, db_field, request, **kwargs):
        if db_field.name == "variant":
            from apps.catalog.models import ProductVariant

            kwargs["queryset"] = ProductVariant.objects.none()
        return super().formfield_for_foreignkey(db_field, request, **kwargs)

    @admin.display(description="پیش‌نمایش")
    def thumbnail_preview(self, obj):
        try:
            url = obj.image.url if obj and obj.image else None
        except (ValueError, AttributeError):
            url = None
        return format_html('<img src="{}" alt="" style="max-height:64px;max-width:96px">', url) if url else "—"


class ProductSlugRedirectInline(admin.TabularInline):
    model = ProductSlugRedirect
    extra = 0
    can_delete = False
    fields = ("language", "old_slug", "created_at")
    readonly_fields = fields

    def has_add_permission(self, request, obj=None):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(Category)
class CategoryAdmin(admin.ModelAdmin):
    inlines = [CategoryTranslationInline]
    list_display = ("code", "localized_name", "languages_display", "is_active", "display_order", "updated_at")
    list_editable = ("is_active", "display_order")
    list_filter = ("is_active",)
    search_fields = ("code", "translations__name", "translations__slug")

    def get_queryset(self, request):
        return super().get_queryset(request).prefetch_related("translations")

    @admin.display(description="نام")
    def localized_name(self, obj):
        return localized_translation_label(obj, "name", obj.code)

    @admin.display(description="زبان‌ها")
    def languages_display(self, obj):
        return language_list(obj)


@admin.action(description="فعال‌سازی محصولات انتخاب‌شده")
def activate_products(modeladmin, request, queryset):
    queryset.update(is_active=True)
    modeladmin.message_user(request, "محصولات انتخاب‌شده فعال شدند.", messages.SUCCESS)


@admin.action(description="غیرفعال‌سازی محصولات انتخاب‌شده")
def deactivate_products(modeladmin, request, queryset):
    queryset.update(is_active=False)
    modeladmin.message_user(request, "محصولات انتخاب‌شده غیرفعال شدند.", messages.SUCCESS)


@admin.register(Product)
class ProductAdmin(admin.ModelAdmin):
    inlines = [ProductTranslationInline, ProductVariantInline, ProductImageInline, ProductSlugRedirectInline]
    list_display = ("code", "localized_name", "category", "languages_display", "default_sku_display", "is_featured", "is_active", "display_order", "updated_at")
    list_editable = ("is_featured", "is_active", "display_order")
    list_filter = ("is_active", "is_featured", "category")
    search_fields = ("code", "translations__name", "translations__slug", "variants__sku")
    autocomplete_fields = ("category",)
    actions = (activate_products, deactivate_products)

    def get_queryset(self, request):
        return super().get_queryset(request).select_related("category").prefetch_related(
            "translations", "variants", "category__translations"
        )

    @admin.display(description="نام")
    def localized_name(self, obj):
        return localized_translation_label(obj, "name", obj.code)

    @admin.display(description="زبان‌ها")
    def languages_display(self, obj):
        return language_list(obj)

    @admin.display(description="شناسه تنوع پیش‌فرض")
    def default_sku_display(self, obj):
        return next((variant.sku for variant in obj.variants.all() if variant.is_default), "—")

    def save_formset(self, request, form, formset, change):
        model = formset.model
        if model not in (ProductTranslation, ProductVariant, ProductImage):
            return super().save_formset(request, form, formset, change)
        with transaction.atomic():
            formset.new_objects = []
            formset.changed_objects = []
            formset.deleted_objects = []
            deleted_forms = list(formset.deleted_forms)
            for child_form in deleted_forms:
                obj = child_form.instance
                formset.deleted_objects.append(obj)
                obj.delete()

            if model is ProductTranslation:
                self._save_translation_formset(formset, deleted_forms)
            elif model is ProductVariant:
                self._save_variant_formset(formset, deleted_forms)
            else:
                self._save_image_formset(formset, deleted_forms)

    def _save_translation_formset(self, formset, deleted_forms):
        for child_form in formset.forms:
            if child_form in deleted_forms or not child_form.has_changed():
                continue
            obj = child_form.save(commit=False)
            obj.product = formset.instance
            changed_fields = list(child_form.changed_data)
            if obj.pk and "slug" in changed_fields:
                new_slug = child_form.cleaned_data["slug"]
                stored_slug = ProductTranslation.objects.get(pk=obj.pk).slug
                obj.slug = stored_slug
                update_fields = [
                    field
                    for field in changed_fields
                    if field != "slug" and field in {item.name for item in obj._meta.fields}
                ]
                if update_fields:
                    update_fields.append("updated_at")
                    obj.save(update_fields=update_fields)
                obj = update_product_slug(obj, new_slug)
                child_form.instance = obj
            elif obj.pk:
                obj.save()
            else:
                ProductSlugRedirect.objects.filter(
                    product=obj.product, language=obj.language, old_slug=obj.slug
                ).delete()
                obj.save()
                child_form.instance = obj
                formset.new_objects.append(obj)
            if changed_fields and obj.pk and obj not in formset.new_objects:
                formset.changed_objects.append((obj, changed_fields))

    def _save_variant_formset(self, formset, deleted_forms):
        default_target = None
        for child_form in formset.forms:
            if child_form in deleted_forms or not child_form.has_changed():
                continue
            obj = child_form.save(commit=False)
            obj.product = formset.instance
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
        if default_target is not None:
            set_default_variant(default_target)

    def _save_image_formset(self, formset, deleted_forms):
        primary_target = None
        for child_form in formset.forms:
            if child_form in deleted_forms or not child_form.has_changed():
                continue
            obj = child_form.save(commit=False)
            obj.product = formset.instance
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
        if primary_target is not None:
            set_primary_product_image(primary_target)


@admin.register(ProductTranslation)
class ProductTranslationAdmin(admin.ModelAdmin):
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
        return bool(obj.meta_title)

    @admin.display(boolean=True, description="توضیحات سئو")
    def has_meta_description(self, obj):
        return bool(obj.meta_description)

    @admin.display(description="پیش‌نمایش سئو")
    def seo_preview(self, obj):
        if not obj or not obj.pk:
            return "پس از ذخیره نمایش داده می‌شود."
        metadata = build_seo_metadata(obj)
        return format_html("<strong>{}</strong><br>{}", metadata.title, metadata.description)

    @transaction.atomic
    def save_model(self, request, obj, form, change):
        if change and "slug" in form.changed_data:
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
                ProductSlugRedirect.objects.filter(
                    product=obj.product, language=obj.language, old_slug=obj.slug
                ).delete()
            super().save_model(request, obj, form, change)


@admin.register(ProductSlugRedirect)
class ProductSlugRedirectAdmin(admin.ModelAdmin):
    list_display = ("old_slug", "language", "product", "created_at")
    list_filter = ("language",)
    search_fields = ("old_slug", "product__code", "product__translations__name")

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return request.user.is_superuser and super().has_delete_permission(request, obj)


class ProductVariantTranslationInline(admin.TabularInline):
    model = ProductVariantTranslation
    extra = 0
    max_num = 3


class VariantAttributeValueSummaryInline(admin.TabularInline):
    model = VariantAttributeValue
    extra = 0
    max_num = 0
    show_change_link = True
    can_delete = True
    fields = ("attribute", "formatted_value", "admin_hint")
    readonly_fields = fields

    def get_queryset(self, request):
        return super().get_queryset(request).select_related("attribute").prefetch_related(
            "attribute__translations", "translations"
        )

    @admin.display(description="مقدار")
    def formatted_value(self, obj):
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
        return "برای افزودن یا ویرایش، از فرم اختصاصی مقدار ویژگی استفاده کنید."


@admin.register(ProductVariant)
class ProductVariantAdmin(admin.ModelAdmin):
    form = ProductVariantForm
    list_display = ("sku", "product", "localized_label", "is_default", "is_active", "display_order")
    list_filter = ("is_active", "is_default", "product")
    search_fields = ("sku", "product__code", "translations__label")
    autocomplete_fields = ("product",)
    inlines = [ProductVariantTranslationInline, VariantAttributeValueSummaryInline]

    def get_queryset(self, request):
        return super().get_queryset(request).select_related("product").prefetch_related("translations")

    @admin.display(description="برچسب")
    def localized_label(self, obj):
        return localized_translation_label(obj, "label", obj.sku)

    @transaction.atomic
    def save_model(self, request, obj, form, change):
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
    form = ProductImageForm
    list_display = ("thumbnail_preview", "product", "variant", "is_primary", "display_order", "alt_languages_display")
    list_filter = ("is_primary", "product")
    search_fields = ("product__code", "variant__sku", "translations__alt_text")
    autocomplete_fields = ("product", "variant")
    inlines = [ProductImageTranslationInline]

    def get_queryset(self, request):
        return super().get_queryset(request).select_related("product", "variant").prefetch_related("translations")

    @admin.display(description="تصویر")
    def thumbnail_preview(self, obj):
        try:
            url = obj.image.url if obj.image else None
        except (ValueError, AttributeError):
            url = None
        return format_html('<img src="{}" alt="" style="max-height:64px;max-width:96px">', url) if url else "—"

    @admin.display(description="زبان‌های متن جایگزین")
    def alt_languages_display(self, obj):
        return language_list(obj)

    @transaction.atomic
    def save_model(self, request, obj, form, change):
        if obj.is_primary:
            obj.is_primary = False
            super().save_model(request, obj, form, change)
            set_primary_product_image(obj)
        else:
            super().save_model(request, obj, form, change)


class AttributeTranslationInline(admin.TabularInline):
    model = AttributeTranslation
    extra = 0
    max_num = 3


@admin.register(Attribute)
class AttributeAdmin(admin.ModelAdmin):
    form = AttributeAdminForm
    inlines = [AttributeTranslationInline]
    list_display = ("code", "localized_name", "data_type", "unit_code", "display_order")
    list_filter = ("data_type",)
    search_fields = ("code", "translations__name")

    def get_queryset(self, request):
        return super().get_queryset(request).prefetch_related("translations")

    @admin.display(description="نام")
    def localized_name(self, obj):
        return localized_translation_label(obj, "name", obj.code)


@admin.register(VariantAttributeValue)
class VariantAttributeValueAdmin(admin.ModelAdmin):
    form = VariantAttributeValueAdminForm
    list_display = ("variant", "attribute", "formatted_value", "updated_at")
    list_filter = ("attribute", "attribute__data_type")
    search_fields = ("variant__sku", "attribute__code", "attribute__translations__name", "translations__text_value")
    autocomplete_fields = ("variant", "attribute")

    def get_queryset(self, request):
        return super().get_queryset(request).select_related("variant__product", "attribute").prefetch_related("translations")

    @admin.display(description="مقدار")
    def formatted_value(self, obj):
        if obj.attribute.data_type == Attribute.DataType.NUMBER:
            value = obj.numeric_value
        elif obj.attribute.data_type == Attribute.DataType.BOOLEAN:
            value = "بله" if obj.boolean_value else "خیر"
        else:
            value = localized_translation_label(obj, "text_value", "—")
        return f"{value}{f' {obj.attribute.unit_code}' if value is not None and obj.attribute.unit_code else ''}"

    @transaction.atomic
    def save_model(self, request, obj, form, change):
        attribute = form.cleaned_data["attribute"]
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

        previous_languages = set()
        if obj.pk and attribute.data_type == Attribute.DataType.TEXT:
            previous_languages = set(
                VariantAttributeValueTranslation.objects.filter(
                    attribute_value_id=obj.pk
                ).values_list("language", flat=True)
            )
        saved = set_variant_attribute_value(
            form.cleaned_data["variant"],
            attribute,
            numeric_value=form.cleaned_data.get("numeric_value"),
            boolean_value=form.cleaned_data.get("boolean_value"),
            text_translations=text_translations,
        )
        if attribute.data_type == Attribute.DataType.TEXT:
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
    list_display = ("attribute_value", "language", "text_value")
    search_fields = ("text_value", "attribute_value__variant__sku", "attribute_value__attribute__code")
    autocomplete_fields = ("attribute_value",)

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(ProductVariantTranslation)
class ProductVariantTranslationAdmin(admin.ModelAdmin):
    list_display = ("variant", "language", "label")
    search_fields = ("variant__sku", "label")
    autocomplete_fields = ("variant",)


@admin.register(ProductImageTranslation)
class ProductImageTranslationAdmin(admin.ModelAdmin):
    list_display = ("image", "language", "alt_text")
    search_fields = ("image__product__code", "alt_text")
    autocomplete_fields = ("image",)

