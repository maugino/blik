"""Safeguards for deleting unused review cycles."""
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from accounts.models import Reviewee, UserProfile
from accounts.permissions import assign_organization_admin, assign_organization_member
from core.factories import OrganizationFactory, UserFactory
from questionnaires.factories import QuestionnaireFactory
from reviews.models import ReviewCycle, ReviewerToken
from reviews.cycle_deletion import can_delete_unused_cycle


class CycleDeletionTests(TestCase):
    def setUp(self):
        self.org = OrganizationFactory()
        self.admin = UserFactory()
        UserProfile.objects.create(user=self.admin, organization=self.org)
        assign_organization_admin(self.admin)

        self.person = Reviewee.objects.create(
            organization=self.org,
            name="Test Participant",
            email="participant@example.com",
        )
        self.questionnaire = QuestionnaireFactory(organization=self.org)
        self.cycle = ReviewCycle.objects.create(
            reviewee=self.person,
            questionnaire=self.questionnaire,
            created_by=self.admin,
            status="active",
            send_links_email=False,
        )
        self.url = reverse("delete_unused_cycle", args=[self.cycle.uuid])
        self.client.force_login(self.admin)

    def test_unused_cycle_can_be_deleted_without_deleting_person(self):
        self.assertTrue(can_delete_unused_cycle(self.cycle))
        response = self.client.post(self.url)
        self.assertEqual(response.status_code, 302)
        self.assertFalse(ReviewCycle.objects.filter(pk=self.cycle.pk).exists())
        self.assertTrue(Reviewee.objects.filter(pk=self.person.pk).exists())

    def test_get_cannot_delete(self):
        self.assertEqual(self.client.get(self.url).status_code, 405)
        self.assertTrue(ReviewCycle.objects.filter(pk=self.cycle.pk).exists())

    def test_queued_invitation_blocks_deletion(self):
        ReviewerToken.objects.create(
            cycle=self.cycle, category="peer",
            reviewer_email="reviewer@example.com",
            invitation_queued_at=timezone.now(),
        )
        self.assertFalse(can_delete_unused_cycle(self.cycle))
        self.client.post(self.url)
        self.assertTrue(ReviewCycle.objects.filter(pk=self.cycle.pk).exists())

    def test_sent_invitation_blocks_deletion(self):
        ReviewerToken.objects.create(
            cycle=self.cycle, category="peer",
            reviewer_email="reviewer@example.com",
            invitation_sent_at=timezone.now(),
        )
        self.assertFalse(can_delete_unused_cycle(self.cycle))

    def test_claimed_token_blocks_deletion(self):
        ReviewerToken.objects.create(
            cycle=self.cycle, category="peer",
            claimed_at=timezone.now(),
        )
        self.assertFalse(can_delete_unused_cycle(self.cycle))

    def test_completed_cycle_cannot_be_deleted(self):
        self.cycle.status = "completed"
        self.cycle.save(update_fields=["status"])
        self.assertFalse(can_delete_unused_cycle(self.cycle))

    def test_queued_reviewee_email_blocks_deletion(self):
        self.cycle.links_email_queued_at = timezone.now()
        self.cycle.save(update_fields=["links_email_queued_at"])
        self.assertFalse(can_delete_unused_cycle(self.cycle))

    def test_member_cannot_delete(self):
        member = UserFactory()
        UserProfile.objects.create(user=member, organization=self.org)
        assign_organization_member(member)
        self.client.force_login(member)
        self.assertIn(self.client.post(self.url).status_code, (403, 404))
        self.assertTrue(ReviewCycle.objects.filter(pk=self.cycle.pk).exists())
