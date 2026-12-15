import asyncio
import json
import unittest
from datetime import UTC, datetime
from email.message import Message
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch
from uuid import uuid4

from conversation_fixtures import model
from nex.conversation.public_dialogue import FOLLOW_UP, PUBLIC, SPOKEN
from nex.conversation.routing_prompt import ROUTE_HEADER
from nex.conversation.spoken_thinking import SPOKEN_REVIEW
from nex.conversation.thinking import DECIDE
from nex.http_api import API
from nex.live.dialogue import Dialogue, Turn
from nex.store import RecordingConflict, Store
from nex.worker import Worker
from nex.workspace_chat_pages import chat_page


class LiveThinkingTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.store = Store(self.enterContext(TemporaryDirectory()), 0, 2**20)
        self.dialogue = Dialogue(self.store, "/unused", None, local_model_id=lambda: "qwen-3.5-4b")
        self.addAsyncCleanup(self.dialogue.close)
        self.dialogue.budget_completion = AsyncMock(side_effect=lambda _, options: options)
        self.dialogue.complete = self.complete
        self.calls = []
        self.work = "direct"
        self.brief = "The later train allows enough time for the transfer."
        self.answer = "A model-written spoken answer."
        self.review_response = {"objective": self.brief, "alternatives": [], "spoken_answer": self.answer}
        self.base = model([], approval_notice="Open your private inbox to review this request.")

    async def complete(self, client, messages, tokens, *, on_delta=None, **options):
        wire = await self.dialogue.completion_options(client, messages, tokens, thinking=None,
                                                     reasoning_effort=None, **options)
        prompt = messages[0]["content"]
        self.calls.append((prompt, wire))
        if prompt.startswith(ROUTE_HEADER):
            return '{"capabilities":["answer"],"language":"en"}'
        if prompt == DECIDE:
            return json.dumps({"work": self.work, "time_basis": "supplied"})
        if prompt.endswith(SPOKEN_REVIEW):
            self.assertIn("response_format", wire)
            return json.dumps(self.review_response)
        if prompt.startswith((PUBLIC, SPOKEN, FOLLOW_UP)):
            if on_delta:
                await on_delta(self.answer)
            return self.answer
        return self.base(messages)

    async def test_each_question_uses_its_mode_and_only_the_review_thinks(self):
        history = [{"kind": "question", "text": "I am choosing between two trains."},
                   {"kind": "answer", "text": "One train requires a transfer."}]
        for mode, work, request in (
            (None, "plan", "Help me decide which one to take."),
            ("off", "compare", "How do those routes differ?"),
            ("auto", "direct", "Which one has a transfer?"),
            ("auto", "compare", "What would I give up by taking the earlier one?"),
            ("auto", "plan", "How could I leave time to change trains?"),
            ("on", "direct", "Which one has a transfer?"),
        ):
            with self.subTest(mode=mode, work=work):
                self.work = work
                self.calls.clear()
                options = {"thinking_mode": mode} if mode else {}
                turn = Turn(str(uuid4()), "iphone", request, "en", "UTC", datetime.now(UTC), **options)
                spoken = Mock()
                result, _ = await self.dialogue.live_reply(turn, history, spoken)
                self.assertEqual(result["text"], self.answer)
                spoken.assert_called_once_with(self.answer, "en")
                thinking = [p for p, wire in self.calls if wire["chat_template_kwargs"]["enable_thinking"]]
                review = mode == "on" or (mode == "auto" and work != "direct")
                self.assertEqual([p.endswith(SPOKEN_REVIEW) for p in thinking], [True] if review else [])
                decisions = [wire for p, wire in self.calls if p == DECIDE]
                self.assertEqual(len(decisions), int(mode in ("auto", "on")))
                if decisions:
                    context = json.loads(decisions[0]["messages"][1]["content"])
                    self.assertEqual(context["question"], request)
                    self.assertIn("transfer", str(context["history"]))
                for prompt, wire in self.calls:
                    self.assertEqual("reasoning_budget_tokens" in wire, prompt.endswith(SPOKEN_REVIEW))
                self.assertEqual(self.calls[-1][0].endswith(SPOKEN_REVIEW), review)
                self.assertNotIn(self.brief, str(result))

    async def test_private_handoff_preserves_mode_before_approval(self):
        turn = Turn(str(uuid4()), "mac", "Compare my appointments.", "en", "UTC",
                    datetime.now(UTC), thinking_mode="on")
        with patch("nex.live.public_reply.needs_unlock", return_value=True):
            result, _ = await self.dialogue.live_reply(turn, (), Mock())
        self.assertEqual(result["engine"], "private_request")
        with self.store.privacy.transaction() as db:
            payload = json.loads(db.execute("SELECT payload FROM requests WHERE id=?", (turn.id,)).fetchone()[0])
        self.assertEqual(payload["thinking_mode"], "on")
        self.assertFalse(any(wire["chat_template_kwargs"]["enable_thinking"] for _, wire in self.calls))
        self.assertEqual(chat_page(self.store)["items"], [])

    async def test_shared_question_is_available_during_generation_and_after_review_failure(self):
        entered, finish = asyncio.Event(), asyncio.Event()
        self.review_response = {"objective": "Choose a train"}
        turn = Turn(str(uuid4()), "mac", "Which train would you take?", "en", "UTC", datetime.now(UTC),
                    thinking_mode="on")

        async def delayed_review(client, messages, tokens, **options):
            if messages[0]["content"].endswith(SPOKEN_REVIEW):
                entered.set()
                await finish.wait()
            return await self.complete(client, messages, tokens, **options)

        self.dialogue.complete = delayed_review
        spoken = Mock()
        pending = asyncio.create_task(self.dialogue.live_reply(turn, (), spoken))
        try:
            await asyncio.wait_for(entered.wait(), 2)
            history = chat_page(self.store)["items"]
            self.assertEqual([(row["id"], row["text"]) for row in history], [("q-" + turn.id, turn.text)])
        finally:
            finish.set()
            result, _ = await pending
        self.assertEqual((result["engine"], result["text"]), ("model_unavailable", ""))
        spoken.assert_not_called()
        reopened = Store(self.store.root, 0, 2**20)
        self.assertNotIn("failure_code", history[0])
        self.assertEqual(chat_page(reopened)["items"], [history[0] | {"failure_code": "model_unavailable"}])

    async def test_unclassified_question_stays_out_of_shared_chat(self):
        self.dialogue.complete = AsyncMock(return_value="")
        turn = Turn(str(uuid4()), "iphone", "Which train would you take?", "en", "UTC", datetime.now(UTC))
        spoken = Mock()
        result, _ = await self.dialogue.live_reply(turn, (), spoken)
        self.assertEqual(result["engine"], "model_unavailable")
        self.assertEqual(chat_page(self.store)["items"], [])
        spoken.assert_not_called()


