from django.contrib import admin
from django.utils.html import format_html

from apps.core.admin import localized_translation_label
from apps.core.models import LanguageChoices
from apps.reviews.models import Endorsement, EndorsementTranslation


class EndorsementTranslationInline(admin.StackedInline):
    model = EndorsementTranslation
    extra = 0
    max_num = len(LanguageChoices.values)


@admin.register(Endorsement)
class EndorsementAdmin(admin.ModelAdmin):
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
        return super().get_queryset(request).prefetch_related("translations")

    @admin.display(description="تصویر")
    def avatar_preview(self, obj):
        try:
            url = obj.avatar.url if obj.avatar else None
        except (ValueError, AttributeError):
            url = None
        return format_html('<img src="{}" alt="" style="max-height:48px;max-width:48px">', url) if url else "—"

    @admin.display(description="نام")
    def localized_name(self, obj):
        return localized_translation_label(obj, "full_name", "—")

    @admin.display(description="سمت")
    def role_or_title_display(self, obj):
        return localized_translation_label(obj, "role_or_title", "—")

    @admin.display(description="شهر")
    def city_display(self, obj):
        return localized_translation_label(obj, "city", "—")

    @admin.display(description="زبان‌ها")
    def languages_display(self, obj):
        codes = {item.language for item in obj.translations.all()}
        return "، ".join(code for code in LanguageChoices.values if code in codes) or "—"
