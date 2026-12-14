"""The listener gets one answer even when Chat outlives a voice turn."""

import asyncio
import importlib.util
import json
import tempfile
import unittest
from datetime import UTC, datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock
from uuid import uuid4

from conversation_fixtures import model
from nex.assistant import Assistant
from nex.conversation.public_dialogue import VOICE_OPENING
from nex.conversation.spoken_thinking import CHAT_FROM_REVIEW, SPOKEN_REVIEW
from nex.conversation.thinking import DECIDE
from nex.live.dialogue import Dialogue, Turn
from nex.live.sentence_playback import SentencePlayback
from nex.live_memory import LiveMemory
from nex.privacy.voice import voice_reply_text
from nex.store import Store
from nex.worker import Worker
from nex.workspace_chat_pages import chat_page

BRIEF = "Air scatters more blue light than red light."
FULL = BRIEF + "\n\nShorter wavelengths scatter more readily in the atmosphere."
QUESTION = "Why does the sky look blue?"


class RecordingTests(unittest.TestCase):
    def test_recorded_writer_publishes_once_before_chat_finishes(self):
        store = Store(self.enterContext(tempfile.TemporaryDirectory()), 0, 2**20)
        for device, question in (("iphone", QUESTION), ("mac", "What makes the sky blue?")):
            with self.subTest(device=device):
                self.check_recorded(store, device, question)

    def check_recorded(self, store, device, question):
        engines = Mock()
        assistant = Assistant(store, engines, SimpleNamespace(read=dict))
        worker = Worker(store, engines, assistant, assistant.settings)
        target = {"id": str(uuid4()), "device": device, "time_zone": "UTC", "started": datetime.now(UTC).isoformat()}
        plan = model([], compose=FULL)

        def generate(messages, *_args, **options):
            if emit := options.get("on_text"):
                self.assertIn(VOICE_OPENING, messages[0]["content"])
                self.assertEqual(json.loads(messages[1]["content"])["question"], question)
                emit(BRIEF + "\n")
                events = worker.voice_streams.turns[target["id"]][1]
                self.assertEqual(events[-1]["text"], BRIEF)
                self.assertTrue(events[-1]["speech_complete"])
                emit(FULL[len(BRIEF) + 1:])
            return plan(messages)

        engines.generate.side_effect = generate
        result = worker.answer_spoken(SimpleNamespace(text=question, target=target), "en", None)
        self.assertEqual(result["text"], FULL)
        self.assertEqual(voice_reply_text(result), BRIEF)
        self.assertEqual([item["kind"] for item in worker.voice_streams.turns[target["id"]][1]],
                         ["chime", "speech"])
        self.assertEqual(sum("on_text" in call.kwargs for call in engines.generate.call_args_list), 1)

    def test_checked_results_and_legacy_and_private_receipts(self):
        emit = Mock()
        result = {"engine": "web_lookup", "language": "en", "text": BRIEF + " [1]\n- More detail [2]"}
        original = result["text"]
        SentencePlayback(emit).finish(result)
        self.assertEqual(result["text"], original)
        emit.assert_called_once_with(BRIEF, "en")
        self.assertEqual(voice_reply_text(result), BRIEF)
        self.assertEqual(voice_reply_text({"text": "Legacy."}), "Legacy.")
        self.assertEqual(voice_reply_text(result | {"engine": "private_request"}), "")
        self.assertEqual(voice_reply_text(result | {"engine": "private_request", "approval_notice": "Pending."}), "Pending.")

    def test_duplicate_opening_does_not_repeat_in_chat(self):
        result = {"language": "en", "text": BRIEF + "\n\n" + FULL}
        SentencePlayback(None).finish(result)
        self.assertEqual(result["text"], FULL)
        self.assertEqual(result["spoken_text"], BRIEF)


class VoiceTimingTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        root = self.enterContext(tempfile.TemporaryDirectory())
        self.store = Store(root, 0, 2**20)
        self.dialogue = Dialogue(LiveMemory(root), "/unused", None)
        self.addAsyncCleanup(self.dialogue.close)
        self.plan = model([], compose=FULL, goal_intent='{"capabilities":["answer"],"language":"en"}')

    async def test_review_can_release_its_answer_before_writing_details(self):
        emit = Mock()

        async def complete(client, messages, tokens, **kwargs):
            task = messages[0]["content"]
            if task == DECIDE:
                return '{"work":"synthesize"}'
            if task.endswith(SPOKEN_REVIEW):
                return json.dumps({"objective": "private working notes", "alternatives": [],
                                   "spoken_answer": BRIEF, "expand_in_chat": True})
            if task == CHAT_FROM_REVIEW:
                emit.assert_called_once_with(BRIEF, "en")
                self.assertIn(QUESTION, messages[1]["content"])
                await kwargs["on_delta"]("A different written opening. ")
                return "A different written opening. Further explanation."
            return self.plan(messages)

        self.dialogue.complete = complete
        turn = Turn(str(uuid4()), "mac", QUESTION, "en", "UTC", datetime.now(UTC), thinking_mode="on")
        result, _ = await self.dialogue.live_reply(turn, [], emit)
        self.assertEqual(result["spoken_text"], BRIEF)
        self.assertTrue(result["text"].endswith("Further explanation."))
        self.assertNotIn("working notes", str(result))
        emit.assert_called_once_with(BRIEF, "en")

    @unittest.skipUnless(importlib.util.find_spec("pipecat"), "requires the live speech virtual environment")
    async def test_followup_preempts_chat_then_the_original_turn_finishes_silently(self):
        from nex.live.session import Session

        drained, preempted, resume = asyncio.Event(), asyncio.Event(), asyncio.Event()
        speech = Mock()
        speech.listen.return_value.vad.num_frames_required.return_value = 512
        speech.speak.side_effect = lambda *_: iter([bytes(128)])
        events = []

        async def send(event):
            events.append(event)
            if event["kind"] == "speech_end":
                drained.set()

        async def complete(client, messages, tokens, *, on_delta=None, **options):
            if VOICE_OPENING not in messages[0]["content"]:
                return self.plan(messages)
            context = json.loads(messages[1]["content"])
            if context["question"] != QUESTION:
                self.assertEqual(context["history"][-1]["content"], BRIEF)
                return "Blue light."
            if on_delta:
                await on_delta(BRIEF + "\n\nShorter")
                try:
                    await asyncio.Event().wait()
                finally:
                    preempted.set()
            await resume.wait()
            return FULL

        self.dialogue.complete = complete
        socket = SimpleNamespace(send_json=send, send_bytes=AsyncMock())
        session = Session(socket, "iphone", "en", "UTC", False, speech, self.dialogue, Mock(), local_chime=True)
        async with asyncio.timeout(5):
            await session.begin_with_question(QUESTION)
            await drained.wait()
            self.assertFalse(session.responding())
            self.assertEqual([row["text"] for row in chat_page(self.store)["items"]], [QUESTION])
            await session.interrupt()
            await session.begin_with_question("Which light did you say?")
            await preempted.wait()
            await session.playback
            self.assertEqual(events[-1]["reply"]["text"], "Blue light.")
            resume.set()
            await asyncio.gather(*self.dialogue.pending_chat.tasks)
        self.assertEqual([c.args[0] for c in speech.speak.call_args_list], [BRIEF, "Blue light."])
        self.assertEqual(socket.send_bytes.await_count, 2)
        self.assertEqual([row["text"] for row in chat_page(self.store)["items"]],
                         [QUESTION, FULL, "Which light did you say?", "Blue light."])
        self.assertEqual(sum(e["kind"] == "reply" for e in events), 1)
