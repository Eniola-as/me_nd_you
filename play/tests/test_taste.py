"""Stage and topics (play.taste): private to each member, used by the Daily
Question and Questions; a "not now" from either takes a topic out for both."""

import datetime
from unittest import mock

from django.core.cache import cache
from django.test import Client, TestCase
from django.utils import timezone

from accounts.export import export_for
from chat.tests import make_couple, with_chat_key
from couples.for_tests import both_pick
from couples.models import Couple, Membership
from game.models import Question
from play import daily, services, taste
from play.cards import cards_for
from play.models import DailyDay

NOW = datetime.datetime(2026, 12, 24, 12, tzinfo=datetime.timezone.utc)


class TasteTests(TestCase):
    def setUp(self):
        cache.clear()
        self.couple, (self.ann, self.ben) = make_couple("ann@example.com", "ben@example.com")

    def test_a_stage_counts_only_when_both_picked_it(self):
        self.assertEqual(taste.stages(self.couple), ["any"])
        taste.save(self.ann, self.couple, "talking", {})
        self.assertEqual(taste.stages(self.couple), ["any"])
        taste.save(self.ben, self.couple, "together", {})
        self.assertEqual(taste.stages(self.couple), ["any"])
        taste.save(self.ben, self.couple, "talking", {})
        self.assertEqual(taste.stages(self.couple), ["any", "talking"])
        self.assertTrue(daily._pool(self.couple).filter(stage="talking").exists())
        self.assertFalse(daily._pool(self.couple).filter(stage="together").exists())

    def test_not_now_from_either_wins_and_leaves_questions_at_once(self):
        room = services.room_for(self.ann, self.couple, "answer_reveal", "questions")
        deep = {f"q:{pk}" for pk in Question.objects.filter(mode="questions", category__in=("deep", "deep_us"))
                .values_list("pk", flat=True)}
        self.assertTrue(deep & set(room.state["deck"]))
        taste.save(self.ann, self.couple, "", {"deep": "more"})
        taste.save(self.ben, self.couple, "", {"deep": "less"})
        self.assertNotIn("deep", taste.wanted(self.couple))
        room.refresh_from_db()
        self.assertFalse(deep & set(room.state["deck"][room.state["position"]:]))
        taste.save(self.ben, self.couple, "", {})
        room.refresh_from_db()
        self.assertTrue(deep & set(room.state["deck"]))  # Back again.
        self.assertTrue(deep & {c["key"] for c in cards_for(self.couple, "questions").all()})

    def test_a_topic_asked_for_comes_up_more(self):
        taste.save(self.ann, self.couple, "", {"flirty": "more"})
        daily._rng.seed(7)
        flirty = set(Question.objects.filter(mode="daily", category="flirty").values_list("pk", flat=True))
        with_more = sum(daily._pick(self.couple) in flirty for _ in range(60))
        taste.save(self.ann, self.couple, "", {"flirty": "less"})
        self.assertEqual(sum(daily._pick(self.couple) in flirty for _ in range(30)), 0)
        self.assertGreater(with_more, 8)

    def test_a_friends_space_has_no_stage_and_no_couple_topics(self):
        Couple.objects.filter(pk=self.couple.pk).update(kind="friends")
        self.couple.refresh_from_db()
        taste.save(self.ann, self.couple, "together", {"flirty": "more", "fun": "more"})
        mine = taste.mine(Membership.objects.get(user=self.ann))
        self.assertEqual((mine["stage"], mine["more"]), ("", ["fun"]))
        self.assertNotIn("flirty", dict(taste.topics_for(self.couple)))

    def test_the_page_is_private_to_each_member(self):
        ann, ben = Client(), Client()
        ann.force_login(self.ann)
        ben.force_login(self.ben)
        url = f"/s/{self.couple.pk}/topics/"
        ann.post(url, {"stage": "together", "topic-deep": "less"})
        self.assertContains(ann.get(url), 'name="stage" value="together" checked')
        self.assertNotContains(ben.get(url), 'value="together" checked')
        self.assertNotContains(ben.get(url), 'value="less" checked')
        both_pick(self.couple)  # Asked one thing at a time: Sweet or Spicy comes first.
        self.assertContains(ben.get(f"/s/{self.couple.pk}/us/"), "What do you like to talk about?")
        self.assertNotContains(ann.get(f"/s/{self.couple.pk}/us/"), "What do you like to talk about?")
        self.assertEqual(export_for(self.ben)["spaces"][0]["your_stage_and_topics"]["less"], [])
        self.assertEqual(export_for(self.ann)["spaces"][0]["your_stage_and_topics"]["less"], ["deep"])


@with_chat_key
class PacingTests(TestCase):
    def setUp(self):
        self.couple, (self.ann, self.ben) = make_couple("ann@example.com", "ben@example.com")
        Couple.objects.filter(pk=self.couple.pk).update(day_zone="UTC")
        self.couple.refresh_from_db()

    def fill(self, depth, count, start):
        for n, question in enumerate(Question.objects.filter(mode="daily", stage="any", depth=depth)[:count]):
            DailyDay.objects.create(couple=self.couple, date=start + datetime.timedelta(days=n), question=question,
                                    both_answered_at=timezone.now())

    def test_the_deepest_questions_are_rare_and_never_two_days_running(self):
        self.fill(1, 10, datetime.date(2026, 1, 1))
        self.fill(2, 10, datetime.date(2026, 2, 1))
        self.assertEqual(daily.unlocked_depth(self.couple), 3)
        daily._rng.seed(3)
        depths = [Question.objects.get(pk=daily._pick(self.couple)).depth for _ in range(80)]
        self.assertTrue(0 < depths.count(3) < 24, depths.count(3))
        self.assertGreater(depths.count(1), 20)
        self.fill(3, 1, datetime.date(2026, 3, 1))
        self.assertNotIn(3, [Question.objects.get(pk=daily._pick(self.couple)).depth for _ in range(40)])

    def test_swap_once_a_day_and_only_before_an_answer(self):
        day = daily.open_today(self.couple, now=NOW)
        shown = daily.swap(self.ann, self.couple, day.date, now=NOW)
        self.assertNotEqual(shown["question"], day.question.text)
        self.assertFalse(shown["can_swap"])
        with self.assertRaises(daily.Invalid):
            daily.swap(self.ben, self.couple, day.date, now=NOW)
        tomorrow = NOW + datetime.timedelta(days=1)
        day = daily.open_today(self.couple, now=tomorrow)
        daily.answer(self.ann, self.couple, day.date, "Rice", now=tomorrow)
        with self.assertRaises(daily.Invalid):
            daily.swap(self.ben, self.couple, day.date, now=tomorrow)

    def test_an_open_question_stays_when_a_stage_changes(self):
        for user in (self.ann, self.ben):
            taste.save(user, self.couple, "talking", {})
        talking = Question.objects.filter(mode="daily", stage="talking").first()
        with mock.patch.object(daily, "_pick", return_value=talking.pk):
            day = daily.open_today(self.couple, now=NOW)
        taste.save(self.ben, self.couple, "together", {})
        self.assertTrue(daily._allowed(self.couple, day))
