import hmac
import json
import logging
from functools import wraps

from django.conf import settings
from django.contrib import messages
from django.contrib.auth import get_user_model, login, logout
from django.contrib.auth.decorators import login_required
from django.contrib.auth.forms import SetPasswordForm
from django.contrib.auth.tokens import default_token_generator
from django.contrib.auth.views import LoginView, PasswordResetDoneView, PasswordResetView
from django.core.exceptions import NON_FIELD_ERRORS, ValidationError
from django.core.cache import cache
from django.db import transaction
from django.http import Http404, HttpResponse, JsonResponse
from django.shortcuts import redirect, render
from django.utils import timezone
from django.utils.http import url_has_allowed_host_and_scheme, urlsafe_base64_decode
from django.views.decorators.csrf import csrf_exempt, ensure_csrf_cookie
from django.views.decorators.http import require_http_methods, require_POST

from rest_framework.throttling import UserRateThrottle

from insights import counting as insight_counting
from insights import sources as insight_sources

from couples import starter
from couples.access import space_member_required
from couples.notices import send_closure_notices

from . import deletion, emails, limits
from .checks import PURGE_TOKEN_MIN_LENGTH
from .consents import missing_consents, record_consents
from .export import export_for
from .legal import email_provider_name
from .limits import ClientRateThrottle, EveryoneThrottle
from .forms import (
    ConsentForm,
    EmailAuthenticationForm,
    ProfileForm,
    RegistrationForm,
    ResetRequestForm,
    ticked_consents,
)
from .sessions import sign_out_everywhere

logger = logging.getLogger(__name__)

# Session flag: the verification banner was dismissed. Signing in starts a
# new session, so it comes back on the next sign-in.
BANNER_DISMISSED = "verify_banner_dismissed"


def rate_limited(scope):
    """Limit POSTs to a view per client address (rates in settings), using
    the same throttle as the API. Counts are per process (in-memory cache)."""

    throttle_class = type(f"{scope.title()}Throttle", (ClientRateThrottle,), {"scope": scope})
    hashes_password = scope in ("account_login", "account_register")

    def decorator(view):
        @wraps(view)
        def wrapped(request, *args, **kwargs):
            if request.method == "POST" and not (
                throttle_class().allow_request(request, None)
                and (not hashes_password or EveryoneThrottle().allow_request(request, None))
            ):
                return render(request, "accounts/too_many.html", status=429)
            return view(request, *args, **kwargs)

        return wrapped

    return decorator


def _next_url(request, default="/space/"):
    candidate = request.POST.get("next") or request.GET.get("next")
    if candidate and url_has_allowed_host_and_scheme(
        candidate, allowed_hosts={request.get_host()}, require_https=request.is_secure()
    ):
        return candidate
    return default


@rate_limited("account_register")
@require_http_methods(["GET", "POST"])
def register(request):
    if request.user.is_authenticated:
        return redirect("/space/")
    form = RegistrationForm(request.POST or None)
    if request.method == "POST":
        # A source carried from a ?ref= visit (insights.sources): in the
        # form only, never stored with the account.
        request.visit_source = insight_sources.normalize(request.POST["from"]) if "from" in request.POST else None
    if request.method == "POST" and form.is_valid():
        with transaction.atomic():
            user = form.save()
            record_consents(user, ticked_consents(form))
        insight_counting.count_signup(request.visit_source)
        login(request, user)  # Starts a fresh session (new session key).
        emails.send_verification_email(request, user)  # A failure doesn't stop sign-up.
        from couples.views import begin_from_picks  # It imports this module.

        # From the three picks (/start/): straight to their new space.
        return redirect(begin_from_picks(request) or _next_url(request))
    if form.existing_user is not None:
        emails.send_signup_alert(request, form.existing_user)
    return render(request, "accounts/register.html", {
        "form": form, "next": _next_url(request), "email_enabled": settings.EMAIL_ENABLED,
        # Three quick picks waiting to be saved (/start/, couples.starter).
        "made": bool(starter.made(request.session)) and not request.session.get("pending_invite"),
    })


