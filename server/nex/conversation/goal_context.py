"""Give Nex current, persisted facts for goals mentioned in private Chat."""

from datetime import datetime

from ..conversation_history import MAX_EXCHANGES
from ..goal_writing import json_object, json_value, model_messages
from ..goals import Goals
from ..recall_dates import time_zone
from ..store import excerpt
from ..workspace_features import enabled
from ..workspace_schema import WorkspaceMissing


def clarification_exchange(history):
    if len(history) < 2:
        return ()
    question, answer = history[-2:]
    if (question["kind"] == "question" and answer.get("private") and not answer.get("goal_id")
            and "manage_goal" in answer.get("selected_tools", ())
            and (answer.get("goal_choices") or "?" in answer["text"])):
        return question, answer
    return ()


def pending_management(history):
    exchange = clarification_exchange(history)
    tools = json_value(exchange[1].get("selected") or "") if exchange else None
    if isinstance(tools, list):
        return next((tool for tool in tools if isinstance(tool, dict) and tool.get("name") == "manage_goal"), {})
    return {}


async def continues_deletion(turn, generate):
    question, answer = clarification_exchange(turn.history)
    instructions = ("Did the latest user identify which goal to remove in answer to the preceding choice? "
                    "Choose identify when they select the removal target, including a request to keep the "
                    "other option. Choose cancel when they withdraw the removal, otherwise choose other.")
    schema = {"type": "object", "required": ["answer"], "additionalProperties": False,
              "properties": {"answer": {"enum": ["identify", "cancel", "other"]}}}
    context = {"original_request": question["text"], "preceding_question": answer["text"], "latest_user": turn.text}
    raw = await generate(model_messages(instructions, context, schema=schema), 30)
    return json_object(raw or "").get("answer") == "identify"


def pending_pdf_action(history):
    tool = pending_management(history)
    if tool.get("operation") == "remove_pdf":
        return "REMOVE"
    if tool.get("format_only") is True:
        return "FORMAT"
    return None


def pdf_removal_history(history):
    """Retain the original request through consecutive private target clarifications."""
    start = len(history) - 2
    if pending_pdf_action(history) != "REMOVE":
        return history[start:]
    while start >= 2 and pending_pdf_action(history[start - 2:start]) == "REMOVE":
        start -= 2
    return history[start:]


def routing_titles(store):
    """A bounded directory for the unlocked intent selector, never tool arguments or reply context."""
    with store.connect() as db:
        db.execute("BEGIN")
        if not enabled(db, "goals"):
            return ()
        return tuple(row[0] for row in db.execute("SELECT title FROM goals ORDER BY updated DESC,id LIMIT 24"))


def with_goal_state(store, history):
    goals = Goals(store)
    states = {}
    enriched = []
    for item in history:
        identifier = item.get("goal_id") if item.get("private") else None
        if identifier and identifier not in states:
            states[identifier] = load_goal_state(goals, identifier)
        if identifier:
            state = states[identifier]
            item = dict(item, goal_state=state) if state else dict(item, goal_unavailable=True)
        enriched.append(item)
    return tuple(enriched)


def load_goal_state(goals, identifier):
    try:
        goal = goals.detail(identifier)
    except WorkspaceMissing:
        return None
    zone = time_zone(goal["zone"])
    state = {"title": goal["title"], "prompt": excerpt(goal["prompt"], 320), "status": goal["status"],
             "frequency_minutes": goal["frequency_minutes"], "time_zone": zone.key}
    if provider := goal.get("watch_provider"):
        state["watch_provider"] = provider
    state["pdf_enabled"] = bool(goal.get("pdf_instruction"))
    if next_run := goal["next_run"]:
        state["next_run"] = datetime.fromisoformat(next_run).astimezone(zone).isoformat(timespec="minutes")
    if follow_up := goal["follow_up"]:
        if follow_up["question"] is None:
            local = datetime.fromisoformat(follow_up["due"]).astimezone(zone)
            state["next_check_in"] = local.isoformat(timespec="minutes")
        elif follow_up["can_answer"]:
            state["awaiting_check_in_answer"] = True
    return state


def goal_references(history):
    recent = {}
    history = history[-2 * MAX_EXCHANGES:]
    for index, item in reversed(tuple(enumerate(history))):
        identifier = item.get("goal_id")
        if identifier and item["kind"] == "answer" and item.get("private") and not item.get("goal_unavailable"):
            question = history[index - 1] if index else {}
            recent.setdefault(identifier, {
                "request": excerpt(question["text"], 240) if question.get("kind") == "question" else "",
                **(item.get("goal_state") or {}),
            })
    return tuple(recent.items())
