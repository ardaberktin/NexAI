import json
import unittest
from datetime import UTC, datetime, time, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock

from nex.conversation.goal_authorization import (
    owner_recurring_activity,
    requested_future_action,
)
from nex.conversation.goal_clarifications import compose_recurring_clarification
from nex.conversation.goal_edit_fields import edit_schema
from nex.conversation.goal_offers import accepted_offer, public_exchange
from nex.conversation.goal_tools import original_goal_request
from nex.conversation.plan import Turn, requested_schedule, select_schedule, validated
from nex.conversation.planning_schema import plan_schema
from nex.conversation.recurring_task import contains_action, plan_recurring
from nex.conversation.schedule_pattern import (
    Pattern,
    interval_minutes,
    read_delivery,
    read_pattern,
    unsupported_schedule,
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
        unchanged = {"tool_calls": [{"id": "c", "function": {"name": "leave_check_ins_as_they_are", "arguments": "{}"}}]}
        generate = AsyncMock(side_effect=[json.dumps(pattern), '{"intent":"context"}', json.dumps(unchanged)])
        _, plan = await requested_schedule(context, generate, check_in=True)
        self.assertEqual((plan.error, plan.clarify, plan.tools), ("", False, ()))

    async def test_check_in_disagreement_requires_owner_and_subject_from_the_current_message(self):
        context = {"question": "My lock is broken. Would you ask me afterwards if it works?",
                   "history": [{"role": "user", "content": "Would you contact my neighbor?"}]}
        for words, subject, expected in (("Would you ask me afterwards", "my lock", True),
                                         ("Would you contact my neighbor?", "my lock", False),
                                         ("Would you ask me afterwards", "the skylight", False)):
            choice = {"tool_calls": [{"id": "c", "function": {"name": "start_outcome_check_in",
                                  "arguments": json.dumps({"owner_request": words, "subject": subject})}}]}
            model = AsyncMock(side_effect=['{"intent":"context"}', json.dumps(choice)])
            self.assertIs(await requested_future_action(context, model, check_in=True), expected)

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
        for kind in ("activity", "timing", "agreement"):
            answers = [json.dumps(cadence), json.dumps({"activity": task}),
                       json.dumps({"content": kind})]
            generate = AsyncMock(side_effect=answers)
            plan = await select_schedule(turn, generate, turn.prompt(), goal_type="recurring")
            request = json.loads(generate.await_args_list[1].args[0][-1]["content"])
            self.assertEqual(request, {"latest_owner_message": latest, "previous_owner_messages": [previous]})
            if kind == "activity":
                self.assertEqual(plan.tools, (tool | {"query": task},))
                self.assertEqual(original_goal_request(turn, plan.tools[0]), previous + "\n\n" + latest)
            else:
                self.assertTrue(plan.clarify and plan.private)
                self.assertEqual((plan.tools, plan.clarification_tool), ((), "recurring_task"))

    async def test_recurring_activity_is_grounded_in_owner_words_and_can_be_replaced(self):
        history = [{"role": "user", "content": "Geçen hafta kartuşları saymamı hatırlat demiştim."},
                   {"role": "assistant", "content": "Would you like to place an order?"}]
        context = {"history": history, "question": "Her cuma nem sensörlerini kontrol etmemi hatırlat."}
        for words, expected in (("nem sensörlerini kontrol etmemi hatırlat", "nem sensörlerini kontrol etmemi hatırlat"),
                                ("place an order", ""), (None, "")):
            model = AsyncMock(return_value=json.dumps({"activity": words}))
            self.assertEqual(await owner_recurring_activity(context, model), expected)
        self.assertIsNone(await owner_recurring_activity(context, AsyncMock(return_value=None)))

    async def test_unclear_earlier_activity_requires_owner_authority_and_grounded_action(self):
        task = "compare the calibration cards"
        context = {"question": "Thursday works.", "history": [
            {"role": "user", "content": "Remind me to compare the calibration cards."}]}
        unclear = '{"content":"unclear"}'
        authorized = '{"intent":"request","words":"Remind me"}'
        for replies, expected in ((['{"intent":"context"}'], False), ([None], None),
                                  ([authorized, None], None),
                                  ([authorized, '{"action_words":"send","subject_words":"cards"}'], False),
                                  ([authorized, '{"action_words":"compare","subject_words":"calibration cards"}'], True)):
            self.assertIs(await contains_action(task, context, AsyncMock(side_effect=[unclear, *replies])), expected)
        for kind in ("unclear", "timing", "agreement"):
            generate = AsyncMock(return_value=json.dumps({"content": kind}))
            self.assertIs(await contains_action(context["question"], context, generate), False)
            generate.assert_awaited_once()

    async def test_missing_recurring_detail_uses_a_model_question_checked_against_unsaved_state(self):
        turn = Turn("test", "watch", "Every Thursday, please.", "en", "UTC")
        for field, missing in (("recurring_task", "activity"), ("recurring_start", "first start")):
            generate = AsyncMock(side_effect=['{"question":"Saved. Anything else?"}', "NO",
                                              '{"question":"What should the reminder be for?"}', "YES"])
            result = await compose_recurring_clarification(turn, field, generate, "Use brief questions.")
            self.assertEqual(result, "What should the reminder be for?")
            data = json.loads(generate.await_args.args[0][1]["content"])
            self.assertEqual(data["outcome"], {"status": "clarification_needed", "saved": False, "missing": missing})
            self.assertEqual(data["owner_preferences"], "Use brief questions.")
        self.assertFalse(await compose_recurring_clarification(turn, "recurring_task", AsyncMock(return_value=None), ""))

    async def test_accepting_a_public_offer_needs_verbatim_proposal_and_new_owner_approval(self):
        prior = "My seedlings wilt in the heat. Keep this to my home garden."
        offer = "Would you like a reminder to check the seedlings?"
        latest = "Yes, please do that every Thursday at eight."
        turn = Turn("test", "mac", latest, "en", "UTC", history=(
            {"kind": "question", "text": prior}, {"kind": "answer", "text": offer, "engine": "local_model"}))
        pattern = Pattern("interval", 10080, ("Thursday",), time(8), "clock")
        own_offer = '{"author":"assistant_offer"}'
        proposed = '{"offered_activity":"check the seedlings"}'
        generate = AsyncMock(side_effect=['{"activity":null}', own_offer, proposed, '{"words_of_agreement":"Yes, please do that"}',
                                          '{"content":"activity"}'])
        plan = await plan_recurring(turn, turn.prompt() | {"goal_references": []}, pattern, generate)
        goal, = plan.tools
        self.assertEqual(goal["query"], "check the seedlings")
        self.assertEqual(original_goal_request(turn, goal), prior + "\n\n" + latest)
        exchange = public_exchange(turn.history)
        for answers in (['{"author":"other"}'], [own_offer, '{"offered_activity":"check the seed"}'],
                        [own_offer, '{"offered_activity":null}'],
                        [own_offer, proposed, '{"words_of_agreement":"I approve that transfer"}'],
                        [own_offer, proposed, '{"words_of_agreement":null}']):
            self.assertEqual(await accepted_offer(exchange, latest, AsyncMock(side_effect=answers)), "")
        for metadata in ({"private": True}, {"sources": ["mail"]}, {"engine": "web"}, {"selected_tools": ["gmail"]}):
            self.assertIsNone(public_exchange((turn.history[0], turn.history[1] | metadata)))

    def test_unsaved_interval_preserves_valid_quantities_and_legacy_outcomes(self):
        for minutes, amount in ((20160, {"count": 2, "unit": "week"}), (30, {"count": 30, "unit": "minute"}),
                                (180, {"count": 3, "unit": "hour"})):
            self.assertEqual(unsupported_schedule(minutes)["unavailable_interval"], amount)
        for minutes in (None, True, -1, "20160", 10080):
            self.assertNotIn("unavailable_interval", unsupported_schedule(minutes))

    async def test_replacement_week_must_be_explicit_in_the_latest_request(self):
        cadence = {"pattern": "calendar_pattern", "count": 1, "unit": "week", "weekdays": ["Monday"],
                   "clock": "10:00", "first_start": "implicit"}
        history = [{"role": "user", "content": "İki haftada bir pazartesi kartuşları saymamı hatırlat."}]
        for latest, words, expected in (("Her pazartesi onda yapalım.", "Her pazartesi", "interval"),
                                        ("Saat onda olsun.", None, "calendar_pattern"),
                                        ("Aynı saatte olsun.", "Her pazartesi", "calendar_pattern")):
            generate = AsyncMock(side_effect=[json.dumps(cadence), '{"weekly":false}', json.dumps({"weekly_words": words})])
            pattern = await read_pattern({"history": history, "question": latest}, generate)
            self.assertEqual(pattern.kind, expected)

    async def test_noncalendar_first_start_can_be_repaired_without_rewriting_the_task(self):
        turn = Turn("test", "mac", "Check the basement sensor every hour, starting after lunch.", "en", "UTC")
        context = {"question": turn.text, "history": [], "goal_references": [], "local_time": turn.started.isoformat()}
        pattern = Pattern("interval", 60, (), None, "date")
        checked = ['{"activity":"Check the basement sensor"}', '{"content":"activity"}']
        start = (turn.started + timedelta(hours=2)).isoformat(timespec="minutes").split("+")[0]
        generate = AsyncMock(side_effect=[*checked, '{"start":"bad"}', json.dumps({"start": start})])
        plan = await plan_recurring(turn, context, pattern, generate)
        self.assertEqual(plan.tools, ({"name": "goal", "frequency": 60, "query": turn.text, "start": start},))
        self.assertEqual(json.loads(generate.await_args.args[0][-1]["content"])["rejected_start"], "bad")
        for response, error, detail in (('{"start":null}', "", "recurring_start"), (None, "model_unavailable", "")):
            plan = await plan_recurring(turn, context, pattern, AsyncMock(side_effect=[*checked, response]))
            self.assertEqual((plan.tools, plan.error, plan.clarification_tool), ((), error, detail))
            if detail:
                self.assertTrue(plan.private)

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
