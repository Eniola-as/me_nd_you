"""Usage counting for the private Insights page (docs/INSIGHTS_PLAN.md).

The counting records nothing about anyone: only dated totals, and the days
each signed-in person used the app (kept 35 days).

Finding problems (Trail to LookUp; owner, 2026-12-24: "where each users get
stuck should be recorded so we will be able to fix bug") notes the screens
and buttons people use, under a code, for 30 days. Never anything they
wrote, drew or sent, and never an IP address (insights.steps)."""

from django.conf import settings
from django.db import models


class Counter(models.Model):
    """A dated total: page views, visits and sign-ups by source, and the
    nightly totals. A number and nothing else."""

    date = models.DateField()  # A UTC day.
    metric = models.CharField(max_length=60)
    value = models.BigIntegerField(default=0)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["date", "metric"], name="insights_one_counter_per_day")]
        indexes = [models.Index(fields=["date"], name="insights_counter_date")]


class ActivityDay(models.Model):
    """A day a signed-in person used the app (UTC). For active and returning
    counts only; deleted after 35 days and with the account."""

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="+")
    date = models.DateField()

    class Meta:
        constraints = [models.UniqueConstraint(fields=["user", "date"], name="insights_one_activity_per_day")]
        indexes = [models.Index(fields=["date"], name="insights_activity_date")]


class Milestone(models.Model):
    """When a kind of counting began, so the page can say "Counted from".
    Written once by a migration, which runs at deploy (insights 0002)."""

    STEPS = "steps"  # Screens and buttons (insights.steps).
    HOME_SCREEN_AND_STYLES = "home_screen_and_styles"  # Home-screen opens; Emoji Decoder rounds by style.

    key = models.CharField(max_length=40, unique=True)
    date = models.DateField()


class Trail(models.Model):
    """The code someone's steps are kept under. The admin pages show the
    code; only looking someone up by their email joins the two, and every
    look-up is noted (LookUp). Goes with the account."""

    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="+")
    code = models.CharField(max_length=6, unique=True)
    created_at = models.DateTimeField(auto_now_add=True)


class Step(models.Model):
    """One thing someone did, or that went wrong for them. `screen` and
    `what` are the app's own names for its screens and buttons."""

    OPENED, DID, ROUND = "opened", "did", "round"
    BROKEN, TAPS, LOST, LEFT = "broken", "taps", "lost", "left"
    STUCK = (BROKEN, TAPS, LOST)  # Written down as they happen; LEFT is worked out.

    trail = models.ForeignKey(Trail, on_delete=models.CASCADE, related_name="steps")
    at = models.DateTimeField()
    kind = models.CharField(max_length=6)
    screen = models.CharField(max_length=40)
    what = models.CharField(max_length=80, blank=True)
    phone = models.CharField(max_length=10)
    home_screen = models.BooleanField(default=False)

    class Meta:
        ordering = ["at", "id"]
        indexes = [
            models.Index(fields=["trail", "at"], name="insights_step_trail"),
            models.Index(fields=["kind", "at"], name="insights_step_kind"),
        ]


class Problem(models.Model):
    """A place people get stuck, and what has been done about it."""

    NEW, LOOKING, FIXED, IGNORED = "new", "looking", "fixed", "ignored"
    STATES = [(NEW, "New"), (LOOKING, "Looking"), (FIXED, "Fixed"), (IGNORED, "Not a problem")]

    kind = models.CharField(max_length=6)
    screen = models.CharField(max_length=40)
    what = models.CharField(max_length=80, blank=True)
    state = models.CharField(max_length=8, choices=STATES, default=NEW)
    since = models.DateTimeField()  # When it was first seen, or came back after a fix.
    fixed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["kind", "screen", "what"], name="insights_one_problem_each")]


class LookUp(models.Model):
    """Someone's code was looked up by their email address."""

    at = models.DateTimeField(auto_now_add=True)
    by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="+")
    trail = models.ForeignKey(Trail, on_delete=models.CASCADE, related_name="+")


class Release(models.Model):
    """When a version of the app first started, so a new problem can be told
    from an old one."""

    commit = models.CharField(max_length=40, unique=True)
    at = models.DateTimeField()
