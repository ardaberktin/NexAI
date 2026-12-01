import json
import unittest
from datetime import time
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

from nex.accounts.task_fields import apply_fields, bind_scheduled_fields, field_request
from nex.accounts.write_tools import ACTIONS
from nex.conversation.goal_lookup import shared_title_candidates
from nex.conversation.local_deadline import matches_deadline
from nex.conversation.plan import Plan, Turn
from nex.conversation.question_quotes import question_page, select_quotes
from nex.conversation.routing_prompt import route_turn
from nex.conversation.verify_tool_reply import verified_tool_reply
from nex.conversation_recall import QuestionCandidates
from nex.mcp.request_scope import SCHEMA, review_scope
from nex.mcp.scheduled_scope import required_sources
from nex.mcp.tool import Tool
from nex.privacy.planned import review_goal_scope
from nex.scheduled_plan import fits_sources, plan_for, read_plan
from test_mcp_connections import IMMEDIATE_SCOPE


class ScopeTests(unittest.IsolatedAsyncioTestCase):
    async def test_unlocked_directory_is_available_when_distinguishing_goal_inspection_from_a_fresh_read(self):
        for question, target in [("What is my orchid report configured to do?", "inspect"),
                                 ("What does today's orchid report email say?", "gmail")]:
            turn = Turn("test", "mac", question, "en", "UTC", goal_titles=("Orchid report",))
            model = AsyncMock(side_effect=[json.dumps({"capabilities": [label], "language": "en"})
                                          for label in ("inspect", target)])
            route = await route_turn(turn, model, turn.prompt())
            self.assertEqual(route.label, "inspect" if target == "inspect" else "general")
            if target == "gmail":
                self.assertIn("gmail", route.tools)
            user_input = json.loads(model.await_args.args[0][-1]["content"])
            self.assertEqual(user_input["available_saved_goals"], ["Orchid report"])

    def test_decoder_cannot_schedule_or_require_a_provider_from_a_missing_quote(self):
        combinations = set()
        for shape in SCHEMA["anyOf"]:
            fields = shape["properties"]
            has_time = fields["time_expression"]["type"] == "string"
            has_source = fields["lookup_words"]["type"] == "string"
            if not has_time:
                self.assertEqual(fields["applies_to"], {"const": "no_scheduled_invocation"})
            if not has_source:
                self.assertEqual(fields["lookup_source"], {"const": "none"})
            combinations.add((has_time, has_source))
        self.assertEqual(combinations, {(False, False), (False, True), (True, False), (True, True)})

    async def scope(self, question, fields, *reviews):
        model = AsyncMock(side_effect=[json.dumps(IMMEDIATE_SCOPE | fields), *reviews])
        tools = {"create": ("Fixture", Tool("create", "Create the requested item",
                                          {"properties": {"start": {"format": "date-time"}}}, False))}
        return await review_scope(model, question, [], tools, "general", frozenset())

    async def test_deferred_invocation_requires_both_a_literal_time_and_an_independent_decision(self):
        fields = {"time_expression": "after lunch", "applies_to": "one_future_invocation"}
        self.assertEqual(await self.scope("Check the status after lunch.", fields, "YES"), ("schedule", set()))
        self.assertEqual(await self.scope("Create the event for after lunch.", fields, "NO"), ("general", set()))
        self.assertEqual(await self.scope("Check the status at sunrise.", fields), ("clarify", set()))

    async def test_grounded_read_is_required_and_model_supplied_instructions_cannot_add_a_read(self):
        fields = {"lookup_source": "mailbox", "lookup_words": "Read the grant notice"}
        self.assertEqual(await self.scope("Read the grant notice and add a task.", fields), ("mixed", {"gmail"}))
        self.assertEqual(await self.scope("Add a task to call the library.", fields), ("clarify", set()))
        self.assertEqual(await self.scope("Add a task.", {"lookup_source": [], "applies_to": {}}), ("model_unavailable", set()))

    async def test_timing_on_a_lookup_with_no_date_argument_defers_dispatch(self):
        model = AsyncMock(return_value=json.dumps(IMMEDIATE_SCOPE | {"time_expression": "after lunch", "applies_to": "one_future_invocation"}))
        tools = {"lookup": ("Fixture", Tool("lookup", "Read stock", {"properties": {"sku": {"type": "string"}}}, True))}
        result = await review_scope(model, "Check stock after lunch.", [], tools, "mixed", frozenset())
        self.assertEqual(result, ("schedule", set()))
        model.assert_awaited_once()

    async def test_repeated_invocation_cannot_be_written_as_a_single_due_date(self):
        scope = IMMEDIATE_SCOPE | {"time_expression": "Each Monday", "applies_to": "repeated_invocations"}
        model = AsyncMock(return_value=json.dumps(scope))
        task = Tool("create", "Create a task", {"properties": {"due": {"format": "date-time"}}}, False)
        result = await review_scope(model, "Each Monday add a task.", [], {"create": ("Tasks", task)},
                                    "schedule", frozenset())
        self.assertEqual(result, ("recurring", set()))
        model.assert_awaited_once()

    async def test_grounded_item_time_recovers_a_calendar_action_and_an_unquoted_fake_schedule(self):
        event = Tool("create_event", "Create a calendar event", {"properties": {"start": {"type": "string"}}}, False)
        catalog = {"create": ("calendar", event)}
        intent = json.dumps(IMMEDIATE_SCOPE | {"time_expression": "tomorrow", "applies_to": "one_future_invocation"})
        model = AsyncMock(side_effect=[intent, "NO"])
        self.assertEqual(await review_scope(model, "Add my event tomorrow.", [], catalog, "schedule", frozenset()),
                         ("general", set()))
        model = AsyncMock(return_value=json.dumps(IMMEDIATE_SCOPE))
        self.assertEqual(await review_scope(model, "Send my message.", [], catalog, "clarify", frozenset()),
                         ("general", set()))

    async def test_conflicting_connected_schedule_needs_grounded_authorization(self):
        operation = Tool("relocate", "Relocate a stored item", {"properties": {"bin": {"type": "string"}}}, False)
        catalog = {"relocate": ("Warehouse", operation)}
        for request, decision, quote, expected in (
            ("Move the samples to C2.", "immediate", "Move the samples", "general"),
            ("When the truck arrives, move the samples.", "once_later", "When the truck arrives", "schedule"),
            ("Her sevkiyatta numuneleri taşı.", "recurring", "Her sevkiyatta", "recurring"),
            ("Prepare a draft of the instruction.", "clarify", "", "clarify"),
            ("Wait until I confirm.", "immediate", "Move now", "clarify"),
        ):
            with self.subTest(request=request):
                model = AsyncMock(side_effect=[json.dumps(IMMEDIATE_SCOPE), json.dumps({"when": decision, "words": quote})])
                self.assertEqual(await review_scope(model, request, [], catalog, "schedule", frozenset()),
                                 (expected, frozenset()))
        request = "Read the incoming ticket and move its samples to C2."
        scope = IMMEDIATE_SCOPE | {"lookup_words": "Read the incoming ticket", "lookup_source": "mailbox"}
        model = AsyncMock(side_effect=[json.dumps(scope), json.dumps({"when": "immediate", "words": "move its samples"})])
        self.assertEqual(await review_scope(model, request, [], catalog, "schedule", frozenset()), ("mixed", {"gmail"}))

    def test_task_uses_the_requested_name_and_excludes_an_unspecified_due_date(self):
        result = apply_fields({"title": "Add File receipts", "due": "2030-04-05T12:00:00Z"},
                              {"instruction_prefix": "Add", "title_words": "File receipts", "due_words": None},
                              ["Add File receipts to my list."])
        self.assertEqual(result, {"title": "File receipts"})
        due = "2030-04-05T12:00:00Z"
        fields = {"instruction_prefix": "Add", "title_words": "File receipts", "due_words": "due Friday at noon"}
        self.assertEqual(apply_fields({"title": "File receipts", "due": due}, fields,
                                      ["Add File receipts to my list, due Friday at noon."])["due"], due)
        with self.assertRaises(ValueError):
            apply_fields({"title": "File receipts", "due": due}, fields, ["Add File receipts to my list."])

    def test_opening_command_and_repeated_verb_in_a_task_name_are_distinct_spans(self):
        fields = {"instruction_prefix": "Put", "title_words": "Put Paint gate", "due_words": None}
        for request, expected in [("Put Paint gate on my list.", "Paint gate"),
                                  ("Put the task called Put Paint gate on my list.", "Put Paint gate")]:
            result = apply_fields({"title": "Put Paint gate"}, fields, [request])
            self.assertEqual(result["title"], expected)

    async def test_calendar_destination_with_no_lookup_quote_requires_an_independent_source_check(self):
        tool = Tool("add", "Create an event", {"properties": {"start": {"type": "string"}}}, False)
        request = "Add the lunch event tomorrow, based on my note."
        first = IMMEDIATE_SCOPE | {"time_expression": "tomorrow", "applies_to": "field_on_created_item",
                                   "lookup_words": None, "lookup_source": "calendar"}
        for source, words, outcome in [("none", None, ("general", set())),
                                      ("recordings", "my note", ("mixed", {"archive"})),
                                      ("mailbox", "check email", ("clarify", set()))]:
            model = AsyncMock(side_effect=[json.dumps(first), json.dumps({"source": source, "words": words})])
            self.assertEqual(await review_scope(model, request, [], {"add": ("Calendar", tool)}, "general", set()), outcome)

    def test_title_span_is_bounded_by_the_proposed_name_and_keeps_the_destination_separate(self):
        request = "Put Collect invoices on my Home list, due Friday."
        data, schema = field_request({"title": "Put Collect invoices", "list": "Home"}, request)
        self.assertEqual(data["destination_list"], "Home")
        self.assertIn("Collect invoices", schema["properties"]["title_words"]["enum"])
        self.assertNotIn("Home", schema["properties"]["title_words"]["enum"])
        with self.assertRaises(ValueError):
            field_request({"due": "2031-02-05"}, request)

    async def test_latest_eligible_archived_question_uses_storage_order_and_keeps_its_cursor(self):
        entries = (("Hello", "q-3", {"turn": "3"}), ("Where is the library?", "q-2", {"turn": "2"}),
                   ("Who founded it?", "q-1", {"turn": "1"}))
        model = AsyncMock(return_value='{"kinds":["other","request","request"]}')
        result = await select_quotes(QuestionCandidates(1, entries), model)
        self.assertEqual(result, ({"questions": ["Where is the library?"]}, ["q-2"], {"turn": "2"}))

    async def test_question_pagination_can_continue_or_start_fresh_with_an_existing_cursor(self):
        turn = SimpleNamespace(text="And the earlier two?", history=[
            {"kind": "question", "text": "Quote my last question."},
            {"kind": "answer", "text": "A prior question", "recall_cursor": {"turn": "2"}}])
        calls = [{"name": "past_questions", "before": "last_result", "count": 1}]
        for anchor in ("A prior question", None):
            model = AsyncMock(return_value=json.dumps({"skip_through": anchor, "count": 2, "topic": None}))
            tool, = await question_page(turn, calls, model)
            self.assertEqual(tool["count"], 2)
            self.assertEqual(tool.get("before"), "last_result" if anchor else None)
            messages = model.await_args.args[0]
            self.assertEqual([m["role"] for m in messages], ["system", "user", "assistant", "user"])
            self.assertEqual(messages[1]["content"], turn.history[0]["text"])
            self.assertEqual(messages[2]["content"], turn.history[1]["text"])
            self.assertEqual(messages[-1]["content"], turn.text)

    async def test_deadline_is_resolved_independently_in_the_devices_zone(self):
        turn = SimpleNamespace(text="Yarın saat üçte bana hatırlat.", zone="Europe/Istanbul")
        data = {"local_time": "2030-03-17T10:00+03:00", "tomorrow_date": "2030-03-18"}
        model = AsyncMock(return_value='{"deadline":"2030-03-18T15:00"}')
        for hour, expected in [("12", True), ("13", False)]:
            self.assertEqual(await matches_deadline(turn, {"timing": "Yarın saat üçte"},
                                                   f"2030-03-18T{hour}:00+00:00", data, model), expected)
        self.assertNotIn("proposed", model.await_args.args[0][-1]["content"])

    async def test_read_clock_and_independently_resolved_day_must_both_match_the_written_proposal(self):
        turn = SimpleNamespace(text="Tomorrow at three remind me to visit the library.", zone="Europe/Istanbul")
        data = {"local_time": "2030-03-17T10:00+03:00", "tomorrow_date": "2030-03-18"}
        model = AsyncMock(return_value='{"day":"2030-03-18"}')
        for deadline, expected in [("2030-03-18T12:00Z", True), ("2030-03-19T12:00Z", False), ("2030-03-18T00:00Z", False)]:
            self.assertEqual(await matches_deadline(turn, {}, deadline, data, model, clock=time(15)), expected)
        self.assertEqual(model.await_count, 2)

    async def test_repeating_local_clock_advances_across_dst_only_for_an_ordinary_recurrence(self):
        turn = SimpleNamespace(text="Every day at nine, check the inventory.", zone="America/New_York")
        data = {"local_time": "2030-03-09T15:00-05:00", "tomorrow_date": "2030-03-10", "mcp_frequency": 1440}
        tool = {"frequency": 1440}
        start = "2030-03-10T13:00+00:00"
        for basis, clock, proposed, expected in [
            ("ordinary_recurrence", "09:00", start, True), ("explicit_start", "09:00", start, False),
            ("ordinary_recurrence", "08:00", start, False), ("ordinary_recurrence", "09:00", "2030-03-11T13:00Z", False),
        ]:
            model = AsyncMock(return_value=json.dumps({"first_date": basis, "deadline": f"2030-03-09T{clock}"}))
            self.assertEqual(await matches_deadline(turn, tool, proposed, data, model), expected)

    async def test_mail_summary_can_establish_a_read_only_when_grounded(self):
        classifications = json.dumps({"mail_search": "none", "saved_watch": False, "cadence": None,
                                      "wrong_next_check": False, "unsupported_delivery": False})
        evidence = {"gmail": {"status": "ok", "messages": [{"subject": "Workshop", "excerpt": "The room is D3."}]}}
        claim = {"message": 1, "answer_words": "room D3", "source_words": "room is D3"}
        for answer, match, accepted in [
            ("The workshop email gives room D3.", claim, True),
            ("I will search later.", claim | {"message": None}, False),
            ("Room D7.", claim | {"answer_words": "D7", "source_words": "D7"}, False),
        ]:
            model = AsyncMock(side_effect=[classifications, json.dumps(match)])
            self.assertIs(await verified_tool_reply("Summarize the workshop message", answer, evidence, "", model), accepted)

    def test_worker_keeps_each_required_read_and_strips_unrequested_provider_deadlines(self):
        create = next(alias for alias, entry in ACTIONS.items() if entry.tool.name == "create_task")
        required = {"gmail", create}
        call = {"name": create, "arguments": {"title": "Buy paper", "due": "2030-03-18T12:00:00Z"}}
        self.assertFalse(fits_sources([call], required, required, 2))
        self.assertTrue(fits_sources([{"name": "gmail"}, call], required, required, 2))
        self.assertTrue(fits_sources([{"name": "new_mail"}], {"gmail", "new_mail"}, {"gmail"}, 1))
        result = bind_scheduled_fields([call], {"goal": "Every Tuesday add Buy paper."},
                                       lambda *args: '{"instruction_prefix":null,"title_words":"Buy paper","due_words":null}')
        self.assertEqual(result[0]["arguments"], {"title": "Buy paper"})

    async def test_goal_clarification_restricts_choices_to_shared_words_from_the_user(self):
        choices = [{"title": name} for name in ("Morning meeting", "Afternoon meeting", "Library returns")]
        context = {"question": "Remove the meeting, please."}
        for quote, expected in [("meeting", choices[:2]), ("Library", []), ("please", [])]:
            model = AsyncMock(return_value=json.dumps({"words": quote}))
            self.assertEqual(await shared_title_candidates(choices, context, model), expected)

    def test_scheduled_private_read_requires_distinct_authorization_for_a_public_lookup(self):
        operation = {"create", "web"}
        fields = json.dumps(IMMEDIATE_SCOPE | {"lookup_words": "my email", "lookup_source": "mailbox"})
        for words, allowed in [(None, {"create", "gmail"}), ("the public timetable", {"create", "gmail", "web"})]:
            model = Mock(side_effect=[fields, json.dumps({"words": words})])
            goal = "Read my email and the public timetable, then add the change."
            self.assertEqual(required_sources(model, goal, operation), allowed)
        self.assertIsNone(required_sources(lambda *_: "{}", "Read and file the receipt.", operation))

    def test_scheduled_browser_requires_an_address_from_the_saved_task(self):
        url = "https://library.example.test/notices"
        for goal, offered in (("Look up the latest library notice.", False), (f"Open {url} and read its title.", True)):
            model = Mock(return_value='{"sources":["none"]}')
            self.assertEqual(plan_for(model, {"goal": goal}), [])
            schema = model.call_args.args[0].response_format["json_schema"]["schema"]
            names = schema["properties"]["sources"]["anyOf"][1]["items"]["enum"]
            self.assertEqual("browser" in names, offered)
            call = {"tools": [{"name": "browser", "url": url}]}
            self.assertEqual(read_plan(call, {"goal": goal}), call["tools"] if offered else None)

    def test_scheduled_unknown_service_cannot_substitute_a_public_search_for_a_private_record(self):
        first = json.dumps(IMMEDIATE_SCOPE | {"lookup_source": "connected_service"})
        goal = "Read the notice someone sent me before adding the appointment."
        model = Mock(side_effect=[first, '{"source":"mailbox","words":"the notice someone sent me"}', '{"words":null}'])
        self.assertEqual(required_sources(model, goal, {"web", "create"}), {"gmail", "create"})
        model = Mock(side_effect=[first, '{"source":"connected_service","words":"the notice"}'])
        self.assertIsNone(required_sources(model, goal, {"web", "create"}))

    async def test_connected_lookup_needs_a_real_read_tool_before_an_external_change(self):
        request = "Read the notice about the grant and add a task to apply for it."
        first = json.dumps(IMMEDIATE_SCOPE | {"lookup_source": "connected_service", "lookup_words": "the notice"})
        choices = {"write": ("Tasks", Tool("add", "Create task", {}, False))}
        model = AsyncMock(side_effect=[first, '{"source":"mailbox","words":"Read the notice"}'])
        self.assertEqual(await review_scope(model, request, [], choices, "general", set()), ("mixed", {"gmail"}))
        choices["inbox"] = ("Notices", Tool("read", "Read notices", {}, True))
        self.assertEqual(await review_scope(AsyncMock(return_value=first), request, [], choices, "general", set()),
                         ("mixed", {"inbox"}))


class ApprovedGoalScopeTests(unittest.TestCase):
    def test_approved_goal_retry_can_resolve_an_edit_only_from_the_owners_directory(self):
        assistant, turn = Mock(), SimpleNamespace(private_chat=False, journal=None, prompt=Mock(return_value={}))
        failure = Plan((), "unsupported_goal_schedule")
        with patch("nex.privacy.planned.routing_titles", return_value=("Library return",)) as titles, \
                patch("nex.privacy.planned.generator"), patch("nex.privacy.planned.saved_action", new_callable=AsyncMock) as review:
            review.return_value = SimpleNamespace(label="delete")
            self.assertIs(review_goal_scope(assistant, turn, failure), failure)
            review.return_value = SimpleNamespace(label="edit")
            self.assertEqual(review_goal_scope(assistant, turn, failure).tools, ({"name": "manage_goal", "operation": "edit"},))
            turn.private_chat = True
            titles.reset_mock()
            self.assertIs(review_goal_scope(assistant, turn, failure), failure)
            titles.assert_not_called()
