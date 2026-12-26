"""Where people get stuck (owner, 2026-12-24, docs/INSIGHTS_PLAN.md §8).

For someone signed in who has agreed to the current privacy notice, this
notes which screens they open, which buttons they press, and what goes
wrong: under a code (Trail), for 30 days. The page's script
(static/js/trail.js) sends a button's own name in the code, never its text,
and everything it sends is cut down to plain letters here, so nothing anyone
wrote, drew or sent can get in."""

import datetime
import re
import secrets

from django.conf import settings
from django.db import IntegrityError, transaction
from django.urls import Resolver404, resolve
from django.utils import timezone

from accounts.consents import SESSION_KEY as CONSENT_SESSION_KEY

from .models import Problem, Step, Trail

KEPT = datetime.timedelta(days=30)
A_DAY = 200  # Steps per person; more is a stuck page, not a person.
AT_ONCE = 40
LETTERS = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"  # No 0, 1, I or O to mix up.

SCREENS = {
    "landing": "Front page", "start": "Three picks", "register": "Sign up", "login": "Sign in", "consent": "Agree",
    "password_reset": "Forgotten password", "password_reset_sent": "Forgotten password",
    "password_reset_confirm": "New password", "space": "Couple space", "spaces": "Your spaces",
    "space_page": "Pick a game", "space_us": "Us", "space_welcome": "Welcome", "space_three": "Three picks",
    "invitation_page": "Invitation", "invitation_welcome": "Invitation", "invitation_guess": "Three guesses",
    "shared": "Shared question", "shared_guess": "Shared question", "shared_down": "Shared question", "your_turn": "Your turn link",
    "share_link": "Send it to a friend", "modes": "Pick a game", "answers": "Saved answers", "daily": "Daily Question", "space_daily": "Daily Question",
    "space_daily_answer": "Daily Question", "space_daily_swap": "Daily Question", "space_daily_react": "Daily Question",
    "topics": "Topics", "moments": "Moments", "moment_photo": "Moments", "settings": "Settings",
    "space_settings": "Settings", "profile": "Settings", "download_my_data": "Settings", "delete_account": "Settings",
    "daily_push_settings": "Settings", "push_key": "Alerts", "push_subscribe": "Alerts", "push_unsubscribe": "Alerts",
    "notification_list": "Alerts", "notifications_read_all": "Alerts", "open_notification": "Alerts",
    "space_custom_questions": "Your own questions", "space_mode": "Pick a game", "privacy": "Privacy notice",
    "terms": "Terms", "password_check": "Chat",
}
# Not a step of anyone's: the page's own background calls.
BACKGROUND = {"space_here", "time_zone", "trail", "service_worker", "offline", "favicon", "dismiss_verification_banner"}
# Names of buttons that don't say enough by themselves.
BUTTONS = {
    "chat-fab": "Open the chat", "chat-send": "Send a message", "chat-close": "Close the chat", "chat-input": "Message box",
    "next-btn": "Next card", "reset-btn": "Start again", "flip-container": "Turn the card",
}
WENT_WRONG = {
    400: "The app refused it", 403: "Not allowed", 404: "Page not found", 413: "Too big to send",
    429: "Too many tries", 500: "The app broke", 502: "The server was away", 503: "The server was busy",
}


def _modes():
    from game.models import PLAY_MODES

    return dict(PLAY_MODES)


def screen_of(name, mode=None):
    if name == "play":
        return _modes().get(mode, "A game")
    return SCREENS.get(name, (name or "Another page").replace("_", " ").capitalize())[:40]


def screen_at(address):
    """The screen at a page's own address ("/s/.../play/?mode=truth")."""
    path, _, query = str(address or "").partition("?")
    try:
        name = resolve(path).url_name
    except Resolver404:
        return screen_of(None)
    found = re.search(r"(?:^|&)mode=([a-z_]{1,20})", query)
    return screen_of(name, found and found[1])


def phone_of(agent):
    agent = agent or ""
    for mark, name in (("iPhone", "iPhone"), ("iPad", "iPad"), ("Android", "Android"), ("Windows", "Windows"),
                       ("Macintosh", "Mac"), ("Linux", "Linux")):
        if mark in agent:
            return name
    return "Other"


def button(name):
    """A button's name in the code, as words: letters only, so a number that
    points at someone's own thing goes too."""
    name = str(name or "")[:60]
    if name in BUTTONS:
        return BUTTONS[name]
    words = re.sub(r"[^a-z]+", " ", re.sub(r"([a-z])([A-Z])", r"\1 \2", name).lower()).strip()
    words = re.sub(r"\b(btn|button|id|js)\b", "", words)
    return " ".join(words.split())[:60].capitalize() or "A button"


