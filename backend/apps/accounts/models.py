from django.conf import settings
from django.db import models
from django.db.models.functions import Lower


class VerifiedEmail(models.Model):
    """An email address whose ownership was proven using an emailed token."""

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="verified_emails",
    )
    email = models.EmailField()
    verified_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(Lower("email"), name="unique_verified_email_ci"),
        ]
        indexes = [
            models.Index(fields=("user", "email"), name="verified_email_user_idx"),
        ]


class EmailChangeRequest(models.Model):
    """Single-use email ownership challenge for an authenticated account change."""

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="email_change_requests",
    )
    email = models.EmailField()
    token_hash = models.CharField(max_length=64, unique=True)
    expires_at = models.DateTimeField()
    used_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ("-created_at",)
        indexes = [
            models.Index(fields=("user", "used_at", "-created_at"), name="email_change_user_idx"),
        ]


class AuthRateLimit(models.Model):
    """Database-backed counters so throttles are shared by every web worker."""

    key = models.CharField(max_length=100, unique=True)
    attempts = models.PositiveIntegerField(default=0)
    expires_at = models.DateTimeField()
    locked_until = models.DateTimeField(null=True, blank=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        indexes = [
            models.Index(fields=("expires_at",), name="auth_rate_expiry_idx"),
            models.Index(fields=("locked_until",), name="auth_rate_lock_idx"),
        ]


class ResidentNotificationPreference(models.Model):
    user = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="resident_notification_preferences",
    )
    email_enabled = models.BooleanField(default=False)
    allocation_updates = models.BooleanField(default=True)
    document_updates = models.BooleanField(default=True)
    property_updates = models.BooleanField(default=True)
    estate_announcements = models.BooleanField(default=True)
    updated_at = models.DateTimeField(auto_now=True)
