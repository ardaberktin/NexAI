"""MCP status must never be inferred from the saved tool list or a user toggle."""

import json
from unittest.mock import patch

from nex.mcp import MCPAccessError, MCPError
from nex.mcp.connections import catalog
from nex.mcp.execution import execute
from test_mcp_connections import READ, SECRET, MCPFixture


class HealthTests(MCPFixture):
    def test_probe_is_private_read_only_and_keeps_tools_and_permissions(self):
        item = self.add()
        self.assertEqual(item["status"], "connected")
        path = "/" + item["id"] + "/check"
        configured = self.permission(item, READ, access="off")
        self.client.list_tools.reset_mock()
        self.settings("POST", path, body={}, locked=True, status=403)
        self.client.list_tools.assert_not_called()
        for error, expected in ((MCPAccessError(SECRET), "denied"), (MCPError(SECRET), "unavailable"), (None, "connected")):
            self.client.list_tools.side_effect = error
            self.client.list_tools.return_value = []
            result = self.settings("POST", path, body={})
            self.assertEqual(result, configured | {"status": expected})
            self.assertEqual(self.settings()["items"], [result])
            self.assertNotIn(SECRET, json.dumps(result))
        self.client.call.assert_not_called()
        with patch("nex.mcp.health.time", return_value=1):
            self.assertEqual(self.settings()["items"][0]["status"], "unchecked")

    def test_paused_server_is_not_probed_and_reenabling_requires_verification(self):
        path = "/" + self.add()["id"]
        self.settings("PUT", path, body={"enabled": False})
        self.client.list_tools.reset_mock()
        self.assertEqual(self.settings("POST", path + "/check", body={})["status"], "paused")
        self.client.list_tools.assert_not_called()
        self.assertEqual(self.settings("PUT", path, body={"enabled": True})["status"], "unchecked")

    def test_interactive_call_failure_and_recovery_are_observable(self):
        self.add()
        alias = next(alias for alias, (_, tool) in catalog(self.store).items() if tool.read_only)
        call = {"name": alias, "arguments": {"warehouse": "West"}}
        self.client.call.side_effect = MCPAccessError("Denied")
        with self.assertRaises(MCPAccessError):
            execute(self.store, call)
        self.assertEqual(self.settings()["items"][0]["status"], "denied")
        self.client.call.side_effect = None
        self.assertEqual(execute(self.store, call)["status"], "ok")
        self.assertEqual(self.settings()["items"][0]["status"], "connected")
