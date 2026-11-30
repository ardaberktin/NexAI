import json
import unittest

from nex.accounts.task_source import grounded_task, source_request
from nex.mcp import MCPError
from test_account_writes import tool_call


class TaskSourceTests(unittest.TestCase):
    def setUp(self):
        self.call, _ = tool_call("create_task", title="Visit the listed room", list="Studio",
                                 due="2026-11-28T12:00:00-07:00")
        self.request = "Read the venue page, then add a task to visit the listed room."
        self.data = source_request(self.call, self.request, {"web": [{"text": "The meeting is in room C14."}]})
        self.fields = {"mode": "from_record", "record": 1, "fact": "C14", "title": "Visit room C14", "content": None}

    def test_only_task_text_changes_after_observing_the_page(self):
        actual = grounded_task(self.call, self.data, json.dumps(self.fields))
        self.assertEqual(actual, self.call | {"arguments": self.call["arguments"] | {"title": "Visit room C14"}})
        self.assertEqual(self.call["arguments"]["title"], "Visit the listed room")

    def test_missing_invented_or_unapplied_facts_cannot_be_sent_to_the_provider(self):
        for diff in ({"fact": "C15"}, {"record": 2}, {"title": "Visit the room"}, {"mode": "missing"}):
            with self.subTest(diff=diff), self.assertRaises(MCPError):
                grounded_task(self.call, self.data, json.dumps(self.fields | diff))
        mail = {"gmail": {"status": "empty", "search_scope": {"query": "C14"}, "messages": []}}
        self.assertEqual(source_request(self.call, self.request, mail)["returned_records"], [])

    def test_fixed_owner_text_and_unrelated_operations_keep_their_original_arguments(self):
        fixed = {"mode": "owner_text", "record": None, "fact": "visit the listed room", "title": None, "content": None}
        self.assertEqual(grounded_task(self.call, self.data, json.dumps(fixed)), self.call)
        with self.assertRaises(MCPError):
            grounded_task(self.call, self.data, json.dumps(fixed | {"fact": "invented instruction"}))
        complete, _ = tool_call("complete_task", title="Visit the listed room")
        self.assertIsNone(source_request(complete, self.request, {"web": [{"text": "C14"}]}))
        self.assertIsNone(source_request(self.call, self.request, {}))
