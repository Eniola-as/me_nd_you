"""Usage counting for the private Insights page (docs/INSIGHTS_PLAN.md).

Nothing here records what anyone wrote, which pages they opened, their IP
address or their browser: only dated totals, and the days each signed-in
person used the app (kept 35 days)."""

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

    HOME_SCREEN_AND_STYLES = "home_screen_and_styles"  # Home-screen opens; Emoji Decoder rounds by style.

    key = models.CharField(max_length=40, unique=True)
    date = models.DateField()
