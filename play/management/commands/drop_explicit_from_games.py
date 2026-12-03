"""Drop explicit questions from every open game (owner, 2026-12-04).

The first step of the emergency rollback (me_nd_you_review deploy
checklist), run from the owner's PC against the live database BEFORE
"migrate game 0020": a game keeps the text of the card on screen, so
removing the rows alone would leave an explicit card showing, and gaps in
its deck, once the older code is back. Each game drops them as when a
player turns explicit questions off (play.services.drop_explicit). Works
whether or not EXPLICIT_QUESTIONS_OFF is set; running it twice changes
nothing. Prints only counts."""

from django.core.management.base import BaseCommand

from play import services
from play.models import GameRoom


class Command(BaseCommand):
    help = "Drop explicit questions from every open game (before undoing game 0022)."

    def handle(self, *args, **options):
        changed = 0
        for room_id in GameRoom.objects.filter(status=GameRoom.ACTIVE).order_by("pk").values_list("pk", flat=True):
            before = GameRoom.objects.filter(pk=room_id).values_list("version", flat=True).first()
            room = services.drop_explicit(room_id, force=True)
            if room is not None and room.version != before:
                changed += 1
        self.stdout.write(f"Explicit questions dropped from {changed} game(s).")
