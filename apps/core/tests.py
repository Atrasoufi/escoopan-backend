from django.core.exceptions import ValidationError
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
