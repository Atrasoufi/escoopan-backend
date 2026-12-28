from django.db import models
from apps.core.models import IsActiveModel, LanguageChoices, OrderedModel, TimeStampedModel, TranslationModel


class Endorsement(TimeStampedModel, IsActiveModel, OrderedModel):
    avatar = models.ImageField(upload_to="reviews/avatars/%Y/%m/", null=True, blank=True, verbose_name="تصویر")
    class Meta:
        ordering = ["display_order", "id"]
        verbose_name = "دیدگاه تاییدی"
        verbose_name_plural = "دیدگاه‌های تاییدی"
        indexes = [models.Index(fields=["is_active", "display_order"], name="endorse_active_order_idx")]


class EndorsementTranslation(TimeStampedModel, TranslationModel):
    endorsement = models.ForeignKey(Endorsement, on_delete=models.CASCADE, related_name="translations", verbose_name="دیدگاه تاییدی")
    full_name = models.CharField(max_length=120, verbose_name="نام کامل")
    role_or_title = models.CharField(max_length=120, blank=True, default="", verbose_name="سمت")
    city = models.CharField(max_length=80, blank=True, default="", verbose_name="شهر")
    quote = models.TextField(verbose_name="متن دیدگاه")
    class Meta:
        verbose_name = "ترجمه دیدگاه تاییدی"
        verbose_name_plural = "ترجمه‌های دیدگاه تاییدی"
        constraints = [models.UniqueConstraint(fields=["endorsement", "language"], name="uniq_endorsement_language"), models.CheckConstraint(condition=models.Q(language__in=LanguageChoices.values), name="endorsement_translation_language_valid")]