@login_required
@rate_limited("account_profile")
@require_http_methods(["GET", "POST"])
def profile(request):
    """Your name. The profile page is now part of Settings (owner,
    2026-11-27): visiting it goes there, and its form still posts here."""
    if request.method == "GET":
        return redirect("/settings/")  # Browsers keep #download and #delete.
    form = ProfileForm(request.POST, instance=request.user)
    if form.is_valid():
        form.save()
        messages.success(request, "Your name is updated.")
        return redirect("/settings/")
    return _render_profile(request, form)


@login_required
@rate_limited("account_profile")
@require_POST
def time_zone(request):
    """Pages send the browser's time zone here while it isn't known (204);
    Settings sends a chosen one with set=1 (then back to Settings)."""
    from . import time_zones

    if request.POST.get("set") != "1":
        try:
            time_zones.capture(request.user, request.POST.get("zone"))
        except time_zones.ZoneError:
            return HttpResponse(status=400)
        return HttpResponse(status=204)
    try:
        time_zones.set_own(request.user, request.POST.get("zone"))
        messages.success(request, "Saved.")
    except time_zones.ZoneError as error:
        messages.error(request, str(error))
    return redirect(_next_url(request, default="/settings/"))


@login_required
@require_http_methods(["GET"])
def settings_page(request):
    """/settings/: the Settings of the space opened last; without a space,
    the account's settings only."""
    from couples.access import landing_space, space_url

    landing = landing_space(request.user)
    if landing is not None:
        return redirect(space_url(landing, "settings/"))
    return _render_profile(request)


@space_member_required
@require_http_methods(["GET"])
def space_settings_page(request):
    """/s/<id>/settings/: Settings, with this space's Game and Danger zone."""
    return _render_profile(request, space=request.membership)


def _render_profile(request, form=None, space=None, **extra):
    """The Settings page: Game, Notifications, Account, Privacy & data and
    Danger zone. Game and leaving are for one space (its membership, `space`)
    and their forms post to that space's page, then come back here; without
    one, only the account's settings show."""
    from couples import services as couples
    from game.levels import suggest
    from play import comfort, days, history, modes, who_knows_daily

    user = request.user
    membership = space
    couple = membership.couple if membership else None
    partner = couples.partner_in(user, couple)
    day_zone = days.space_zone(couple) if couple else None
    from play.daily_push import HOURS

    return render(request, "accounts/settings.html", {
        "daily_push_hours": list(HOURS),
        "contact_email": settings.PRIVACY_CONTACT_EMAIL,
        "time_zones": days.zone_choices(),
        "day_zone": day_zone,
        "day_zone_label": days.zone_label(day_zone) if couple else None,
        "form": form or ProfileForm(instance=user),
        "consents": user.consents.order_by("given_at", "pk"),
        "email_enabled": settings.EMAIL_ENABLED,
        "membership": membership,
        "partner": partner,
        "partner_name": partner.name_in(couple) if partner else None,
        "review_questions": [(q, suggest(q.text)) for q in comfort.reviewable_questions(user, couple)],
        "save_answers": history.choices(user, couple),
        # "Use my saved Daily answers in Who Knows Who Best": shown only while saving is on for both.
        "daily_in_quiz": who_knows_daily.choices(user, couple) if couple and history.saving_on(couple.pk) else None,
        **modes.page_context(user, couple),
        **extra,
    })


@login_required
@rate_limited("account_profile")
@require_POST
def delete_account(request):
    """Close the account now; it's purged after 7 days unless its owner
    signs in again before then (accounts.deletion)."""
    if request.POST.get("confirm") != "yes":
        return _render_profile(request, delete_error="Tick the box to confirm.")
    if not request.user.check_password(request.POST.get("password", "")):
        return _render_profile(request, delete_error="That password isn't right.")
    user = request.user
    closed = deletion.request_deletion(user)
    for couple in closed:
        send_closure_notices(request, couple)
    if settings.EMAIL_ENABLED:
        try:
            emails.send_account_email(user, "account_deletion", {
                "date": deletion.deletion_date(user),
                "link": request.build_absolute_uri("/accounts/login/"),
                "contact_email": settings.PRIVACY_CONTACT_EMAIL,
                "closed_couple": bool(closed),
                "closed_count": len(closed),
                "closed_friends": all(space.kind == "friends" for space in closed),
            })
        except Exception:
            logger.exception("Could not send an account deletion email.")
    logout(request)
    return redirect("/accounts/deleted/")


