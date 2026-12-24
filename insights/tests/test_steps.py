"""Where people get stuck (owner, 2026-12-24; docs/INSIGHTS_PLAN.md §8):
screens, buttons and errors under a code, only after they agree, never
anything they wrote, gone after 30 days or with the account."""

import datetime
import json

from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.test import Client, TestCase
from django.utils import timezone

from accounts import deletion, export
from accounts.testing import without_auto_consent
from insights import jobs, panel, steps
from insights.models import Counter, LookUp, Problem, Release, Step, Trail
from play import services
from play.tests.test_services import make_couple

PASSWORD = "a-long-passphrase-1"
IPHONE = "Mozilla/5.0 (iPhone; CPU iPhone OS 18_0 like Mac OS X)"


def make_user(email="ann@example.com", **flags):
    return get_user_model().objects.create_user(email=email, password=PASSWORD, display_name="Ann", **flags)


def signed_in(user, **kwargs):
    client = Client(**kwargs)
    client.force_login(user)
    return client


class RecordingTests(TestCase):
    def setUp(self):
        cache.clear()
        self.ann = make_user()
        self.client = signed_in(self.ann)
        self.client.get("/settings/")  # Notes in the session that they've agreed.
        Step.objects.all().delete()

    def send(self, *sent, page="/settings/", client=None, **extra):
        return (client or self.client).post("/api/trail/", json.dumps({"page": page, "app": True, "steps": list(sent), **extra}),
                                            content_type="application/json", headers={"User-Agent": IPHONE})

    def test_a_page_opened_is_noted_under_a_code(self):
        self.client.get("/settings/?src=pwa", headers={"User-Agent": IPHONE})
        step = Step.objects.get()
        self.assertEqual((step.kind, step.screen, step.phone, step.home_screen), ("opened", "Settings", "iPhone", True))
        self.assertRegex(step.trail.code, r"^[A-Z2-9]{4}$")

    def test_nothing_is_noted_before_they_agree(self):
        with without_auto_consent():
            client = signed_in(make_user("new@example.com"))
        client.get("/settings/")
        client.get("/privacy/")
        self.assertEqual(self.send({"k": "tap", "w": "save"}, client=client).status_code, 403)
        self.assertFalse(Trail.objects.filter(user__email="new@example.com").exists())

    def test_nothing_is_noted_signed_out(self):
        client = Client()
        client.get("/")
        self.send({"k": "tap", "w": "save"}, client=client)
        self.assertFalse(Step.objects.exists())

    def test_buttons_errors_and_drops_from_the_page(self):
        response = self.send({"k": "tap", "w": "save-answer", "ago": 4000}, {"k": "taps", "w": "saveAnswer"},
                             {"k": "error", "w": "play-seats.js:120 TypeError"}, {"k": "lost"})
        self.assertEqual((response.status_code, response.content), (204, b""))
        self.assertEqual(list(Step.objects.values_list("kind", "what")), [
            ("did", "Save answer"), ("taps", "Save answer"),
            ("broken", "The page broke at play-seats.js line 120 (TypeError)"), ("lost", "Dropped twice in a few minutes")])
        self.assertEqual(Problem.objects.count(), 3)

    def test_nothing_anyone_wrote_can_get_in(self):
        self.send({"k": "error", "w": "I love you, call me on 0815"}, {"k": "tap", "w": "note-4471"}, {"k": "secret", "w": "hello"},
                  "words", {"k": "tap", "w": ["x"], "text": "hello"}, page="/s/x/?q=hello")
        self.assertEqual([s.what for s in Step.objects.order_by("id")], ["The page broke", "Note", "X"])
        self.assertNotIn("hello", str(list(Step.objects.values())))

    def test_odd_bodies_are_ignored(self):
        for body in ("", "[]", "nonsense", '{"steps": 3}', '{"steps": [' + "1," * 15_000 + "1]}"):
            self.assertEqual(self.client.post("/api/trail/", body, content_type="application/json").status_code, 204)
        self.assertFalse(Step.objects.exists())

    def test_it_needs_the_page_s_own_token(self):
        client = signed_in(self.ann, enforce_csrf_checks=True)
        self.assertEqual(self.send({"k": "tap", "w": "save"}, client=client).status_code, 403)
        self.assertEqual(self.client.get("/api/trail/").status_code, 405)

    def test_a_stuck_page_cant_fill_the_database(self):
        for _ in range(15):
            self.send(*[{"k": "tap", "w": "x"}] * 60)
        self.assertEqual(Step.objects.count(), steps.A_DAY)

    def test_a_page_that_fails_is_a_problem(self):
        self.client.get("/s/00000000-0000-0000-0000-000000000000/")
        self.assertEqual(Problem.objects.get().what, "Page not found")

    def test_the_script_is_only_on_pages_of_people_who_agreed(self):
        self.assertContains(self.client.get("/settings/"), 'data-trail="on"')
        self.assertNotContains(Client().get("/"), "data-trail")

    def test_a_finished_round_is_noted_for_whoever_ended_it(self):
        couple, (ben, cleo) = make_couple("ben@example.com", "cleo@example.com")
        steps.trail_of(ben)
        room = services.room_for(ben, couple, "questions", "truth")
        for number in range(2):
            room.refresh_from_db()
            services.apply_action(ben, room.pk, "next", room.version, f"00000000-0000-0000-0000-00000000000{number}")
        self.assertTrue(Step.objects.filter(trail__user=ben, kind="round").exists())
        self.assertFalse(Trail.objects.filter(user=cleo).exists())

    def test_they_go_with_the_account_after_30_days_and_into_the_download(self):
        self.send({"k": "taps", "w": "save"})
        self.assertEqual(export.export_for(self.ann)["screens_and_buttons"][0]["what"], "Save")
        Step.objects.update(at=timezone.now() - datetime.timedelta(days=31))
        Problem.objects.update(since=timezone.now() - datetime.timedelta(days=31))
        steps.forget()
        self.assertFalse(Step.objects.exists() or Problem.objects.exists())
        self.send({"k": "tap", "w": "save"})
        deletion.request_deletion(self.ann)
        self.assertFalse(Trail.objects.exists() or Step.objects.exists())


