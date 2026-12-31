# This file stores support requests exactly as customers submitted them.
# Tickets intentionally have no translation table so the original message is preserved unchanged.
# Database checks keep language and workflow status values inside the supported choices.
from django.db import models
from apps.core.models import LanguageChoices, TimeStampedModel


# One row holds customer contact details, the original message, workflow status, and staff note.
class SupportTicket(TimeStampedModel):
    class Status(models.TextChoices):
        # These states describe the staff workflow from receipt through resolution.
        NEW = "new", "جدید"
        IN_PROGRESS = "in_progress", "در حال بررسی"
        RESOLVED = "resolved", "پاسخ داده‌شده"
    # The code records the customer's message language; new tickets default to Persian.
    language = models.CharField(max_length=2, choices=LanguageChoices.choices, default=LanguageChoices.FA, verbose_name="زبان")
    full_name = models.CharField(max_length=120, verbose_name="نام کامل")
    phone = models.CharField(max_length=24, verbose_name="تلفن")
    city_or_project = models.CharField(max_length=160, blank=True, default="", verbose_name="شهر یا پروژه")
    message = models.TextField(verbose_name="پیام")
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.NEW, verbose_name="وضعیت")
    # This internal field is separate from the customer's original message.
    admin_note = models.TextField(blank=True, default="", verbose_name="یادداشت مدیر")
    class Meta:
        ordering = ["-created_at"]
        verbose_name = "درخواست پشتیبانی"
        verbose_name_plural = "درخواست‌های پشتیبانی"
        # These checks reject unsupported language and status values, including direct SQL writes.
        constraints = [models.CheckConstraint(condition=models.Q(language__in=LanguageChoices.values), name="ticket_language_valid"), models.CheckConstraint(condition=models.Q(status__in=["new", "in_progress", "resolved"]), name="ticket_status_valid")]
        # This index helps staff filter by status and view newest tickets first.
        indexes = [models.Index(fields=["status", "-created_at"], name="ticket_status_created_idx")]
