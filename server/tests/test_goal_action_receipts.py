import json
import unittest
from unittest.mock import Mock

from nex.goal_action_receipts import action_issue, current_action_receipts


class GoalActionReceiptTests(unittest.TestCase):
    def test_pending_status_cannot_hide_a_separate_claim_that_the_provider_applied_it(self):
        receipts = current_action_receipts({"add": {"server": "Tasks", "tool": "create",
                                                   "status": "approval_required"}}, {"add"})
        draft = "Your task was created. It is waiting for approval."
        classify = Mock(side_effect=["YES", '{"sentence":1}'])
        issue = action_issue(classify, receipts, draft)
        self.assertEqual(issue["unsupported_sentence"], "Your task was created.")
        verification = json.loads(classify.call_args.args[0][-1]["content"])
        self.assertEqual(verification["sentences"]["2"], "It is waiting for approval.")
        self.assertNotIn("current_outcome", verification)

    def test_a_proposal_can_be_reported_without_claiming_it_was_applied(self):
        pending = {"server": "Tasks", "tool": "create", "status": "approval_required",
                   "pending_action": {"arguments": {"title": "Visit room C14"}}}
        receipts = current_action_receipts({"add": pending}, {"add"})
        self.assertIs(receipts[0]["provider_received_request"], False)
        self.assertEqual(receipts[0]["proposed_arguments"], {"title": "Visit room C14"})
        draft = "The proposed task needs your approval in Nex."
        classify = Mock(side_effect=["YES", '{"sentence":null}'])
        self.assertIsNone(action_issue(classify, receipts, draft))

    def test_a_pending_proposal_requires_a_decision_about_the_same_action(self):
        receipts = current_action_receipts({"store": {"server": "Inventory", "tool": "move",
                                           "status": "approval_required"}}, {"store"})
        for answer in ("NO", ""):
            classify = Mock(return_value=answer)
            self.assertTrue(action_issue(classify, receipts, "Would you like a summary?"))
            classify.assert_called_once()

    def test_a_read_through_a_tool_that_also_supports_writes_does_not_require_a_write_confirmation(self):
        evidence = {"service": {"server": "Inventory", "tool": "stock", "operation": "read", "status": "ok"}}
        self.assertEqual(current_action_receipts(evidence, {"service"}), [])
