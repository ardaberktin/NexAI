"""Page-bound, one-use native approvals using Nex's existing Sentinel and write pipeline."""

import json
from datetime import UTC, datetime, timedelta
from uuid import uuid4

from ..accounts.write_tools import ACTIONS
from ..mcp import MCPError, processing
from ..mcp.execution import call_profile, current_tool, review_arguments
from ..mcp.goal_writes import bounded_receipt
from ..mcp.tool import validate_arguments, validate_call
from ..pending_actions import PendingActions
from ..recall_dates import time_key
from ..sentinel import parse_sentinel_verdict, sentinel_review_messages
from ..workspace_features import revision
from ..workspace_schema import WorkspaceConflict, WorkspaceMissing
from .definition import WRITE_TOOLS, decode, encode, text
from .records import check_revision, find, fingerprint, identifier

PUBLIC = ("id", "server_name", "tool_name", "arguments_json", "status", "receipt_json")


def public(row):
    return {key: row[key] for key in PUBLIC}


def _contract(db, alias):
    if entry := ACTIONS.get(alias):
        return fingerprint(alias, entry.tool.schema, entry.tool.description)
    connection, tool = current_tool(db, alias)
    if not connection.permission(tool).access.allows_write or tool.read_only:
        raise MCPError("Choose a connected tool with write access.")
    return processing.contract(connection, tool).digest


def _prior(db, request_id, signature):
    row = db.execute("SELECT * FROM page_actions WHERE request_id=?", (request_id,)).fetchone()
    if row and row["fingerprint"] != signature:
        raise WorkspaceConflict("This request ID is already in use.")
    return public(row) if row else None


def _review(store, generate, alias, key, inputs):
    server, tool, access, review = call_profile(store, alias)
    if tool.read_only or not access.allows_write:
        raise MCPError("The requested action does not have write access.")
    call = {"name": alias, "arguments": inputs}
    validate_call(call)
    validate_arguments(tool, inputs)
    arguments = review_arguments(call)
    if review:
        review.record(store, generate(review.messages(), 32))
    event = {"interaction": "page_button", "declared_action": key, "requested_operation": tool.name,
             "destination": server, "confirmation_required": True}
    messages = sentinel_review_messages(event, server, tool, arguments, access, tainted=True)
    response = generate(messages, 12)
    if not response:
        raise RuntimeError("Local action review is unavailable.")
    allowed = parse_sentinel_verdict(response, access, tainted=True) == "APPROVE"
    return server, tool.name, encode(arguments), "pending" if allowed else "denied"


class ActionRequests:
    def __init__(self, store, device, generate):
        self.store, self.device, self.generate = store, device, generate

    def propose(self, page_id, data):
        request_id = identifier(data.get("request_id"))
        key = text(data.get("action_id"), "action", 40)
        inputs = decode(data.get("input_json"), 16384)
        version = data.get("revision")
        signature = fingerprint(self.device, page_id, version, key, inputs)
        with self.store.connect() as db:
            db.execute("BEGIN")
            page = find(db, page_id)
            check_revision(page, version)
            if prior := _prior(db, request_id, signature):
                return prior
            if not page["document"]:
                raise ValueError("Preview actions are disabled.")
            actions = json.loads(json.loads(page["document"])["actions_json"])
            if not (tool := next((item["tool"] for item in actions if item["id"] == key), None)):
                raise ValueError("Choose a declared Page action.")
            alias = WRITE_TOOLS.get(tool, tool)
            contract, epoch = _contract(db, alias), revision(db, "pages")
        server, name, arguments, status = _review(self.store, self.generate, alias, key, inputs)
        expires = time_key(datetime.now(UTC) + timedelta(minutes=10))
        with self.store.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            check_revision(find(db, page_id), version)
            if prior := _prior(db, request_id, signature):
                return prior
            if revision(db, "pages") != epoch or contract != _contract(db, alias):
                raise WorkspaceConflict("The operation changed during review.")
            db.execute("INSERT INTO page_actions VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                       (str(uuid4()), page_id, version, key, request_id, signature, contract, epoch, self.device,
                        alias, server, name, arguments, status, None, expires))
            return _prior(db, request_id, signature)

    def _find(self, db, page_id, version, action_id):
        check_revision(find(db, page_id), version)
        row = db.execute("SELECT * FROM page_actions WHERE id=? AND page_id=? AND device=? AND revision=?",
                         (action_id, page_id, self.device, version)).fetchone()
        if not row:
            raise WorkspaceMissing("This Page action is no longer available.")
        return row

    def decide(self, page_id, version, action_id, decision):
        if decision not in ("approve_once", "deny"):
            raise ValueError("Allow once or deny this action.")
        with self.store.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            row = self._find(db, page_id, version, action_id)
            if row["status"] != "pending":
                return public(row)
            if decision == "deny" or not _valid(db, row):
                db.execute("UPDATE page_actions SET status='denied' WHERE id=?", (action_id,))
                return public(row) | {"status": "denied"}
            # Reserve before doing IO. A lost reply or client retry must never send a second write.
            db.execute("UPDATE page_actions SET status='approved_once' WHERE id=?", (action_id,))
        action = {"id": action_id, "source_type": "page", "operation": "write", "tool_alias": row["alias"],
                  "arguments": json.loads(row["arguments_json"])}
        receipt = PendingActions(self.store).execute_approved(action, write_run=PageDispatch(self.store, row))
        status = "executed" if receipt.get("status") == "ok" else "failed"
        result = encode(bounded_receipt(receipt))
        if len(result.encode()) > 32768:
            result = encode({"status": receipt.get("status"), "omitted": True})
        with self.store.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            db.execute("UPDATE page_actions SET status=?,receipt_json=? WHERE id=?", (status, result, action_id))
            return public(self._find(db, page_id, version, action_id))


def _valid(db, row):
    return (row["epoch"] == revision(db, "pages") and row["expires"] > time_key(datetime.now(UTC))
            and row["contract"] == _contract(db, row["alias"]))


class PageDispatch:
    """Recheck the reviewed operation immediately before the existing provider dispatch."""

    def __init__(self, store, row):
        self.store, self.row = store, row

    def receipt(self, alias):
        return None  # Only the winner of the pending -> approved_once transaction reaches dispatch.

    def dispatch(self, call, server, tool, operation, authorize, invoke):
        row = self.row
        with self.store.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            current = db.execute("SELECT status FROM page_actions WHERE id=?", (row["id"],)).fetchone()
            if (not current or current["status"] != "approved_once" or not _valid(db, row)
                    or call["name"] != row["alias"] or encode(call["arguments"]) != row["arguments_json"]
                    or server != row["server_name"] or tool != row["tool_name"] or operation != "write"):
                raise MCPError("The Page or its action changed before execution.")
            authorize(db)
        return invoke()
