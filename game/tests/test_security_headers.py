import re
from html.parser import HTMLParser
from pathlib import Path

from django.conf import settings
from django.test import Client, SimpleTestCase, TestCase, override_settings

from chat.tests import make_couple, with_chat_key

from .utils import load_settings

CSP = "Content-Security-Policy"
CSP_REPORT_ONLY = "Content-Security-Policy-Report-Only"


def directives(header):
    """{"script-src": ["'self'", ...], ...} from a CSP header value."""
    parsed = {}
    for part in header.split(";"):
        words = part.split()
        if words:
            parsed[words[0]] = words[1:]
    return parsed


class PermissionsPolicyTests(SimpleTestCase):
    def test_every_page_turns_off_browser_features_the_app_never_uses(self):
        response = self.client.get("/")
        policy = response["Permissions-Policy"]
        for feature in ("camera", "microphone", "geolocation", "payment", "usb"):
            self.assertIn(f"{feature}=()", policy)

    def test_features_the_app_uses_stay_allowed(self):
        # Copying the invite link uses the clipboard; it must not be blocked.
        policy = self.client.get("/")["Permissions-Policy"]
        self.assertNotIn("clipboard-write=()", policy)


class ContentSecurityPolicyTests(SimpleTestCase):
    def test_report_only_by_default(self):
        response = self.client.get("/")
        self.assertIn(CSP_REPORT_ONLY, response)
        self.assertNotIn(CSP, response)

    @override_settings(CONTENT_SECURITY_POLICY_ENFORCE=True)
    def test_enforced_when_switched_on(self):
        response = self.client.get("/")
        self.assertIn(CSP, response)
        self.assertNotIn(CSP_REPORT_ONLY, response)

    def test_only_this_site_can_supply_scripts_styles_images_and_fonts(self):
        policy = directives(self.client.get("/")[CSP_REPORT_ONLY])
        self.assertEqual(policy["default-src"], ["'self'"])
        for name in ("script-src", "style-src", "img-src", "font-src"):
            self.assertEqual(policy[name][0], "'self'", name)
            self.assertFalse([s for s in policy[name] if s.startswith(("http", "*"))], name)

    def test_no_plugins_no_base_tag_tricks_no_framing_and_forms_post_here(self):
        policy = directives(self.client.get("/")[CSP_REPORT_ONLY])
        self.assertEqual(policy["object-src"], ["'none'"])
        self.assertEqual(policy["base-uri"], ["'self'"])
        self.assertEqual(policy["form-action"], ["'self'"])
        self.assertEqual(policy["frame-ancestors"], ["'none'"])

    def test_websockets_may_connect_to_this_host_only(self):
        policy = directives(self.client.get("/", HTTP_HOST="testserver")[CSP_REPORT_ONLY])
        self.assertEqual(policy["connect-src"], ["'self'", "ws://testserver"])

    def test_websockets_use_wss_over_https(self):
        policy = directives(self.client.get("/", secure=True)[CSP_REPORT_ONLY])
        self.assertEqual(policy["connect-src"], ["'self'", "wss://testserver"])

    def test_inline_scripts_need_the_pages_nonce_not_unsafe_inline(self):
        policy = directives(self.client.get("/")[CSP_REPORT_ONLY])
        self.assertNotIn("'unsafe-inline'", policy["script-src"])
        self.assertTrue([s for s in policy["script-src"] if re.fullmatch(r"'nonce-[A-Za-z0-9_-]{22,}'", s)])

    def test_every_response_gets_a_fresh_nonce(self):
        first = directives(self.client.get("/")[CSP_REPORT_ONLY])["script-src"]
        second = directives(self.client.get("/")[CSP_REPORT_ONLY])["script-src"]
        self.assertNotEqual(first, second)

    def test_static_files_get_the_headers_too(self):
        response = self.client.get("/service-worker.js")
        self.assertIn(CSP_REPORT_ONLY, response)
        self.assertIn("Permissions-Policy", response)


EXECUTABLE_SCRIPT_TYPES = {"", "text/javascript", "application/javascript", "module"}


