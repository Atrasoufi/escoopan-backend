from django.core.exceptions import ValidationError
from django.contrib.auth import get_user_model
from django.contrib import admin
from django.test import RequestFactory
from django.test import Client
from django.urls import reverse
from django.db import IntegrityError, transaction
from django.test import TestCase
from apps.core.models import SiteSettings, SiteSettingsTranslation


class SiteSettingsTests(TestCase):
    def test_singleton_and_translation_language_unique(self):
        settings = SiteSettings.objects.create()
        self.assertEqual(settings.pk, 1)
        with self.assertRaises(ValidationError):
            SiteSettings.objects.create()
        SiteSettingsTranslation.objects.create(settings=settings, language="fa", site_name="نام")
        with self.assertRaises(IntegrityError), transaction.atomic():
            SiteSettingsTranslation.objects.create(settings=settings, language="fa", site_name="نام دیگر")

    def test_singleton_clean_rejects_other_primary_key(self):
        SiteSettings.objects.create()
        with self.assertRaises(ValidationError):
            SiteSettings().clean()


class CoreAdminTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_superuser(
            username="core-admin", email="core@example.test", password="safe-pass-123"
        )
        self.client = Client()
        self.client.force_login(self.user)

    def test_admin_index_is_persian_and_rtl(self):
        response = self.client.get(reverse("admin:index"))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'lang="fa"')
        self.assertContains(response, 'dir="rtl"')
        self.assertContains(response, "پنل مدیریت اسکوپان")

    def test_site_settings_add_and_delete_permissions(self):
        model_admin = admin.site._registry[SiteSettings]
        request = RequestFactory().get(add_url := reverse("admin:core_sitesettings_add"))
        request.user = self.user
        self.assertEqual(self.client.get(add_url).status_code, 200)
        self.assertTrue(model_admin.has_add_permission(request))
        settings = SiteSettings.objects.create()
        self.assertFalse(model_admin.has_add_permission(request))
        self.assertFalse(model_admin.has_delete_permission(request, settings))
