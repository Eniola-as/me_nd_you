"""Privacy policy and terms pages, the footer that links them, and the
self-hosted font (no page loads anything from Google)."""

import os
import re
import subprocess
import sys
from html import unescape
from pathlib import Path

from django.conf import settings
from django.contrib.auth import get_user_model
from django.test import Client, SimpleTestCase, TestCase, override_settings
from django.utils.html import strip_tags

from couples import services
from game.tests.test_settings import PRODUCTION_ENV
from game.tests.utils import SETTINGS_ENV_KEYS, load_settings

PASSWORD = "a-long-passphrase-1"
FONT_DIR = Path(settings.BASE_DIR) / "static" / "fonts"


def member_client():
    ann = get_user_model().objects.create_user(email="ann@example.com", password=PASSWORD)
    services.create_couple(ann)
    client = Client()
    client.force_login(ann)
    return client


PUBLIC_PAGES = ["/", "/accounts/login/", "/accounts/register/", "/accounts/password/reset/", "/privacy/"]
MEMBER_PAGES = ["/space/", "/modes/", "/play/?mode=questions", "/play/?mode=truth", "/accounts/profile/"]


@override_settings(PRIVACY_CONTACT_EMAIL="privacy@example.com")
class LegalPagesTests(TestCase):
    def test_the_beta_privacy_notice_is_public(self):
        response = Client().get("/privacy/")
        self.assertContains(response, "<h1>Beta Privacy Notice</h1>", html=True)
        self.assertContains(response, "Me &amp; You is in beta.")

    def test_it_covers_everything_a_beta_tester_needs_to_know(self):
        text = " ".join(strip_tags(Client().get("/privacy/").content.decode()).split())
        for heading in ["What we collect", "Who can see it", "Where it's processed", "How long we keep it",
                        "Your choices", "Beta limits", "Playing safely"]:
            self.assertIn(heading, text)
        self.assertIn("Adewale Saheed", text)
        self.assertIn("We reply within 30 days.", text)
        self.assertIn("Settings → \"Delete my account\"", text)
        self.assertIn("Never your email address.", text)
        self.assertIn("Either of you can skip a prompt or stop playing at any time.", text)
        self.assertIn("not relationship, medical or psychological advice.", text)
        self.assertIn("the web service is in Oregon, USA", text)
        self.assertIn("PostgreSQL database is on Neon, hosted on Amazon Web Services in Oregon, USA", text)
        self.assertIn("Neon's free plan, which doesn't expire. It has a 1 GB limit.", text)
        self.assertIn("6 hours of change history", text)
        self.assertIn("14-day log retention", text)
        self.assertIn("5 GB of bandwidth", text)
        self.assertIn("$0.15/GB", text)
        self.assertIn("Email delivery is disabled for this beta", text)
        self.assertIn("password recovery is unavailable", text.lower())

    def test_the_terms_are_public_short_version_first_with_no_open_notes(self):
        """The owner's own draft of October 2026, brought up to date and
        published on their word of 2026-12-24."""
        response = Client().get("/terms/")
        self.assertContains(response, "<h1>Terms of Use</h1>", html=True)
        text = " ".join(strip_tags(unescape(response.content.decode())).split())
        self.assertLess(text.index("The short version"), text.index("1. Who can use it"))
        for line in ["You must be 18 or older.", "Either of you can skip or stop at any time, for any reason.",
                     "Friends spaces never show any of it.", "to share an intimate picture of someone without their permission",
                     "Nothing here takes away a right that the law gives you.", "Write to privacy@example.com."]:
            self.assertIn(line, text)
        for note in ["[CHECK", "[DEPENDS ON", "₦"]:
            self.assertNotIn(note, text)
        self.assertNotIn("Notes for the owner", Client().get("/privacy/").content.decode())

    def test_the_notice_opens_with_a_short_version(self):
        text = " ".join(strip_tags(unescape(Client().get("/privacy/").content.decode())).split())
        start, end = text.index("The short version What we keep"), text.index("The full notice Me & You is in beta.")
        self.assertLess(end - start, 1800)
        for line in ["They never see your email.", "chat messages are end-to-end encrypted, so only the two of you can open them",
                     "but our server holds that key", "under a code instead of your name, for 30 days",
                     "anyone who opens it sees your name, and your three quick picks if you made them",
                     "no ads, no selling your data, no trackers", "it's the one that counts"]:
            self.assertIn(line, text[start:end])

    def test_the_two_cookies_it_names_are_the_only_ones_set(self):
        text = " ".join(strip_tags(unescape(Client().get("/privacy/").content.decode())).split())
        self.assertIn("Me & You sets two cookies, and it can't work without them:", text)
        client = member_client()
        for page in PUBLIC_PAGES + MEMBER_PAGES + ["/start/", "/invite/", "/settings/"]:
            client.get(page, follow=True)
        client.post("/accounts/verify/resend/", follow=True)  # Leaves a message for the next page.
        self.assertLessEqual(set(client.cookies), {"sessionid", "csrftoken"})
        self.assertIn("(sessionid)", text)
        self.assertIn("(csrftoken)", text)
        self.assertEqual((settings.SESSION_COOKIE_AGE, settings.CSRF_COOKIE_AGE), (14 * 86400, 364 * 86400))
        self.assertEqual(settings.MESSAGE_STORAGE, "django.contrib.messages.storage.session.SessionStorage")

    @override_settings(EMAIL_PROVIDER="brevo")
    def test_with_brevo_on_the_notice_says_what_it_gets(self):
        text = " ".join(strip_tags(unescape(Client().get("/privacy/").content.decode())).split())
        self.assertIn("are sent through Brevo, a French company that stores its data in the European Union. It gets your "
                      "email address and the email itself, never your answers, messages or photos.", text)
        for old in ["Email delivery is disabled", "password recovery is unavailable", "no email provider is configured",
                    "If an email provider is enabled later"]:
            self.assertNotIn(old, text)

    @override_settings(EMAIL_PROVIDER="gmail")
    def test_with_gmail_on_the_notice_says_what_google_gets_and_what_stays(self):
        text = " ".join(strip_tags(unescape(Client().get("/privacy/").content.decode())).split())
        for words in ["Account emails go out through our Gmail.",
                      "are sent from our own Gmail account, run by Google, in the USA and other countries. Google gets your "
                      "email address and the email itself, never your answers, messages or photos.",
                      "A copy stays in that account's Sent folder.",
                      "Emails we sent you: stay in our Gmail's Sent folder until we clear it."]:
            self.assertIn(words, text)
        for old in ["Brevo", "Email delivery is disabled", "no email provider is configured"]:
            self.assertNotIn(old, text)

    def test_the_comfort_setting_is_described_and_everyone_agrees_again(self):
        """Comfort levels (owner, 2026-11-26): the setting is collected, and
        with two people the level can reveal the partner's choice."""
        text = " ".join(strip_tags(Client().get("/privacy/").content.decode()).split())
        self.assertIn("In a couple space, also your comfort level (Sweet or Spicy) and the level chosen for each "
                      "custom question: you play at the lower of your two settings, so your partner can sometimes "
                      "tell which level you picked. Friends spaces always play at Sweet.", text)
        self.assertNotEqual(settings.POLICY_VERSION, "beta-2026-10-30-6")
        self.assertNotIn("draft", settings.POLICY_VERSION)

    def test_game_answers_include_typed_truths_and_everyone_agrees_again(self):
        """Truth answers and Done (owner-approved wording, 2026-11-27)."""
        text = " ".join(strip_tags(unescape(Client().get("/privacy/").content.decode())).split())
        for approved in [
            "Answers in games (Questions, Spicy Only, Mixed, and typed answers to truths), with their emoji "
            "reactions, are kept only until the card moves on (Next, the next draw, or a reset). We also keep "
            "whether each of you has seen the revealed answers and whether a dare or challenge was marked done.",
            "your answers (only after you've both answered) and your typed answers to truths, as soon as you "
            "send them,",
            # The encryption and retention lines changed again with saved answers (next test).
        ]:
            self.assertIn(approved, text)
        self.assertNotIn("Answers in Questions and Spicy Only", text)

    def test_saved_answers_are_described_and_everyone_agrees_again(self):
        """Saved answer history (owner-approved wording, 2026-11-27)."""
        text = " ".join(strip_tags(unescape(Client().get("/privacy/").content.decode())).split())
        for approved in [
            "a dare or challenge was marked done. If you both turn on \"Save our answers\", revealed Questions "
            "answers are kept too (see Saved answers).",
            # These two lines changed again with the Daily Question (2026-12-02, its own test below).
            "Saved answers: only if you both turn on \"Save our answers\": each saved card's text and level (from "
            "Questions or the Daily Question), both your answers with who wrote each, and the emoji reactions on "
            "them. Each of you can see whether the other has it on.",
            "your saved answers (if you both turned saving on), whether you've seen",
            "Saved answers, Daily Question answers and Moments are encrypted when stored, but this is not "
            "end-to-end encryption: "
            # The games in brackets grew with Who Knows Who Best (2026-12-13, WhoKnowsNoticeTests).
            "the server holds the key so it can deliver and show them. Answers in games before they're saved "
            "(including typed answers to truths, Emoji Decoder guesses,",
            "deleted when the card moves on or the game is reset unless you both save them,",
            "Saved answers: kept until either of you deletes them, or until the space is deleted. Deleting your "
            "account deletes your own saved answers and reactions.",
        ]:
            self.assertIn(approved, text)
        self.assertNotIn("draft", settings.POLICY_VERSION)

    def test_emoji_decoder_is_described_and_everyone_agrees_again(self):
        """Emoji Decoder and on-device settings (owner-approved wording,
        2026-11-29, items 1-5), in one version bump."""
        text = " ".join(strip_tags(unescape(Client().get("/privacy/").content.decode())).split())
        for approved in [
            # The best round's wording moved into the scoreboard (owner-approved, 2026-12-03).
            "In Emoji Decoder: the guesses you type, whether you asked for the hint, how you chose to play (Race "
            "or Team up), the hearts you put on a puzzle in round 3 and the scores.",
            # The scoreboard sentences (2026-12-03) now come between these two.
            "In Emoji Decoder they never see your typed guesses or your hint when you Race, only that you guessed "
            "or used a hint; when you Team up, they see both, because you're playing together.",
            "Your explicit questions choice is never shown to them, though they can tell once you've both turned "
            "it on. Never your email address.",
            # These three now also cover Who Knows Who Best and the home-screen card (2026-12-13,
            # WhoKnowsNoticeTests has them in full).
            "Answers in games before they're saved (including typed answers to truths, Emoji Decoder guesses,",
            "Emoji Decoder's until the puzzle moves on,",
            "None of these are ever written to the game's history.",
            "On your device only: whether vibration and game sounds are on, whether you've seen \"How to play\",",
        ]:
            with self.subTest(approved[:40]):
                self.assertIn(approved, text)
        self.assertNotIn("draft", settings.POLICY_VERSION)  # Superseded by later versions.

    def test_spaces_are_described_and_everyone_agrees_again(self):
        """Spaces (owner-approved wording, 2026-11-28), with the reply line
        queued since 2026-11-27."""
        text = " ".join(strip_tags(Client().get("/privacy/").content.decode()).split()).replace("&#x27;", "'")
        for approved in [
            "Your spaces: a couple space (at most one) and friends spaces (up to five), each shared by two people: "
            "who's in each and which kind it is, when you last opened each one (to open it again next time), "
            "invitation links (stored only as a fingerprint, and they expire), and the custom questions each of "
            "you adds, with who wrote each one (from the beta on).",
            "Chat: each space has its own. Your messages and reactions and, for a reply, which earlier message it "
            "answers; when you were last seen, and how far you've read (the other person sees this as \"Seen\" on "
            "their messages).",
            "The other person in each space (your partner, or your friend) sees, in that space only, your display "
            "name,",
            "Nobody in one of your spaces sees anything from your other spaces, not even whether you're online "
            "there.",
            "A closed space (if either of you leaves or deletes their account, or, for a couple space, one of you "
            "joins another couple space):",
            "It also closes every space you're in.",
            "Notifications: kept with the space they're about and deleted with it, or with your account.",
            "Settings → \"Download my data\"",
            "account-deletion and space-closure email notices are also not sent.",
        ]:
            with self.subTest(approved[:40]):
                self.assertIn(approved, text)
        self.assertNotIn("draft", settings.POLICY_VERSION)  # Superseded by later versions.

    def test_the_contact_email_and_policy_version_come_from_settings(self):
        response = Client().get("/privacy/")
        self.assertContains(response, "privacy@example.com")
        self.assertContains(response, settings.POLICY_VERSION)

    @override_settings(EMAIL_PROVIDER="postmark")
    def test_the_email_provider_is_named_from_settings(self):
        text = strip_tags(Client().get("/privacy/").content.decode())
        self.assertIn("Postmark", text)
        self.assertNotIn("email provider not chosen yet", text)

    @override_settings(EMAIL_PROVIDER="")
    def test_an_unconfigured_email_provider_is_disclosed_as_disabled(self):
        text = strip_tags(Client().get("/privacy/").content.decode())
        self.assertIn("no email provider is configured, so account email delivery is disabled", text)
        self.assertIn("Email contents are not sent or written to Render logs", text)
        self.assertNotIn("[CHECK", text)

    @override_settings(PRIVACY_CONTACT_EMAIL="")
    def test_an_unset_contact_email_is_shown_as_missing_not_blank(self):
        self.assertContains(Client().get("/privacy/"), "[contact email not set yet]")

    def test_a_draft_version_shows_a_draft_notice(self):
        with override_settings(POLICY_VERSION="draft-1"):
            self.assertContains(Client().get("/privacy/"), "Draft: under review")
        with override_settings(POLICY_VERSION="2026-11-01"):
            self.assertNotContains(Client().get("/privacy/"), "Draft: under review")

    def test_encryption_is_described_accurately(self):
        text = re.sub(r"<[^>]+>", "", Client().get("/privacy/").content.decode())
        # Only chat messages are (chat.keys); everything else says it isn't.
        self.assertIn("not end-to-end encryption", text)
        claims = re.findall(r"[^.]*end-to-end[^.]*\.", text)
        self.assertGreater(len(claims), 3)
        for claim in claims:
            self.assertTrue("not end-to-end" in claim or "messages" in claim.lower(), claim)
        # And what it can't do is said too.
        for limit in ["We can still see that a message was sent, when, by whom",
                      "Anyone who can sign in as you can read your chat",
                      "you still trust us to send you an honest app"]:
            self.assertIn(limit, text)



