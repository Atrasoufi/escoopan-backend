from django.db import IntegrityError, connection, transaction
from django.test import TestCase
from apps.support.models import SupportTicket


class SupportTicketTests(TestCase):
    def test_defaults(self):
        ticket = SupportTicket.objects.create(full_name="Test", phone="123", message="Hello")
        self.assertEqual(ticket.status, SupportTicket.Status.NEW)
        self.assertEqual(ticket.language, "fa")
        self.assertEqual(ticket.admin_note, "")

    def test_database_rejects_invalid_choice_values(self):
        with connection.cursor() as cursor:
            with self.assertRaises(IntegrityError), transaction.atomic():
                cursor.execute("INSERT INTO support_supportticket (created_at, updated_at, language, full_name, phone, city_or_project, message, status, admin_note) VALUES ('2024-01-01', '2024-01-01', 'xx', 'Test', '1', '', 'Message', 'new', '')")
        with connection.cursor() as cursor:
            with self.assertRaises(IntegrityError), transaction.atomic():
                cursor.execute("INSERT INTO support_supportticket (created_at, updated_at, language, full_name, phone, city_or_project, message, status, admin_note) VALUES ('2024-01-01', '2024-01-01', 'fa', 'Test', '1', '', 'Message', 'invalid', '')")
