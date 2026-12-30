import logging
import smtplib

from django.conf import settings
from django.core.mail import send_mail
from django.db import transaction

from apps.accounts.models import ResidentNotificationPreference
from apps.companies.models import Company, CompanyMembership
from apps.platform_admin.permissions import log_event


logger = logging.getLogger(__name__)

NOTIFICATION_TYPES = {
    "property_allocation": "Property allocation notifications",
    "boundary_issue": "Boundary discrepancy notifications",
}


def schedule_company_notification(*, company_id, notification_type, subject, message):
    if notification_type not in NOTIFICATION_TYPES:
        raise ValueError(f"Unknown company notification type: {notification_type}")
    transaction.on_commit(
        lambda: _deliver_company_notification(
            company_id=company_id,
            notification_type=notification_type,
            subject=subject,
            message=message,
        ),
        robust=True,
    )


def _deliver_company_notification(*, company_id, notification_type, subject, message):
    company = Company.objects.filter(pk=company_id).first()
    if not company:
        return
    preferences = company.settings.get("notification_preferences", {})
    if not isinstance(preferences, dict) or preferences.get(notification_type) is not True:
        return
    recipients = list(
        CompanyMembership.objects.filter(
            company=company,
            role=CompanyMembership.Role.COMPANY_ADMIN,
            is_active=True,
            company__status=Company.Status.ACTIVE,
        )
        .exclude(user__email="")
        .values_list("user__email", flat=True)
    )
    if not recipients:
        return
    try:
        delivered = send_mail(
            subject,
            message,
            settings.DEFAULT_FROM_EMAIL,
            recipients,
            fail_silently=False,
        )
        if delivered != 1:
            raise RuntimeError("The email provider did not accept the notification.")
    except (OSError, smtplib.SMTPException, RuntimeError):
        logger.exception(
            "Company notification delivery failed for company %s (%s).",
            company_id,
            notification_type,
        )
        log_event(
            actor=None,
            action="company_notification.delivery_failed",
            company=company,
            details={"notification_type": notification_type},
        )


def schedule_recipient_notification(*, user_id, subject, message):
    """Deliver property updates through the existing resident preference controls."""
    transaction.on_commit(
        lambda: _deliver_recipient_notification(user_id=user_id, subject=subject, message=message),
        robust=True,
    )


def _deliver_recipient_notification(*, user_id, subject, message):
    preference = ResidentNotificationPreference.objects.select_related("user").filter(user_id=user_id).first()
    if not preference or not preference.email_enabled or not preference.property_updates:
        return
    recipient = preference.user.email
    if not recipient:
        return
    try:
        if send_mail(subject, message, settings.DEFAULT_FROM_EMAIL, [recipient], fail_silently=False) != 1:
            raise RuntimeError("The email provider did not accept the notification.")
    except (OSError, smtplib.SMTPException, RuntimeError):
        logger.exception("Recipient notification delivery failed for user %s.", user_id)
        log_event(actor=None, action="recipient_notification.delivery_failed", details={"user_id": user_id})