class FooterTests(TestCase):
    def test_every_page_links_to_the_privacy_notice_and_says_beta(self):
        member = member_client()
        for page in PUBLIC_PAGES + MEMBER_PAGES:
            with self.subTest(page):
                client = member if page in MEMBER_PAGES else Client()
                # follow: a second play mode redirects to the couple's mode (play.modes).
                html = client.get(page, follow=True).content.decode()
                footer = html[html.index('<footer class="site-footer"'):]
                self.assertIn('href="/privacy/"', footer)
                self.assertIn("Beta", footer)
                self.assertIn('href="/terms/"', footer)

    def test_the_landing_and_sign_up_pages_say_it_is_a_beta(self):
        for page in ["/", "/accounts/register/"]:
            with self.subTest(page):
                self.assertContains(Client().get(page), 'class="beta-label"')

    def test_sign_up_displays_the_play_safety_rules(self):
        response = Client().get("/accounts/register/")
        self.assertContains(response, "Adults 18+ only.")
        self.assertContains(response, "either of you can skip or stop at any time.")
        self.assertContains(response, "not relationship, medical or psychological advice.")
        self.assertContains(response, 'href="/privacy/#playing-safely"')


class SelfHostedFontTests(TestCase):
    def test_no_page_loads_anything_from_google(self):
        member = member_client()
        for page in PUBLIC_PAGES + MEMBER_PAGES:
            with self.subTest(page):
                client = member if page in MEMBER_PAGES else Client()
                # follow: a second play mode redirects to the couple's mode (play.modes).
                html = client.get(page, follow=True).content.decode()
                self.assertNotIn("fonts.googleapis.com", html)
                self.assertNotIn("fonts.gstatic.com", html)
                self.assertIn("/static/fonts/outfit-latin.woff2", html)

    def test_the_font_files_and_their_license_ship_with_the_app(self):
        for name in ["outfit-latin.woff2", "outfit-latin-ext.woff2"]:
            self.assertEqual((FONT_DIR / name).read_bytes()[:4], b"wOF2", name)
        license_text = (FONT_DIR / "OFL.txt").read_text(encoding="utf-8")
        self.assertIn("SIL OPEN FONT LICENSE Version 1.1", license_text)
        self.assertIn("The Outfit Project Authors", license_text)

    def test_nothing_in_the_templates_or_static_files_points_at_google_fonts(self):
        roots = [Path(settings.BASE_DIR) / d for d in ["accounts", "couples", "game", "chat", "static"]]
        hits = [str(p) for root in roots for p in root.rglob("*") if p.suffix in {".html", ".js", ".css", ".json"}
                and "fonts.g" in p.read_text(encoding="utf-8", errors="ignore")]
        self.assertEqual(hits, [])


