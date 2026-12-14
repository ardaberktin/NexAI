import json
import tempfile
import unittest
from datetime import datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock
from uuid import uuid4

from conversation_fixtures import model, unlock
from nex.conversation.clock import CLOCK_FIELDS, DeviceClock
from nex.live.device_clock import DeviceClockTurn
from nex.live.public_reply import public_reply
from nex.privacy.public import answer, chat
from nex.store import Store

HOME = "America/Vancouver"
AWAY = "Asia/Kathmandu"
DEVICE_TIME = datetime.fromisoformat("2026-11-23T12:45:30+05:45")
READING = {
    "unix_seconds": int(DEVICE_TIME.timestamp()),
    "utc_offset_seconds": 20_700,
    "time_zone": AWAY,
}


def model_input(call):
    return json.loads(call.args[0][1]["content"])


def clock_model(basis="device_clock", compose="Your device shows 12:45 PM."):
    decision = {"capabilities": ["answer"], "language": "en", "time_basis": basis}
    return model([], compose=compose, goal_intent=json.dumps(decision))


class ChatClockTests(unittest.TestCase):
    def setUp(self):
        self.store = Store(self.enterContext(tempfile.TemporaryDirectory()), 0, 2**20)
        self.generate = clock_model()
        self.assistant = Mock(store=self.store, settings=None, generate_conversation=self.generate)

    def test_time_request_keeps_the_device_offset_without_a_place_name(self):
        result = chat(self.assistant, str(uuid4()), "iphone", "How late is it where I am?", "en", HOME,
                      device_clock=READING)
        route, writer = map(model_input, self.generate.call_args_list)
        self.assertEqual(route["local_time_zone"], AWAY)
        self.assertEqual(writer["local_time"], "2026-11-23T12:45+05:45")
        self.assertEqual(writer["local_time_display"], "12:45 PM")
        self.assertNotIn("local_time_zone", writer)
        self.assertEqual(result["engine"], "local_model")
        self.assertEqual(result["text"], "Your device shows 12:45 PM.")

    def test_queued_voice_uses_the_original_recording_time_in_the_recorders_zone(self):
        asked_at = datetime.fromisoformat("2026-11-23T07:00:30+00:00")
        output = Mock()
        result = answer(self.assistant, self.store.privacy, str(uuid4()), "watch", "What's the time?", "en", AWAY,
                        asked_at=asked_at, spoken=True, emit=output)
        writer = model_input(self.generate.call_args)
        self.assertEqual(writer["local_time"], "2026-11-23T12:45+05:45")
        self.assertEqual(writer["local_time_display"], "12:45 PM")
        self.assertNotIn("local_time_zone", writer)
        output.assert_called_once_with(result["text"], "en")

    def test_off_and_legacy_clients_use_the_routing_decision_without_an_extra_call(self):
        for mode, question in (("off", "hello how are you"), (None, "How's it going?"), ("off", "Which city is this?")):
            with self.subTest(question=question):
                generate = clock_model("supplied", "Model response.")
                self.assistant.generate_conversation = generate
                result = chat(self.assistant, str(uuid4()), "mac", question, "en", HOME, device_clock=READING,
                              thinking_mode=mode)
                route, writer = generate.call_args_list
                self.assertIn("time_basis", route.args[0].response_format["json_schema"]["schema"]["required"])
                self.assertEqual(model_input(route)["latest_message"], question)
                self.assertEqual(model_input(writer)["question"], question)
                self.assertTrue(CLOCK_FIELDS.isdisjoint(model_input(writer)))
                self.assertEqual(result["text"], "Model response.")

    def test_explicit_zone_request_survives_retry_with_the_original_sample(self):
        identifier = str(uuid4())
        question = "Which time zone is the device set to?"
        self.assistant.generate_conversation = clock_model("device_zone", lambda _: None)
        failed = chat(self.assistant, identifier, "iphone", question, "en", HOME, device_clock=READING)
        self.assertEqual(failed["engine"], "model_unavailable")
        self.assistant.generate_conversation = clock_model("supplied", "Model's zone answer.")
        result = chat(self.assistant, identifier, "iphone", question, "en", HOME)
        self.assertEqual(result["text"], "Model's zone answer.")
        self.assertEqual(model_input(self.assistant.generate_conversation.call_args)["local_time_zone"], AWAY)

    def test_fallback_planner_can_request_a_reading_but_missing_or_invalid_choices_expose_none(self):
        for basis, question in (("device_clock", "What's the time?"), ("unknown", "Hi there"), (None, "Hello")):
            with self.subTest(basis=basis):
                plan = {"tools": []}
                if basis:
                    plan["time_basis"] = basis
                generate = Mock(side_effect=["unrecognized route", json.dumps(plan), "Model response."])
                self.assistant.generate_conversation = generate
                chat(self.assistant, str(uuid4()), "mac", question, "en", HOME, device_clock=READING)
                _, fallback, writer = generate.call_args_list
                self.assertEqual(model_input(fallback)["local_time_zone"], AWAY)
                self.assertIn("time_basis", fallback.args[0].response_format["json_schema"]["schema"]["required"])
                self.assertEqual(model_input(writer)["question"], question)
                self.assertEqual(CLOCK_FIELDS.isdisjoint(model_input(writer)), basis != "device_clock")

    def test_private_approval_preserves_the_requested_clock_scope(self):
        session = unlock(self.store)
        for basis, question in (("device_zone", "What's my configured time zone?"), ("supplied", "Where am I?")):
            with self.subTest(basis=basis):
                identifier = str(uuid4())
                write = Mock(return_value="Model answer.")
                self.assistant.generate_conversation = clock_model(basis, write)
                chat(self.assistant, identifier, "mac", question, "en", HOME, device_clock=READING, force=True)
                chat(self.assistant, identifier, "mac", question, "en", HOME, session=session)
                write.assert_called_once()
                writer, = write.call_args.args
                self.assertNotIn("goal_schedule_capabilities", writer)
                self.assertEqual(writer.get("local_time_zone"), AWAY if basis == "device_zone" else None)
                self.assertEqual(CLOCK_FIELDS.isdisjoint(writer), basis == "supplied")

    def test_device_offset_takes_precedence_over_the_servers_time_zone_rules(self):
        sample = READING | {"time_zone": HOME, "utc_offset_seconds": -7 * 3600}
        clock = DeviceClock.read(sample)
        self.assertEqual(clock.local_time().isoformat(), "2026-11-23T00:00:30-07:00")


