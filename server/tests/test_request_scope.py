import json
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock

from nex.accounts.task_fields import apply_fields, bind_scheduled_fields
from nex.accounts.write_tools import ACTIONS
from nex.conversation.goal_lookup import shared_title_candidates
from nex.conversation.local_deadline import matches_deadline
from nex.conversation.question_quotes import select_quotes
from nex.conversation.verify_tool_reply import verified_tool_reply
from nex.conversation_recall import QuestionCandidates
from nex.mcp.request_scope import review_scope
from nex.mcp.tool import Tool
from nex.scheduled_plan import fits_sources
from test_mcp_connections import IMMEDIATE_SCOPE


class ScopeTests(unittest.IsolatedAsyncioTestCase):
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

    def test_task_uses_the_requested_name_and_excludes_an_unspecified_due_date(self):
        result = apply_fields({"title": "Add File receipts", "due": "2030-04-05T12:00:00Z"},
                              {"title_words": "File receipts", "due_words": None}, ["Add File receipts to my list."])
        self.assertEqual(result, {"title": "File receipts"})
        due = "2030-04-05T12:00:00Z"
        fields = {"title_words": "File receipts", "due_words": "due Friday at noon"}
        self.assertEqual(apply_fields({"title": "File receipts", "due": due}, fields,
                                      ["Add File receipts to my list, due Friday at noon."])["due"], due)
        with self.assertRaises(ValueError):
            apply_fields({"title": "File receipts", "due": due}, fields, ["Add File receipts to my list."])

    async def test_latest_eligible_archived_question_uses_storage_order_and_keeps_its_cursor(self):
        entries = (("Hello", "q-3", {"turn": "3"}), ("Where is the library?", "q-2", {"turn": "2"}),
                   ("Who founded it?", "q-1", {"turn": "1"}))
        model = AsyncMock(return_value='{"indices":[3,2]}')
        result = await select_quotes(SimpleNamespace(text="My most recent question?"), QuestionCandidates(1, entries), model)
        self.assertEqual(result, ({"questions": ["Where is the library?"]}, ["q-2"], {"turn": "2"}))

    async def test_deadline_is_resolved_independently_in_the_devices_zone(self):
        turn = SimpleNamespace(text="Yarın saat üçte bana hatırlat.", zone="Europe/Istanbul")
        data = {"local_time": "2030-03-17T10:00+03:00", "tomorrow_date": "2030-03-18"}
        model = AsyncMock(return_value='{"deadline":"2030-03-18T15:00"}')
        for hour, expected in [("12", True), ("13", False)]:
            self.assertEqual(await matches_deadline(turn, {"timing": "Yarın saat üçte"},
                                                   f"2030-03-18T{hour}:00+00:00", data, model), expected)
        self.assertNotIn("proposed", model.await_args.args[0][-1]["content"])

    async def test_mail_summary_can_establish_a_read_only_when_grounded(self):
        classifications = json.dumps({"mail_search": "none", "saved_watch": False, "cadence": None,
                                      "wrong_next_check": False, "unsupported_delivery": False})
        evidence = {"gmail": {"status": "ok", "messages": [{"subject": "Workshop", "excerpt": "The room is D3."}]}}
        for answer, verdict in [("The workshop email gives room D3.", "YES"), ("I will search later.", "NO")]:
            model = AsyncMock(side_effect=[classifications, verdict])
            self.assertIs(await verified_tool_reply("Summarize the workshop message", answer, evidence, "", model),
                          verdict == "YES")

    def test_worker_keeps_each_required_read_and_strips_unrequested_provider_deadlines(self):
        create = next(alias for alias, entry in ACTIONS.items() if entry.tool.name == "create_task")
        required = {"gmail", create}
        call = {"name": create, "arguments": {"title": "Buy paper", "due": "2030-03-18T12:00:00Z"}}
        self.assertFalse(fits_sources([call], required, required, 2))
        self.assertTrue(fits_sources([{"name": "gmail"}, call], required, required, 2))
        self.assertTrue(fits_sources([{"name": "new_mail"}], {"gmail", "new_mail"}, {"gmail"}, 1))
        result = bind_scheduled_fields([call], {"goal": "Every Tuesday add Buy paper."},
                                       lambda *args: '{"title_words":"Buy paper","due_words":null}')
        self.assertEqual(result[0]["arguments"], {"title": "Buy paper"})

    async def test_goal_clarification_restricts_choices_to_shared_words_from_the_user(self):
        choices = [{"title": name} for name in ("Morning meeting", "Afternoon meeting", "Library returns")]
        context = {"question": "Remove the meeting, please."}
        for quote, expected in [("meeting", choices[:2]), ("Library", []), ("please", [])]:
            model = AsyncMock(return_value=json.dumps({"words": quote}))
            self.assertEqual(await shared_title_candidates(choices, context, model), expected)
