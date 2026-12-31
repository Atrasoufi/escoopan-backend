# This file registers endorsement records and their language-specific text in Django Admin.
# List helpers use prefetched translations and safe HTML for optional avatar previews.
from django.contrib import admin
from django.utils.html import format_html

from apps.core.admin import localized_translation_label
from apps.core.models import LanguageChoices
from apps.reviews.models import Endorsement, EndorsementTranslation


# This inline edits a review's name, role, city, and quote in each language.
class EndorsementTranslationInline(admin.StackedInline):
    model = EndorsementTranslation
    extra = 0
    max_num = len(LanguageChoices.values)


@admin.register(Endorsement)
class EndorsementAdmin(admin.ModelAdmin):
    # This screen manages active endorsements, their ordering, and their translated content.
    inlines = [EndorsementTranslationInline]
    list_display = (
        "avatar_preview",
        "localized_name",
        "role_or_title_display",
        "city_display",
        "languages_display",
        "is_active",
        "display_order",
        "updated_at",
    )
    list_editable = ("is_active", "display_order")
    list_filter = ("is_active",)
    search_fields = ("translations__full_name", "translations__city", "translations__quote")

    def get_queryset(self, request):
        # Load translations once so localized columns do not cause N+1 database queries.
        return super().get_queryset(request).prefetch_related("translations")

    @admin.display(description="تصویر")
    def avatar_preview(self, obj):
        # Return a safe preview when an avatar exists and a dash when it is empty or missing.
        try:
            url = obj.avatar.url if obj.avatar else None
        except (ValueError, AttributeError):
            url = None
        return format_html('<img src="{}" alt="" style="max-height:48px;max-width:48px">', url) if url else "—"

    @admin.display(description="نام")
    def localized_name(self, obj):
        # Display the first available translated full name using the shared language order.
        return localized_translation_label(obj, "full_name", "—")

    @admin.display(description="سمت")
    def role_or_title_display(self, obj):
        # Show the localized role or title, with a dash when no translation has one.
        return localized_translation_label(obj, "role_or_title", "—")

    @admin.display(description="شهر")
    def city_display(self, obj):
        # Show the localized city and fall back to a dash for empty values.
        return localized_translation_label(obj, "city", "—")

    @admin.display(description="زبان‌ها")
    def languages_display(self, obj):
        # List the language codes that have endorsement translation rows.
        codes = {item.language for item in obj.translations.all()}
        return "، ".join(code for code in LanguageChoices.values if code in codes) or "—"
