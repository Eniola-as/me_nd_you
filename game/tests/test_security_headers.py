from django.test import SimpleTestCase, override_settings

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

    def test_static_files_get_the_headers_too(self):
        response = self.client.get("/service-worker.js")
        self.assertIn(CSP_REPORT_ONLY, response)
        self.assertIn("Permissions-Policy", response)


class ContentSecurityPolicySettingTests(SimpleTestCase):
    def test_enforcement_is_off_unless_the_environment_turns_it_on(self):
        self.assertEqual(load_settings({}, ["CONTENT_SECURITY_POLICY_ENFORCE"]),
                         {"CONTENT_SECURITY_POLICY_ENFORCE": False})
        self.assertEqual(
            load_settings({"CONTENT_SECURITY_POLICY_ENFORCE": "True"}, ["CONTENT_SECURITY_POLICY_ENFORCE"]),
            {"CONTENT_SECURITY_POLICY_ENFORCE": True},
        )