class ContactEmailSettingTests(SimpleTestCase):
    def test_the_contact_email_comes_from_the_environment(self):
        values = load_settings({"PRIVACY_CONTACT_EMAIL": "hello@example.com"}, ["PRIVACY_CONTACT_EMAIL"])
        self.assertEqual(values["PRIVACY_CONTACT_EMAIL"], "hello@example.com")

    def test_a_deploy_check_refuses_while_it_is_unset(self):
        # An error since the deploy-safety change (accounts.E004; it was a warning).
        env = {k: v for k, v in os.environ.items() if k not in SETTINGS_ENV_KEYS}
        env.update({k: v for k, v in PRODUCTION_ENV.items() if k != "PRIVACY_CONTACT_EMAIL"})
        result = subprocess.run([sys.executable, "manage.py", "check", "--deploy"], cwd=settings.BASE_DIR,
                                env=env, capture_output=True, text=True)
        self.assertIn("accounts.E004", result.stdout + result.stderr)
        self.assertNotEqual(result.returncode, 0)

    def test_the_render_blueprint_takes_it_from_the_dashboard(self):
        render_yaml = (Path(settings.BASE_DIR) / "render.yaml").read_text()
        self.assertRegex(render_yaml, r"key: PRIVACY_CONTACT_EMAIL\s+sync: false")