@require_http_methods(["GET"])
def account_deleted(request):
    return render(request, "accounts/deleted.html")


class DataExportThrottle(UserRateThrottle):
    """Per account, not per address (rate in settings)."""

    scope = "account_data_export"


@login_required
@require_POST
def download_my_data(request):
    """The user's data as a JSON file, after confirming the password. Every
    attempt counts toward the limit, wrong passwords included."""
    if not DataExportThrottle().allow_request(request, None):
        return HttpResponse("You can download your data 3 times an hour. Please try again later.", status=429)
    if not request.user.check_password(request.POST.get("password", "")):
        return _render_profile(request, export_error="That password isn't right.")
    body = json.dumps(export_for(request.user), ensure_ascii=False, indent=2)
    response = HttpResponse(body, content_type="application/json")
    filename = f"me-and-you-data-{timezone.localdate():%Y-%m-%d}.json"
    response["Content-Disposition"] = f'attachment; filename="{filename}"'
    response["Cache-Control"] = "no-store"
    return response


@login_required
@rate_limited("account_login")
@require_POST
def password_check(request):
    """Is this your password? Asked by the chat before it locks your backup
    with it (static/js/chat-keys.js). Counts toward the sign-in limit."""
    right = request.user.check_password(request.POST.get("password", ""))
    return JsonResponse({"right": right}, status=200 if right else 400)


@login_required
@require_http_methods(["GET", "POST"])
def consent(request):
    """Existing accounts (and everyone after a policy change) accept the
    missing consents here before using the app."""
    missing = missing_consents(request.user)
    next_url = _next_url(request)
    if not missing:
        return redirect(next_url)
    form = ConsentForm(request.POST or None, missing=missing)
    if request.method == "POST" and form.is_valid():
        record_consents(request.user, ticked_consents(form))
        return redirect(next_url)
    return render(request, "accounts/consent.html", {
        "form": form, "next": next_url,
        "is_update": request.user.consents.exists(),
        "whats_new": settings.POLICY_WHATS_NEW,
    })


@require_http_methods(["GET"])
def privacy_notice(request):
    """The beta privacy notice (public)."""
    return _legal_page(request, "accounts/privacy.html")


@require_http_methods(["GET"])
def terms_of_use(request):
    """The terms of use (public since 2026-12-24)."""
    return _legal_page(request, "accounts/terms.html")


def _legal_page(request, template):
    return render(request, template, {
        "contact_email": settings.PRIVACY_CONTACT_EMAIL or "[contact email not set yet]",
        "policy_version": settings.POLICY_VERSION,
        "is_draft": "draft" in settings.POLICY_VERSION.lower(),
        "email_provider": email_provider_name(),
    })


class EmailLoginView(LoginView):
    template_name = "accounts/login.html"
    authentication_form = EmailAuthenticationForm
    redirect_authenticated_user = True

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["email_enabled"] = settings.EMAIL_ENABLED
        return context

    def form_invalid(self, form):
        # A wrong email or password may be an account from before the beta
        # database was reset (owner, 2026-11-29).
        beta_reset_hint = settings.DATABASE_RESET_NOTICE and form.has_error(NON_FIELD_ERRORS, "invalid_login")
        return self.render_to_response(self.get_context_data(form=form, beta_reset_hint=beta_reset_hint))

    def form_valid(self, form):
        response = super().form_valid(form)
        if form.restored:
            messages.success(self.request, "Welcome back. Your account deletion is cancelled.")
        return response


sign_in = rate_limited("account_login")(EmailLoginView.as_view())


@ensure_csrf_cookie
@rate_limited("account_verify_email")
@require_http_methods(["GET", "POST"])
def verify_email(request):
    """Verification links look like /accounts/verify/#<token>. Browsers never
    send the part after "#"; this page reads it and posts it back. Works
    without signing in, and doesn't sign anyone in."""
    if not settings.EMAIL_ENABLED:
        return render(request, "accounts/verify_email.html", {"state": "disabled"})
    if request.method == "GET":
        return render(request, "accounts/verify_email.html", {"state": "pending"})
    user = emails.user_for_verification_token(request.POST.get("token", ""))
    if user is not None:
        emails.mark_verified(user)
    return render(request, "accounts/verify_email.html", {"state": "verified" if user else "invalid"})