class ProblemTests(TestCase):
    def setUp(self):
        self.ann, self.now = make_user(), timezone.now()

    def broke(self, at):
        steps.note(self.ann, [(Step.BROKEN, "Moments", "Too big to send", at)], IPHONE, True, at)

    def test_a_fixed_problem_comes_back_only_if_it_happens_again(self):
        self.broke(self.now - datetime.timedelta(hours=2))
        Problem.objects.update(state=Problem.FIXED, fixed_at=self.now - datetime.timedelta(hours=1))
        panel.problems()
        self.assertEqual(Problem.objects.get().state, Problem.FIXED)
        self.broke(self.now)
        self.assertEqual((Problem.objects.get().state, Problem.objects.get().since), (Problem.NEW, self.now))

    def test_a_left_halfway_fix_gets_a_week_to_show(self):
        Counter.objects.create(date=self.now.astimezone(datetime.timezone.utc).date(), metric="door:register", value=20)
        self.assertEqual([p["people"] for p in panel.problems()], [19])
        Problem.objects.update(state=Problem.FIXED, fixed_at=self.now)
        self.assertEqual([p["state"] for p in panel.problems()], ["fixed"])
        Problem.objects.update(fixed_at=self.now - datetime.timedelta(days=8))
        self.assertEqual([p["state"] for p in panel.problems()], ["new"])

    def test_a_game_opened_by_three_who_never_finish_a_round(self):
        for n in range(4):
            user = make_user(f"p{n}@example.com")
            steps.note(user, [(Step.OPENED, "Ayo", "", self.now)] + ([(Step.ROUND, "Ayo", "", self.now)] if not n else []), IPHONE)
        self.assertEqual([(p["screen"], p["people"]) for p in panel.problems()], [("Ayo", 3)])


