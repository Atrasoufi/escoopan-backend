# This file defines shared model fields and the site's single settings record.
# Abstract models provide reusable fields without creating their own database tables.
# Concrete models use those fields to store site settings and language-specific text.
# Admin forms and catalog services also rely on these shared language and time rules.
# Database constraints provide a final guard when data is written outside the Admin.
from django.core.exceptions import ValidationError
from django.db import models


# These are the only language codes accepted by translated records across the project.
class LanguageChoices(models.TextChoices):
    # TextChoices supplies both stored codes and labels used by model fields and Admin forms.
    FA = "fa", "فارسی"
    EN = "en", "English"
    AR = "ar", "العربية"


# Models inheriting this class automatically store creation and last-update times.
class TimeStampedModel(models.Model):
    # auto_now_add is set once on creation; auto_now updates the timestamp on each normal save.
    created_at = models.DateTimeField(auto_now_add=True, verbose_name="زمان ایجاد")
    updated_at = models.DateTimeField(auto_now=True, verbose_name="زمان ویرایش")

    class Meta:
        # Abstract classes add fields to child tables instead of making a separate table.
        abstract = True


# Translation tables inherit this field so every translated row has a language code.
class TranslationModel(models.Model):
    # max_length=2 matches the short language codes stored by LanguageChoices.
    language = models.CharField(max_length=2, choices=LanguageChoices.choices, verbose_name="زبان")

    class Meta:
        # Each child model chooses its own ordering because these fields are shared by inheritance.
        abstract = True


# SEO-enabled translation tables share optional title and description fields.
class SEOModel(models.Model):
    # The title and description limits keep saved SEO text within common search-result lengths.
    # blank/default allow omitted text as an empty string, avoiding separate NULL and empty states.
    meta_title = models.CharField(max_length=70, blank=True, default="", verbose_name="عنوان سئو")
    meta_description = models.CharField(max_length=160, blank=True, default="", verbose_name="توضیحات سئو")

    class Meta:
        abstract = True


# This mixin adds a simple switch used to hide or publish a record.
class IsActiveModel(models.Model):
    # BooleanField stores a simple on/off state and defaults new records to visible/active.
    is_active = models.BooleanField(default=True, verbose_name="فعال")

    class Meta:
        abstract = True


# This mixin adds a number that controls display order in lists and pages.
class OrderedModel(models.Model):
    # A non-negative integer makes explicit display ordering simple and predictable.
    display_order = models.PositiveIntegerField(default=0, verbose_name="ترتیب نمایش")

    class Meta:
        abstract = True


# This concrete table stores the site's shared contact details in exactly one row.
class SiteSettings(TimeStampedModel):
    # Optional contact strings use empty defaults so missing values do not need NULL checks.
    phone = models.CharField(max_length=24, blank=True, default="", verbose_name="تلفن")
    whatsapp_number = models.CharField(max_length=24, blank=True, default="", verbose_name="شماره واتساپ")
    email = models.EmailField(blank=True, default="", verbose_name="رایانامه")

    class Meta:
        verbose_name = "تنظیمات وب‌سایت"
        verbose_name_plural = "تنظیمات وب‌سایت"

    def clean(self):
        # Model validation rejects a second row and any primary key other than the fixed key 1.
        # Callers must run full_clean() to use this check; bulk_create() bypasses model methods.
        if self.pk not in (None, 1) or (self.pk is None and type(self).objects.exists()):
            raise ValidationError("تنظیمات وب‌سایت فقط یک ردیف دارد.")

    def save(self, *args, **kwargs):
        # Normal saves force the fixed primary key and reject a second settings row.
        # Bulk operations can bypass save(), so they must not be used for this singleton.
        if self.pk is None and type(self).objects.exists():
            raise ValidationError("تنظیمات وب‌سایت فقط یک ردیف دارد.")
        self.pk = 1
        return super().save(*args, **kwargs)


# This table stores one language's site name, addresses, and SEO text for SiteSettings.
class SiteSettingsTranslation(TimeStampedModel, TranslationModel, SEOModel):
    # CASCADE removes language rows with the single settings record; related_name exposes settings.translations.
    settings = models.ForeignKey(SiteSettings, on_delete=models.CASCADE, related_name="translations", verbose_name="تنظیمات")
    site_name = models.CharField(max_length=120, verbose_name="نام وب‌سایت")
    factory_address = models.CharField(max_length=255, blank=True, default="", verbose_name="نشانی کارخانه")
    office_address = models.CharField(max_length=255, blank=True, default="", verbose_name="نشانی دفتر")

    class Meta:
        verbose_name = "ترجمه تنظیمات وب‌سایت"
        verbose_name_plural = "ترجمه‌های تنظیمات وب‌سایت"
        # A settings row has at most one translation per language, and only supported languages are stored.
        constraints = [models.UniqueConstraint(fields=["settings", "language"], name="uniq_site_settings_language"), models.CheckConstraint(condition=models.Q(language__in=LanguageChoices.values), name="site_translation_language_valid")]
