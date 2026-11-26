import os
import re
import subprocess
import sys
from pathlib import Path

from cryptography.fernet import Fernet
from django.conf import settings
from django.test import SimpleTestCase

from .utils import SETTINGS_ENV_KEYS, load_settings

PRODUCTION_ENV = {
    "DEBUG": "False",
    "ALLOWED_HOSTS": "me-nd-you.onrender.com",
    "SECRET_KEY": "test-only-fake-key-not-a-secret-for-deploy-check-0123456789",
    # Test value only; the real count must be verified for Render.
    "TRUSTED_PROXY_COUNT": "1",
    # Placeholder URL: only parsed, never connected to by `check --deploy`.
    "DATABASE_URL": "postgres://app:not-a-real-password@db.internal:5432/me_nd_you",
    # Placeholder values: no provider account exists and nothing is sent.
    "EMAIL_PROVIDER": "brevo",
    "EMAIL_API_KEY": "test-only-fake-api-key",
    "DEFAULT_FROM_EMAIL": "hello@me-nd-you.example",
    "PRIVACY_CONTACT_EMAIL": "privacy@me-nd-you.example",
    # Generated for this test run; not a real key.
    "CHAT_ENCRYPTION_KEYS": Fernet.generate_key().decode(),
    # Test value only (43 characters, like secrets.token_urlsafe(32)).
    "PURGE_TOKEN": "test-only-fake-purge-token-0123456789abcdef",
}


class DeploymentFilesTests(SimpleTestCase):
    root = Path(settings.BASE_DIR)

    def test_requirements_are_plain_utf8(self):
        raw = (self.root / "requirements.txt").read_bytes()
        self.assertFalse(raw.startswith((b"\xff\xfe", b"\xfe\xff", b"\xef\xbb\xbf")))
        raw.decode("utf-8")

    def test_requirements_skip_unused_native_packages(self):
        names = {
            line.split("==")[0].strip().lower()
            for line in (self.root / "requirements.txt").read_text(encoding="utf-8").splitlines()
            if line.strip()
        }
        self.assertTrue(names.isdisjoint({"mysqlclient", "pymysql", "pillow"}))
        self.assertIn("django", names)

    def test_render_blueprint_contains_no_secret_values(self):
        render_yaml = (self.root / "render.yaml").read_text()
        # SECRET_KEY must be set in the Render dashboard, never in the repo.
        self.assertRegex(render_yaml, r"key: SECRET_KEY\s+sync: false")
        # The DB_* variables were never read by settings.py.
        self.assertNotRegex(render_yaml, r"key: DB_")

    def test_render_takes_the_email_settings_from_the_dashboard(self):
        render_yaml = (self.root / "render.yaml").read_text()
        for key in ["EMAIL_PROVIDER", "EMAIL_API_KEY", "DEFAULT_FROM_EMAIL"]:
            self.assertRegex(render_yaml, rf"key: {key}\s+sync: false")

    def test_render_starts_daphne_with_the_asgi_application(self):
        render_yaml = (self.root / "render.yaml").read_text()
        self.assertIn("startCommand: daphne -b 0.0.0.0 -p $PORT me_nd_you.asgi:application", render_yaml)
        self.assertNotIn("gunicorn", render_yaml)

    def test_render_migrates_during_build_for_the_free_plan(self):
        render_yaml = (self.root / "render.yaml").read_text()
        build = next(l for l in render_yaml.splitlines() if "buildCommand:" in l)
        self.assertIn("python manage.py migrate --noinput", build)
        self.assertNotIn("preDeployCommand:", render_yaml)

    def test_render_takes_database_url_from_the_dashboard_and_provisions_nothing(self):
        render_yaml = (self.root / "render.yaml").read_text()
        self.assertRegex(render_yaml, r"key: DATABASE_URL\s+sync: false")
        self.assertNotRegex(render_yaml, r"(?m)^databases:")  # Would create a database.

    def test_requirements_include_the_postgresql_driver(self):
        names = {
            line.split("==")[0].split("[")[0].strip().lower()
            for line in (self.root / "requirements.txt").read_text(encoding="utf-8").splitlines()
            if line.strip()
        }
        self.assertLessEqual({"psycopg", "dj-database-url", "daphne"}, names)

    def test_render_blueprint_pins_python_the_supported_way(self):
        render_yaml = (self.root / "render.yaml").read_text()
        self.assertNotIn("pythonVersion", render_yaml)
        self.assertIn("runtime: python", render_yaml)
        self.assertIn("key: PYTHON_VERSION", render_yaml)


