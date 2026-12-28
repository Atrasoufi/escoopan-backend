from django.test import TestCase
from apps.reviews.models import Endorsement


class EndorsementTests(TestCase):
    def test_empty_avatar_is_supported(self):
        endorsement = Endorsement.objects.create()
        self.assertFalse(endorsement.avatar)
        self.assertIsNone(endorsement.avatar.name or None)
