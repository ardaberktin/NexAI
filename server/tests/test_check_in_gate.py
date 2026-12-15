import asyncio
import json
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

from nex.live.check_in_gate import CheckInGate


class CheckInGateTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.classify = AsyncMock()
        self.attention = SimpleNamespace(room=None, dialogue=SimpleNamespace(classify=self.classify))
        self.invitation = "Have a moment to talk?"
        self.gate = CheckInGate(self.attention, self.invitation)

    async def resolve(self, text, *, history=()):
        return await self.gate.resolve(text, bytearray(b"candidate"), b"prior audio", "auto", history=history)

    def model_data(self):
        messages = self.classify.await_args.args[0]
        return json.loads(messages[-1]["content"])

    async def test_natural_replies_are_classified_in_full_and_forwarded_verbatim(self):
        for text, code, expected in (
            ("Yes", "1", "accept"),
            ("Mhm.", "1", "accept"),
            ("What did you have in mind?", "1", "accept"),
            ("Dinliyorum.", "1", "accept"),
            ("No", "2", "decline"),
            ("I'd rather leave it there.", "2", "decline"),
            ("Actually, what time is it?", "4", "request"),
        ):
            with self.subTest(text=text):
                self.classify.return_value = code
                self.assertEqual(await self.resolve(text), text)
                self.assertEqual(self.gate.decision, expected)
                data = self.model_data()
                self.assertEqual(data["spoken_invitation"], self.invitation)
                self.assertEqual(data["latest_utterance"], text)
                self.assertEqual(data["language"], "auto")
                self.assertIsNone(data["other_speakers_or_media"])
                schema = self.classify.await_args.args[0].response_format["json_schema"]["schema"]
                self.assertEqual(schema, {"type": "integer", "enum": [0, 1, 2, 3, 4]})
                self.assertEqual(self.classify.await_args.kwargs["limit"], 1)

    async def test_only_public_context_reaches_the_decision(self):
        self.classify.return_value = "4"
        history = [
            {"kind": "question", "text": "private question"},
            {"kind": "answer", "text": "private reply", "engine": "private_request"},
            {"kind": "question", "text": "Our topic?", "selected": "private metadata"},
            {"kind": "answer", "text": "Pronunciation", "sources": ["private document"]},
        ]
        await self.resolve("Sure", history=history)
        self.assertEqual(self.model_data()["recent_nex_conversation"], [
            {"role": "user", "content": "Our topic?"}, {"role": "assistant", "content": "Pronunciation"},
        ])
        history[-1]["private"] = True
        await self.resolve("Sure", history=history)
        self.assertEqual(self.model_data()["recent_nex_conversation"], [])

    async def test_followups_use_the_latest_exchange_without_reaccepting_the_invitation(self):
        history = [
            {"kind": "question", "text": "How could I take a break?"},
            {"kind": "answer", "text": "A short walk might help. Want more ideas?"},
        ]
        self.classify.side_effect = ["4", "2", "1"]
        self.assertEqual(await self.resolve("Yes", history=history), "Yes")
        self.assertEqual(self.gate.decision, "request")
        messages = self.classify.await_args.args[0]
        self.assertNotIn(1, messages.response_format["json_schema"]["schema"]["enum"])
        self.assertEqual(await self.resolve("I'm all set.", history=history), "I'm all set.")
        self.assertEqual(self.gate.decision, "decline")
        self.assertEqual(await self.resolve("Yes", history=history), "")
        self.assertEqual(self.gate.decision, "unavailable")

    async def test_only_the_latest_deferral_supplies_a_duration(self):
        self.classify.side_effect = ["3", "30", "3", "0", "3", "5", "0"]
        history = [
            {"kind": "question", "text": "How long will it take?"},
            {"kind": "answer", "text": "Fifteen minutes."},
        ]
        for text, expected in (
            ("Give me half an hour.", 30),
            ("Once I'm off this call, please.", None),
            ("Ask again in five minutes.", 5),
        ):
            with self.subTest(text=text):
                self.assertEqual(await self.resolve(text, history=history), text)
                self.assertEqual(self.gate.decision, "defer")
                self.assertEqual(self.gate.delay_minutes, expected)
                self.assertEqual(self.model_data(), {"language": "auto", "latest_utterance": text})
        self.assertEqual(await self.resolve("Okay"), "")
        self.assertIsNone(self.gate.delay_minutes)

    async def test_independent_scheduling_requests_go_to_the_planner_without_delay_extraction(self):
        self.classify.return_value = "4"
        for text in ("I need a reminder in twenty minutes to call Mia.", "Set a timer for twenty minutes."):
            with self.subTest(text=text):
                self.classify.reset_mock()
                self.assertEqual(await self.resolve(text), text)
                self.classify.assert_awaited_once()
                self.assertEqual(self.model_data()["latest_utterance"], text)
                self.assertEqual(self.gate.decision, "request")
                self.assertIsNone(self.gate.delay_minutes)

    async def test_failed_duration_lookup_never_supplies_a_default(self):
        for invalid in ("", "true", "-1", "1441", "1.5", '"10"', None, TimeoutError()):
            with self.subTest(result=invalid):
                self.classify.side_effect = ["3", invalid]
                self.assertEqual(await self.resolve("Ask me later."), "")
                self.assertEqual(self.gate.decision, "unavailable")
                self.assertIsNone(self.gate.delay_minutes)

    async def test_echo_and_other_conversation_cannot_force_a_turn(self):
        self.classify.side_effect = ["0", "0", "1"]
        self.assertEqual(await self.resolve(self.invitation), "")
        self.classify.assert_not_awaited()
        self.assertEqual(await self.resolve("Go ahead, Alex."), "")
        self.assertEqual(self.model_data()["recent_ambient_speech"], [])
        self.assertEqual(await self.resolve("Okay"), "")
        self.assertEqual(self.model_data()["recent_ambient_speech"], ["Go ahead, Alex."])
        self.assertEqual(self.gate.decision, "ignore")
        self.assertEqual(await self.resolve("Okay"), "Okay")
        self.assertEqual(self.gate.recent, [])

    async def test_partial_playback_uses_the_spoken_reply_and_ignores_punctuation(self):
        history = [
            {"kind": "question", "text": "Any suggestions?"},
            {"kind": "answer", "text": "Full Chat response.", "spoken_text": "A quick break might help."},
        ]
        self.classify.return_value = "4"
        self.assertEqual(await self.resolve("Quick BREAK might help!", history=history), "")
        self.classify.assert_not_awaited()
        self.assertEqual(await self.resolve("Break?", history=history), "Break?")
        self.assertEqual(self.model_data()["recent_nex_conversation"][-1]["content"], history[-1]["spoken_text"])

    async def test_other_speakers_and_media_block_even_an_explicit_address(self):
        room = self.attention.room = SimpleNamespace(busy=Mock(side_effect=[True, False]))
        self.classify.return_value = "1"
        self.assertEqual(await self.resolve("Hey Nex, please continue."), "")
        self.assertEqual(self.gate.decision, "ignore")
        room.busy.assert_called_once_with(b"candidate", b"prior audio")
        self.classify.assert_not_awaited()
        self.assertEqual(await self.resolve("Okay"), "Okay")
        self.assertFalse(self.model_data()["other_speakers_or_media"])
        self.assertEqual(self.model_data()["recent_ambient_speech"], [])
        self.assertEqual(await self.resolve("..."), "")
        self.assertEqual(self.gate.decision, "ignore")
        self.classify.assert_awaited_once()

    async def test_invalid_decisions_and_inference_failures_are_distinct_from_silence(self):
        invalid = ["", "YES", "1.", "5", None, TimeoutError()]
        self.classify.side_effect = [*invalid, "0", asyncio.CancelledError()]
        for result in invalid:
            with self.subTest(result=result):
                self.assertEqual(await self.resolve("Please go on."), "")
                self.assertEqual(self.gate.decision, "unavailable")
                self.assertEqual(self.gate.recent, [])
        self.assertEqual(await self.resolve("Please go on."), "")
        self.assertEqual(self.gate.decision, "ignore")
        with self.assertRaises(asyncio.CancelledError):
            await self.resolve("Please go on.")