@override_settings(PRIVACY_CONTACT_EMAIL="privacy@example.com")
class DailyQuestionNoticeTests(TestCase):
    """The Daily Question (owner-approved wording, 2026-12-02, draft revision 2
    with the owner's changes), in one version bump everyone agrees to."""

    def text(self):
        return " ".join(strip_tags(unescape(Client().get("/privacy/").content.decode())).split())

    def test_the_approved_lines(self):
        text = self.text()
        for approved in [
            "Daily Question: each space gets one question a day. Your answer, and the emoji reaction you give to "
            "the other person's answer. Your answer is encrypted when stored. We also keep which days you both "
            "answered (the date only, never the answers), to show \"Days connected\" and the last 7 days.",
            "Time zones: your time zone, taken from your browser, sets when your Daily Question notifications "
            "arrive. Each space also has a time zone, which sets when its day starts (4am there).",
            "If one of you changes it, the other gets a notice.",
            "For the Daily Question: whether you want reminders and at what hour, and when a Daily Question "
            "notification was sent to you (kept a week, so we never send more than two a day).",
            "your Daily Question answer and reaction (only after you've both answered), the days you both "
            "answered, the space's time zone,",
            "Saved answers, Daily Question answers and Moments are encrypted when stored",
            "Mozilla for Firefox, Microsoft for Edge on Windows)",
            "GitHub (Microsoft), USA: scheduled jobs on GitHub's servers call the app about once an hour, to send "
            "Daily Question reminders and to run cleanups such as deleting expired data. They send only a secret "
            "trigger, never any personal data, and get back only counts.",
            "(4am in the space's time zone, two days after it appears)",
            "Deleting them runs within about an hour while anyone is using the app; when nobody is using the app, "
            "it runs at the next scheduled cleanup, which on our current free hosting has taken up to 18 hours "
            "and isn't guaranteed. We'll state a firm limit here once we have a reliable scheduler.",
            "Daily Question notification records: kept for a week.",
            "Daily Question reminders: in Settings you can turn them off or choose the hour. At most two Daily "
            "Question notifications a day across all your spaces, never between 22:00 and 08:00 your time, and "
            "never what anyone wrote.",
        ]:
            with self.subTest(approved[:40]):
                self.assertIn(approved, text)

    def test_the_account_deletion_line_is_unchanged(self):
        self.assertIn("Cleanup runs when the app is active, so deletion may take longer if the beta is idle.",
                      self.text())

    def test_a_new_version_everyone_agrees_to(self):
        # Superseded by the explicit opt-in and scoreboard version (ExplicitScoreboardNoticeTests).
        self.assertNotEqual(settings.POLICY_VERSION, "beta-2026-12-02-1")

    def test_the_consent_screen_says_whats_new_when_the_notice_changed(self):
        from accounts.consents import CONSENT_KINDS
        from accounts.models import Consent
        from accounts.testing import without_auto_consent

        with without_auto_consent():
            ann = get_user_model().objects.create_user(email="ann@example.com", password=PASSWORD)
        for kind in CONSENT_KINDS:  # Agreed to the previous version.
            Consent.objects.create(user=ann, kind=kind, policy_version="beta-2026-11-29-1")
        client = Client()
        client.force_login(ann)
        html = " ".join(client.get("/accounts/consent/").content.decode().split())
        self.assertIn("We've updated our", html)  # Template text: apostrophes aren't escaped.
        self.assertIn(f"What's new: {settings.POLICY_WHATS_NEW}.", html)  # Each version's own line.


