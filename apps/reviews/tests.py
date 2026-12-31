# These tests cover optional endorsement avatars and the related Admin pages.
# A logged-in superuser sends real Admin requests to catch rendering and permission regressions.
from django.test import TestCase
from django.contrib.auth import get_user_model
from django.test import Client
from django.urls import reverse
from apps.reviews.models import Endorsement


class EndorsementTests(TestCase):
    # Create an endorsement without an avatar and verify the model accepts the empty image field.
    def test_empty_avatar_is_supported(self):
        endorsement = Endorsement.objects.create()
        self.assertFalse(endorsement.avatar)
        self.assertIsNone(endorsement.avatar.name or None)


class EndorsementAdminTests(TestCase):
    # Create a superuser, log in, and prepare an endorsement with no avatar for Admin requests.
    def setUp(self):
        self.user = get_user_model().objects.create_superuser(
            username="review-admin", email="review@example.test", password="safe-pass-123"
        )
        self.client = Client()
        self.client.force_login(self.user)
        self.endorsement = Endorsement.objects.create(avatar=None)

    # Open both list and edit pages and check they render safely when the avatar is empty.
    def test_changelist_and_change_view_support_empty_avatar(self):
        changelist = self.client.get(reverse("admin:reviews_endorsement_changelist"))
        self.assertEqual(changelist.status_code, 200)
        self.assertContains(changelist, "—")
        response = self.client.get(reverse("admin:reviews_endorsement_change", args=[self.endorsement.pk]))
        self.assertEqual(response.status_code, 200)