RESEND_MESSAGES = {
    emails.SENT: (messages.SUCCESS, "We've sent a new link to {email}. It works for 3 days."),
    emails.COOLDOWN: (messages.INFO, "We just sent you a link. Check your inbox, or try again in a couple of minutes."),
    emails.ALREADY_VERIFIED: (messages.INFO, "Your email is already verified."),
    emails.FAILED: (messages.ERROR, "We couldn't send the email just now. Please try again later."),
    emails.DISABLED: (messages.WARNING, "Email delivery is disabled until an email provider is configured."),
}


@login_required
@rate_limited("account_verify_email")
@require_POST
def resend_verification(request):
    level, text = RESEND_MESSAGES[emails.send_verification_email(request, request.user)]
    messages.add_message(request, level, text.format(email=request.user.email))
    return redirect(_next_url(request))


@login_required
@require_POST
def dismiss_verification_banner(request):
    request.session[BANNER_DISMISSED] = True
    return redirect(_next_url(request))


_password_reset_view = rate_limited("account_password_reset")(PasswordResetView.as_view(
    form_class=ResetRequestForm,
    template_name="accounts/password_reset.html",
    success_url="/accounts/password/reset/sent/",
))


def password_reset(request):
    if not settings.EMAIL_ENABLED:
        return render(request, "accounts/password_reset_unavailable.html")
    return _password_reset_view(request)


def password_reset_sent(request):
    if not settings.EMAIL_ENABLED:
        return render(request, "accounts/password_reset_unavailable.html")
    return PasswordResetDoneView.as_view(template_name="accounts/password_reset_sent.html")(request)

# Session key holding "<uid>.<token>" between opening the link and choosing
# the new password, so the token isn't put back into the page.
RESET_TOKEN = "password_reset_token"


def _user_for_reset_token(token):
    """The user a valid "<uid>.<token>" reset token belongs to, or None.
    Django's tokens expire after PASSWORD_RESET_TIMEOUT and stop working
    once the password (or last sign-in) changes."""
    if not token or len(token) > 200:
        return None
    uidb64, _, key = token.partition(".")
    User = get_user_model()
    try:
        user = User.objects.get(pk=urlsafe_base64_decode(uidb64).decode())
    except (ValueError, TypeError, OverflowError, ValidationError, User.DoesNotExist):
        return None
    return user if default_token_generator.check_token(user, key) else None


@ensure_csrf_cookie
@rate_limited("account_password_reset")
@require_http_methods(["GET", "POST"])
def password_reset_confirm(request):
    """Reset links look like /accounts/password/reset/confirm/#<uid>.<token>.
    This page reads the part after "#" and posts it; a valid token is kept
    in the session while the new password is chosen."""
    template = "accounts/password_reset_confirm.html"
    if not settings.EMAIL_ENABLED:
        return render(request, "accounts/password_reset_unavailable.html")
    if request.method == "GET":
        return render(request, template, {"state": "pending"})
    if "token" in request.POST:
        token = request.POST["token"]
        user = _user_for_reset_token(token)
        if user is None:
            return render(request, template, {"state": "invalid"})
        request.session[RESET_TOKEN] = token
        return render(request, template, {"state": "choose", "form": SetPasswordForm(user)})

    user = _user_for_reset_token(request.session.get(RESET_TOKEN))
    if user is None:
        return render(request, template, {"state": "invalid"})
    form = SetPasswordForm(user, request.POST)
    if not form.is_valid():
        return render(request, template, {"state": "choose", "form": form})
    with transaction.atomic():
        form.save()
        emails.mark_verified(user)  # The link proved they read this inbox.
        logout(request)  # This browser too; also drops the stored token.
        sign_out_everywhere(user)
    messages.success(request, "Your password is changed. Sign in with it here, or open Me & You from your home screen and sign in there.")
    return redirect("/accounts/login/")