def place(value):
    """"play-seats.js:120 TypeError": where our own script broke. Nothing
    but a file of ours, a line and the kind of error gets through."""
    found = re.fullmatch(r"([a-z0-9-]{1,40}(?:\.js)?):(\d{1,5}) ([A-Za-z]{1,30})", str(value or ""))
    return f"The page broke at {found[1]} line {found[2]} ({found[3]})" if found else "The page broke"


def allowed(request):
    user = getattr(request, "user", None)
    return bool(user and user.is_authenticated
                and request.session.get(CONSENT_SESSION_KEY) == settings.POLICY_VERSION)


def trail_of(user):
    found = Trail.objects.filter(user=user).first()
    while found is None:
        code = "".join(secrets.choice(LETTERS) for _ in range(4))
        try:
            with transaction.atomic():
                found, _ = Trail.objects.get_or_create(user=user, defaults={"code": code})
        except IntegrityError:  # Someone else's code: another one.
            found = Trail.objects.filter(user=user).first()
    return found


def note(user, rows, agent="", home_screen=False, now=None):
    """Keep these steps: [(kind, screen, what, at)]."""
    now = now or timezone.now()
    trail = trail_of(user)
    room = A_DAY - Step.objects.filter(trail=trail, at__gte=now - datetime.timedelta(days=1)).count()
    rows = rows[:max(room, 0)]
    Step.objects.bulk_create([
        Step(trail=trail, kind=kind, screen=screen[:40], what=what[:80], at=at or now, phone=phone_of(agent),
             home_screen=home_screen) for kind, screen, what, at in rows])
    for kind, screen, what, at in rows:
        if kind in Step.STUCK:
            seen(kind, screen, what, at or now)


def seen(kind, screen, what, at):
    """A problem happened: it's new, or it came back after it was fixed."""
    problem, new = Problem.objects.get_or_create(kind=kind, screen=screen[:40], what=what[:80], defaults={"since": at})
    if not new and problem.state == Problem.FIXED and problem.fixed_at and at > problem.fixed_at:
        problem.state, problem.since, problem.fixed_at = Problem.NEW, at, None
        problem.save(update_fields=["state", "since", "fixed_at"])


def note_request(request, response, home_screen=False):
    """From the middleware: a page opened, something done, or refused."""
    match = getattr(request, "resolver_match", None)
    if match is None or match.url_name in BACKGROUND or not allowed(request):
        return
    screen, status = screen_of(match.url_name, request.GET.get("mode")), response.status_code
    if status >= 400:
        row = (Step.BROKEN, screen, WENT_WRONG.get(status, f"Error {status}"), None)
    elif request.method == "GET" and status == 200 and response.get("Content-Type", "").startswith("text/html"):
        row = (Step.OPENED, screen, "", None)
    else:
        return
    note(request.user, [row], request.headers.get("User-Agent"), home_screen)


def note_round(user, mode):
    """A round finished in a game: under a trail that's there already, so
    only for someone who has agreed."""
    trail = Trail.objects.filter(user=user).first() if user is not None else None
    if trail is not None:
        Step.objects.create(trail=trail, kind=Step.ROUND, screen=_modes().get(mode, "A game"), at=timezone.now())


def from_page(request, sent):
    """What the page's script handed in: {"page", "app", "steps": [{"k", "w",
    "ago"}]}. Anything odd is left out."""
    if not isinstance(sent, dict) or not isinstance(sent.get("steps"), list):
        return
    now, rows = timezone.now(), []
    screen = screen_at(sent.get("page"))
    for step in sent["steps"][:AT_ONCE]:
        if not isinstance(step, dict):
            continue
        ago = step.get("ago") if type(step.get("ago")) is int else 0
        at = now - datetime.timedelta(milliseconds=min(max(ago, 0), 3_600_000))
        kind = step.get("k")
        if kind == "tap":
            rows.append((Step.DID, screen, button(step.get("w")), at))
        elif kind == "taps":
            rows.append((Step.TAPS, screen, button(step.get("w")), at))
        elif kind == "error":
            rows.append((Step.BROKEN, screen, place(step.get("w")), at))
        elif kind == "lost":
            rows.append((Step.LOST, screen, "Dropped twice in a few minutes", at))
    if rows:
        note(request.user, rows, request.headers.get("User-Agent"), sent.get("app") is True, now)


def forget(now=None):
    """Nightly: steps older than 30 days, and problems nobody has met since."""
    before = (now or timezone.now()) - KEPT
    Step.objects.filter(at__lt=before).delete()
    for problem in Problem.objects.filter(since__lt=before).exclude(kind=Step.LEFT):
        if not Step.objects.filter(kind=problem.kind, screen=problem.screen, what=problem.what).exists():
            problem.delete()
