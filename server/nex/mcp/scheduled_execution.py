"""Execute and authorize one scheduled connected call against its occurrence and read receipts."""

import json

from ..accounts import task_source
from ..goal_writing import format_evidence
from ..sentinel import PendingActions, parse_sentinel_verdict, sentinel_review_messages
from . import MCPError
from .call_intent import review_messages, reviewed_operation
from .execution import account_write_already_attempted, call_profile, review_arguments
from .execution import execute as execute_mcp
from .permissions import Access, CallApproval
from .tool import is_alias


def scheduled_mcp(store, goal, call, generate, write_run, evidence, *, local_time, taint=None):
    alias = call["name"]
    server, tool, access, review = call_profile(store, alias, scheduled=True)
    receipts = {}
    if not tool.read_only:
        if write_run is None:
            raise MCPError("A saved run is required for this MCP write.")
        receipts = write_run.receipts()
        if (saved := receipts.get(alias)) is not None:
            return saved
    if review:
        review.record(store, generate(review.messages(), 32) if generate else None)
    approval = None
    if not tool.read_only:
        if account_write_already_attempted(alias, receipts):
            return {"status": "skipped", "tool": tool.name, "server": server,
                    "detail": "This connected account already had a write attempt for this goal run."}
        if data := task_source.source_request(call, goal["prompt"], evidence):
            raw = generate(task_source.messages(data), 420) if generate else None
            try:
                grounded = task_source.grounded_task(call, data, raw)
            except task_source.SourceValueMismatch as mismatch:
                shared = generate(mismatch.messages(), 70) if generate else None
                grounded = task_source.grounded_task(call, data, raw, shared_value=shared or "")
            call = write_run.bind_arguments(call, grounded)
        args = review_arguments(call)
        context = {name: value if is_alias(name) and len(json.dumps(value)) <= 1_450 else format_evidence(name, value)
                   for name, value in evidence.items()}
        occurrence = {"goal_id": write_run.goal_id, "due_at": write_run.due, "current_local_time": local_time}
        message = review_messages(goal["prompt"], server, tool, args, access, evidence=context, occurrence=occurrence)
        operation = reviewed_operation(generate(message, 12) if generate else None, access)
        if operation is None:
            raise MCPError("Nex could not authorize this operation for the goal and tool access.")
        approval = CallApproval(tool, operation)
        pending_mgr = PendingActions(store)
        if taint and taint.tainted and not pending_mgr.has_goal_grant(goal["id"], alias):
            message = sentinel_review_messages(goal["prompt"], server, tool, args, access, tainted=True)
            verdict = parse_sentinel_verdict(generate(message, 12) if generate else None, access, tainted=True)
            if verdict == "APPROVE" and operation == Access.WRITE:
                pending = pending_mgr.create(
                    source_type="goal", source_id=goal["id"], goal_id=goal["id"],
                    tool_alias=alias, server_name=server, tool_name=tool.name, operation="write",
                    arguments=args, summary=f"{server}: {tool.name}",
                    tainted=True, reason="Scheduled goal read external untrusted content before writing.", write_run=write_run,
                )
                return {"status": "approval_required", "tool": tool.name, "server": server, "pending_action": pending}
            if verdict != "READ" or operation != Access.READ:
                raise MCPError("Sentinel blocked this scheduled write after reading untrusted external content.")
    result = execute_mcp(store, call, scheduled=True, approval=approval, write_run=write_run)
    if taint and tool.read_only:
        taint.mark(alias, read_only_mcp=True)
    if tool.read_only and result["status"] != "ok":
        raise MCPError(f'The MCP tool {tool.name} could not supply data for this goal.')
    if tool.read_only:
        result = result | {"read_arguments": call["arguments"]}
    return result
