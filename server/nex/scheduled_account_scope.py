"""Resolve the date and purpose of an ambiguous account lookup before a scheduled read."""

from .accounts.intent import validate_scope
from .conversation.calendar_scope import (
    CALENDAR_READS,
    RESOLVE_SCOPE,
    resolved_scope,
    scope_prompt,
    weekday_selector,
    with_weekday,
)
from .goal_writing import ask, json_object
from .mcp.request_scope import quoted

REVIEW = """Read the owner's instruction and identify the requested work in this account. Choose change_only
if it asks to create, edit or remove records without asking about anything already in the account. A title,
date, list or recipient can be part of the new record. Choose look_up_records for a request to find or
report existing information, including requests that also change a record. Use other for a reminder
to the owner or when neither operation is requested. For a change copy the owner's exact wording."""
CHOICE = {"type": "object", "additionalProperties": False, "required": ["operation", "change_words"],
          "properties": {"operation": {"enum": ["change_only", "look_up_records", "other"]},
                         "change_words": {"type": ["string", "null"]}}}


def scoped_tool(tool, goal, anchor, generate, *, writes_available):
    if tool["name"] not in CALENDAR_READS:
        return tool
    if weekday := weekday_selector(tool):
        return with_weekday(tool, weekday, goal["zone"], anchor)
    try:
        validate_scope(tool, goal["zone"], anchor)
    except ValueError:
        if not writes_available and tool["name"] in {"calendar", "ticktick"}:
            request = {"owner_instruction": goal["prompt"], "account": tool["name"]}
            choice = json_object(ask(generate, REVIEW, request, 100, schema=CHOICE))
            if choice.get("operation") == "change_only" and quoted(choice.get("change_words"), goal["prompt"]):
                return None
            if choice.get("operation") != "look_up_records":
                raise ValueError("The local AI could not verify the requested account lookup.") from None
        data = scope_prompt(goal["prompt"], goal["zone"], anchor, tool.get("query", ""))
        return resolved_scope(tool, ask(generate, RESOLVE_SCOPE, data, 80), goal["zone"], anchor)
    return tool
