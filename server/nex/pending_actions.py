"""Persist and execute external actions approved by the workspace owner."""

import json
from datetime import UTC, datetime
from uuid import uuid4

from .mcp import MCPError, deferred_writes
from .mcp.execution import call_profile, execute, review_arguments
from .mcp.goal_writes import bounded_receipt
from .mcp.permissions import Access, CallApproval


def _stamp():
    return datetime.now(UTC).isoformat(timespec="milliseconds")


def _row_dict(row):
    return {
        "id": row["id"],
        "source_type": row["source_type"],
        "source_id": row["source_id"],
        "goal_id": row["goal_id"],
        "tool_alias": row["tool_alias"],
        "server_name": row["server_name"],
        "tool_name": row["tool_name"],
        "operation": row["operation"],
        "arguments": json.loads(row["arguments_json"]),
        "summary": row["summary"],
        "tainted": bool(row["tainted"]),
        "reason": row["reason"],
        "status": row["status"],
        "receipt": json.loads(row["receipt_json"]) if row["receipt_json"] else None,
        "created": row["created"],
        "updated": row["updated"],
    }


class PendingActions:
    """Persist, list, approve, deny, and execute HITL-gated external actions."""

    def __init__(self, store):
        self.store = store

    def has_goal_grant(self, goal_id, tool_alias):
        if not goal_id:
            return False
        with self.store.connect() as db:
            row = db.execute(
                "SELECT 1 FROM goal_action_grants WHERE goal_id=? AND tool_alias=?",
                (goal_id, tool_alias),
            ).fetchone()
            return row is not None

    def create(self, *, source_type, source_id, tool_alias, server_name, tool_name, operation,
               arguments, summary, tainted=False, reason="", goal_id=None, write_run=None):
        action_id = str(uuid4())
        stamp = _stamp()
        args_json = json.dumps(arguments, ensure_ascii=False, sort_keys=True)
        with self.store.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            if write_run is not None:
                write_run.current(db)
                existing = db.execute(
                    "SELECT p.* FROM pending_actions p JOIN goal_action_occurrences o ON o.action_id=p.id "
                    "WHERE o.goal_id=? AND o.due=? AND o.revision=? AND o.epoch=? AND o.tool_alias=?",
                    (goal_id, write_run.due, write_run.revision, write_run.epoch, tool_alias),
                ).fetchone()
                if existing:
                    if json.loads(existing["arguments_json"]) != arguments:
                        raise MCPError("This occurrence already requested approval for different arguments.")
                    return _row_dict(existing)
            db.execute(
                """INSERT INTO pending_actions(
                    id, source_type, source_id, goal_id, tool_alias, server_name, tool_name,
                    operation, arguments_json, summary, tainted, reason, status, receipt_json, created, updated
                ) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,'pending',NULL,?,?)""",
                (action_id, source_type, source_id, goal_id, tool_alias, server_name, tool_name,
                 operation, args_json, summary[:300], int(bool(tainted)), reason[:300], stamp, stamp),
            )
            row = db.execute("SELECT * FROM pending_actions WHERE id=?", (action_id,)).fetchone()
            if write_run is not None:
                deferred_writes.bind(db, write_run, row)
        return _row_dict(row)

    def list(self, *, status="pending", limit=50):
        with self.store.connect() as db:
            if status:
                rows = db.execute(
                    "SELECT * FROM pending_actions WHERE status=? ORDER BY created DESC LIMIT ?",
                    (status, limit),
                ).fetchall()
            else:
                rows = db.execute(
                    "SELECT * FROM pending_actions ORDER BY created DESC LIMIT ?",
                    (limit,),
                ).fetchall()
        return [_row_dict(row) for row in rows]

    def get(self, action_id):
        with self.store.connect() as db:
            row = db.execute("SELECT * FROM pending_actions WHERE id=?", (action_id,)).fetchone()
        return _row_dict(row) if row else None

    def review_processing(self, action_id, generate):
        action = self.get(action_id)
        if not action or action["status"] not in {"pending", "approved_once", "approved_goal"} or action["receipt"]:
            return
        try:
            *_, review = call_profile(self.store, action["tool_alias"], scheduled=action["source_type"] == "goal")
        except MCPError:
            # Dispatch records revoked permissions and missing tools using the existing approval receipt.
            return
        if review:
            # Older approval cards may predate the check. An unavailable model leaves the decision retryable.
            review.record(self.store, generate(review.messages(), 32) if generate else None)

    def decide(self, action_id, decision, *, generate=None):
        if decision not in {"approve_once", "approve_goal", "deny"}:
            raise ValueError("Choose approve_once, approve_goal, or deny.")
        if decision != "deny":
            self.review_processing(action_id, generate)
        stamp = _stamp()
        with self.store.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT * FROM pending_actions WHERE id=?", (action_id,)).fetchone()
            if row is None:
                raise LookupError("Pending action not found.")
            if row["status"] != "pending":
                approved = {"approved_once": "approve_once", "approved_goal": "approve_goal"}.get(row["status"])
                if row["source_type"] != "goal" or approved != decision or row["receipt_json"]:
                    return _row_dict(row)
            elif decision == "deny":
                db.execute(
                    "UPDATE pending_actions SET status='denied', updated=? WHERE id=?",
                    (stamp, action_id),
                )
                if binding := deferred_writes.occurrence(db, action_id):
                    deferred_writes.record_decision(db, binding, {"status": "denied", "tool": row["tool_name"],
                                                    "server": row["server_name"], "operation": row["operation"]})
                return _row_dict(db.execute("SELECT * FROM pending_actions WHERE id=?", (action_id,)).fetchone())
            if row["source_type"] == "goal" and not deferred_writes.occurrence(db, action_id):
                try:
                    deferred_writes.bind_legacy(db, self.store, row)
                except MCPError as exc:
                    return self.finish(db, row, {"status": "error", "detail": str(exc)})
            next_status = "approved_goal" if decision == "approve_goal" and row["source_type"] == "goal" else "approved_once"
            db.execute("UPDATE pending_actions SET status=?, updated=? WHERE id=?", (next_status, stamp, action_id))
            action = _row_dict(row)
        try:
            receipt = self.execute_approved(action)
        except deferred_writes.DispatchReserved:
            return self.get(action_id)
        with self.store.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT * FROM pending_actions WHERE id=?", (action_id,)).fetchone()
            if row is None:
                raise LookupError("This action and its goal were deleted.")
            if row["status"] in {"executed", "failed"}:
                return _row_dict(row)
            return self.finish(db, row, receipt)

    def execute_approved(self, action, *, write_run=None):
        scheduled = action["source_type"] == "goal"
        call = {"name": action["tool_alias"], "arguments": action["arguments"]}
        try:
            _, tool, access, _ = call_profile(self.store, action["tool_alias"], scheduled=scheduled)
            operation = Access.WRITE if action["operation"] == "write" else Access.READ
            if operation == Access.WRITE and not access.allows_write:
                raise MCPError("Write access is currently disabled for this tool.")
            approval = CallApproval(tool, operation)
            review_arguments(call)
            if scheduled:
                return execute(self.store, call, scheduled=True, approval=approval,
                               write_run=deferred_writes.ApprovedGoalWrite(self.store, action["id"]))
            return execute(self.store, call, scheduled=False, approval=approval, write_run=write_run)
        except (MCPError, ValueError) as exc:
            return {"status": "error", "detail": str(exc)}

    @staticmethod
    def finish(db, row, receipt):
        stamp = _stamp()
        status = "executed" if receipt.get("status") == "ok" else "failed"
        receipt = {"server": row["server_name"], "tool": row["tool_name"], "operation": row["operation"],
                   **bounded_receipt(receipt)}
        if binding := deferred_writes.occurrence(db, row["id"]):
            deferred_writes.record_decision(db, binding, receipt)
            if status == "executed" and row["status"] == "approved_goal" and deferred_writes.current(db, binding):
                db.execute("INSERT OR REPLACE INTO goal_action_grants(goal_id,tool_alias,granted) VALUES(?,?,?)",
                           (row["goal_id"], row["tool_alias"], stamp))
        db.execute("UPDATE pending_actions SET status=?,receipt_json=?,updated=? WHERE id=?",
                   (status, json.dumps(receipt, ensure_ascii=False), stamp, row["id"]))
        return _row_dict(db.execute("SELECT * FROM pending_actions WHERE id=?", (row["id"],)).fetchone())