class PageTests(TestCase):
    def setUp(self):
        cache.clear()
        self.now = timezone.now()
        self.ann = make_user("ann-secret@example.com")
        steps.note(self.ann, [(Step.OPENED, "Moments", "", self.now), (Step.DID, "Moments", "Send win", self.now),
                              (Step.BROKEN, "Moments", "Too big to send", self.now)], IPHONE, True, self.now)
        self.problem, self.trail = Problem.objects.get(), Trail.objects.get()
        self.pages = ("/insights/", "/insights/stuck/", f"/insights/stuck/{self.problem.pk}/", "/insights/people/",
                      f"/insights/people/{self.trail.code}/", "/insights/games/", "/insights/health/")
        self.owner = make_user("owner@example.com", is_superuser=True)

    def test_only_the_owner_sees_any_of_it(self):
        for client in (Client(enforce_csrf_checks=True), signed_in(self.ann, enforce_csrf_checks=True),
                       signed_in(make_user("st@example.com", is_staff=True), enforce_csrf_checks=True)):
            unknown = client.get("/no-such-page-at-all/").content
            for page in self.pages:
                for response in (client.get(page), client.post(page), client.get(page.rstrip("/"))):
                    self.assertEqual((response.status_code, response.content), (404, unknown), page)

    def test_the_owner_sees_every_page_and_no_names(self):
        client = signed_in(self.owner)
        for page in self.pages:
            response = client.get(page)
            self.assertEqual(response.status_code, 200, page)
            self.assertIn("no-store", response["Cache-Control"])
            self.assertEqual(response["X-Robots-Tag"], "noindex, nofollow")
            self.assertNotContains(response, "ann-secret")
        self.assertContains(client.get("/insights/"), "Moments: too big to send")
        self.assertContains(client.get(self.pages[2]), "iPhone, home screen app")

    def test_times_are_the_owners_own(self):
        page = signed_in(self.owner).get("/insights/")
        lagos = page.context["now"]
        self.assertEqual(lagos.utcoffset(), datetime.timedelta(hours=1))

    def test_the_pages_work_with_nothing_recorded(self):
        Trail.objects.all().delete()
        Problem.objects.all().delete()
        client = signed_in(self.owner)
        for page in ("/insights/", "/insights/stuck/", "/insights/people/", "/insights/games/", "/insights/health/"):
            self.assertEqual(client.get(page).status_code, 200, page)

    def test_marking_a_problem(self):
        client = signed_in(self.owner)
        address = f"/insights/stuck/{self.problem.pk}/"
        self.assertRedirects(client.post(address, {"state": "fixed"}), "/insights/stuck/")
        self.problem.refresh_from_db()
        self.assertEqual(self.problem.state, "fixed")
        client.post(address, {"state": "nonsense"})
        self.problem.refresh_from_db()
        self.assertEqual(self.problem.state, "fixed")
        self.assertEqual(signed_in(self.owner, enforce_csrf_checks=True).post(address, {"state": "new"}).status_code, 403)

    def test_finding_someone_by_email_is_noted(self):
        client = signed_in(self.owner)
        self.assertRedirects(client.post("/insights/people/", {"email": " Ann-Secret@example.com "}), self.pages[4])
        self.assertEqual(LookUp.objects.get().by, self.owner)
        self.assertContains(client.post("/insights/people/", {"email": "nobody@example.com"}), "No steps are kept")
        self.assertEqual(LookUp.objects.count(), 1)

    def test_new_problems_since_the_latest_update(self):
        Release.objects.create(commit="a", at=self.now - datetime.timedelta(minutes=1))
        self.assertEqual([p["what"] for p in panel.health()["new_since"]], ["Too big to send"])
        Release.objects.create(commit="b", at=self.now + datetime.timedelta(minutes=1))
        self.assertEqual(panel.health()["new_since"], [])

    def test_a_question_most_people_skip(self):
        from game.models import Question

        question = Question.objects.create(text="A dull one?", mode="truth", kind="truth")
        today = self.now.astimezone(datetime.timezone.utc).date()
        for metric, n in ((f"card_skipped:q:{question.pk}", 4), (f"card_played:q:{question.pk}", 2), (f"card_skipped:w:{question.pk}", 9)):
            Counter.objects.create(date=today, metric=metric, value=n)
        self.assertEqual([(c["text"], c["n"], c["shown"]) for c in panel.games()["skipped"]], [("A dull one?", 4, 6)])

    def test_the_nightly_job_forgets(self):
        Step.objects.update(at=self.now - datetime.timedelta(days=31))
        jobs.run_due()
        self.assertFalse(Step.objects.exists())