class ExplicitScoreboardNoticeTests(TestCase):
    """The explicit opt-in and the scoreboard (owner-approved wording,
    2026-12-03, me_nd_you_review/PRIVACY_DRAFT_EXPLICIT_SCOREBOARD.md), in
    one version bump and one re-consent."""

    def text(self):
        return " ".join(strip_tags(unescape(Client().get("/privacy/").content.decode())).split())

    def test_the_approved_wording(self):
        text = self.text()
        for approved in [
            "Friends spaces always play at Sweet. In a couple space, also whether you've turned on explicit "
            "questions. The other person isn't told your choice: explicit questions appear only if you both turn "
            "them on, so they can only tell once you both have.",
            # The scoreboard sentences now cover both games (2026-12-13, WhoKnowsNoticeTests).
            "In Emoji Decoder: the guesses you type, whether you asked for the hint, how you chose to play (Race "
            "or Team up), the hearts you put on a puzzle in round 3 and the scores.",
            "Nothing on a scoreboard is ever compared with other spaces, and we never send notifications about it.",
            "when you Team up, they see both, because you're playing together.",
            "You both see the same scoreboards for your space. Your explicit questions choice is never shown to "
            "them, though they can tell once you've both turned it on.",
            "the admin pages show account emails, names and dates. They don't show custom questions, chat, "
            "answers or your explicit questions choice.",
            "is kept until the space is deleted. It only ever adds up: nothing on it resets or expires.",
            "Your explicit questions choice: until you change it, or the space is deleted.",
        ]:
            with self.subTest(approved[:40]):
                self.assertIn(approved, text)
        self.assertNotIn("in Team up, also your best round in that space", text)  # Replaced.

    def test_one_new_version_everyone_agrees_to(self):
        # Superseded by the usage counts version (UsageCountsNoticeTests).
        self.assertNotEqual(settings.POLICY_VERSION, "beta-2026-12-04-1")


