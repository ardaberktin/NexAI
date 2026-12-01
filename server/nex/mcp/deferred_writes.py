"""Bind an owner's approval to the exact call and scheduled occurrence that requested it."""

import json
from dataclasses import dataclass
from datetime import datetime

from ..goal_schedule import following_run
from ..workspace_features import revision as feature_revision
from . import MCPError
from .execution import review_arguments
from .goal_writes import GoalWrites, bounded_receipt


def bind(db, run, action):
    """Reserve the worker's write slot before publishing its approval card."""
    alias = action["tool_alias"]
    entry = run.entry(db)
    if (action["source_id"] != run.goal_id or action["goal_id"] != run.goal_id or entry is None
            or entry["revision"] != run.revision or not any(
                item["name"] == alias and review_arguments(item) == json.loads(action["arguments_json"])
                for item in json.loads(entry["plan"]))):
        raise MCPError("This action does not match the saved occurrence and arguments.")
    receipts = json.loads(entry["receipts"])
    if alias in receipts:
        raise MCPError("This occurrence already reserved the tool call.")
    db.execute("INSERT INTO goal_action_occurrences VALUES(?,?,?,?,?,?)",
               (action["id"], run.goal_id, run.due, run.revision, run.epoch, alias))
    receipts[alias] = {"status": "approval_required", "server": action["server_name"], "tool": action["tool_name"],
                       "operation": action["operation"], "pending_action": {"id": action["id"], "status": "pending"}}
    run.save_receipts(db, receipts)


def occurrence(db, action_id):
    return db.execute("SELECT * FROM goal_action_occurrences WHERE action_id=?", (action_id,)).fetchone()


def bind_legacy(db, store, action):
    """Recover a pre-upgrade card only while its saved plan identifies one occurrence."""
    goal_id = action["goal_id"]
    goal = db.execute("SELECT * FROM goals WHERE id=?", (goal_id,)).fetchone()
    entry = db.execute("SELECT * FROM mcp_goal_runs WHERE goal_id=?", (goal_id,)).fetchone()
    epoch = feature_revision(db, "goals")
    if (goal is None or entry is None or epoch != 0 or goal["status"] != "active"
            or goal["revision"] != entry["revision"]):
        raise MCPError("The original scheduled occurrence can no longer be verified.")
    created = datetime.fromisoformat(action["created"])
    due = datetime.fromisoformat(entry["due"])
    end = following_run(entry["due"], goal["interval_minutes"], goal["zone"], due)
    if (created < max(due, datetime.fromisoformat(goal["updated"]))
            or (end and created >= datetime.fromisoformat(end))):
        raise MCPError("This approval belongs to a different scheduled occurrence.")
    bind(db, GoalWrites(store, goal_id, entry["due"], entry["revision"], epoch), action)


def current(db, binding):
    goal = db.execute("SELECT status,revision FROM goals WHERE id=?", (binding["goal_id"],)).fetchone()
    return (goal is not None and goal["status"] == "active" and goal["revision"] == binding["revision"]
            and feature_revision(db, "goals") == binding["epoch"])


def record_decision(db, binding, receipt):
    """An advanced scheduler may already have rotated its current receipts."""
    entry = db.execute("SELECT receipts FROM mcp_goal_runs WHERE goal_id=? AND due=? AND revision=?",
                       (binding["goal_id"], binding["due"], binding["revision"])).fetchone()
    if entry:
        receipts = json.loads(entry["receipts"])
        alias = binding["tool_alias"]
        if receipts.get(alias, {}).get("pending_action", {}).get("id") == binding["action_id"]:
            receipts[alias] = bounded_receipt(receipt)
            db.execute("UPDATE mcp_goal_runs SET receipts=? WHERE goal_id=? AND due=?",
                       (json.dumps(receipts), binding["goal_id"], binding["due"]))


class DispatchReserved(Exception):
    """Another approval request may already be committing the provider write."""


def prior_receipt(row):
    if row and row["receipt_json"]:
        receipt = json.loads(row["receipt_json"])
        if receipt["status"] == "unconfirmed":
            raise DispatchReserved
        return receipt
    return None


@dataclass(frozen=True)
class ApprovedGoalWrite:
    store: object
    action_id: str

    def receipt(self, alias):
        with self.store.connect() as db:
            row = db.execute("SELECT receipt_json FROM pending_actions WHERE id=? AND tool_alias=?",
                             (self.action_id, alias)).fetchone()
            return prior_receipt(row)

    def dispatch(self, call, server, tool, operation, authorize, invoke):
        with self.store.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT * FROM pending_actions WHERE id=?", (self.action_id,)).fetchone()
            binding = occurrence(db, self.action_id)
            if (row is None or binding is None or not current(db, binding)
                    or row["status"] not in {"approved_once", "approved_goal"}
                    or (row["source_id"], row["goal_id"]) != (binding["goal_id"], binding["goal_id"])
                    or (call["name"], server, tool, operation) != (
                        binding["tool_alias"], row["server_name"], row["tool_name"], row["operation"])
                    or call["arguments"] != json.loads(row["arguments_json"])):
                raise MCPError("The goal or its approved call changed before dispatch.")
            authorize(db)
            if saved := prior_receipt(row):
                return saved
            pending = {"status": "unconfirmed", "server": server, "tool": tool, "operation": operation,
                       "detail": "The connected service has not confirmed this approved operation."}
            db.execute("UPDATE pending_actions SET receipt_json=? WHERE id=?", (json.dumps(pending), self.action_id))
        try:
            return invoke()
        except MCPError:
            return pending
