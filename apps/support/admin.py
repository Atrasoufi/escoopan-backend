from django.contrib import admin

from apps.support.models import SupportTicket


@admin.register(SupportTicket)
class SupportTicketAdmin(admin.ModelAdmin):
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
