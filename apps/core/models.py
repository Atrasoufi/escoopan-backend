from django.core.exceptions import ValidationError
from django.db import models


class LanguageChoices(models.TextChoices):
    FA = "fa", "فارسی"
    EN = "en", "English"
    AR = "ar", "العربية"


class TimeStampedModel(models.Model):
    created_at = models.DateTimeField(auto_now_add=True, verbose_name="زمان ایجاد")
    updated_at = models.DateTimeField(auto_now=True, verbose_name="زمان ویرایش")

    class Meta:
        abstract = True


class TranslationModel(models.Model):
    language = models.CharField(max_length=2, choices=LanguageChoices.choices, verbose_name="زبان")

    class Meta:
        abstract = True


class SEOModel(models.Model):
    meta_title = models.CharField(max_length=70, blank=True, default="", verbose_name="عنوان سئو")
    meta_description = models.CharField(max_length=160, blank=True, default="", verbose_name="توضیحات سئو")

    class Meta:
        abstract = True


class IsActiveModel(models.Model):
    is_active = models.BooleanField(default=True, verbose_name="فعال")

    class Meta:
        abstract = True


class OrderedModel(models.Model):
    display_order = models.PositiveIntegerField(default=0, verbose_name="ترتیب نمایش")

    class Meta:
        abstract = True


class SiteSettings(TimeStampedModel):
    phone = models.CharField(max_length=24, blank=True, default="", verbose_name="تلفن")
    whatsapp_number = models.CharField(max_length=24, blank=True, default="", verbose_name="شماره واتساپ")
    email = models.EmailField(blank=True, default="", verbose_name="رایانامه")

    class Meta:
        verbose_name = "تنظیمات وب‌سایت"
        verbose_name_plural = "تنظیمات وب‌سایت"

    def clean(self):
        if self.pk not in (None, 1) or (self.pk is None and type(self).objects.exists()):
            raise ValidationError("تنظیمات وب‌سایت فقط یک ردیف دارد.")

    def save(self, *args, **kwargs):
        if self.pk is None and type(self).objects.exists():
            raise ValidationError("تنظیمات وب‌سایت فقط یک ردیف دارد.")
        self.pk = 1
        return super().save(*args, **kwargs)


class SiteSettingsTranslation(TimeStampedModel, TranslationModel, SEOModel):
    settings = models.ForeignKey(SiteSettings, on_delete=models.CASCADE, related_name="translations", verbose_name="تنظیمات")
    site_name = models.CharField(max_length=120, verbose_name="نام وب‌سایت")
    factory_address = models.CharField(max_length=255, blank=True, default="", verbose_name="نشانی کارخانه")
    office_address = models.CharField(max_length=255, blank=True, default="", verbose_name="نشانی دفتر")

    class Meta:
        verbose_name = "ترجمه تنظیمات وب‌سایت"
        verbose_name_plural = "ترجمه‌های تنظیمات وب‌سایت"
        constraints = [models.UniqueConstraint(fields=["settings", "language"], name="uniq_site_settings_language"), models.CheckConstraint(condition=models.Q(language__in=LanguageChoices.values), name="site_translation_language_valid")]
