"""Install and offline: the service worker is served from the site root so it
covers the whole app, every page registers it the same way, and the offline
page it falls back to is public and holds nothing personal. Its caching
rules are tested in tests/js/service-worker.test.js."""

import re
from pathlib import Path

from django.conf import settings
from django.contrib.auth import get_user_model
from django.test import Client, TestCase

from couples import services

PASSWORD = "a-long-passphrase-1"
REGISTER = 'navigator.serviceWorker.register("/service-worker.js", { scope: "/" })'
PUBLIC_PAGES = ["/", "/accounts/login/", "/accounts/register/", "/privacy/", "/offline/"]
MEMBER_PAGES = ["/space/", "/modes/", "/play/?mode=questions", "/settings/"]


def member_client():
    ann = get_user_model().objects.create_user(email="ann@example.com", password=PASSWORD,
                                               display_name="Annabel")
    services.create_couple(ann)
    client = Client()
    client.force_login(ann)
    return client


class ServiceWorkerTests(TestCase):
    def test_it_is_served_from_the_root_so_it_covers_every_page(self):
        response = Client().get("/service-worker.js")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["Content-Type"], "application/javascript")
        source = (Path(settings.BASE_DIR) / "static" / "service-worker.js").read_text(encoding="utf-8")
        self.assertEqual(response.content.decode(), source)

    def test_browsers_always_check_for_a_new_version(self):
        self.assertIn("no-cache", Client().get("/service-worker.js")["Cache-Control"])

    def test_every_page_registers_it_once_for_the_whole_site(self):
        member = member_client()
        for page in PUBLIC_PAGES + MEMBER_PAGES:
            with self.subTest(page):
                client = member if page in MEMBER_PAGES else Client()
                html = client.get(page, follow=True).content.decode()  # On to the space's own page.
                self.assertEqual(html.count(REGISTER), 1)
                self.assertNotIn("/static/service-worker.js", html)

    def test_the_manifest_starts_the_installed_app_at_the_root(self):
        import json

        manifest = json.loads((Path(settings.BASE_DIR) / "static" / "manifest.json").read_text(encoding="utf-8"))
        # ?src=pwa counts an open from the home screen (insights); the id
        # keeps installs made before it the same app.
        self.assertEqual((manifest["id"], manifest["start_url"], manifest["scope"], manifest["display"]),
                         ("/", "/?src=pwa", "/", "standalone"))


class IconTests(TestCase):
    """The logo (owner, 2026-11-26): favicon.svg is the main icon and
    favicon-32.png the fallback for browsers without SVG icons, on every
    page, from one shared include."""

    ICONS = Path(settings.BASE_DIR) / "static" / "icons"

    @staticmethod
    def png_size(path):
        header = path.read_bytes()[:24]
        assert header[:8] == b"\x89PNG\r\n\x1a\n", path
        return int.from_bytes(header[16:20], "big"), int.from_bytes(header[20:24], "big")

    def test_every_page_has_the_svg_icon_with_a_png_fallback(self):
        member = member_client()
        for page in PUBLIC_PAGES + MEMBER_PAGES:
            with self.subTest(page):
                client = member if page in MEMBER_PAGES else Client()
                html = client.get(page, follow=True).content.decode()
                svg = html.find('rel="icon" type="image/svg+xml"')
                png = html.find('rel="icon" type="image/png" sizes="32x32"')
                self.assertEqual(html.count('rel="icon"'), 2)
                self.assertIn("icons/favicon.svg", html)
                self.assertIn("icons/favicon-32.png", html)
                # Browsers that can show SVG take the later SVG link.
                self.assertTrue(0 < png < svg)
                self.assertEqual(html.count('rel="apple-touch-icon"'), 1)

    def test_the_icon_files_have_their_sizes(self):
        for name, size in [("icon-192-v2.png", 192), ("icon-512-v2.png", 512), ("icon-maskable-512-v2.png", 512),
                           ("icon-maskable-192-v2.png", 192), ("icon-monochrome-512-v2.png", 512),
                           ("apple-touch-icon-v2.png", 180), ("favicon-32.png", 32)]:
            self.assertEqual(self.png_size(self.ICONS / name), (size, size), name)
        self.assertTrue((self.ICONS / "favicon.ico").read_bytes().startswith(b"\x00\x00\x01\x00"))
        svg = (self.ICONS / "favicon.svg").read_text(encoding="utf-8")
        self.assertIn("<svg", svg)
        self.assertNotIn("<script", svg.lower())

    def test_the_manifest_uses_the_logo_plum(self):
        import json

        manifest = json.loads((Path(settings.BASE_DIR) / "static" / "manifest.json").read_text(encoding="utf-8"))
        self.assertEqual(manifest["theme_color"], "#25213D")
        self.assertEqual((manifest["name"], manifest["background_color"]), ("Me & You", "#0d0d0d"))

    def test_the_manifest_lists_every_app_icon_once(self):
        import json

        manifest = json.loads((Path(settings.BASE_DIR) / "static" / "manifest.json").read_text(encoding="utf-8"))
        icons = {(icon["src"], icon["sizes"], icon["purpose"]) for icon in manifest["icons"]}
        self.assertEqual(icons, {
            ("/static/icons/icon-192-v2.png", "192x192", "any"),
            ("/static/icons/icon-512-v2.png", "512x512", "any"),
            ("/static/icons/icon-maskable-192-v2.png", "192x192", "maskable"),
            ("/static/icons/icon-maskable-512-v2.png", "512x512", "maskable"),
            ("/static/icons/icon-monochrome-512-v2.png", "512x512", "monochrome"),
        })
        self.assertEqual(len(manifest["icons"]), 5)
        for icon in manifest["icons"]:
            self.assertTrue((Path(settings.BASE_DIR) / icon["src"].lstrip("/")).exists(), icon["src"])

    def test_installed_apps_pick_up_the_new_icons(self):
        source = (Path(settings.BASE_DIR) / "static" / "service-worker.js").read_text(encoding="utf-8")
        # v9: the cached manifest's new start address (?src=pwa, insights).
        self.assertIn('const CACHE_NAME = "me-and-you-v9";', source)

    def test_the_app_icons_have_new_names_so_phones_fetch_them_again(self):
        """Versioned names (owner, 2026-11-27): a phone that cached an old
        icon by its URL can't keep showing it."""
        old = ["icon-192.png", "icon-512.png", "icon-maskable-192.png", "icon-maskable-512.png",
               "icon-monochrome-512.png", "apple-touch-icon.png"]
        for name in old:
            self.assertFalse((self.ICONS / name).exists(), name)
        base = Path(settings.BASE_DIR)
        sources = [base / "static" / "manifest.json", base / "static" / "service-worker.js",
                   base / "accounts" / "templates" / "accounts" / "_icons.html",
                   base / "game" / "templates" / "game" / "offline.html"]
        for source in sources:
            text = source.read_text(encoding="utf-8")
            for name in old:
                self.assertNotIn(f"icons/{name}", text, (source.name, name))
        self.assertIn("icons/apple-touch-icon-v2", Client().get("/").content.decode())
        worker = (base / "static" / "service-worker.js").read_text(encoding="utf-8")
        self.assertIn('"/static/icons/icon-192-v2.png"', worker)