class RecordedThinkingTests(unittest.TestCase):
    def setUp(self):
        self.store = Store(self.enterContext(TemporaryDirectory()), 0, 2**20)
        self.worker = Worker(self.store, Mock(), Mock(), Mock())
        self.room = str(uuid4())

    def upload(self, identifier, device, mode, *, voice=True):
        headers = Message()
        for key, value in {"Content-Type": "audio/mp4", "X-Nex-Duration": "2", "X-Nex-Started": "2026-12-01T09:00:00Z",
                           "X-Nex-Mode": "voice" if voice else "ambient", "X-Nex-Language": "en"}.items():
            headers[key] = value
        if device == "watch":
            headers["X-Nex-Watch-Conversation"] = self.room
        if mode is not None:
            headers["X-Nex-Live-Thinking"] = mode
        api = Mock(headers=headers, app=SimpleNamespace(store=self.store, worker=self.worker))
        api.read.return_value = bytes(4) + b"ftyp" + bytes(32)
        API.upload(api, identifier, device)
        return api.send.call_args.args[1]

    def test_watch_retries_and_recorded_fallback_keep_mode(self):
        for device, mode, expected in (("watch", None, "off"), ("watch", "auto", "auto"),
                                       ("iphone", "on", "on"), ("mac", "off", "off"), ("iphone", None, None)):
            with self.subTest(device=device, mode=mode):
                identifier = str(uuid4())
                self.assertEqual(self.upload(identifier, device, mode), 201)
                self.assertEqual(self.upload(identifier, device, None), 200)
                if mode == "auto":
                    with self.assertRaises(RecordingConflict):
                        self.upload(identifier, device, "on")
                with self.store.connect() as db:
                    row = db.execute("SELECT * FROM recordings WHERE id=?", (identifier,)).fetchone()
                question = SimpleNamespace(target=row, neighbor=None, text="Which train should I take?")
                with patch("nex.worker.public_answer", return_value={"text": ""}) as answer:
                    self.worker.answer_spoken(question, "en", identifier)
                self.assertEqual(answer.call_args.kwargs["thinking_mode"], expected)

    def test_invalid_or_ambient_mode_is_rejected_before_audio_is_saved(self):
        for mode, voice in (("invalid", True), ("on", False)):
            with self.subTest(mode=mode, voice=voice), self.assertRaises(ValueError):
                self.upload(str(uuid4()), "iphone", mode, voice=voice)

    def test_existing_watch_queue_migrates_and_replays_original_recording(self):
        identifier = str(uuid4())
        self.assertEqual(self.upload(identifier, "watch", None), 201)
        with self.store.connect() as db:
            db.execute("ALTER TABLE recordings DROP COLUMN live_thinking_mode")
        self.store = Store(self.store.root, 0, 2**20)
        self.assertEqual(self.upload(identifier, "watch", "on"), 200)
        with self.store.connect() as db:
            row = db.execute("SELECT * FROM recordings WHERE id=?", (identifier,)).fetchone()
        self.assertIsNone(row["live_thinking_mode"])
        self.assertEqual(row["watch_conversation"], self.room)