@override_settings(PRIVACY_CONTACT_EMAIL="privacy@example.com")
class UsageCountsNoticeTests(TestCase):
    """Usage counts for the private Insights pages (owner-approved wording,
    2026-12-11, Documents/insights-cp5-privacy-draft.md changes 1 to 4), in
    one version bump and one re-consent."""

    def text(self):
        return " ".join(strip_tags(unescape(Client().get("/privacy/").content.decode())).split())

    def test_what_we_collect_says_usage_is_counted_in_totals(self):
        self.assertIn(
            "Usage counts: We count how Me & You is used in total, for example how many people use it each day, "
            "how many pages are opened, how often the app is opened from the home screen, how often each game is "
            "played, and how many people who sign up go on to play with someone (and how soon), so we can keep "
            "it running and improve it. These are totals, and your IP address isn't recorded for this. To count active and returning users we note the days "
            "you used the app and keep that for 35 days. We also count which kind of link brought visitors here "
            "(for example a link shared on TikTok or WhatsApp) and how many of them sign up. Nothing you write is "
            "ever counted or read for this, and we use no third-party analytics or advertising trackers.",
            self.text())

    def test_no_third_party_analytics_rather_than_no_analytics(self):
        text = self.text()
        self.assertIn("We don't show ads, sell your data, or use third-party analytics or tracking tools. Fonts "
                      "are served by the app itself, so no third party sees your visit.", text)
        self.assertNotIn("or use analytics or tracking tools", text)  # Replaced: we count usage now.

    def test_how_long_usage_counts_are_kept(self):
        self.assertIn(
            "Usage counts: the days you used the app are kept for 35 days, and deleted when you delete your "
            "account. The totals contain nothing about you and are kept for 2 years. Cleanup runs when the app "
            "is in use, so deletion may run up to a day later when nobody is using the app.",
            self.text())

    def test_one_new_version_everyone_agrees_to(self):
        # Superseded by the Who Knows Who Best version (WhoKnowsNoticeTests).
        self.assertNotEqual(settings.POLICY_VERSION, "beta-2026-12-11-1")


