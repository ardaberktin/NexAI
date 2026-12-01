"""Ground browser follow-ups and mail confirmations in the original operation."""

import json
import unittest
from unittest.mock import AsyncMock

from nex.conversation.plan import plan_messages, validated
from nex.conversation.planning_schema import plan_schema
from nex.conversation.reply import compose
from nex.conversation.sync import make_turn
from nex.conversation.tools import Evidence


class ConversationSourceReceiptTests(unittest.IsolatedAsyncioTestCase):
    async def test_inspection_retries_against_saved_cadence_and_next_run(self):
        turn = make_turn("query", "mac", "What have I set up?", "en", "UTC")
        for minutes, recurrence in ((15, {"count": 15, "unit": "minute"}), (1440, {"count": 1, "unit": "day"}),
                                    (10080, {"count": 1, "unit": "week"}), (0, None)):
            goal = {"action": "inspected", "title": "Meter report", "prompt": "Read the shop meter",
                    "status": "active", "frequency_minutes": minutes, "schedule_text": "March 6 at 9:00 AM",
                    "watch_provider": "gmail", "check_in": False, "pdf_enabled": True}
            with self.subTest(minutes=minutes):
                model = AsyncMock(side_effect=["Incomplete description.", "NO", "Revised description.", "YES"])
                reply = await compose(turn, {"manage_goal": Evidence(goal, goal_id="g")}, model)
                self.assertEqual(reply, "Revised description.")
                for call in model.await_args_list:
                    data = json.loads(call.args[0][-1]["content"])
                    saved = data["existing_goal"]
                    self.assertEqual((saved["task"], saved["status"]), ("Read the shop meter", "active"))
                    self.assertEqual((saved["recurrence"], saved["next_run"]), (recurrence, goal["schedule_text"]))
                    self.assertTrue(saved["pdf_enabled"])
                    self.assertEqual(saved["watch_provider"], "gmail")
                self.assertNotIn("recurrence", goal)

    def test_browser_planning_distinguishes_visited_page_from_listed_destination(self):
        page, link = "https://example.org/meeting", "https://example.org/agenda"
        history = [
            {"kind": "question", "text": "List its links."},
            {"kind": "answer", "engine": "browser", "text": f"Agenda {link}", "sources": [page]},
            {"kind": "question", "text": "What is in my notes?"},
            {"kind": "answer", "engine": "private_request", "text": "Saved.", "sources": [link]},
        ]
        turn = make_turn("query", "mac", "Search the same page.", "en", "UTC", history=history)
        data = turn.prompt(planning=True)
        for name in ("browser", "memory"):
            schema = plan_schema({name})
            messages = plan_messages(turn, "Select arguments.", data, {name}, schema)
            request = json.loads(messages[-1]["content"])
            if name == "browser":
                self.assertEqual(request["last_page_inspected"], page)
                self.assertIn("action", schema["properties"]["tools"]["items"]["anyOf"][0]["required"])
            else:
                self.assertNotIn("last_page_inspected", request)
        self.assertNotIn("last_page_inspected", data)
        legacy = {"name": "browser", "url": page}
        self.assertEqual(validated([legacy]).tools, (legacy,))

    async def test_mail_writer_receives_one_scheduling_record_with_its_actual_status(self):
        turn = make_turn("query", "mac", "Search my mail and remind me tomorrow.", "en", "UTC")
        mail = Evidence({"status": "ok", "messages": [{"subject": "Orchard"}]})
        cases = (
            ("goal", "goal-id", {"status": "active", "schedule_text": "March 6 at 09:00"}, "one_time_reminder"),
            ("goal", None, {"status": "incomplete"}, "one_time_reminder"),
            ("goal", "goal-id", {"status": "active", "frequency_minutes": 1440}, "goal"),
            ("goal", "goal-id", {"status": "active", "watch_provider": "gmail", "frequency_minutes": 60}, "goal"),
            ("manage_goal", "goal-id", {"status": "active", "updated": True}, "manage_goal"),
        )
        for source, identifier, fields, expected in cases:
            with self.subTest(source=source, fields=fields):
                generate = AsyncMock(return_value="Model output.")
                evidence = {"gmail": mail, source: Evidence(fields, goal_id=identifier)}
                self.assertEqual(await compose(turn, evidence, generate), "Model output.")
                request = json.loads(generate.await_args.args[0][-1]["content"])
                self.assertEqual(request["tools"], {"gmail": mail.data, expected: fields | {"saved": bool(identifier)}})
                self.assertEqual(evidence[source].data, fields)

        generate = AsyncMock(return_value="Model output.")
        goal = Evidence({"status": "active"}, goal_id="goal-id")
        clock = Evidence({"status": "scheduled", "kind": "timer"})
        await compose(turn, {"gmail": mail, "goal": goal, "clock": clock}, generate)
        request = json.loads(generate.await_args.args[0][-1]["content"])
        self.assertEqual(request["tools"], {"gmail": mail.data, "goal": goal.data | {"saved": True}, "clock": clock.data})
