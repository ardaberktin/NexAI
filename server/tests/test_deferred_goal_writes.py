"""A scheduled approval can outlive its worker without authorizing a second provider write."""

from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from threading import Event
from uuid import uuid4

from nex import workspace_features
from nex.goal_runner import scheduled_mcp
from nex.goals import Goals
from nex.mcp import MCPError
from nex.mcp.goal_writes import GoalWrites
from nex.mcp.tool import Tool
from nex.sentinel import PendingActions, TurnTaint
from test_mcp_connections import NOW, WRITE, MCPFixture


class DeferredGoalWriteTests(MCPFixture):
    def setUp(self):
        super().setUp()
        self.item = self.add()
        self.permission(self.item, WRITE, access="write", allow_goal_writes=True)
        self.alias = Tool.discovered(WRITE).alias(self.item["id"])
        self.call = {"name": self.alias, "arguments": {"quantity": 3}}
        self.goals = Goals(self.store)
        self.actions = PendingActions(self.store)
        self.goal = self.save_goal()

    def save_goal(self):
        return self.goals.save(str(uuid4()), {"prompt": "Check stock and order three monitors.",
                               "zone": "UTC", "scheduled_at": NOW.isoformat(), "frequency_minutes": 60},
                               NOW - timedelta(minutes=1))

    def run_for(self, goal):
        run = GoalWrites(self.store, goal["id"], goal["next_run"], goal["revision"], 0)
        run.prepare([self.call])
        return run

    def propose(self, run, goal):
        return scheduled_mcp(self.store, goal, self.call, lambda *_: "WRITE", run, {"web": "Three in stock"},
                             local_time=NOW.isoformat(), taint=TurnTaint({"web"}))

    def test_approval_after_rotation_executes_the_saved_call_once_and_scopes_the_grant(self):
        run = self.run_for(self.goal)
        card = self.propose(run, self.goal)["pending_action"]
        self.assertEqual(self.propose(run, self.goal)["pending_action"]["id"], card["id"])
        tomorrow = (NOW + timedelta(days=1)).isoformat()
        with self.store.connect() as db:
            db.execute("UPDATE goals SET next_run=? WHERE id=?", (tomorrow, self.goal["id"]))
        later = self.run_for(self.goals.detail(self.goal["id"]))
        self.client.call.assert_not_called()
        done = self.actions.decide(card["id"], "approve_goal")
        self.assertEqual((done["status"], done["receipt"]["status"]), ("executed", "ok"))
        self.assertEqual(self.actions.decide(card["id"], "approve_goal"), done)
        self.client.call.assert_called_once()
        self.assertEqual(later.receipts(), {})
        self.assertEqual(self.propose(later, self.goal)["status"], "ok")
        self.assertEqual(self.client.call.call_count, 2)
        other = self.save_goal()
        self.assertEqual(self.propose(self.run_for(other), other)["status"], "approval_required")
        self.assertEqual(self.client.call.call_count, 2)

    def test_approve_once_replaces_worker_reservation_and_preserves_the_next_gate(self):
        run = self.run_for(self.goal)
        card = self.propose(run, self.goal)["pending_action"]
        self.assertEqual(self.actions.decide(card["id"], "approve_once")["receipt"]["status"], "ok")
        self.assertEqual(self.propose(run, self.goal)["status"], "ok")
        self.assertFalse(self.actions.has_goal_grant(self.goal["id"], self.alias))
        self.client.call.assert_called_once()

    def test_denial_prevents_dispatch_on_replay(self):
        run = self.run_for(self.goal)
        card = self.propose(run, self.goal)["pending_action"]
        self.actions.decide(card["id"], "deny")
        self.assertEqual(self.propose(run, self.goal)["status"], "denied")
        self.assertEqual(self.actions.decide(card["id"], "approve_goal")["status"], "denied")
        self.client.call.assert_not_called()

    def test_bound_arguments_are_durable_and_a_stale_competing_binding_cannot_replace_them(self):
        run = self.run_for(self.goal)
        resolved = self.call | {"arguments": {"quantity": 2}}
        other = self.call | {"arguments": {"quantity": 5}}
        self.assertEqual(run.bind_arguments(self.call, resolved), resolved)
        self.assertEqual(run.bind_arguments(self.call, other), resolved)
        self.assertEqual(run.plan(), [resolved])
        self.client.call.assert_not_called()

    def test_resolving_new_source_values_after_an_approval_card_preserves_its_original_call(self):
        run = self.run_for(self.goal)
        pending = self.propose(run, self.goal)["pending_action"]
        replacement = self.call | {"arguments": {"quantity": 5}}
        self.assertEqual(run.bind_arguments(self.call, replacement), self.call)
        self.assertEqual(self.actions.get(pending["id"])["arguments"], self.call["arguments"])
        self.assertEqual(run.plan(), [self.call])

    def test_edited_goal_revoked_tool_and_toggled_feature_each_prevent_approval(self):
        for change in ("edit", "revoke", "disable"):
            with self.subTest(change=change):
                goal = self.save_goal()
                card = self.propose(self.run_for(goal), goal)["pending_action"]
                if change == "edit":
                    self.goals.action(goal["id"], "paused", goal["revision"], NOW)
                elif change == "revoke":
                    self.permission(self.item, WRITE, allow_goal_writes=False)
                else:
                    workspace_features.update(self.store, "goals", False)
                    workspace_features.update(self.store, "goals", True)
                self.assertEqual(self.actions.decide(card["id"], "approve_goal")["status"], "failed")
                self.assertFalse(self.actions.has_goal_grant(goal["id"], self.alias))
                self.permission(self.item, WRITE, allow_goal_writes=True)
        self.client.call.assert_not_called()

    def test_uncertain_dispatch_survives_retries_without_a_goal_wide_grant(self):
        run = self.run_for(self.goal)
        card = self.propose(run, self.goal)["pending_action"]
        self.client.call.side_effect = MCPError("Disconnected before the response.")
        done = self.actions.decide(card["id"], "approve_goal")
        self.assertEqual((done["status"], done["receipt"]["status"]), ("failed", "unconfirmed"))
        self.assertEqual(self.actions.decide(card["id"], "approve_goal"), done)
        self.assertEqual(run.receipt(self.alias)["status"], "unconfirmed")
        self.assertFalse(self.actions.has_goal_grant(self.goal["id"], self.alias))
        self.client.call.assert_called_once()

    def test_recovered_approval_and_concurrent_responses_dispatch_once(self):
        run = self.run_for(self.goal)
        card = self.propose(run, self.goal)["pending_action"]
        with self.store.connect() as db:
            db.execute("UPDATE pending_actions SET status='approved_once' WHERE id=?", (card["id"],))
        entered, release = Event(), Event()

        def in_flight(*_args, **_kwargs):
            entered.set()
            self.assertTrue(release.wait(3))
            return {"content": [{"type": "text", "text": "Order received"}]}

        self.client.call.side_effect = in_flight
        with ThreadPoolExecutor(max_workers=1) as worker:
            first = worker.submit(self.actions.decide, card["id"], "approve_once")
            try:
                self.assertTrue(entered.wait(3))
                duplicate = self.actions.decide(card["id"], "approve_once")
                self.assertEqual(duplicate["receipt"]["status"], "unconfirmed")
                self.client.call.assert_called_once()
            finally:
                release.set()
            self.assertEqual(first.result()["status"], "executed")

    def test_pre_upgrade_cards_require_matching_saved_arguments_and_occurrence(self):
        for offset, qty, succeeds in [(1, 3, True), (61, 3, False), (1, 5, False)]:
            goal = self.save_goal()
            self.run_for(goal)
            card = self.actions.create(source_type="goal", source_id=goal["id"], goal_id=goal["id"],
                                       tool_alias=self.alias, server_name="Warehouse", tool_name=WRITE["name"],
                                       operation="write", arguments={"quantity": qty}, summary="Order monitors")
            with self.store.connect() as db:
                db.execute("UPDATE pending_actions SET created=? WHERE id=?",
                           ((NOW + timedelta(minutes=offset)).isoformat(), card["id"]))
            done = self.actions.decide(card["id"], "approve_once")
            self.assertEqual(done["status"], "executed" if succeeds else "failed")
        self.client.call.assert_called_once()
