"""Test-runner support (used only by `manage.py test`).

Hundreds of tests create users directly and sign them in. Real new users
give their consents at sign-up, so the runner gives every user a test
creates the current consents too. Tests about consent itself switch this off
with `without_auto_consent()`."""

import asyncio
from contextlib import contextmanager

from django.db import connections
from django.db.models.signals import post_save
from django.test.runner import DiscoverRunner

_auto_consent = {"on": True}


async def in_a_thread(fn, *args):
    """Run database work beside an open socket, as another request would. Its
    connection goes back afterwards, or the pool would run out of them."""

    def work():
        try:
            return fn(*args)
        finally:
            connections.close_all()

    return await asyncio.get_running_loop().run_in_executor(None, work)


@contextmanager
def without_auto_consent():
    previous = _auto_consent["on"]
    _auto_consent["on"] = False
    try:
        yield
    finally:
        _auto_consent["on"] = previous


def _give_current_consents(sender, instance, created, raw=False, **kwargs):
    if created and not raw and _auto_consent["on"]:
        from .consents import CONSENT_KINDS, record_consents

        record_consents(instance, CONSENT_KINDS)


class ConsentingTestRunner(DiscoverRunner):
    def setup_test_environment(self, **kwargs):
        super().setup_test_environment(**kwargs)
        from django.conf import settings

        # No background Daily jobs started by test requests (play.daily_push);
        # its own tests turn this back on.
        settings.DAILY_JOB_ON_TRAFFIC = False
        from django.contrib.auth import get_user_model

        post_save.connect(_give_current_consents, sender=get_user_model(),
                          dispatch_uid="accounts.testing.auto_consent")
