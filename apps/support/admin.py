# This file registers customer support requests in Django Admin.
# Existing customer-submitted details are read-only so staff can update workflow fields safely.
# New records remain available for inquiries received outside the website.
from django.contrib import admin

from apps.support.models import SupportTicket


@admin.register(SupportTicket)
class SupportTicketAdmin(admin.ModelAdmin):
    # This screen lets staff search requests, change status, and add an internal note.
    list_display = ("full_name", "phone", "city_or_project", "language", "status", "created_at")
    list_filter = ("status", "language", "created_at")
    search_fields = ("full_name", "phone", "city_or_project", "message")
    list_editable = ("status",)
    fields = (
        "language",
        "full_name",
        "phone",
        "city_or_project",
        "message",
        "status",
        "admin_note",
        "created_at",
        "updated_at",
    )

    def get_readonly_fields(self, request, obj=None):
        # On add, only timestamps are locked so staff can record a phone inquiry.
        # On edit, protect the original customer message and contact fields while leaving staff fields editable.
        if obj is None:
            return ("created_at", "updated_at")
        return (
            "language",
            "full_name",
            "phone",
            "city_or_project",
            "message",
            "created_at",
            "updated_at",
        )
