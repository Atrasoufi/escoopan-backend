# This file brands Django Admin and registers the site's singleton settings editor.
# The shared translation helper uses prefetched rows and a fixed language fallback order.
# Settings translations are edited alongside their parent settings record.
from django.contrib import admin

from apps.core.models import LanguageChoices, SiteSettings, SiteSettingsTranslation


def localized_translation_label(obj, field_name="name", fallback_code="—"):
    # Read translated rows already loaded on the object and return the first non-empty value.
    # The fixed fa, en, ar order makes list output stable and avoids extra lookup queries.
    """Return a prefetched localized field using a deterministic language order."""
    translations = {item.language: item for item in obj.translations.all()}
    for language in ("fa", "en", "ar"):
        item = translations.get(language)
        value = getattr(item, field_name, "") if item else ""
        if value:
            return value
    return fallback_code


# These labels replace Django's default Admin branding throughout the site.
admin.site.site_header = "پنل مدیریت اسکوپان"
admin.site.site_title = "مدیریت اسکوپان"
admin.site.index_title = "مدیریت کاتالوگ، نظرات و پشتیبانی"


# This inline keeps each language's site name, addresses, and SEO fields with the parent record.
class SiteSettingsTranslationInline(admin.StackedInline):
    model = SiteSettingsTranslation
    extra = 0
    max_num = len(LanguageChoices.values)


@admin.register(SiteSettings)
class SiteSettingsAdmin(admin.ModelAdmin):
    # This screen edits the one settings row and its translated content.
    inlines = [SiteSettingsTranslationInline]
    list_display = ("site_name_display", "phone", "whatsapp_number", "email", "updated_at")

    def get_queryset(self, request):
        # Prefetch translations so the displayed site name does not query once per row.
        return super().get_queryset(request).prefetch_related("translations")

    @admin.display(description="نام وب‌سایت")
    def site_name_display(self, obj):
        # Show the first available localized site name, then a simple fallback.
        return localized_translation_label(obj, "site_name", "—")

    def has_add_permission(self, request):
        # Allow the first settings row, but hide Add after the singleton exists.
        return not SiteSettings.objects.exists() and super().has_add_permission(request)

    def has_delete_permission(self, request, obj=None):
        # The settings row is required by the site, so it cannot be deleted in Admin.
        return False
