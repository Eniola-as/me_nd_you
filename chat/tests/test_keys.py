"""End-to-end encrypted chat, the server's side (chat.keys; owner, 2026-12-24:
"do like WhatsApp"): it keeps public keys and locked keys only, never lets a
message be sent the older way once both people can lock, and takes a locked
one only if every device can open it. The locking itself is tested in
tests/js/chat-keys.test.js."""

import base64
import json
import os
import uuid

from django.test import TestCase

from accounts.export import export_for
from chat import crypto, keys, services
from chat.models import ChatDevice, ChatKey, ChatKeyCopy, ChatMessage
from play.tests.test_services import make_couple

from . import with_chat_key


def b64(n):
    return base64.b64encode(os.urandom(n)).decode()


def rid():
    return str(uuid.uuid4())


@with_chat_key
class KeysCase(TestCase):
    def setUp(self):
        self.couple, (self.ann, self.ben) = make_couple("ann@example.com", "ben@example.com")
        self.space = self.couple.pk

    def phone(self, user):
        ref, public = rid(), b64(65)
        self.assertTrue(keys.hello(user, self.space, ref, public) in (True, False))
        return ref, public

    def copies(self, made_with, **extra):
        return [{"device": str(d.ref), "from": made_with, "data": b64(76), **extra} for d in keys.devices(self.space)]

    def both(self):
        self.ann_phone, self.ben_phone = self.phone(self.ann), self.phone(self.ben)
        self.key = rid()
        keys.add_key(self.ann, self.space, self.key, self.copies(self.ann_phone[1]))

    def send(self, user=None, **extra):
        return services.send(user or self.ann, self.space, None, rid(), key=self.key, data=b64(60), **extra)


class SendingTests(KeysCase):
    def test_the_older_way_until_both_have_a_phone_that_can_then_never_again(self):
        services.send(self.ann, self.space, "before", rid())
        self.phone(self.ann)
        services.send(self.ann, self.space, "still before", rid())
        self.phone(self.ben)
        with self.assertRaises(services.KeysChanged):
            services.send(self.ann, self.space, "too late", rid())
        self.assertEqual(ChatMessage.objects.count(), 2)

    def test_a_locked_message_is_kept_as_it_came_and_shown_to_both_locked(self):
        self.both()
        message = self.send()
        shown = services.message_for(self.ben, self.space, message.pk)
        self.assertEqual(shown["locked"], {"key": self.key, "data": message.body, "by": 1,
                                           "ref": f"r:{message.request_id}"})
        self.assertEqual(shown["text"], "Reload the page to read this.")
        self.assertIsNone(crypto.decrypt(message.body))
        reply = self.send(self.ben, reply_to=message.pk)
        quote = services.message_for(self.ann, self.space, reply.pk)["replyTo"]
        self.assertEqual((quote["preview"], quote["fromYou"], quote["locked"]["data"]), ("", True, message.body))

    def test_not_taken_until_every_device_has_the_key(self):
        self.both()
        ref, _ = self.phone(self.ben)  # Another phone.
        with self.assertRaises(services.KeysChanged):
            self.send()
        copy = {"key": self.key, "device": ref, "from": self.ann_phone[1], "data": b64(76)}
        keys.share(self.ann, self.space, [copy])
        self.send()

    def test_a_key_of_another_chat_or_none_is_refused(self):
        self.both()
        other, (cat, _) = make_couple("cat@example.com", "dan@example.com")
        for key in (rid(), "nonsense", None):
            with self.subTest(key=key), self.assertRaises((services.KeysChanged, services.Invalid)):
                services.send(self.ann, self.space, None, rid(), key=key, data=b64(60))
        with self.assertRaises(services.KeysChanged):
            services.send(cat, other.pk, None, rid(), key=self.key, data=b64(60))
        for data in ("", "not base64!!" * 5, "A" * 7000, 5, None):
            with self.subTest(data=data), self.assertRaises(services.Invalid):
                services.send(self.ann, self.space, None, rid(), key=self.key, data=data)


