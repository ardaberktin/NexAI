import json
import unittest
from tempfile import TemporaryDirectory
from unittest.mock import AsyncMock
from uuid import uuid4

from nex.clock_alerts import ClockAlerts
from nex.conversation.clock_evidence import CHECK_TIMING, CHOOSE_SOURCE, READ_TIMING
from nex.conversation.clock_planning import plan_clock
from nex.conversation.clock_tool import clock_call
from nex.conversation.plan import Plan, Turn
from nex.conversation.reply import run
from nex.store import Store


def proposed(name, words, **fields):
    arguments = {"kind": "timer", "timing_words": words, **fields}
    function = {"name": name, "arguments": json.dumps(arguments)}
    return json.dumps({"tool_calls": [{"id": "clock-1", "function": function}]})


class ClockEvidenceTests(unittest.IsolatedAsyncioTestCase):
    async def test_whole_request_without_timing_cannot_authorize_any_clock_form(self):
        missing = '{"words":null}'
        for name, fields in (("start_after_interval", {"duration_seconds": 1800}),
                             ("set_at_clock_time", {"local_time": "17:00"}),
                             ("set_on_date", {"local_at": "2026-12-05T17:00"})):
            with self.subTest(name=name):
                turn = Turn("test", "mac", "Start a timer.", "en", "UTC")
                generate = AsyncMock(side_effect=[proposed(name, turn.text, **fields), missing])
                plan = await plan_clock(turn, turn.prompt(), generate)
                self.assertEqual((plan.tools, plan.clarify, plan.clarification_tool), ((), True, "clock"))
                messages = generate.await_args.args[0]
                self.assertEqual(messages[0]["content"], READ_TIMING)
                self.assertEqual(json.loads(messages[1]["content"]), {"earlier_owner_requests": [], "latest_request": turn.text})

    async def test_interval_repair_uses_the_independent_seconds_and_preserves_the_request(self):
        turn = Turn("test", "mac", "Start another for the same length.", "en", "UTC",
                    history=({"kind": "question", "text": "Set a timer for half a minute."},
                             {"kind": "answer", "text": "A timer was started."}))
        wrong = proposed("start_after_interval", "half a minute", duration_seconds=1800)
        right = proposed("start_after_interval", "half a minute", duration_seconds=30)
        generate = AsyncMock(side_effect=[wrong, '{"message_number":1}', '{"words":"half a minute"}',
                                          '{"comparison":"different"}', right, '{"comparison":"same"}'])
        plan = await plan_clock(turn, turn.prompt(), generate)
        self.assertEqual(plan.tools, ({"name": "clock", "operation": "create", "kind": "timer", "duration_seconds": 30},))
        messages = [call.args[0] for call in generate.await_args_list]
        self.assertEqual(messages[1][0]["content"], CHOOSE_SOURCE)
        self.assertEqual(json.loads(messages[1][1]["content"])["earlier_owner_requests"],
                         [{"number": 1, "text": "Set a timer for half a minute."}])
        self.assertEqual(json.loads(messages[2][1]["content"]), {"earlier_owner_requests": [], "latest_request": turn.history[0]["text"]})
        self.assertEqual(messages[3][0]["content"], CHECK_TIMING)
        self.assertEqual(messages[4][-1]["tool_call_id"], "clock-1")
        self.assertEqual(json.loads(messages[5][1]["content"])["proposal"], {"duration_seconds": 30})

    async def test_unavailable_or_unquoted_evidence_never_creates_the_clock(self):
        turn = Turn("test", "mac", "Could you set an alarm?", "en", "UTC")
        for result, error in ((None, "model_unavailable"), ('{"words":"at seven"}', "")):
            with self.subTest(result=result):
                candidate = proposed("set_at_clock_time", turn.text, local_time="07:00")
                plan = await plan_clock(turn, turn.prompt(), AsyncMock(side_effect=[candidate, result]))
                self.assertFalse(plan.tools)
                self.assertEqual(plan.error, error)

    async def test_quoted_deadline_stays_a_wall_clock_operation(self):
        turn = Turn("test", "mac", "Ring an alarm at noon.", "en", "UTC")
        candidate = proposed("set_at_clock_time", "at noon", local_time="12:00")
        plan = await plan_clock(turn, turn.prompt(), AsyncMock(side_effect=[candidate, '{"words":"at noon"}', '{"comparison":"same"}']))
        self.assertEqual(plan.tools[0]["local_time"], "12:00")

    async def test_restored_plan_rechecks_the_owner_and_recovers_a_committed_alert_by_request_id(self):
        store = Store(self.enterContext(TemporaryDirectory()), 0, 2**20)
        tool = {"name": "clock", "operation": "create", "kind": "timer", "duration_seconds": 30}
        turn = Turn(str(uuid4()), "mac", "Start a timer.", "en", "UTC")
        missing = AsyncMock(return_value='{"words":null}')
        self.assertEqual((await clock_call(store, turn, tool, missing))["status"], "needs_detail")
        self.assertEqual(ClockAlerts(store).overview(), [])
        turn = Turn(str(uuid4()), "mac", "Start one for half a minute.", "en", "UTC")
        half_minute = AsyncMock(side_effect=['{"words":"half a minute"}', '{"comparison":"same"}'])
        receipt = await clock_call(store, turn, tool, half_minute)
        retry = Turn(turn.id, "mac", turn.text, "en", "UTC")
        offline = AsyncMock(return_value=None)
        self.assertEqual(await clock_call(store, retry, tool, offline), receipt)
        self.assertEqual(len(ClockAlerts(store).overview()), 1)
        offline.assert_not_awaited()

    async def test_queued_clock_with_an_unavailable_model_surfaces_the_app_status(self):
        store = Store(self.enterContext(TemporaryDirectory()), 0, 2**20)
        turn = Turn(str(uuid4()), "mac", "Start a timer.", "en", "UTC")
        tool = {"name": "clock", "operation": "create", "kind": "timer", "duration_seconds": 1800}
        unavailable = AsyncMock(return_value=None)
        answer = await run(store, turn, Plan((tool,)), unavailable, private=True)
        self.assertEqual((answer["text"], answer["engine"]), ("", "model_unavailable"))
        unavailable.assert_awaited_once()
        self.assertEqual(ClockAlerts(store).overview(), [])

    async def test_an_unrelated_prior_alert_and_a_fabricated_deadline_are_both_refused(self):
        store = Store(self.enterContext(TemporaryDirectory()), 0, 2**20)
        turn = Turn(str(uuid4()), "mac", "Start a new timer.", "en", "UTC",
                    history=({"kind": "question", "text": "Set a timer for twenty minutes."},))
        tool = {"name": "clock", "kind": "timer", "operation": "create", "duration_seconds": 1200}
        model = AsyncMock(side_effect=['{"message_number":0}', '{"words":"twenty minutes"}'])
        self.assertEqual((await clock_call(store, turn, tool, model))["status"], "needs_detail")
        turn = Turn(str(uuid4()), "mac", "Wake me at seven.", "en", "UTC")
        tool = {"name": "clock", "kind": "alarm", "operation": "create", "local_time": "19:30"}
        model = AsyncMock(side_effect=['{"words":"at seven"}', '{"comparison":"different"}'])
        self.assertEqual((await clock_call(store, turn, tool, model))["status"], "needs_detail")
        self.assertEqual(ClockAlerts(store).overview(), [])
