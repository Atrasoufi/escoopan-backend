# These tests check support-ticket defaults, database guards, and Admin editing rules.
# Raw SQL verifies database constraints even when Django model validation is bypassed.
# Admin requests verify which customer and staff fields can be changed.
from django.db import IntegrityError, connection, transaction
from django.contrib.auth import get_user_model
from django.test import Client, TestCase
from django.urls import reverse
from apps.support.models import SupportTicket


class SupportTicketTests(TestCase):
    # Create a minimal ticket and verify its default language, status, and internal note.
    def test_defaults(self):
        ticket = SupportTicket.objects.create(full_name="Test", phone="123", message="Hello")
        self.assertEqual(ticket.status, SupportTicket.Status.NEW)
        self.assertEqual(ticket.language, "fa")
        self.assertEqual(ticket.admin_note, "")

    # Insert invalid language and status values with SQL and verify database checks reject them.
    def test_database_rejects_invalid_choice_values(self):
        with connection.cursor() as cursor:
            with self.assertRaises(IntegrityError), transaction.atomic():
                cursor.execute("INSERT INTO support_supportticket (created_at, updated_at, language, full_name, phone, city_or_project, message, status, admin_note) VALUES ('2024-01-01', '2024-01-01', 'xx', 'Test', '1', '', 'Message', 'new', '')")
        with connection.cursor() as cursor:
            with self.assertRaises(IntegrityError), transaction.atomic():
                cursor.execute("INSERT INTO support_supportticket (created_at, updated_at, language, full_name, phone, city_or_project, message, status, admin_note) VALUES ('2024-01-01', '2024-01-01', 'fa', 'Test', '1', '', 'Message', 'invalid', '')")


class SupportTicketAdminTests(TestCase):
    # Create and log in a superuser, then prepare a customer-submitted ticket for Admin tests.
    def setUp(self):
        self.user = get_user_model().objects.create_superuser(
            username="support-admin", email="support@example.test", password="safe-pass-123"
        )
        self.client = Client()
        self.client.force_login(self.user)

    # Post changed customer and staff fields; verify customer data stays fixed while status and note update.
    def test_edit_keeps_customer_fields_read_only_but_updates_staff_fields(self):
        ticket = SupportTicket.objects.create(
            language="fa", full_name="نام اولیه", phone="123", city_or_project="شهر",
            message="پیام اولیه", status=SupportTicket.Status.NEW,
        )
        response = self.client.get(reverse("admin:support_supportticket_change", args=[ticket.pk]))
        self.assertEqual(response.status_code, 200)
        for field in ("language", "full_name", "phone", "city_or_project", "message", "created_at", "updated_at"):
            self.assertContains(response, f"{field}")
        response = self.client.post(
            reverse("admin:support_supportticket_change", args=[ticket.pk]),
            {
                "language": "en",
                "full_name": "تغییر نام",
                "phone": "999",
                "city_or_project": "تغییر شهر",
                "message": "تغییر پیام",
                "status": SupportTicket.Status.IN_PROGRESS,
                "admin_note": "پیگیری داخلی",
            },
        )
        self.assertEqual(response.status_code, 302)
        ticket.refresh_from_db()
        self.assertEqual(ticket.full_name, "نام اولیه")
        self.assertEqual(ticket.phone, "123")
        self.assertEqual(ticket.city_or_project, "شهر")
        self.assertEqual(ticket.message, "پیام اولیه")
        self.assertEqual(ticket.language, "fa")
        self.assertEqual(ticket.status, SupportTicket.Status.IN_PROGRESS)
        self.assertEqual(ticket.admin_note, "پیگیری داخلی")

    # Open the add form and submit a manually recorded inquiry, then verify the ticket is created.
    def test_add_allows_staff_to_record_phone_inquiry(self):
        response = self.client.get(reverse("admin:support_supportticket_add"))
        self.assertEqual(response.status_code, 200)
        response = self.client.post(
            reverse("admin:support_supportticket_add"),
            {
                "language": "fa",
                "full_name": "تماس‌گیرنده",
                "phone": "12345",
                "city_or_project": "",
                "message": "درخواست تماس",
                "status": SupportTicket.Status.NEW,
                "admin_note": "",
            },
        )
        self.assertEqual(response.status_code, 302)
        self.assertTrue(SupportTicket.objects.filter(phone="12345", full_name="تماس‌گیرنده").exists())