PURGE_TRIGGER_COOLDOWN = 10 * 60  # Seconds between real runs.
PURGE_TRIGGER_LAST_RUN = "accounts:purge-trigger:last-run"


class PurgeTriggerThrottle(ClientRateThrottle):
    """5 attempts a minute. Per real client once TRUSTED_PROXY_COUNT is
    verified; until then every request arrives from Render's proxy, so all
    clients honestly share one limit instead of a fakeable per-header one."""

    scope = "purge_trigger"

    def get_ident(self, request):
        if settings.TRUSTED_PROXY_COUNT is None:
            return "all-clients"
        return super().get_ident(request)


def _purge_token_matches(request):
    expected = settings.PURGE_TOKEN
    if len(expected) < PURGE_TOKEN_MIN_LENGTH:
        return False  # Disabled (deploy checks W005/W006).
    header = request.headers.get("Authorization", "")
    if not header.startswith("Bearer "):
        return False
    return hmac.compare_digest(header[len("Bearer "):].encode(), expected.encode())


@csrf_exempt  # Called by a scheduled job with a bearer token, never a browser.
@require_POST
def purge_trigger(request):
    """The daily purge (a GitHub Actions schedule, docs/DEPLOYMENT.md): runs
    accounts.deletion.purge_due at most once every 10 minutes and answers
    with counts only. Anything without the right token is a 404."""
    if not PurgeTriggerThrottle().allow_request(request, None):
        return JsonResponse({"detail": "Too many attempts."}, status=429)
    if not _purge_token_matches(request):
        logger.warning("Purge trigger refused: missing or wrong token.")
        raise Http404
    if not cache.add(PURGE_TRIGGER_LAST_RUN, True, PURGE_TRIGGER_COOLDOWN):
        return JsonResponse({"skipped": "ran less than 10 minutes ago"})
    try:
        result = deletion.purge_due()
    except Exception:
        cache.delete(PURGE_TRIGGER_LAST_RUN)  # Let the job's retry run it again.
        raise
    deletion.run_insights_job()
    logger.info("Purge trigger ran: %s account(s), %s closed couple space(s).",
                result["accounts"], result["couple_spaces"])
    return JsonResponse(result)


class DailyTriggerThrottle(PurgeTriggerThrottle):
    scope = "daily_trigger"


@csrf_exempt  # Called by a scheduled job with a bearer token, never a browser.
@require_POST
def daily_trigger(request):
    """The Daily Question's hourly job (play.daily_push; GitHub Actions at :23,
    .github/workflows/daily-question.yml), with the purge token. Safe to run
    late or twice. Answers with counts only, and how late the run is, to
    measure GitHub's schedule. Anything without the right token is a 404."""
    from play import daily_push

    if not DailyTriggerThrottle().allow_request(request, None):
        return JsonResponse({"detail": "Too many attempts."}, status=429)
    if not _purge_token_matches(request):
        logger.warning("Daily trigger refused: missing or wrong token.")
        raise Http404
    now = timezone.now()
    result = daily_push.run_now(now=now)
    if result is None:  # Started by app traffic a moment ago; it does the same work.
        return JsonResponse({"skipped": "a run is in progress"})
    result["late_minutes"] = daily_push.late_minutes(now)
    logger.info("Daily trigger ran %s min after its slot: %s", result["late_minutes"], result)
    return JsonResponse(result)


@login_required
@rate_limited("account_profile")
@require_POST
def daily_push_settings(request):
    """Daily Question pushes on or off, and the reminder hour (Settings)."""
    from play.daily_push import HOURS

    user = request.user
    hour = request.POST.get("hour", "")
    if not hour.isdigit() or int(hour) not in HOURS:
        messages.error(request, "Choose an hour between 08:00 and 21:00.")
        return redirect(_next_url(request, default="/settings/"))
    user.daily_push = request.POST.get("daily_push") == "on"
    user.daily_push_hour = int(hour)
    user.save(update_fields=["daily_push", "daily_push_hour"])
    messages.success(request, "Saved.")
    return redirect(_next_url(request, default="/settings/"))
