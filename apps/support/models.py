from django.db import models
from apps.core.models import LanguageChoices, TimeStampedModel


class SupportTicket(TimeStampedModel):
    class Status(models.TextChoices):
        NEW = "new", "جدید"
        IN_PROGRESS = "in_progress", "در حال بررسی"
        RESOLVED = "resolved", "پاسخ داده‌شده"
    language = models.CharField(max_length=2, choices=LanguageChoices.choices, default=LanguageChoices.FA, verbose_name="زبان")
    full_name = models.CharField(max_length=120, verbose_name="نام کامل")
    phone = models.CharField(max_length=24, verbose_name="تلفن")
    city_or_project = models.CharField(max_length=160, blank=True, default="", verbose_name="شهر یا پروژه")
    message = models.TextField(verbose_name="پیام")
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.NEW, verbose_name="وضعیت")
    admin_note = models.TextField(blank=True, default="", verbose_name="یادداشت مدیر")
    class Meta:
        ordering = ["-created_at"]
        verbose_name = "درخواست پشتیبانی"
        verbose_name_plural = "درخواست‌های پشتیبانی"
        constraints = [models.CheckConstraint(condition=models.Q(language__in=LanguageChoices.values), name="ticket_language_valid"), models.CheckConstraint(condition=models.Q(status__in=["new", "in_progress", "resolved"]), name="ticket_status_valid")]
        indexes = [models.Index(fields=["status", "-created_at"], name="ticket_status_created_idx")]