class KeyTests(KeysCase):
    def test_a_new_key_needs_a_copy_for_every_device(self):
        self.both()
        with self.assertRaises(services.KeysChanged):
            keys.add_key(self.ann, self.space, rid(), self.copies(self.ann_phone[1])[:1])
        self.assertEqual(ChatKey.objects.count(), 1)

    def test_a_phone_sees_only_its_own_copies_and_its_persons_backup(self):
        self.both()
        keys.keep_backup(self.ben, self.space, rid(), b64(65), b64(166))
        ann = keys.shown(self.ann, self.space, self.ann_phone[0])
        self.assertEqual([c["device"] for c in ann["copies"]], [self.ann_phone[0]])
        self.assertIsNone(ann["backup"])
        self.assertNotIn("secret", json.dumps(ann["devices"]))
        self.assertTrue(keys.shown(self.ben, self.space, self.ben_phone[0])["backup"]["secret"])
        self.assertEqual((ann["you"], ann["ready"], len(ann["devices"])), (1, True, 3))

    def test_nobody_else_can_ask_hand_in_or_send(self):
        self.both()
        _, (cat, _) = make_couple("cat@example.com", "dan@example.com")
        for act in (lambda: keys.shown(cat, self.space, self.ann_phone[0]),
                    lambda: keys.hello(cat, self.space, rid(), b64(65)),
                    lambda: keys.add_key(cat, self.space, rid(), self.copies(b64(65))),
                    lambda: keys.share(cat, self.space, self.copies(b64(65), key=self.key)),
                    lambda: keys.keep_backup(cat, self.space, rid(), b64(65), b64(166)),
                    lambda: keys.older(cat, self.space),
                    lambda: keys.seal(cat, self.space, [{"id": 1, "key": self.key, "data": b64(60)}])):
            with self.assertRaises(services.Forbidden):
                act()

    def test_nobody_can_take_over_someones_phone(self):
        self.both()
        with self.assertRaises(services.Invalid):
            keys.hello(self.ben, self.space, *self.ann_phone)
        with self.assertRaises(services.Invalid):
            keys.hello(self.ann, self.space, self.ann_phone[0], b64(65))

    def test_a_copy_already_there_isnt_replaced(self):
        self.both()
        before = set(ChatKeyCopy.objects.values_list("data", flat=True))
        keys.share(self.ben, self.space, self.copies(b64(65), key=self.key))
        self.assertEqual(set(ChatKeyCopy.objects.values_list("data", flat=True)), before)

    def test_the_phone_unused_for_longest_makes_room(self):
        first, _ = self.phone(self.ann)
        for _ in range(keys.MAX_PHONES):
            self.phone(self.ann)
        self.assertEqual(ChatDevice.objects.filter(user=self.ann).count(), keys.MAX_PHONES)
        self.assertFalse(ChatDevice.objects.filter(ref=first).exists())

    def test_one_backup_each_and_a_new_one_replaces_it(self):
        self.both()
        for _ in range(2):
            keys.keep_backup(self.ann, self.space, rid(), b64(65), b64(166))
        self.assertEqual(ChatDevice.objects.filter(user=self.ann, kind=ChatDevice.BACKUP).count(), 1)
        self.assertTrue(keys.ready(self.space))

    def test_bad_keys_are_refused(self):
        for public in ("", b64(64), "?" * 88, None, 7):
            with self.subTest(public=public), self.assertRaises(services.Invalid):
                keys.hello(self.ann, self.space, rid(), public)
        for ref in ("x", None, 7):
            with self.subTest(ref=ref), self.assertRaises(services.Invalid):
                keys.hello(self.ann, self.space, ref, b64(65))

    def test_the_mark_is_the_one_the_page_works_out(self):
        self.assertEqual(keys.mark("ada@example.com"), "tq6CAHFRjGTcMk4Fms7kmm86BzqhjhkGZ4emP+W1LLg=")


class OlderMessagesTests(KeysCase):
    def test_your_own_older_messages_can_be_locked_by_your_phone_only(self):
        mine = services.send(self.ann, self.space, "before you came", rid())
        theirs = services.send(self.ben, self.space, "and me", rid())
        self.assertEqual(keys.older(self.ann, self.space), [])  # Not until both can open them.
        self.both()
        self.assertEqual(keys.older(self.ann, self.space), [{"id": mine.pk, "text": "before you came"}])
        data = b64(60)
        keys.seal(self.ann, self.space, [{"id": mine.pk, "key": self.key, "data": data},
                                         {"id": theirs.pk, "key": self.key, "data": data}])
        mine.refresh_from_db()
        theirs.refresh_from_db()
        self.assertEqual((mine.body, str(mine.chat_key)), (data, self.key))
        self.assertIsNone(theirs.chat_key)
        self.assertEqual(services.message_for(self.ben, self.space, mine.pk)["locked"]["ref"], f"m:{mine.pk}")
        self.assertEqual(keys.older(self.ann, self.space), [])

    def test_a_locked_one_cant_be_swapped_for_another(self):
        self.both()
        message = self.send()
        keys.seal(self.ann, self.space, [{"id": message.pk, "key": self.key, "data": b64(60)}])
        body = message.body
        message.refresh_from_db()
        self.assertEqual(message.body, body)


class AroundItTests(KeysCase):
    def test_the_download_says_which_messages_only_your_phone_can_open(self):
        services.send(self.ann, self.space, "before", rid())
        self.both()
        self.send()
        rows = export_for(self.ann)["spaces"][0]["chat_messages"]
        self.assertEqual([r["text"] for r in rows], ["before", None])
        self.assertEqual([r.get("end_to_end_encrypted", False) for r in rows], [False, True])

    def test_deleting_the_space_or_the_account_deletes_the_keys(self):
        self.both()
        self.couple.delete()
        self.assertFalse(ChatKey.objects.exists() or ChatKeyCopy.objects.exists())
        self.ann.delete()
        self.assertEqual(ChatDevice.objects.count(), 1)

    def test_the_password_question_answers_only_for_your_own(self):
        self.ann.set_password("a-long-passphrase-1")
        self.ann.save()
        self.assertEqual(self.client.post("/accounts/password/check/", {"password": "x"}).status_code, 302)
        self.client.force_login(self.ann)
        self.assertEqual(self.client.post("/accounts/password/check/", {"password": "wrong"}).status_code, 400)
        self.assertEqual(self.client.post("/accounts/password/check/", {"password": "a-long-passphrase-1"}).status_code, 200)
