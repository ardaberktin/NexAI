import json
import unittest
from unittest.mock import AsyncMock

from nex.conversation.agent import decide_next_step
from nex.conversation.plan import validated
from nex.conversation.tools import Evidence


class PublicSearchFollowupTests(unittest.IsolatedAsyncioTestCase):
    async def propose(self, tool, executed=()):
        page = {"title": "Open house", "excerpt": "The schedule is in the visitor program."}
        generate = AsyncMock(return_value=json.dumps({"action": "call_tools", "tools": [tool]}))
        tools = await decide_next_step("Find the doors-open time in the program.", {"web": Evidence([page])},
                                       set(executed), {"web"}, generate)
        messages, _ = generate.await_args.args
        return tools, messages

    async def test_lookup_accepts_native_arguments_and_exposes_the_flat_validated_schema(self):
        arguments = {"query": "visitor program opening hours"}
        expected = {"name": "web", **arguments}
        for proposal in (expected, {"name": "web", "arguments": arguments}):
            with self.subTest(proposal=proposal):
                tools, messages = await self.propose(proposal)
                self.assertEqual(validated(tools).tools, (expected,))
                calls = messages.response_format["json_schema"]["schema"]["properties"]["tools"]
                choice, = calls["items"]["anyOf"]
                self.assertFalse(choice["additionalProperties"])
                self.assertEqual(set(choice["properties"]), {"name", "date", "query"})

    async def test_nested_arguments_cannot_repeat_a_query_or_expand_public_access(self):
        signature = (("name", "web"), ("query", "visitor program"))
        for proposal in ({"name": "web", "arguments": {"query": "visitor program"}},
                         {"name": "web", "arguments": {"name": "gmail", "query": "receipts"}},
                         {"name": "web", "arguments": {"url": "https://example.test/private"}},
                         {"name": "gmail", "arguments": {"query": "visitor program"}}):
            with self.subTest(proposal=proposal):
                tools, _ = await self.propose(proposal, [signature])
                self.assertEqual(tools, [])
