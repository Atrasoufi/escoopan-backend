from django.contrib import admin

from apps.core.models import LanguageChoices, SiteSettings, SiteSettingsTranslation


def localized_translation_label(obj, field_name="name", fallback_code="—"):
    """Return a prefetched localized field using a deterministic language order."""
    translations = {item.language: item for item in obj.translations.all()}
    for language in ("fa", "en", "ar"):
        item = translations.get(language)
        value = getattr(item, field_name, "") if item else ""
        if value:
            return value
    return fallback_code


admin.site.site_header = "پنل مدیریت اسکوپان"
admin.site.site_title = "مدیریت اسکوپان"
admin.site.index_title = "مدیریت کاتالوگ، نظرات و پشتیبانی"


class SiteSettingsTranslationInline(admin.StackedInline):
    model = SiteSettingsTranslation
    extra = 0
    max_num = len(LanguageChoices.values)


@admin.register(SiteSettings)
class SiteSettingsAdmin(admin.ModelAdmin):
    inlines = [SiteSettingsTranslationInline]
    list_display = ("site_name_display", "phone", "whatsapp_number", "email", "updated_at")

    def get_queryset(self, request):
        return super().get_queryset(request).prefetch_related("translations")

    @admin.display(description="نام وب‌سایت")
    def site_name_display(self, obj):
        return localized_translation_label(obj, "site_name", "—")

    def has_add_permission(self, request):
        return not SiteSettings.objects.exists() and super().has_add_permission(request)

    def has_delete_permission(self, request, obj=None):
        return False
