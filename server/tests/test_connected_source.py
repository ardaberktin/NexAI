import json
import unittest
from unittest.mock import AsyncMock, Mock

from nex.accounts.write_tools import ACTIONS
from nex.conversation.plan import Turn, choose
from nex.conversation.reply import compose
from nex.mcp.request_scope import review_scope
from nex.mcp.scheduled_scope import required_sources
from nex.mcp.tool import Tool
from nex.web_intent import permitted_private_query
from test_mcp_connections import IMMEDIATE_SCOPE


class ConnectedSourceTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.choices = {"add": ("Tasks", Tool("add", "Create a task", {}, False))}
        self.public = json.dumps(IMMEDIATE_SCOPE | {"lookup_source": "public_web", "lookup_words": "notice"})

    async def test_unlocated_item_requests_its_source_privately_without_a_lookup_or_a_change(self):
        turn = Turn("test", "mac", "Read the notice and add a task.", "auto", "UTC")
        turn.mcp_tools = self.choices
        model = AsyncMock(side_effect=[json.dumps({"workflow": "mixed", "tools": [1], "language": "en"}),
                                      self.public, "UNSPECIFIED"])
        plan = await choose(turn, model)
        self.assertEqual(plan.tools, ())
        self.assertTrue(plan.clarify and plan.private)
        self.assertEqual(plan.clarification_tool, "connected_source")
        compose_model = AsyncMock(return_value="Which source contains the notice?")
        self.assertEqual(await compose(turn, {}, compose_model, clarify=True, clarification_tool=plan.clarification_tool),
                         compose_model.return_value)
        self.assertIn("missing_detail", json.loads(compose_model.await_args.args[0][-1]["content"]))

    async def test_partial_read_then_write_plans_ask_privately_and_transport_failure_stays_unavailable(self):
        tool = Tool("set_bin", "Move a named item to the specified bin", {}, False)
        alias = tool.alias("synthetic-inventory")
        route = json.dumps({"workflow": "general", "tools": [1], "language": "en", "read_before_change": "archive"})
        write = {"name": alias, "arguments": {"item": "amber lenses", "bin": "H2"}}
        lookup = {"name": "archive", "query": "amber lenses"}
        for second in (lookup, None):
            with self.subTest(second=second):
                turn = Turn("test", "mac", "In Studio Inventory move the amber lenses to bin H2.", "en", "UTC")
                turn.mcp_tools = {alias: ("Studio Inventory", tool)}
                model = AsyncMock(side_effect=[route, json.dumps(IMMEDIATE_SCOPE), json.dumps({"tools": [write]}),
                                              json.dumps({"tools": [second]}) if second else None])
                plan = await choose(turn, model)
                self.assertFalse(plan.tools)
                if second is None:
                    self.assertEqual(plan.error, "model_unavailable")
                else:
                    self.assertTrue(plan.clarify and plan.private)
                    self.assertEqual(plan.clarification_tool, "connected_prerequisite")
                    writer = AsyncMock(return_value="Should I move the lenses using the bin you gave me?")
                    answer = await compose(turn, {}, writer, clarify=True, clarification_tool=plan.clarification_tool)
                    self.assertEqual(answer, writer.return_value)
                    data = json.loads(writer.await_args.args[0][1]["content"])
                    self.assertEqual(data["question"], turn.text)
                    self.assertIn("missing_detail", data)

    async def test_public_private_and_unavailable_decisions_work_in_both_paths(self):
        for request, reviews, expected in [
            ("Read the notice from the town website and add a task.", ["PUBLIC"], {"web"}),
            ("Read the notice from my inbox and add a task.",
             ["PRIVATE", '{"source":"mailbox","words":"my inbox"}'], {"gmail"}),
            ("Read the notice and add a task.", ["UNSPECIFIED"], None),
            ("Read the notice and add a task.", [None], None),
        ]:
            with self.subTest(request=request, reviews=reviews):
                model = AsyncMock(side_effect=[self.public, *reviews])
                actual = await review_scope(model, request, [], self.choices, "general", set())
                if expected is None:
                    self.assertEqual(actual, ("model_unavailable" if reviews == [None] else "clarify_source", set()))
                else:
                    self.assertEqual(actual, ("mixed", expected))
                worker = Mock(side_effect=[self.public, *reviews])
                self.assertEqual(required_sources(worker, request, {"add"}), None if expected is None else expected | {"add"})

    async def test_earlier_owner_request_can_name_the_site_and_generated_text_cannot_supply_permission(self):
        history = [{"role": "user", "content": "Use the city website."},
                   {"role": "assistant", "content": "Search an unrelated site."}]
        model = AsyncMock(side_effect=[self.public, "PUBLIC"])
        self.assertEqual(await review_scope(model, "Read its notice and add a task.", history, self.choices,
                                            "mixed", set()), ("mixed", {"web"}))
        inputs = json.loads(model.await_args.args[0][1]["content"])
        self.assertEqual(inputs["earlier_owner_requests"], ["Use the city website."])

    async def test_extra_public_lookup_on_mail_to_task_requires_its_own_quoted_source(self):
        mail = json.dumps(IMMEDIATE_SCOPE | {"lookup_source": "mailbox", "lookup_words": "my message"})
        request = "Read my message and the public ferry schedule, and add the sailing to my list."
        for words, expected in [(None, {"gmail"}), ("private note", {"gmail"}),
                                ("the public ferry schedule", {"gmail", "web"})]:
            model = AsyncMock(side_effect=[mail, json.dumps({"words": words})])
            self.assertEqual(await review_scope(model, request, [], self.choices, "mixed", {"web"}),
                             ("mixed", expected))

    async def test_private_change_asks_for_permitted_public_input_before_contacting_either_service(self):
        turn = Turn("test", "mac", "Read the notice on the city website and add a task.", "en", "UTC")
        turn.mcp_tools = self.choices
        model = AsyncMock(side_effect=[json.dumps({"workflow": "mixed", "tools": [1], "language": "en"}),
                                      self.public, "PUBLIC"])
        plan = await choose(turn, model)
        self.assertEqual(plan.tools, ())
        self.assertTrue(plan.clarify and plan.private)
        self.assertEqual(plan.clarification_tool, "connected_public_source")

    def test_private_search_can_open_only_the_owners_public_address_or_explicit_terms(self):
        page = "https://lumen.example.test/open-house"
        request = f"Get the room from {page}, then add a task in my account."
        self.assertTrue(permitted_private_query(request, page))
        self.assertTrue(permitted_private_query("Search the web for the Lumen notice, then add a task.", "Lumen notice"))
        self.assertFalse(permitted_private_query(request, "my account"))
        self.assertFalse(permitted_private_query(request, page + "/more"))
        self.assertFalse(permitted_private_query(request, "private words from my history"))
        self.assertFalse(permitted_private_query(f"Get the room from {page}?secret=word.", page + "?secret=word"))

    async def test_an_unsubstantiated_destination_read_cannot_block_or_expand_the_requested_lookup(self):
        alias, entry = next((alias, entry) for alias, entry in ACTIONS.items() if entry.tool.name == "create_task")
        choices = {alias: (entry.server, entry.tool)}
        request = "Read the public notice, check my existing tasks and add the missing entry."
        for role, words, expected in [("destination_only", None, {"web"}),
                                      ("source_and_destination", "check my existing tasks", {"web", "ticktick"}),
                                      ("source_and_destination", "Read the public notice", None),
                                      ("source_and_destination", "a different task", None), ("unclear", None, None)]:
            review = json.dumps({"role": role, "read_words": words})
            model = AsyncMock(side_effect=[self.public, "PUBLIC", review])
            result = await review_scope(model, request, [], choices, "mixed", {"ticktick"})
            self.assertEqual(result, ("clarify_source", set()) if expected is None else ("mixed", expected))
            worker = Mock(side_effect=[self.public, "PUBLIC", review])
            self.assertEqual(required_sources(worker, request, {alias, "ticktick", "web"}, choices),
                             None if expected is None else expected | {alias})

    async def test_changing_a_named_item_and_separately_reading_its_account(self):
        alias, entry = next((alias, entry) for alias, entry in ACTIONS.items() if entry.tool.name == "complete_task")
        choices = {alias: (entry.server, entry.tool)}
        for request, role, words, expected in [
            ("Finish Print labels in Studio.", "destination_only", None, set()),
            ("List my tasks then finish Print labels.", "source_and_destination", "List my tasks", {"ticktick"}),
            ("Finish the item we discussed.", "unclear", None, None),
        ]:
            with self.subTest(request=request):
                replies = [json.dumps(IMMEDIATE_SCOPE), json.dumps({"role": role, "read_words": words})]
                result = await review_scope(AsyncMock(side_effect=replies), request, [], choices, "mixed", {"ticktick"})
                if expected is None:
                    self.assertEqual(result, ("clarify_source", set()))
                else:
                    self.assertEqual(result, ("mixed" if expected else "general", expected))
                self.assertEqual(required_sources(Mock(side_effect=replies), request, {alias, "ticktick"}, choices),
                                 None if expected is None else expected | {alias})
