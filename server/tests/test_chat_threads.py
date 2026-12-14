"""Exercise chat isolation and destructive controls through the unlocked HTTP API."""

import json
from datetime import UTC, datetime, timedelta
from time import time
from unittest.mock import patch
from urllib.parse import urlencode
from uuid import uuid4

from nex.clock_alerts import ClockAlerts
from nex.conversation.plan import Plan, Turn
from nex.conversation_history import recent_dialogue
from nex.conversation_recall import archive_questions
from nex.privacy.chat_recall import recall_chat
from nex.privacy.requests import RETENTION_SECONDS, prune
from nex.store import Store, now
from nex.workspace_chat_pages import PAGE_SIZE, chat_page
from test_hosted_accounts import HostedAccountFixture

CHAT = "workspace/chat"
CHATS = "workspace/chats"
ANSWER = {"text": "Synthetic answer", "language": "en", "sources": [], "engine": "local_model"}


class ChatThreadTests(HostedAccountFixture):
    def setUp(self):
        super().setUp()
        self.store = self.host.owner.store
        self.devices = {role: self.register_device(role) for role in ("mac", "iphone")}
        self.sessions = {role: self.unlock(login) for role, login in self.devices.items()}
        self.plan = self.enterContext(patch("nex.privacy.public.select", return_value=Plan(())))
        self.enterContext(patch("nex.privacy.public.execute", return_value=ANSWER))
        self.enterContext(patch("nex.privacy.requests.approved_reply", return_value=ANSWER))

    def call(self, path, body=None, device="iphone", status=200):
        return self.request("GET" if body is None else "POST", path, self.devices[device]["token"],
                            workspace=self.sessions[device], body=body, status=status)

    def create(self, title="Itinerary"):
        return self.call(CHATS, {"action": "create", "title": title})["created"]

    def ask(self, chat_id, text, *, private=False):
        data = {"id": str(uuid4()), "text": text, "chat_id": chat_id, "access": "private" if private else "standard"}
        self.call("chat", data)
        return data

    def test_existing_archives_and_legacy_clients_stay_in_main(self):
        data = {"id": str(uuid4()), "text": "From before the upgrade"}
        self.call("chat", data)
        with self.store.connect() as db:
            db.execute("DROP INDEX chat_timeline")
            db.execute("ALTER TABLE memory DROP COLUMN chat_id")
        reopened = Store(self.store.root, 0, 2**20)
        self.assertEqual(chat_page(reopened)["items"][0]["text"], data["text"])
        side = self.create()
        self.assertEqual(chat_page(reopened, chat_id=side)["items"], [])
        self.call("chat", data)
        self.assertEqual(self.plan.call_count, 1)
        self.assertEqual(self.call(CHAT + "?chat_id=main")["items"], self.call(CHAT)["items"])

    def test_interrupted_delete_rolls_back_both_databases(self):
        side = self.create()
        self.ask(side, "Public fixture")
        self.ask(side, "Private fixture", private=True)
        before = self.call(CHAT + "?chat_id=" + side)
        with patch("nex.chat_threads.directory", side_effect=ValueError("Interrupted")):
            self.call(CHATS, {"action": "delete", "chat_id": side}, status=400)
        self.assertEqual(self.call(CHAT + "?chat_id=" + side), before)
        self.assertEqual(self.call("privacy/inbox?threads=1")["items"][0]["question"], "Private fixture")
        self.assertTrue(self.host.owner.chat_followups.previous("iphone", self.sessions["iphone"], side))

    def test_followups_recall_and_retries_do_not_cross_chats(self):
        first = self.ask("main", "Which morning trains stop here?")
        side = self.create()
        second = self.ask(side, "Compare flights to Orion.")
        self.assertFalse(self.plan.call_args.args[1].history)
        self.ask("main", "What about tomorrow?")
        self.assertEqual(self.plan.call_args.args[1].history[0]["text"], first["text"])
        self.ask(side, "And on Saturday?")
        self.assertEqual(self.plan.call_args.args[1].history[0]["text"], second["text"])
        self.call("chat", first | {"chat_id": side}, status=400)
        self.call("chat", second | {"chat_id": "main"}, status=400)
        self.assertEqual(self.plan.call_count, 4)
        self.assertNotIn("Orion", str(self.call(CHAT)))
        self.assertNotIn("trains", str(self.call(CHAT + "?chat_id=" + side, device="mac")))
        self.assertNotIn("Orion", str(recent_dialogue(self.store)))
        self.assertEqual(self.store.search("Orion", evidence_only=True), [])
        self.assertIn("Orion", self.store.search("Orion", evidence_only=True, chat_id=side)[0]["text"])
        self.assertNotIn("Orion", str([row["body"] for row in archive_questions(self.store, "", "9999", None)]))
        turn = Turn("new", "iphone", "Which flight?", "en", "UTC", datetime.now(UTC) + timedelta(seconds=1))
        self.assertEqual(recall_chat(self.store, turn, self.sessions["iphone"], "Orion")["status"], "no_match")
        turn.chat_id = side
        self.assertEqual(recall_chat(self.store, turn, self.sessions["iphone"], "Orion")["status"], "found")

    def test_delete_removes_only_this_side_chat_and_private_replies(self):
        main = self.ask("main", "Keep this private question.", private=True)
        side, other = self.create(), self.create("Other")
        self.ask(other, "Keep this message.")
        public = self.ask(side, "Vermilion sketch")
        private = self.ask(side, "Private sketch", private=True)
        self.call("chat", private | {"chat_id": "main"}, status=400)
        self.assertEqual([row["id"] for row in self.call("privacy/inbox")["items"]], [main["id"]])
        items = self.call("privacy/inbox?threads=1", device="mac")["items"]
        self.assertEqual({item["chat_id"] for item in items}, {side, "main"})
        clock = ClockAlerts(self.store).create(private["id"], "alarm", "Check sketch", "UTC",
                                                lambda start: start + timedelta(minutes=5))
        before = self.call(CHAT + "?chat_id=" + side)
        self.assertEqual(len(before["directory"]["sides"]), 2)
        self.call(CHATS, {"action": "delete", "chat_id": side}, device="mac")
        after = self.call(CHAT + "?chat_id=" + side + "&wait=1&cursor=" + before["cursor"])
        self.assertEqual(after["items"], [])
        self.assertEqual(after["directory"]["sides"], [{"id": other, "title": "Other"}])
        self.assertIn("Keep this message", str(self.call(CHAT + "?chat_id=" + other)))
        self.assertEqual(self.store.search("Vermilion"), [])
        self.assertEqual(self.call("privacy/inbox?threads=1")["items"][0]["id"], main["id"])
        self.assertEqual(len(self.call("privacy/inbox?threads=1")["items"]), 1)
        self.assertIn(clock["id"], str(ClockAlerts(self.store).overview()))
        self.call("chat", public, status=400)
        self.call("chat", public | {"chat_id": "main"}, status=400)
        self.call("chat", private | {"chat_id": "main"}, status=400)
        self.assertFalse(self.host.owner.chat_followups.previous("iphone", self.sessions["iphone"], side))
        with self.store.connect() as db:
            self.assertIsNone(db.execute("SELECT * FROM public_chat WHERE id=?", (public["id"],)).fetchone())
            self.assertIsNone(db.execute("SELECT * FROM personal_events WHERE id=?", ("q-" + public["id"],)).fetchone())

    def test_removing_chat_text_preserves_private_images_until_the_original_expiry(self):
        for action, chat in [("delete", self.create()), ("clear", "main")]:
            request = self.ask(chat, "Image prompt", private=True)
            route = "workspace/studio/image?id=" + request["id"]
            with self.store.privacy.transaction(write=True) as db:
                db.execute("INSERT INTO generated_images VALUES(?,?)", (request["id"], b"png"))
            image = self.call(route)
            self.call(CHATS, {"action": action, "chat_id": chat})
            self.assertEqual(self.call("privacy/inbox?threads=1")["items"], [])
            self.call("chat", request | {"chat_id": "main"}, status=400)
            self.request("GET", route, self.devices["mac"]["token"], status=403)
            self.assertEqual(self.call(route, device="mac"), image)
            with self.store.privacy.transaction(write=True) as db:
                self.assertIsNone(db.execute("SELECT id FROM requests WHERE id=?", (request["id"],)).fetchone())
                prune(db, time() + RETENTION_SECONDS + 1)
            self.call(route, status=404)

    def test_clear_keeps_main_recording_goal_files_and_new_updates(self):
        side = self.create()
        self.ask(side, "Unrelated")
        first = self.ask("main", "Clear this text")
        self.ask("main", "Also private", private=True)
        clip, stamp = str(uuid4()), now()
        self.store.save_recording(clip, "iphone", stamp, 2, "voice", False, "en", b"audio")
        with self.store.connect() as db:
            db.execute("UPDATE recordings SET state='ready',transcript='Original',reply=?", (json.dumps(ANSWER),))
            self.store.add_memory(db, clip, stamp, "recording", "iphone", "Original")
            self.store.add_memory(db, "a-" + clip, stamp, "answer", "iphone", "Recorded reply", [clip])
            db.execute("""INSERT INTO goals(id,title,prompt,zone,interval_minutes,status,created,updated)
                          VALUES('goal','Goal','Prompt','UTC',60,'active',?,?)""", (stamp, stamp))
            db.execute("""INSERT INTO goal_activity(id,goal_id,created,title,detail,artifact)
                          VALUES('old','goal',?,'Saved','Old update',1)""", (stamp,))
        self.assertEqual(len(self.call(CHAT)["items"]), 5)
        self.assertEqual(len(self.call(CHAT + "?chat_id=" + side)["items"]), 2)
        result = self.call(CHATS, {"action": "clear", "chat_id": "main"}, device="mac")
        self.assertEqual(result["directory"]["cleared"], 1)
        self.assertEqual(self.call(CHAT)["items"], [])
        self.assertEqual(self.call("privacy/inbox?threads=1")["items"], [])
        self.assertIn("Unrelated", str(self.call(CHAT + "?chat_id=" + side)))
        self.call("chat", first, status=400)
        reopened = Store(self.store.root, 0, 2**20)
        self.assertEqual(chat_page(reopened)["items"], [])
        self.assertEqual(reopened.recording(clip)["transcript"], "Original")
        self.assertEqual(reopened.audio_path(clip).read_bytes(), b"audio")
        self.assertEqual(reopened.source(clip)["text"], "Original")
        self.assertIn("Old update", str(self.call("workspace/artifacts")))
        with reopened.connect() as db:
            self.assertEqual(db.execute("SELECT status FROM goals").fetchone()[0], "active")
            db.execute("""INSERT INTO goal_activity(id,goal_id,created,title,detail,artifact)
                          VALUES('new','goal',?,'Saved','New update',1)""", (now(),))
        self.assertEqual([m["id"] for m in self.call(CHAT)["items"]], ["new"])
        self.ask("main", "Start again")
        self.assertFalse(self.plan.call_args.args[1].history)

    def test_scoped_pages_and_destructive_action_guards(self):
        side = self.create()
        with self.store.connect() as db:
            for chat_id in ["main", side]:
                for index in range(PAGE_SIZE + 2):
                    self.store.add_memory(db, "q-" + str(uuid4()), now(), "question", "mac", str(index), chat_id=chat_id)
        latest = self.call(CHAT + "?chat_id=" + side)
        page = self.call(CHAT + "?" + urlencode({"before": latest["next_before"], "chat_id": side}))
        self.assertEqual(len(page["items"]), 2)
        self.assertIsNone(page["next_before"])
        deletion = {"action": "delete", "chat_id": side}
        self.request("POST", CHATS, self.devices["mac"]["token"], body=deletion, status=403)
        self.call(CHATS, {"action": "clear", "chat_id": side}, status=400)
        self.call(CHATS, {"action": "delete", "chat_id": "main"}, status=400)
        self.call(CHATS, {"action": "create", "title": "   "}, status=400)
        with self.host.owner.chat_slot:
            self.call(CHATS, deletion, status=429)
        self.assertEqual(self.call(CHAT + "?chat_id=" + side), latest)
