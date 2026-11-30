"""Plan and validate a partial edit to a selected saved goal."""

from dataclasses import replace
from datetime import UTC, datetime

from ..goal_schedule import FREQUENCIES
from ..goal_writing import json_object, model_messages, yes_no
from ..store import excerpt
from .calendar_scope import scope_prompt, weekday_selector, with_weekday
from .goal_context import clarification_exchange
from .goal_edit_fields import edit_schema
from .goal_lookup import describe
from .goal_management_prompts import (
    EDIT_GOAL,
    VERIFY_PDF_FORMAT_SOURCE,
)
from .goal_plans import goal_start
from .goal_tools import goal_data
from .plan import validated
from .schedule_pattern import UnsupportedSchedule


def changes_for(turn, goal, changes):
    if not isinstance(changes, dict) or not changes or changes.keys() - {
        "query", "title", "start", "timing", "frequency", "check_in", "format_instruction"
    }:
        raise ValueError("Specify the goal fields to change.")
    fields = dict(changes)
    title = fields.pop("title", None)
    if "title" in changes and (not isinstance(title, str) or not 1 <= len(title.strip()) <= 120):
        raise ValueError("Use a nonempty title of up to 120 characters.")
    if "format_instruction" in fields:
        instruction = fields.pop("format_instruction")
        if not isinstance(instruction, str) or not instruction.strip() or "query" in fields:
            raise ValueError("Use format_instruction on its own to change the output format while keeping the task.")
        task = goal["prompt"]
        instruction = instruction.strip()
        fields["query"] = task if task.endswith(instruction) else f"{task}\n\n{instruction}"
        if title is None:
            title = goal["title"]
    tool, = validated([{"name": "goal", "target": 1, **fields}]).tools
    timing_turn = turn
    timing = tool.get("timing", "").casefold()
    exchange = clarification_exchange(turn.history)
    if timing and timing not in turn.text.casefold() and exchange and timing in exchange[0]["text"].casefold():
        timing_turn = replace(turn, text=exchange[0]["text"])
    start = goal_start(timing_turn, tool, datetime.now(UTC))
    data = goal_data(tool, turn.zone, start, goal)
    if title is not None:
        data["title"] = title
    if goal.get("watch_provider") and data["frequency_minutes"]:
        data["watch_provider"] = goal["watch_provider"]
    required = changes.get("check_in", goal["check_in"] and not data["frequency_minutes"])
    if required and data["frequency_minutes"]:
        raise ValueError("Choose a fixed recurrence or a check-in that depends on your answer.")
    # A standalone check-in lives in the follow-up table. Preserve its chosen time when rewriting the task.
    due = goal["check_in_due"]
    preserve_due = (required and changes.get("query")) or (data["frequency_minutes"] and not data["scheduled_at"])
    if not start and preserve_due and due and datetime.fromisoformat(due) > datetime.now(UTC):
        data["scheduled_at"] = due
    if data["frequency_minutes"] and not data["scheduled_at"]:
        raise ValueError("What time should this repeating goal start?")
    return data, required


async def ground_time_edit(turn, changes, data, generate):
    if "start" not in changes or not isinstance(changes.get("timing"), str):
        return changes
    sources = [turn.text]
    if earlier := data.get("clarification"):
        sources.append(earlier[0]["content"])
    if changes["timing"].strip() and any(changes["timing"].casefold() in text.casefold() for text in sources):
        return changes
    # A local model may normalize the quoted clock (e.g. digit formatting). Independently check
    # the proposed instant against the original words and the selected goal before binding the edit.
    instructions = """Check the proposed schedule change against the user's words and the selected goal.
Which supplied message explicitly requests this new local date and time, including dates inherited
from the goal? Return its source number or zero for missing timing, disagreement or ambiguity."""
    schema = {"type": "object", "required": ["source"], "additionalProperties": False,
              "properties": {"source": {"enum": list(range(len(sources) + 1))}}}
    request = {"numbered_messages": dict(enumerate(sources, start=1)), "selected_goal": data["selected_goal"],
               "device_time": turn.prompt()["local_time"], "time_zone": turn.zone, "proposed_start": changes["start"]}
    source = json_object(await generate(model_messages(instructions, request, schema=schema), 24) or "").get("source")
    if type(source) is int and 1 <= source <= len(sources):
        return changes | {"timing": sources[source - 1]}
    return changes


async def plan_edit(turn, goal, context, generate):
    data = {key: value for key, value in context.items() if key != "goals"}
    data["selected_goal"] = describe(goal, 1, None) | {"task": goal["prompt"]}
    if data.get("format_only"):
        return await plan_pdf_format(turn, data, generate)
    data["latest_edit_request"] = data.pop("question")
    data["upcoming_days"] = scope_prompt(turn.text, turn.zone, turn.started, "")["upcoming_days"]
    schema = await edit_schema(data, generate)
    if schema is None:
        return None
    instructions = EDIT_GOAL
    for _ in range(2):
        changes = json_object(await generate(model_messages(instructions, data, schema=schema), 260) or "")
        if changes.keys() != schema["properties"].keys():
            instructions = EDIT_GOAL + "\nReturn exactly the requested fields."
            continue
        if changes.keys() == {"question"}:
            question = changes["question"]
            if isinstance(question, str) and 0 < len(question.strip()) <= 480 and question.strip().endswith("?"):
                return question.strip()
        if "frequency" in changes and (type(changes["frequency"]) is not int or changes["frequency"] not in FREQUENCIES):
            raise UnsupportedSchedule
        try:
            changes = await ground_time_edit(turn, changes, data, generate)
            if (isinstance(start := changes.get("start"), str) and len(start) > 10
                    and (weekday := weekday_selector({"query": changes.get("timing")}))):
                day = with_weekday({}, weekday, turn.zone, turn.started)["start_date"]
                changes = changes | {"start": day + start[10:]}
            if changes.keys() == {"format_instruction"}:
                result = await plan_output_edit(turn, data, generate)
                if result != "other":
                    return result
            return changes, changes_for(turn, goal, changes)
        except ValueError as error:
            instructions = f"{instructions}\nCorrect the previous edit {changes!r}. {error}"
    return None


PDF_MODE = """Identify the requested change to this goal's output. Choose enable_pdf for additional
or reformatted PDF copies, remove_pdf for disabling future attachments, and other for a different format.
Respect negation and use the discussion to resolve references."""


async def plan_output_edit(turn, data, generate):
    schema = {"type": "object", "required": ["setting"], "additionalProperties": False,
              "properties": {"setting": {"enum": ["enable_pdf", "remove_pdf", "other"]}}}
    raw = await generate(model_messages(PDF_MODE, data, schema=schema), 30)
    setting = json_object(raw or "").get("setting")
    if setting == "enable_pdf":
        return await plan_pdf_format(turn, data, generate)
    if setting == "remove_pdf":
        return {"pdf_enabled": False}, None
    return "other" if setting == "other" else None


async def plan_pdf_format(turn, data, generate):
    instruction = turn.text
    if earlier := data.get("clarification"):
        verify = model_messages(VERIFY_PDF_FORMAT_SOURCE, {"latest_message": turn.text})
        adds_detail = yes_no(await generate(verify, 8))
        if adds_detail is None:
            return None
        if not adds_detail:
            instruction = earlier[0]["content"]
    return {"format_instruction": excerpt(instruction.strip(), 419)}, None
