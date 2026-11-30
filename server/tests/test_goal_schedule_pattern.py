import json
import unittest
from datetime import UTC, datetime, time
from types import SimpleNamespace
from unittest.mock import AsyncMock

from nex.conversation.goal_authorization import requested_future_action
from nex.conversation.goal_edit_fields import edit_schema
from nex.conversation.plan import Turn, requested_schedule, select_schedule, validated
from nex.conversation.planning_schema import plan_schema
from nex.conversation.schedule_pattern import (
    Pattern,
    interval_minutes,
    read_delivery,
    read_pattern,
)
from nex.conversation.verify_tool_reply import mail_claim_matches


class GoalSchedulePatternTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.turn = SimpleNamespace(started=datetime.fromisoformat("2026-06-01T07:00:00+00:00"), zone="UTC")
        self.context = {"question": "Check for new volunteer shifts twice an hour."}

    async def test_unrounded_period_and_weekday_subsets_never_reach_the_goal_writer(self):
        for minutes, days in ((30, []), (1440, ["Monday", "Wednesday"]), (15, ["Tuesday"])):
            with self.subTest(minutes=minutes, days=days):
                generate = AsyncMock(return_value=json.dumps({"pattern": "interval", "count": minutes, "unit": "minute",
                                      "weekdays": days, "clock": None, "first_start": "implicit"}))
                pattern, plan = await requested_schedule(self.context, generate)
                self.assertIsNone(pattern)
                self.assertEqual((plan.tools, plan.error), ((), "unsupported_goal_schedule"))

    async def test_permission_and_unavailable_classification_are_distinct(self):
        for payload, expected in (({"pattern": "no_request", "count": None, "unit": None, "weekdays": [],
                                   "clock": None, "first_start": "implicit"}, ("", False)),
                                  ({"pattern": "interval", "weekdays": "Friday"}, ("model_unavailable", False))):
            _, plan = await requested_schedule(self.context, AsyncMock(return_value=json.dumps(payload)))
            self.assertEqual((plan.error, plan.clarify, plan.tools), (*expected, ()))

    async def test_sharing_personal_context_does_not_force_a_clarification(self):
        context = {"question": "I was able to finish the photo album. I wanted to share the news."}
        pattern = {"pattern": "unspecified", "count": None, "unit": None, "weekdays": [],
                   "clock": None, "first_start": "implicit"}
        generate = AsyncMock(side_effect=[json.dumps(pattern), '{"intent":"context"}'])
        _, plan = await requested_schedule(context, generate, check_in=True)
        self.assertEqual((plan.error, plan.clarify, plan.tools), ("", False, ()))

    async def test_accepted_recurring_schedule_preserves_the_owners_task_and_source(self):
        previous = "Every other Wednesday, compare the two calibration readings in my local notebook."
        latest = "Wednesday at nine each week works for me."
        turn = Turn("test", "mac", latest, "en", "UTC", datetime.now(UTC), history=(
            {"kind": "question", "text": previous}, {"kind": "answer", "text": "Would a weekly check work?", "private": True},
        ))
        cadence = {"pattern": "interval", "count": 1, "unit": "week", "weekdays": ["Wednesday"],
                   "clock": "09:00", "first_start": "clock"}
        first = Pattern("interval", 10080, ("Wednesday",), time(9), "clock").next_clock_occurrence(turn)
        tool = {"name": "goal", "frequency": 10080, "start": first.isoformat(timespec="minutes")}
        task = "Compare the two calibration readings in my local notebook."
        def with_query(query):
            return json.dumps({"tools": [tool | {"query": query}]})

        for proposal, verdict in ((with_query(task), "YES"), ('{"tools":[]}', None)):
            answers = [json.dumps(cadence), with_query(latest), "NO", proposal]
            if verdict:
                answers.append(verdict)
            generate = AsyncMock(side_effect=answers)
            plan = await select_schedule(turn, generate, turn.prompt(), goal_type="recurring")
            review = json.loads(generate.await_args_list[2].args[0][-1]["content"])
            self.assertEqual((review["proposed_task"], review["latest_request"]), (latest, latest))
            self.assertIn({"role": "user", "content": previous}, review["conversation"])
            if verdict:
                self.assertEqual(plan.tools, (tool | {"query": task},))
            else:
                self.assertTrue(plan.clarify and plan.private)
                self.assertEqual((plan.tools, plan.clarification_tool), ((), "recurring_task"))

    async def test_cadence_without_a_clock_does_not_invent_a_first_time(self):
        payload = {"pattern": "interval", "count": 1, "unit": "hour", "weekdays": [], "clock": None, "first_start": "clock"}
        result = await read_pattern(self.context, AsyncMock(return_value=json.dumps(payload)))
        self.assertEqual((result.minutes, result.first_start), (60, "implicit"))

    async def test_arrival_trigger_can_recover_from_an_invented_weekday_restriction(self):
        raw = json.dumps({"pattern": "calendar_pattern", "count": None, "unit": None,
                          "weekdays": ["Monday", "Friday"], "clock": None, "first_start": "implicit"})
        for extra, quoted, schedule, expected in (("", "when a shift arrives", None, "unspecified"),
                (" on Monday and Friday", "when a shift arrives", "Monday and Friday", "calendar_pattern"),
                ("", "a phrase the user never said", None, "calendar_pattern")):
            question = "Tell me when a shift arrives" + extra
            generate = AsyncMock(side_effect=[raw, json.dumps({"arrival_words": quoted, "polling_schedule": schedule})])
            result = await read_pattern({"question": question, "mail_watch": True}, generate)
            self.assertEqual(result.kind, expected)

    async def test_future_action_needs_authorization_grounded_in_the_latest_message(self):
        message = "Please check on the package tomorrow."
        for decision, expected in (({"intent": "context"}, False),
                                   ({"intent": "request", "words": "check on the package tomorrow"}, True),
                                   ({"intent": "request", "words": "Notify me every hour"}, False)):
            result = await requested_future_action({"question": message}, AsyncMock(return_value=json.dumps(decision)))
            self.assertIs(result, expected)

    async def test_calendar_label_requires_independent_confirmation_of_a_fixed_week(self):
        raw = json.dumps({"pattern": "calendar_pattern", "count": 1, "unit": "week", "weekdays": ["Wednesday"],
                          "clock": "12:00", "first_start": "implicit"})
        for fixed, expected in ((True, "interval"), (False, "calendar_pattern")):
            model = AsyncMock(side_effect=[raw, json.dumps({"weekly": fixed})])
            parsed = await read_pattern({"question": "Deliver the report on Wednesdays."}, model)
            self.assertEqual(parsed.kind, expected)
            self.assertEqual(parsed.unsupported, not fixed)

    def test_interval_conversion_preserves_the_quantity_and_unit(self):
        for count, unit, result in ((15, "minute", 15), (0.5, "hour", 30), (2, "week", 20160),
                                    (True, "minute", None), (1, "unknown", None)):
            with self.subTest(count=count, unit=unit):
                self.assertEqual(interval_minutes({"count": count, "unit": unit}), result)

    async def test_requested_delivery_distinguishes_future_work_from_an_immediate_read(self):
        question = "Each morning, give me a summary of my appointments."
        for when, quote, expected in (("recurring", "Each morning", "recurring"), ("now", None, None),
                                      ("recurring", "each evening", None)):
            decision = {"when": when, "delivery_words": quote}
            self.assertEqual(await read_delivery(question, AsyncMock(return_value=json.dumps(decision))), expected)

    async def test_filter_edit_exposes_only_the_task_field(self):
        data = {"selected_goal": {"title": "Paid shifts"}, "latest_edit_request": "Only weekend openings now."}
        result = await edit_schema(data, AsyncMock(return_value='{"fields":["query"],"authorization":"Only weekend openings"}'))
        self.assertEqual(result["required"], ["query"])
        self.assertEqual(set(result["properties"]), {"query"})
        self.assertFalse(result["additionalProperties"])

    def test_gmail_planner_must_decide_search_scope_and_old_plans_still_replay(self):
        schema = plan_schema({"gmail"})["properties"]["tools"]["items"]["anyOf"][0]
        self.assertEqual(set(schema["required"]), {"name", "query", "terms"})
        for tool in ({"name": "gmail"}, {"name": "gmail", "query": "", "terms": []},
                     {"name": "gmail", "query": "summer placement", "terms": ["internship"]}):
            self.assertEqual(validated([tool]).tools, (tool,))

    def test_empty_filtered_search_cannot_establish_an_empty_inbox(self):
        search = {"status": "empty", "messages": [], "search_scope": {"query": "summer placements"}}
        self.assertTrue(mail_claim_matches("checked", search))
        self.assertFalse(mail_claim_matches("inbox_empty", search))
        self.assertTrue(mail_claim_matches("inbox_empty", search | {"search_scope": {}}))

    def test_first_weekly_run_uses_next_actual_occurrence_and_respects_delayed_start(self):
        tool = {"start": "2026-06-15T07:15", "frequency": 1440}
        for hour, first_mode, expected in ((8, "clock", "2026-06-01T08:00"), (6, "clock", "2026-06-08T06:00"),
                                           (8, "date", "2026-06-15T08:00")):
            with self.subTest(hour=hour, mode=first_mode):
                pattern = Pattern("interval", 10080, ("Monday",), time(hour), first_mode)
                self.assertEqual(pattern.bind(tool, self.turn, new_goal=True), {"frequency": 10080, "start": expected})