class LiveClockTests(unittest.IsolatedAsyncioTestCase):
    async def test_live_voice_waits_for_a_clock_sample_from_its_own_turn(self):
        identifier = str(uuid4())
        pending = DeviceClockTurn(identifier)
        message = {"device_clock": READING}
        pending.receive(message | {"id": "another-turn"})
        self.assertFalse(pending.reply.done())
        pending.receive(message | {"id": identifier})

        voice = SimpleNamespace(id=identifier, device="iphone", text="How late is it where I am?",
                                language="en", zone=HOME, started=datetime.fromisoformat("2026-11-23T06:00:00+00:00"),
                                journal=None, coordinates=None)
        generate = clock_model()
        store = Store(self.enterContext(tempfile.TemporaryDirectory()), 0, 2**20)
        dialogue = SimpleNamespace(complete=AsyncMock(side_effect=lambda _, messages, *args, **kwargs: generate(messages)),
                                   local=object(), memory=store)
        read_clock = AsyncMock(side_effect=lambda _: pending.reply.result())
        output = Mock()
        result = await public_reply(dialogue, voice, [], output, read_clock=read_clock)

        read_clock.assert_awaited_once_with(identifier)
        route, writer = map(model_input, generate.call_args_list)
        self.assertEqual(route["local_time_zone"], AWAY)
        self.assertEqual(writer["local_time"], "2026-11-23T12:45+05:45")
        self.assertEqual(writer["local_time_display"], "12:45 PM")
        self.assertNotIn("local_time_zone", writer)
        self.assertEqual(result["text"], "Your device shows 12:45 PM.")
        output.assert_called_once_with(result["text"], "en")
