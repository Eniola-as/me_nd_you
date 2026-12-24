"""Move every space off Who Knows Who Best: the step right after rolling
the site back to a version without the game, which would show an error on
every page of a space that has it as its mode, or as a requested one.

Run it from the owner's PC, from this version of the code, against the
live database (Render's free plan has no shell). On its own it only prints
the two counts; --apply changes them. Spaces playing it go to Questions,
and a waiting request to switch to it is taken back. Nothing is deleted:
the game's room, scoreboard and questions stay for when it returns.
Running it twice changes nothing. Prints only counts.

Needs the owner's yes at the time."""

from django.core.management.base import BaseCommand
from django.db import transaction
from django.db.models import F

from play.models import CoupleMode

MODE = "who_knows"
FALLBACK = "questions"


class Command(BaseCommand):
    help = "Move spaces off Who Knows Who Best after a rollback (a dry run unless --apply)."

    def add_arguments(self, parser):
        parser.add_argument("--apply", action="store_true", help="Change them; without it, only count.")

    def handle(self, *args, **options):
        playing, asked = CoupleMode.objects.filter(mode=MODE), CoupleMode.objects.filter(pending_mode=MODE)
        self.stdout.write(f"Playing it: {playing.count()} space(s). Asked to switch to it: {asked.count()} space(s).")
        if not options["apply"]:
            self.stdout.write("Nothing changed (add --apply to change them).")
            return
        with transaction.atomic():
            cleared = asked.update(pending_mode="", requested_by=None, version=F("version") + 1)
            moved = playing.update(mode=FALLBACK, version=F("version") + 1)
        self.stdout.write(f"Moved to Questions: {moved} space(s). Requests taken back: {cleared}.")