@override_settings(PRIVACY_CONTACT_EMAIL="privacy@example.com")
class WhoKnowsNoticeTests(TestCase):
    """Who Knows Who Best, its Daily-answer switch, and the add-to-home-screen
    card's counts on the device (owner-approved wording, 2026-12-13), and the
    hearts of round 3 (2026-12-24, a draft for the owner), in one version
    bump and one re-consent."""

    def text(self):
        return " ".join(strip_tags(unescape(Client().get("/privacy/").content.decode())).split())

    def test_what_we_collect_in_games_and_the_scoreboards(self):
        self.assertIn(
            "In Emoji Decoder: the guesses you type, whether you asked for the hint, how you chose to play (Race "
            "or Team up), the hearts you put on a puzzle in round 3 and the scores. In Who Knows Who Best: the "
            "options you pick about yourself, your guesses and predictions about the other person, your rankings, "
            "the hearts you put on a guess in round 3, how you chose to play and the scores; for a question from a "
            "saved Daily answer, the guess the other person typed and whether the person it's about tapped Got it "
            "or Not quite. For each space and each of these two games, we also keep a scoreboard: your best Team "
            "up round, your best Team up round 3 (kept apart, because hearts can take it higher), how many puzzles you've solved (Emoji Decoder) or questions at least one of you got right "
            "(Who Knows Who Best), in either style, the badges you've earned, and your Race record (how many "
            "games each of you has won, and ties). Your title (such as \"Code Crackers\" or \"Mind Readers\") comes "
            "from that number; it isn't stored separately. Nothing on a scoreboard is ever compared with other "
            "spaces, and we never send notifications about it.",
            self.text())

    def test_saved_daily_answers_in_the_game(self):
        self.assertIn(
            "Each of you can see whether the other has it on. Each of you can also turn on \"Use my saved Daily "
            "answers in Who Knows Who Best\". Then the game can ask the other person about your own saved Daily "
            "Question answers: only in that space, only answers you've both already seen, and only short ones (3 "
            "to 60 characters). It's off until you turn it on, and the other person can see whether it's on.",
            self.text())

    def test_who_can_see_it(self):
        text = self.text()
        self.assertIn(
            "when you Team up, they see both, because you're playing together. In Who Knows Who Best they see "
            "your pick or guess for a question only once you've both sent yours (for a saved Daily answer, once "
            "the guess is in), never before. In Race, and always in Who Knows Who Best, they see how many hearts "
            "you put on something only once it's revealed; in Emoji Decoder's Team up you share the hearts, so "
            "you both see them. You both see the same scoreboards for your space.", text)
        self.assertIn(
            "Answers in games before they're saved (including typed answers to truths, Emoji Decoder guesses, and "
            "Who Knows Who Best picks and guesses, along with the copy of a saved Daily answer while the game asks "
            "about it), and custom questions, are not encrypted.", text)

    def test_how_long_we_keep_it(self):
        text = self.text()
        self.assertIn(
            "Emoji Decoder guesses and Who Knows Who Best picks and guesses: kept only while you play: Emoji "
            "Decoder's until the puzzle moves on, Who Knows Who Best's until the next round starts. The last round "
            "of a Who Knows Who Best game stays on its end screen until you start a new game. Your picks and "
            "guesses are also deleted when a new game starts, when you reset or switch games, and when the space "
            "closes. The hearts you put on each question or puzzle stay with that round's results until the next "
            "round or a new game starts, or you reset. None of these are ever written to the game's history. A saved Daily answer the game asks about is "
            "copied into the game only for that question's round, and is taken out at once if it's deleted, or "
            "if saving or the switch is turned off. Each scoreboard (best Team up rounds, puzzles solved or "
            "questions got right, badges and Race record) is kept until the space is deleted. It only ever adds "
            "up: nothing on it resets or expires.", text)
        self.assertNotIn("Your space's scoreboard (best Team up round, puzzles solved,", text)  # Replaced.

    def test_your_choices_and_the_device(self):
        text = self.text()
        self.assertIn(
            "Saved Daily answers in Who Knows Who Best: in the space's Settings, while \"Save our answers\" is on. "
            "\"Download my data\" includes your choice.", text)
        self.assertIn(
            "On your device only: whether vibration and game sounds are on, whether you've seen \"How to play\", "
            "and, for the add-to-home-screen card, how many cards and rounds you've played and when you tapped "
            "\"Not now\". Your phone's private chat key is there too. These stay in your browser and are never sent to us.", text)

    def test_one_new_version_everyone_agrees_to(self):
        self.assertEqual(settings.POLICY_VERSION, "beta-2026-12-26-1")  # The day it ships: re-date if later.
        self.assertEqual(settings.POLICY_WHATS_NEW,
                         "links you can send from a game, which let anyone who has one try a question of ours or, only "
                         "if you choose to share it, see a drawing you made, for 30 days. If you last agreed before 26 "
                         "December, also: a short version at the top of the privacy notice, terms of use, emails to reset a forgotten "
                         "password (once switched on, sent from our Gmail, by Google), a line on our two cookies, chat messages "
                         "that are end-to-end encrypted, so that only the two of you can open them, and a note of which "
                         "screens and buttons you use, under a code and never what you write, so we can fix problems. If you last "
                         "agreed before 24 December, also: a new game, Who Knows Who Best, which can use your saved Daily answers only if you turn "
                         "that on, hearts you can put on a guess in the last round of both guessing games, three games "
                         "that keep what you write or draw until the game ends (Same Wavelength, Two Truths and a Lie, and "
                         "the drawing game), Moments for wins, thank-yous, photos and dates, three quick picks that anyone with "
                         "your invitation link can guess, and telling us privately what you like to talk about")
