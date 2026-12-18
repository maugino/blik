"""Safeguards for deleting unused review cycles."""

from django.db.models import Q

from notifications.models import SentEmail
from reports.models import Report


def can_delete_unused_cycle(cycle):
    """Allow deletion only when the cycle has never been used."""

    if cycle.status != "active":
        return False

    if cycle.report_finalized_at or cycle.close_check_sent_at:
        return False

    if cycle.invited_addresses is not None:
        return False

    if cycle.links_email_queued_at or cycle.links_email_attempts:
        return False

    # The sent timestamp for reviewee links is cleared after delivery.
    # Conservatively protect cycles configured to send those links.
    if cycle.send_links_email:
        return False

    if Report.objects.filter(cycle=cycle).exists():
        return False

    if cycle.responses.exists():
        return False

    if cycle.tokens.filter(
        Q(invitation_sent_at__isnull=False)
        | Q(invitation_queued_at__isnull=False)
        | Q(reminder_queued_at__isnull=False)
        | Q(last_reminder_sent_at__isnull=False)
        | Q(claimed_at__isnull=False)
        | Q(completed_at__isnull=False)
        | Q(email_attempts__gt=0)
    ).exists():
        return False

    if SentEmail.objects.filter(
        object_id=cycle.pk,
        kind__in=[
            SentEmail.CYCLE_SUMMARY,
            SentEmail.NEXT_CYCLE,
        ],
    ).exists():
        return False

    return True