class NoInertSecuritySettingsTests(SimpleTestCase):
    def test_settings_without_an_installed_consumer_are_absent(self):
        # CSP_* needs django-csp; SECURE_BROWSER_XSS_FILTER was removed in Django 4.0.
        inert = [
            name
            for name in dir(settings)
            if name.startswith("CSP_") or name == "SECURE_BROWSER_XSS_FILTER"
        ]
        self.assertEqual(inert, [])


class AdminUrlTests(SimpleTestCase):
    def admin_index(self, extra_env):
        env = {k: v for k, v in os.environ.items() if k not in SETTINGS_ENV_KEYS}
        env.update({"SECRET_KEY": "test-key", "DEBUG": "True", **extra_env})
        script = (
            "import os, django; os.environ.setdefault('DJANGO_SETTINGS_MODULE', "
            "'me_nd_you.settings'); django.setup(); from django.urls import reverse; "
            "print(reverse('admin:index'))"
        )
        return subprocess.run(
            [sys.executable, "-c", script], cwd=settings.BASE_DIR, env=env,
            capture_output=True, text=True, check=True,
        ).stdout.strip()

    def test_admin_lives_at_admin_by_default(self):
        self.assertEqual(self.admin_index({}), "/admin/")

    def test_admin_path_can_be_moved_by_environment(self):
        self.assertEqual(self.admin_index({"ADMIN_URL": "backstage-7f3k/"}), "/backstage-7f3k/")


class PasswordHasherSettingsTests(SimpleTestCase):
    def test_outside_the_test_runner_django_uses_its_real_slow_hasher(self):
        # PASSWORD_HASHERS unset means Django's default (PBKDF2) in production.
        self.assertIsNone(load_settings({}, ["PASSWORD_HASHERS"])["PASSWORD_HASHERS"])

    def test_only_the_test_runner_uses_a_fast_hasher(self):
        # Real hashing takes about half a second per password by design; the
        # suite creates hundreds of test users.
        self.assertEqual(settings.PASSWORD_HASHERS, ["django.contrib.auth.hashers.MD5PasswordHasher"])


class DatabaseSettingsTests(SimpleTestCase):
    def test_sqlite_is_the_default_without_database_url(self):
        values = load_settings({}, ["DATABASES"])
        self.assertEqual(values["DATABASES"]["default"]["ENGINE"], "django.db.backends.sqlite3")

    def test_database_url_selects_postgresql(self):
        values = load_settings(
            {"DATABASE_URL": "postgres://app:not-a-real-password@db.internal:5432/me_nd_you"},
            ["DATABASES"],
        )
        db = values["DATABASES"]["default"]
        self.assertEqual(db["ENGINE"], "django.db.backends.postgresql")
        self.assertEqual((db["HOST"], db["PORT"], db["NAME"], db["USER"]),
                         ("db.internal", 5432, "me_nd_you", "app"))

    def test_connections_are_not_kept_open_between_requests(self):
        # Conservative for one Daphne process: Channels runs database work in
        # a thread pool, where long-lived connections are not reused safely.
        values = load_settings({"DATABASE_URL": "postgres://app:x@db.internal:5432/me_nd_you"}, ["DATABASES"])
        db = values["DATABASES"]["default"]
        self.assertEqual(db["CONN_MAX_AGE"], 0)
        self.assertTrue(db["CONN_HEALTH_CHECKS"])

    def test_deploy_check_warns_when_production_uses_sqlite(self):
        env = {k: v for k, v in os.environ.items() if k not in SETTINGS_ENV_KEYS}
        env.update({k: v for k, v in PRODUCTION_ENV.items() if k != "DATABASE_URL"})
        result = subprocess.run(
            [sys.executable, "manage.py", "check", "--deploy"],
            cwd=settings.BASE_DIR, env=env, capture_output=True, text=True,
        )
        self.assertIn("game.W002", result.stderr + result.stdout)


