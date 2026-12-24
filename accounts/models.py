from django.contrib.auth.models import AbstractUser, BaseUserManager
from django.db import models
from django.db.models.functions import Lower
from django.utils import timezone


class UserManager(BaseUserManager):
    use_in_migrations = True

    def normalize_email(self, email):
        # Emails are compared case-insensitively, so store them lowercased.
        return super().normalize_email((email or "").strip()).lower()

    def _create_user(self, email, password, **extra_fields):
        if not email:
            raise ValueError("Users must have an email address.")
        user = self.model(email=self.normalize_email(email), **extra_fields)
        user.set_password(password)
        user.save(using=self._db)
        return user

    def create_user(self, email, password=None, **extra_fields):
        extra_fields.setdefault("is_staff", False)
        extra_fields.setdefault("is_superuser", False)
        return self._create_user(email, password, **extra_fields)

    def create_superuser(self, email, password=None, **extra_fields):
        extra_fields.setdefault("is_staff", True)
        extra_fields.setdefault("is_superuser", True)
        if not (extra_fields["is_staff"] and extra_fields["is_superuser"]):
            raise ValueError("Superusers must have is_staff and is_superuser set.")
        return self._create_user(email, password, **extra_fields)


class User(AbstractUser):
    """A person using Me & You. Signs in with email and password; there is
    no username. Profile fields and couple membership come later."""

    username = None
    email = models.EmailField("email address", unique=True)
    # What a partner sees. The email is private to its owner (and admins).
    display_name = models.CharField(max_length=40, blank=True, default="")
    # Set the first time a verification link is used. Verification is a
    # reminder only: unverified users can use everything.
    email_verified_at = models.DateTimeField(null=True, blank=True)
    # Set when the user deletes their account (it's also made inactive).
    # Signing in within 7 days cancels; after that it's purged
    # (accounts.deletion).
    deletion_requested_at = models.DateTimeField(null=True, blank=True)
    # This person's time zone (an IANA name such as "Africa/Lagos"), from
    # their browser, changeable in Settings; "" until known. It sets only
    # their own notification times, never a space's day (play.days).
    # db_default too: the old version still serving during a deploy can
    # still create users.
    time_zone = models.CharField(max_length=64, blank=True, default="", db_default="")
    # Daily Question pushes (play.daily_push): on unless turned off, and the
    # hour of the "today's question is ready" reminder in their own zone
    # (8 to 21, so never in quiet hours; owner, 2026-12-02: default 19:00).
    daily_push = models.BooleanField(default=True, db_default=True)
    daily_push_hour = models.PositiveSmallIntegerField(default=19, db_default=19)

    USERNAME_FIELD = "email"
    REQUIRED_FIELDS = []

    objects = UserManager()

    class Meta:
        constraints = [
            # unique=True alone is case-sensitive on PostgreSQL.
            models.UniqueConstraint(Lower("email"), name="accounts_user_email_ci_unique"),
        ]

    @property
    def name_for_partner(self):
        """Never falls back to the email address."""
        return self.display_name or "Your partner"

    def name_in(self, space):
        """This member's name as the other member of this space (an object or
        its id) sees it: their display name, else "Your friend" in a friends
        space and "Your partner" in a couple space. Never the email address."""
        if self.display_name:
            return self.display_name
        from couples.models import Couple

        if not isinstance(space, Couple):
            space = Couple.objects.filter(pk=space).first()
        return f"Your {space.other_word if space else 'partner'}"

    @staticmethod
    def nobody_in(space):
        """What a space calls the other member before anyone has joined."""
        from couples.models import Couple

        if not isinstance(space, Couple):
            space = Couple.objects.filter(pk=space).first()
        return f"Your {space.other_word if space else 'partner'}"

    def clean(self):
        super().clean()
        self.email = self.__class__.objects.normalize_email(self.email)


class Consent(models.Model):
    """One agreement a user gave, with when and to which policy version.
    Rows are only added: withdrawing consent means deleting the account."""

    AGE = "age_18"
    TERMS = "terms_privacy"
    SENSITIVE = "sensitive_data"
    TRANSFER = "data_transfer"
    KIND_CHOICES = [
        (AGE, "Confirmed being 18 or older"),
        # One box for both: the terms came back on 2026-12-24.
        (TERMS, "Read the beta privacy notice and, from 24 December 2026, agreed to the terms of use"),
        (SENSITIVE, "Consented to intimate and sensitive content being stored and processed"),
        (TRANSFER, "Consented to data being stored and processed outside Nigeria"),
    ]

    user = models.ForeignKey("accounts.User", on_delete=models.CASCADE, related_name="consents")
    kind = models.CharField(max_length=20, choices=KIND_CHOICES)
    policy_version = models.CharField(max_length=40)
    given_at = models.DateTimeField(default=timezone.now)

    class Meta:
        ordering = ["given_at", "pk"]
        constraints = [
            models.UniqueConstraint(fields=["user", "kind", "policy_version"], name="accounts_consent_once_per_version"),
        ]

    def __str__(self):
        return f"{self.get_kind_display()} ({self.policy_version})"