class SharePreviewTests(TestCase):
    """Link previews (owner, 2026-11-26) on the public pages only: a shared
    link shows the logo card, never anything from a member page."""

    SHARE_PAGES = ["/", "/accounts/login/", "/accounts/register/", "/privacy/"]
    TAGS = [
        '<meta property="og:title" content="Me &amp; You" />',
        '<meta property="og:description" content="Every connection deserves a little play." />',
        '<meta name="twitter:card" content="summary_large_image" />',
    ]

    def test_public_pages_have_the_preview_tags_once(self):
        for page in self.SHARE_PAGES:
            with self.subTest(page):
                html = Client().get(page).content.decode()
                for tag in self.TAGS:
                    self.assertEqual(html.count(tag), 1, tag)
                self.assertEqual(html.count('property="og:image"'), 1)

    def test_the_image_is_an_absolute_url_on_the_sites_own_address(self):
        with self.settings(SITE_URL="https://me-nd-you.onrender.com"):
            html = Client().get("/privacy/").content.decode()
        self.assertIn('<meta property="og:image" content="https://me-nd-you.onrender.com/static/'
                      'social/share-preview-1200x630', html)
        # From the configured address, never the request's Host header.
        self.assertNotIn("//testserver", html)
        image = Path(settings.BASE_DIR) / "static" / "social" / "share-preview-1200x630.png"
        self.assertEqual(IconTests.png_size(image), (1200, 630))

    def test_member_and_other_pages_have_none(self):
        member = member_client()
        for page in MEMBER_PAGES + ["/offline/"]:
            with self.subTest(page):
                client = member if page in MEMBER_PAGES else Client()
                html = client.get(page, follow=True).content.decode()
                self.assertNotIn('property="og:', html)
                self.assertNotIn("twitter:card", html)


class OfflinePageTests(TestCase):
    def test_it_is_public_and_says_what_works_offline(self):
        response = Client().get("/offline/")
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "You're offline")
        self.assertContains(response, "needs a connection")

    def test_it_is_the_same_for_everyone_and_holds_nothing_personal(self):
        # The service worker stores this page, so it must never contain
        # anything about whoever happened to load it.
        anonymous = Client().get("/offline/").content.decode()
        signed_in = member_client().get("/offline/").content.decode()
        # The Content-Security-Policy nonce is random per response, like the
        # CSRF token, and says nothing about who loaded the page.
        self.assertEqual(self.nonce_free(anonymous.replace(self.csrf(anonymous), "")),
                         self.nonce_free(signed_in.replace(self.csrf(signed_in), "")))
        for personal in ["Annabel", "ann@example.com", "csrfmiddlewaretoken", "chat-fab"]:
            self.assertNotIn(personal, signed_in)

    @staticmethod
    def nonce_free(html):
        return re.sub(r'nonce="[^"]+"', "", html)

    @staticmethod
    def csrf(html):
        marker = 'name="csrfmiddlewaretoken" value="'
        if marker not in html:
            return "\0"
        start = html.index(marker) + len(marker)
        return html[start:html.index('"', start)]

    def test_it_is_reachable_before_accepting_the_consents(self):
        from accounts.testing import without_auto_consent

        with without_auto_consent():
            bob = get_user_model().objects.create_user(email="bob@example.com", password=PASSWORD)
        client = Client()
        client.force_login(bob)
        self.assertEqual(client.get("/offline/").status_code, 200)
        self.assertEqual(client.get("/service-worker.js").status_code, 200)
