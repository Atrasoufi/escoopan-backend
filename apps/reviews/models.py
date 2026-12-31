# This file stores endorsement records and their translated text.
# The base row holds shared status, order, and optional image data.
# A separate translation row stores names, roles, cities, and quotes for each language.
from django.db import models
from apps.core.models import IsActiveModel, LanguageChoices, OrderedModel, TimeStampedModel, TranslationModel


# One row represents a review endorsement that can be shown, hidden, and ordered.
class Endorsement(TimeStampedModel, IsActiveModel, OrderedModel):
    # Null and blank both allow no uploaded file; Admin previews must handle that case.
    avatar = models.ImageField(upload_to="reviews/avatars/%Y/%m/", null=True, blank=True, verbose_name="تصویر")
    class Meta:
        ordering = ["display_order", "id"]
        verbose_name = "دیدگاه تاییدی"
        verbose_name_plural = "دیدگاه‌های تاییدی"
        # This index supports the common active-only listing in display order.
        indexes = [models.Index(fields=["is_active", "display_order"], name="endorse_active_order_idx")]


# One row stores a person's translated name, optional role and city, and quote text.
class EndorsementTranslation(TimeStampedModel, TranslationModel):
    # CASCADE removes translations with their endorsement; related_name supports endorsement.translations.
    endorsement = models.ForeignKey(Endorsement, on_delete=models.CASCADE, related_name="translations", verbose_name="دیدگاه تاییدی")
    full_name = models.CharField(max_length=120, verbose_name="نام کامل")
    role_or_title = models.CharField(max_length=120, blank=True, default="", verbose_name="سمت")
    city = models.CharField(max_length=80, blank=True, default="", verbose_name="شهر")
    quote = models.TextField(verbose_name="متن دیدگاه")
    class Meta:
        verbose_name = "ترجمه دیدگاه تاییدی"
        verbose_name_plural = "ترجمه‌های دیدگاه تاییدی"
        # Each endorsement has one row per language, and unsupported language codes are rejected.
        constraints = [models.UniqueConstraint(fields=["endorsement", "language"], name="uniq_endorsement_language"), models.CheckConstraint(condition=models.Q(language__in=LanguageChoices.values), name="endorsement_translation_language_valid")]