class InlineCodeFinder(HTMLParser):
    """Collects inline <script> blocks that would run, and on*="" handlers."""

    def __init__(self):
        super().__init__()
        self.scripts = []  # the nonce attribute of each inline script (None if missing)
        self.handlers = []

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        self.handlers += [f"<{tag} {name}=...>" for name in attrs if name.startswith("on")]
        self.handlers += [f"<{tag} {name}=javascript:>" for name, value in attrs.items()
                          if (value or "").strip().lower().startswith("javascript:")]
        if tag == "script" and "src" not in attrs and (attrs.get("type") or "").lower() in EXECUTABLE_SCRIPT_TYPES:
            self.scripts.append(attrs.get("nonce"))


def inline_code(html):
    finder = InlineCodeFinder()
    finder.feed(html)
    return finder


def page_nonce(response):
    header = response.get(CSP) or response.get(CSP_REPORT_ONLY)
    nonces = [s[len("'nonce-"):-1] for s in directives(header)["script-src"] if s.startswith("'nonce-")]
    return nonces[0] if nonces else None


@with_chat_key
class RenderedPagesNonceTests(TestCase):
    """Every page's own inline scripts carry that response's nonce, and no
    page uses inline event handlers (a nonce can't cover those)."""

    def assert_inline_code_allowed(self, client, url):
        response = client.get(url, follow=True)
        self.assertEqual(response.status_code, 200, url)
        found = inline_code(response.content.decode())
        self.assertEqual(found.handlers, [], url)
        nonce = page_nonce(response)
        self.assertTrue(nonce, url)
        self.assertEqual(found.scripts, [nonce] * len(found.scripts), url)
        return len(found.scripts)

    def test_signed_out_pages(self):
        client = Client()
        for url in ("/", "/accounts/login/", "/accounts/register/", "/accounts/password/reset/",
                    "/privacy/", "/offline/"):
            with self.subTest(url=url):
                self.assert_inline_code_allowed(client, url)

    def test_signed_in_pages(self):
        couple, (ann, _ben) = make_couple("ann@example.com", "ben@example.com")
        client = Client()
        client.force_login(ann)
        space = f"/s/{couple.id}/"
        scripts = 0
        for url in ("/spaces/", space, space + "modes/", space + "play/?mode=truth", space + "play/?mode=questions",
                    space + "play/?mode=would", space + "play/?mode=emoji", space + "daily/", space + "answers/",
                    space + "settings/"):
            with self.subTest(url=url):
                scripts += self.assert_inline_code_allowed(client, url)
        self.assertGreater(scripts, 0)  # the check really saw inline scripts


class TemplateInlineCodeTests(SimpleTestCase):
    """The same rule for every template, so a new page can't forget it."""

    NONCE = 'nonce="{{ request.csp_nonce }}"'

    def templates(self):
        for app in ("accounts", "couples", "game", "play", "chat", "notifications", "insights"):
            yield from (Path(settings.BASE_DIR) / app).glob("templates/**/*.html")

    def test_inline_scripts_carry_the_nonce_and_there_are_no_inline_handlers(self):
        checked = 0
        for path in self.templates():
            source = path.read_text(encoding="utf-8")
            for tag in re.findall(r"<script\b[^>]*>", source):
                if "src=" in tag or re.search(r'type="application/(ld\+)?json"', tag):
                    continue
                checked += 1
                self.assertIn(self.NONCE, tag, f"{path.name}: {tag}")
            self.assertEqual(re.findall(r"\son[a-z]+=\"", source), [], path.name)
            self.assertNotIn("javascript:", source, path.name)
        self.assertGreater(checked, 10)


class ContentSecurityPolicySettingTests(SimpleTestCase):
    def test_enforcement_is_off_unless_the_environment_turns_it_on(self):
        self.assertEqual(load_settings({}, ["CONTENT_SECURITY_POLICY_ENFORCE"]),
                         {"CONTENT_SECURITY_POLICY_ENFORCE": False})
        self.assertEqual(
            load_settings({"CONTENT_SECURITY_POLICY_ENFORCE": "True"}, ["CONTENT_SECURITY_POLICY_ENFORCE"]),
            {"CONTENT_SECURITY_POLICY_ENFORCE": True},
        )
