"""Three quick picks (owner, 2026-12-24): the game that opens Me & You.

You tap one of two answers three times, then dare your person to guess them:
"I bet you can't get 3 out of 3 about me." Whoever opens your invitation link
can play the guess before they have an account. Once they've joined they pick
three of their own for you to guess.

Picks are three letters, one per question: "aba". The questions are light on
purpose, because anyone holding the link sees them. Never reword or reorder a
question here: saved picks would change their meaning. Add a new set instead.
"""

from django.db import transaction
from django.utils import timezone

from . import services
from .access import membership_in
from .models import COUPLE, FRIENDS, Picks

QUESTIONS = (
    ("A free Saturday", "Sleep till noon", "Out by nine"),
    ("At a party", "First to dance", "Guarding the food"),
    ("Lost in town", "Ask somebody", "Trust the map"),
)
HOW_MANY = len(QUESTIONS)

# Picks made before signing up, and a guess made from an invitation link,
# wait in the visitor's session (as the invitation itself does).
MADE = "starter_picks"
GUESSED = "starter_guess"


def clean(letters):
    """Three letters, each a or b, else None."""
    ok = isinstance(letters, str) and len(letters) == HOW_MANY and set(letters) <= {"a", "b"}
    return letters if ok else None


def from_form(post):
    """The picks in a submitted form (q0, q1, q2), else None."""
    return clean("".join(post.get(f"q{n}", "") for n in range(HOW_MANY)))


def said(n, letter):
    return QUESTIONS[n][1 if letter == "a" else 2]


def questions():
    """For the forms."""
    return [{"name": f"q{n}", "about": about, "a": a, "b": b} for n, (about, a, b) in enumerate(QUESTIONS)]


def result(picks, guess):
    """How a guess went, question by question."""
    rows = [{"about": QUESTIONS[n][0], "picked": said(n, p), "guessed": said(n, g), "right": p == g}
            for n, (p, g) in enumerate(zip(picks, guess))]
    return {"rows": rows, "score": sum(row["right"] for row in rows), "out_of": HOW_MANY}


def save_picks(user, couple, letters):
    """This person's three, once: they can't change after a guess could have
    been made. Returns whether they were saved now."""
    if clean(letters) is None:
        return False
    membership = membership_in(user, couple)
    if membership is None:
        raise services.NotInCouple()
    _, made = Picks.objects.get_or_create(couple=membership.couple, author=user, defaults={"picks": letters})
    return made


def save_guess(user, couple, letters):
    """This person's guess at the other's three, once. Returns whether it was
    saved now."""
    if clean(letters) is None:
        return False
    if membership_in(user, couple) is None:
        raise services.NotInCouple()
    with transaction.atomic():
        theirs = Picks.objects.select_for_update().filter(couple=couple, guess="").exclude(author=user).first()
        if theirs is None:
            return False
        theirs.guess, theirs.guessed_at = letters, timezone.now()
        theirs.save(update_fields=["guess", "guessed_at"])
    return True


def state(user, couple):
    """Where the two of them are: {mine, theirs, todo}. `todo` is "guess"
    (theirs are waiting), "pick" (your turn to make yours) or None."""
    rows = {row.author_id == user.pk: row for row in Picks.objects.filter(couple=couple)}
    mine, theirs = rows.get(True), rows.get(False)
    todo = "guess" if theirs and not theirs.guess else "pick" if not mine else None
    return {
        "todo": todo,
        "mine": mine,
        "theirs": theirs,
        "about_me": result(mine.picks, mine.guess) if mine and mine.guess else None,
        "about_them": result(theirs.picks, theirs.guess) if theirs and theirs.guess else None,
    }


def of_invitation(raw_token):
    """The three picks of whoever sent this link, or None. Raises
    InvalidInvitation for a link that doesn't work."""
    invitation = services.usable_invitation(raw_token)
    row = Picks.objects.filter(couple=invitation.couple, author=invitation.created_by).first()
    return row.picks if row else None


# Before there's an account.

def keep_made(session, kind, letters):
    session[MADE] = {"kind": kind, "picks": letters}


def made(session):
    """(kind, picks) made on the way to signing up, or None."""
    kept = session.get(MADE)
    if not isinstance(kept, dict) or kept.get("kind") not in (COUPLE, FRIENDS) or clean(kept.get("picks")) is None:
        return None
    return kept["kind"], kept["picks"]


def keep_guess(session, raw_token, letters):
    session[GUESSED] = {"link": services.hash_token(raw_token), "guess": letters}


def guess_for(session, raw_token):
    """The guess this visitor made from this link, or None."""
    kept = session.get(GUESSED)
    if not isinstance(kept, dict) or kept.get("link") != services.hash_token(raw_token):
        return None
    return clean(kept.get("guess"))


def export_for(user, couple):
    """Your three, your guess at theirs, and what was guessed about you."""
    where = state(user, couple)
    mine, theirs = where["mine"], where["theirs"]

    def words(letters):
        return [{"about": QUESTIONS[n][0], "answer": said(n, letter)} for n, letter in enumerate(letters)]

    return {
        "your_picks": words(mine.picks) if mine else [],
        "picked_at": mine.created_at.isoformat() if mine else None,
        "their_guess": words(mine.guess) if mine and mine.guess else [],
        "your_guess": words(theirs.guess) if theirs and theirs.guess else [],
    }