class AsgiDevelopmentServerTests(SimpleTestCase):
    def test_runserver_is_daphnes_asgi_server(self):
        # So local development serves WebSockets like production does.
        from django.core.management import get_commands

        self.assertEqual(settings.INSTALLED_APPS[0], "daphne")
        self.assertEqual(get_commands()["runserver"], "daphne")


class TrustedProxySettingsTests(SimpleTestCase):
    def test_unset_proxy_count_ignores_forwarded_headers(self):
        values = load_settings({}, ["REST_FRAMEWORK"])
        self.assertEqual(values["REST_FRAMEWORK"]["NUM_PROXIES"], 0)

    def test_proxy_count_comes_from_the_environment(self):
        values = load_settings({"TRUSTED_PROXY_COUNT": "2"}, ["REST_FRAMEWORK"])
        self.assertEqual(values["REST_FRAMEWORK"]["NUM_PROXIES"], 2)

    def test_deploy_check_warns_when_proxy_count_is_unset(self):
        env = {k: v for k, v in os.environ.items() if k not in SETTINGS_ENV_KEYS}
        env.update({k: v for k, v in PRODUCTION_ENV.items() if k != "TRUSTED_PROXY_COUNT"})
        result = subprocess.run(
            [sys.executable, "manage.py", "check", "--deploy"],
            cwd=settings.BASE_DIR, env=env, capture_output=True, text=True,
        )
        self.assertIn("game.W001", result.stderr + result.stdout)


class HttpsSettingsTests(SimpleTestCase):
    def test_production_trusts_render_proxy_and_secures_cookies(self):
        values = load_settings(
            PRODUCTION_ENV,
            [
                "SECURE_PROXY_SSL_HEADER",
                "SECURE_SSL_REDIRECT",
                "SESSION_COOKIE_SECURE",
                "CSRF_COOKIE_SECURE",
                "CSRF_TRUSTED_ORIGINS",
            ],
        )
        self.assertEqual(values["SECURE_PROXY_SSL_HEADER"], ["HTTP_X_FORWARDED_PROTO", "https"])
        self.assertTrue(values["SECURE_SSL_REDIRECT"])
        self.assertTrue(values["SESSION_COOKIE_SECURE"])
        self.assertTrue(values["CSRF_COOKIE_SECURE"])
        self.assertIn("https://me-nd-you.onrender.com", values["CSRF_TRUSTED_ORIGINS"])

    def test_local_development_does_not_force_https(self):
        values = load_settings({"DEBUG": "True"}, ["SECURE_SSL_REDIRECT"])
        self.assertFalse(values["SECURE_SSL_REDIRECT"])

    def test_deploy_check_reports_nothing_but_the_unfinished_policy(self):
        # Option (a), owner 2026-10-29: until the owner finishes the policy,
        # the only problems allowed are the policy errors (accounts.E001-E003,
        # accounts/test_policy_deploy_checks.py). Nothing else may appear.
        env = {k: v for k, v in os.environ.items() if k not in SETTINGS_ENV_KEYS}
        env.update(PRODUCTION_ENV)
        result = subprocess.run(
            [sys.executable, "manage.py", "check", "--deploy", "--fail-level", "WARNING"],
            cwd=settings.BASE_DIR,
            env=env,
            capture_output=True,
            text=True,
        )
        output = result.stderr + result.stdout
        issues = set(re.findall(r"\(([a-z]+\.[EW]\d{3})\)", output))
        self.assertTrue(issues <= {"accounts.E001", "accounts.E002", "accounts.E003"}, output)
        if not issues:
            self.assertEqual(result.returncode, 0, output)


class AllowedHostsTests(SimpleTestCase):
    def test_render_external_hostname_is_allowed(self):
        values = load_settings(
            {"ALLOWED_HOSTS": "", "RENDER_EXTERNAL_HOSTNAME": "me-nd-you.onrender.com"},
            ["ALLOWED_HOSTS"],
        )
        self.assertIn("me-nd-you.onrender.com", values["ALLOWED_HOSTS"])

    def test_render_blueprint_allows_the_real_domain(self):
        render_yaml = (Path(settings.BASE_DIR) / "render.yaml").read_text()
        self.assertNotIn("your-render-app.onrender.com", render_yaml)
        self.assertIn("me-nd-you.onrender.com", render_yaml)
