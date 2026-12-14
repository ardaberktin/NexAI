"""Enforce the model-call budget and evidence checks for ordinary typed lookups."""

import json
import unittest
from tempfile import TemporaryDirectory
from unittest.mock import AsyncMock, Mock, patch
from uuid import uuid4

from nex.conversation.plan import choose
from nex.conversation.public_dialogue import SPOKEN, VOICE_OPENING
from nex.conversation.reply import run
from nex.conversation.routing_prompt import CHAT_ROUTE, VOICE_ROUTE
from nex.conversation.sync import make_turn
from nex.conversation.thinking import DECIDE, WEB_REVIEW
from nex.conversation.web_planning import PLAN_WEB
from nex.live.dialogue import Dialogue
from nex.store import Store
from nex.web_html import Page


def turn(question, **kwargs):
    return make_turn(str(uuid4()), "mac", question, "auto", "UTC", agent_loop=True, thinking_mode="auto", **kwargs)


ROUTE = {"capabilities": ["web"], "language": "en", "search": "Lake Orion trail guide"}
READ = {"action": "read", "read_pages": [1], "coverage": "explain_each", "work": "direct", "time_basis": "supplied"}
SELECT = {"table": 1, "total": 2, "count_summary": "The lake guide lists two trails.", "name_column": 1,
          "detail_columns": [2, 3], "rows": "all", "coverage": "complete"}
GUIDE = Page("Lake guide", "https://example.org/trails", "Two trails\nTrail | Surface | View\n"
             "Ridge | Rock | Valley\nCove | Sand | Beach")


class ChatLatencyTests(unittest.IsolatedAsyncioTestCase):
    async def lookup(self, question, *responses):
        request = turn(question)
        store = Store(self.enterContext(TemporaryDirectory()), 0, 2**20)
        generate = AsyncMock(side_effect=[json.dumps(x) if isinstance(x, dict) else x for x in (ROUTE, *responses)])
        plan = await choose(request, generate, recall=Mock())
        self.assertEqual(plan.tools, ({"name": "web", "query": ROUTE["search"]},))
        with patch("nex.web_answers.lookup", return_value=[GUIDE]) as search:
            result = await run(store, request, plan, generate)
        search.assert_called_once()
        return result, [call.args[0] for call in generate.await_args_list]

    async def test_four_decisions_include_full_evidence_and_independent_verification(self):
        for question in ("How many trails are at Lake Orion?", "Walk me through Lake Orion's trail options."):
            with self.subTest(question=question):
                result, calls = await self.lookup(question, READ, SELECT, "YES")
                route, reader, writer, check = calls
                self.assertEqual(route[0]["content"], CHAT_ROUTE)
                self.assertEqual(json.loads(reader[1]["content"])["latest_request"], question)
                self.assertEqual(writer[0], check[0])
                self.assertTrue(check[1]["content"].startswith(writer[1]["content"][:-1]))
                review = json.loads(check[1]["content"])
                self.assertEqual(review["tools"]["web"][0]["excerpt"], GUIDE.text)
                self.assertEqual(review["selection"], SELECT)
                self.assertEqual(review["task"], "review")
                self.assertEqual(result["text"], SELECT["count_summary"] + " [1]\n"
                                 "- Ridge — Rock · View (Valley)\n- Cove — Sand · View (Beach)")

    async def test_failed_verification_still_requires_verified_repair(self):
        repair = {"claims": [{"page": 1, "quotation": "Two trails", "sentence": "Two trails are listed.",
                              "total": 2, "coverage": "complete", "items": [
                                  {"name": "Ridge", "detail": "Rock"}, {"name": "Cove", "detail": "Sand"}]}]}
        result, calls = await self.lookup("What are the trail choices?", READ, SELECT, "NO", repair, "YES")
        self.assertEqual(len(calls), 6)
        self.assertEqual(result["text"], "Two trails are listed. [1]\n- Ridge — Rock\n- Cove — Sand")
        self.assertEqual(json.loads(calls[-1][1]["content"])["reply"], result["text"])

    async def test_brief_selection_does_not_expand_a_table(self):
        answer, calls = await self.lookup("Just the number of trails please.", READ | {"coverage": "brief"},
                                          {"claims": [{"page": 1, "sentence": "Two."}]}, "YES")
        self.assertEqual(answer["text"], "Two. [1]")
        self.assertEqual(len(calls), 4)
        self.assertNotIn("tables", json.loads(calls[2][1]["content"]))
        self.assertEqual(json.loads(calls[-1][1]["content"])["reply"], answer["text"])

    async def test_search_field_cannot_authorize_a_tool(self):
        request = turn("Explain the idea offline.")
        generate = AsyncMock(return_value=json.dumps(ROUTE | {"capabilities": ["answer"]}))
        plan = await choose(request, generate)
        self.assertEqual(plan.tools, ())
        generate.assert_awaited_once()

    async def test_complex_decision_keeps_reasoning_and_invalid_decision_reclassifies(self):
        for work in ("compare", "invalid"):
            with self.subTest(work=work):
                extra = [{"work": "compare", "time_basis": "supplied"}] if work == "invalid" else []
                _, calls = await self.lookup("Compare the trails", READ | {"work": work}, *extra,
                                             "Contrast surfaces and views.", SELECT, "YES")
                self.assertEqual(sum(messages[0]["content"] == DECIDE for messages in calls), len(extra))
                review, = [messages for messages in calls if getattr(messages, "thinking", False)]
                self.assertEqual(review[0]["content"], WEB_REVIEW)
                self.assertEqual(json.loads(review[1]["content"])["tools"]["web"][0]["excerpt"], GUIDE.text)

    async def test_scoped_planner_keeps_control_of_sensitive_or_incomplete_routes(self):
        for search, private in ((None, False), ([], False), ("", False), ("a" * 421, False),
                                ("private key", False), ("public topic", True)):
            with self.subTest(search=search, private=private):
                request = turn("Find the lake guide", private_chat=private)
                tool = {"id": "lookup", "function": {"name": "search_public_web", "arguments": {"query": "lake"}}}
                generate = AsyncMock(side_effect=[json.dumps(ROUTE | {"search": search}), json.dumps({"tool_calls": [tool]})])
                plan = await choose(request, generate)
                self.assertEqual(plan.tools, ({"name": "web", "query": "lake"},))
                self.assertIn(PLAN_WEB, generate.await_args_list[1].args[0][0]["content"])

    async def test_warmup_uses_static_instructions_only(self):
        dialogue = Dialogue(None, "/unused", None, local_model_id=lambda: "qwen-3.5-4b")
        self.addAsyncCleanup(dialogue.close)
        dialogue.health = AsyncMock()
        dialogue.local.get = AsyncMock(return_value=Mock(is_success=False))
        dialogue.complete = AsyncMock()
        await dialogue.wait_ready()
        prefixes = (SPOKEN + VOICE_OPENING, VOICE_ROUTE, CHAT_ROUTE)
        self.assertEqual(dialogue.complete.await_count, len(prefixes))
        for call, prefix in zip(dialogue.complete.await_args_list, prefixes, strict=True):
            client, messages, limit = call.args
            self.assertIs(client, dialogue.local)
            self.assertEqual(messages, [{"role": "system", "content": prefix}, {"role": "user", "content": "{}"}])
            self.assertEqual(limit, 1)
            self.assertTrue(call.kwargs["immediate"])
