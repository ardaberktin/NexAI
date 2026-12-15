"""Failed exchanges reach unlocked peers without creating answers, approvals or shared secrets."""

import asyncio
import json
import unittest
from datetime import UTC, datetime
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch
from uuid import uuid4

from nex.assistant import Assistant
from nex.conversation.plan import Plan
from nex.conversation_history import recent_dialogue
from nex.live.chat_writer import live_answer
from nex.live.dialogue import Dialogue, Turn
from nex.live_memory import LiveMemory
from nex.privacy.requests import inbox
from nex.store import Store, now
from nex.worker import Worker
from nex.workspace_chat_pages import chat_page
from nex.workspace_content import chat_history
from test_hosted_accounts import HostedAccountFixture

CHAT = "workspace/chat?paged=1&chat_id=main"
INBOX = "privacy/inbox?threads=1&failures=1"
ANSWER = {"engine": "local_model", "text": "Synthetic answer.", "language": "en", "sources": []}
FAILURE = ANSWER | {"text": "", "engine": "web_verification_failed"}


class DeliverySyncTests(HostedAccountFixture):
    def setUp(self):
        super().setUp()
        self.store = self.host.owner.store
        self.mac, self.phone = self.register_device("mac"), self.register_device("iphone")
        self.mac_session, self.phone_session = self.unlock(self.mac), self.unlock(self.phone)
        self.data = {"id": str(uuid4()), "text": "What can you observe right now?", "thinking_mode": "off"}

    def send(self, status=200, **options):
        return self.request("POST", "chat", self.mac["token"], workspace=self.mac_session,
                            body=self.data | options, status=status)

    def peer(self, path):
        return self.request("GET", path, self.phone["token"], workspace=self.phone_session)["items"]

    def test_failure_alone_moves_cursor_and_retry_clears_status_without_replanning(self):
        snapshots = []

        def respond(*_args, **_kwargs):
            snapshots.append(self.request("GET", CHAT, self.phone["token"], workspace=self.phone_session))
            return FAILURE if len(snapshots) == 1 else ANSWER

        with (patch("nex.privacy.public.select", return_value=Plan(())) as select,
              patch("nex.privacy.public.execute", side_effect=respond) as execute):
            self.assertEqual(self.send(), FAILURE)
            before = snapshots[0]
            self.assertNotIn("failure_code", before["items"][0])
            expected = [before["items"][0] | {"failure_code": "web_verification_failed"}]
            self.assertEqual(self.peer(CHAT + "&cursor=" + before["cursor"]), expected)
            self.assertEqual(self.peer("workspace/chat"), expected)
            self.assertFalse(recent_dialogue(self.store))
            self.assertEqual(self.send(), ANSWER)
            self.assertEqual(self.send(), ANSWER)
            self.assertEqual(snapshots[1]["items"], before["items"])
            self.assertEqual(execute.call_count, 2)
            select.assert_called_once()
        question, answer = self.peer(CHAT)
        self.assertNotIn("failure_code", question)
        self.assertEqual(answer["text"], ANSWER["text"])

    def test_unrouted_question_stays_private_until_same_sender_retries(self):
        with (patch("nex.privacy.public.select", side_effect=[Plan((), "model_unavailable"), Plan(())]) as select,
              patch("nex.privacy.public.execute", return_value=ANSWER) as execute):
            self.assertEqual(self.send()["engine"], "model_unavailable")
            self.assertEqual(self.peer(CHAT), [])
            self.assertEqual(self.peer("privacy/inbox?threads=1"), [])
            self.request("GET", INBOX, self.phone["token"], status=403)
            item, = self.peer(INBOX)
            self.assertEqual((item["state"], item["failure_code"], item["answer"]), ("failed", "routing_failed", None))
            self.assertEqual(item["question"], self.data["text"])
            self.assertIsNone(self.store.source("q-" + item["id"]))
            self.request("POST", "chat", self.phone["token"], workspace=self.phone_session, body=self.data, status=400)
            self.send(status=400, access="standard")
            self.send(status=400, tool_modes={"web": "on"})
            self.send(status=400, agent_loop=False)
            self.send(status=400, after_goal_update="different-update")
            self.assertEqual(self.peer(INBOX), [item])
            execute.assert_not_called()
            self.assertEqual(self.send(), ANSWER)
            self.assertEqual(select.call_args_list[0].args[1].started, select.call_args_list[1].args[1].started)
            self.assertEqual(self.peer(INBOX), [])
            self.assertEqual([row["text"] for row in self.peer(CHAT)], [self.data["text"], ANSWER["text"]])
            execute.assert_called_once()

    def test_private_failure_never_reexecutes_or_enters_history(self):
        with (patch("nex.privacy.public.select", return_value=Plan(())),
              patch("nex.privacy.requests.approved_reply", return_value=FAILURE) as execute):
            for _ in range(2):
                self.assertEqual(self.send(access="private")["engine"], "private_request")
            execute.assert_called_once()
        item, = self.peer(INBOX)
        self.assertEqual((item["state"], item["failure_code"]), ("failed", FAILURE["engine"]))
        self.assertEqual(self.peer(CHAT), [])
        self.assertIsNone(self.store.source("q-" + item["id"]))


class VoiceDeliveryTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.store = Store(self.enterContext(TemporaryDirectory()), 0, 2**20)

    async def test_disconnect_during_routing_and_writing_preserves_only_authorized_questions(self):
        dialogue = Dialogue(LiveMemory(self.store.root), "/unused", None)
        self.addAsyncCleanup(dialogue.close)
        for stage in ("choose", "run"):
            started = asyncio.Event()

            async def stalled(*_args, started=started, **_options):
                started.set()
                await asyncio.Event().wait()

            turn = Turn(str(uuid4()), "mac", "Describe what is happening.", "en", "UTC", datetime.now(UTC))
            with (patch("nex.live.public_reply.choose", return_value=Plan(())),
                  patch("nex.live.public_reply." + stage, side_effect=stalled)):
                task = asyncio.create_task(live_answer(dialogue, turn, (), Mock()))
                await asyncio.wait_for(started.wait(), 3)
                task.cancel()
                with self.assertRaises(asyncio.CancelledError):
                    await task
            if stage == "choose":
                self.assertEqual(chat_page(self.store)["items"], [])
                failed, = inbox(self.store.privacy, failures=True)["items"]
                self.assertEqual((failed["id"], failed["failure_code"]), (turn.id, "routing_failed"))
            else:
                failed, = chat_page(self.store)["items"]
                self.assertEqual((failed["id"], failed["failure_code"]), ("q-" + turn.id, "interrupted"))
        self.assertEqual(len(inbox(self.store.privacy, failures=True)["items"]), 1)

    def test_recorded_failures_are_visible_without_replaying_raw_private_audio_in_chat(self):
        settings = Mock()
        settings.read.return_value = dict.fromkeys(("whisper_cli", "whisper_model", "ffmpeg"))
        worker = Worker(self.store, Mock(), Assistant(self.store, None, None), settings)
        for text, plan in [("Describe the room.", Plan((), "model_unavailable")), ("Find news.", Plan(()))]:
            identifier = str(uuid4())
            self.store.save_recording(identifier, "iphone", now(), 3, "voice", False, "en", b"audio")
            worker.local_transcript(identifier, "iphone", text)
            with (patch("nex.privacy.public.select", return_value=plan),
                  patch("nex.privacy.public.execute", return_value=FAILURE)):
                worker.process(worker.claim())
        private, = inbox(self.store.privacy, failures=True)["items"]
        self.assertEqual((private["question"], private["failure_code"]), ("Describe the room.", "routing_failed"))
        shared, = chat_history(self.store)
        self.assertEqual((shared["text"], shared["failure_code"]), ("Find news.", FAILURE["engine"]))
        self.assertEqual(chat_page(self.store)["items"], [shared])

    def test_upgrade_marks_only_old_unanswered_questions_as_interrupted(self):
        stamp = "2020-01-01T00:00:00Z"
        self.store.save_recording("legacy", "iphone", stamp, 3, "voice", False, "en", b"audio")
        with self.store.connect() as db:
            db.execute("ALTER TABLE memory DROP COLUMN reply_failure")
            db.execute("ALTER TABLE memory DROP COLUMN reply_started")
            db.execute("UPDATE recordings SET reply=? WHERE id='legacy'", (json.dumps(FAILURE),))
            self.store.add_memory(db, "legacy", stamp, "recording", "iphone", "Older question")
            for name in ("lost", "done"):
                self.store.add_memory(db, "q-" + name, stamp, "question", "mac", name)
            self.store.add_memory(db, "a-done", now(), "answer", "mac", "Answer")
            self.store.add_memory(db, "q-new", now(), "question", "iphone", "New question")
        reopened = Store(self.store.root, 0, 2**20)
        flags = {item["id"]: item["failure_code"] for item in chat_page(reopened)["items"] if "failure_code" in item}
        self.assertEqual(flags, {"q-lost": "interrupted", "q-legacy": FAILURE["engine"]})
