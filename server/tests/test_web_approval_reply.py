import asyncio
import json
import unittest
from unittest.mock import AsyncMock
from uuid import uuid4

from nex.conversation.reply import compose
from nex.conversation.sync import make_turn
from nex.conversation.tools import Evidence
from nex.conversation.web_citations import CITE_ANSWER


class WebApprovalReplyTests(unittest.TestCase):
    def setUp(self):
        self.turn = make_turn(str(uuid4()), "mac", "Read the schedule and add a task to visit the room.", "en", "UTC")
        self.approval = {"server_name": "Tasks", "tool_name": "create_task", "arguments": {"title": "Visit room K8"}}
        page = {"number": 1, "title": "Open house", "excerpt": "The open house is in room K8."}
        self.evidence = {"web": Evidence([page], ["Open house"], "web_lookup"),
                         "mcp_create_task_123456789abc": Evidence({"status": "approval_required", "pending_action": self.approval})}
        self.claim = {"page": 1, "quotation": "in room K8", "sentence": "The open house meets in room K8."}

    def render(self, question, *, quote=None, verdict="NO"):
        claim = self.claim if quote is None else {**self.claim, "quotation": quote}
        result = json.dumps({"claims": [claim], "approval_question": question})
        generate = AsyncMock(side_effect=["Room K8. Shall I add the task?", "NO", "It is in room K8.", result, "YES", verdict])
        answer = asyncio.run(compose(self.turn, self.evidence, generate))
        structured = next(call.args[0] for call in generate.await_args_list if call.args[0][0]["content"].startswith(CITE_ANSWER))
        self.assertEqual(json.loads(structured[1]["content"])["awaiting_owner_decision"], [self.approval])
        return answer

    def test_recovers_an_uncited_finding_and_returns_the_pending_decision(self):
        ask = "Do you approve adding the room visit to Tasks?"
        self.assertEqual(self.render(ask), "The open house meets in room K8. [1]\n\n" + ask)

    def test_requires_the_page_quote_and_owner_question(self):
        self.assertIsNone(self.render("May I add the visit?", quote="room C9"))
        self.assertIsNone(self.render(""))

    def test_repaired_reply_still_requires_a_write_receipt_for_completion(self):
        self.assertFalse(self.render("I have added it to Tasks.", verdict="YES"))

    def test_other_read_results_cannot_be_dropped_to_repair_a_citation(self):
        self.evidence["gmail"] = Evidence({"status": "ok", "messages": []})
        generate = AsyncMock(side_effect=["A public finding.", "NO", "Another uncited reply."])
        self.assertIsNone(asyncio.run(compose(self.turn, self.evidence, generate)))
        self.assertEqual(generate.await_count, 3)
