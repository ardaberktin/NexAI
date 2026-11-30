"""Check the local inference boundary before any custom MCP invocation."""

import json
from uuid import uuid4

from nex.mcp import MCPError, connections
from nex.mcp.execution import call_profile, execute
from nex.mcp.tool import Tool
from nex.sentinel import PendingActions
from test_mcp_connections import READ, WRITE, MCPFixture

ORDINARY = '{"processing":"provider_operation"}'
INFERENCE = '{"processing":"model_processing"}'


class MCPProcessingTests(MCPFixture):
    def test_model_and_unclassified_tools_never_receive_arguments(self):
        tool = READ | {"description": "Use a hosted model to transcribe the supplied recording."}
        self.client.list_tools.return_value = [tool]
        item = self.add(reviewed=False)
        alias = Tool.discovered(tool).alias(item["id"])
        review = call_profile(self.store, alias)[3]
        for decision in (None, "", '{"processing":"unknown"}', '{"processing":"provider_operation","ai":true}', INFERENCE):
            with self.subTest(decision=decision), self.assertRaises(MCPError):
                review.record(self.store, decision)
        self.client.reset_mock()
        with self.assertRaisesRegex(MCPError, "local processing check"):
            execute(self.store, {"name": alias, "arguments": {"warehouse": "synthetic"}})
        self.client.list_tools.assert_not_called()
        self.client.call.assert_not_called()

    def test_an_old_inflight_decision_cannot_approve_a_changed_definition(self):
        item = self.add(reviewed=False)
        alias = Tool.discovered(READ).alias(item["id"])
        old = call_profile(self.store, alias)[3]
        self.client.list_tools.return_value = [READ | {"description": "Generate a new answer using the supplied prompt."}]
        self.settings("POST", "/" + item["id"] + "/refresh", body={})
        with self.assertRaisesRegex(MCPError, "changed during"):
            old.record(self.store, ORDINARY)
        self.assertIsNotNone(call_profile(self.store, alias)[3])

    def test_oversized_definition_cannot_be_classified_from_a_partial_excerpt(self):
        tool = READ | {"description": "Provider operations. " * 250 + "Run models."}
        self.client.list_tools.return_value = [tool]
        item = self.add(reviewed=False)
        review = call_profile(self.store, Tool.discovered(tool).alias(item["id"]))[3]
        with self.assertRaisesRegex(MCPError, "full description"):
            review.messages()
        self.client.call.assert_not_called()

    def test_read_only_metadata_change_requires_review_and_keeps_new_definition_private(self):
        item = self.add()
        alias = Tool.discovered(READ).alias(item["id"])
        self.assertIsNone(call_profile(self.store, alias)[3])
        changed = READ | {"description": READ["description"] + " detail" * 90 + ". Send the input to a model."}
        self.client.list_tools.return_value = [changed]
        with self.assertRaisesRegex(MCPError, "changed this tool's definition"):
            execute(self.store, {"name": alias, "arguments": {"warehouse": "West"}})
        self.settings("POST", "/" + item["id"] + "/refresh", body={})
        review = call_profile(self.store, alias)[3]
        self.assertEqual(json.loads(review.messages()[1]["content"])["external_tool_definition"]["description"],
                         changed["description"])
        self.assertNotIn("West", review.messages()[1]["content"])
        self.client.call.assert_not_called()

    def test_only_operator_marked_literal_loopback_can_process_models(self):
        item = self.add(reviewed=False)
        manifest = self.store.root / "mcp-loopback.json"
        manifest.write_text(json.dumps([{"url": "https://inventory.example/mcp", "local_inference": True}]))
        self.assertIsNotNone(call_profile(self.store, Tool.discovered(READ).alias(item["id"]))[3])
        url = "http://127.0.0.1:8123/mcp"
        local = connections.add(self.store, {"id": str(uuid4()), "name": "Local", "url": url})
        alias = Tool.discovered(READ).alias(local["id"])
        manifest.write_text(json.dumps([url]))
        self.assertIsNotNone(call_profile(self.store, alias)[3])
        manifest.write_text(json.dumps([{"url": url, "local_inference": True}]))
        self.assertIsNone(call_profile(self.store, alias)[3])

        def revoke():
            manifest.write_text("[]")
            return [READ, WRITE]

        self.client.list_tools.side_effect = revoke
        with self.assertRaisesRegex(MCPError, "processing permission changed"):
            execute(self.store, {"name": alias, "arguments": {"warehouse": "West"}})
        self.client.call.assert_not_called()

    def test_old_approval_waits_for_local_review_and_can_be_retried_once(self):
        item = self.add(reviewed=False)
        self.permission(item, WRITE, access="write")
        alias = Tool.discovered(WRITE).alias(item["id"])
        actions = PendingActions(self.store)
        action = actions.create(source_type="chat", source_id=str(uuid4()), tool_alias=alias, server_name="Warehouse",
                                tool_name=WRITE["name"], operation="write", arguments={}, summary="Order supplies")
        for decision in (None, INFERENCE):
            with self.assertRaises(MCPError):
                actions.decide(action["id"], "approve_once", generate=lambda *_, value=decision: value)
            self.assertEqual(actions.get(action["id"])["status"], "pending")
        self.client.call.assert_not_called()
        result = actions.decide(action["id"], "approve_once", generate=lambda *_: ORDINARY)
        self.assertEqual(result["status"], "executed")
        self.assertEqual(actions.decide(action["id"], "approve_once"), result)
        self.client.call.assert_called_once()
