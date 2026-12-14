"""Shape a model plan before validating the proposed operation in application code."""

from ..accounts.write_tools import ACTIONS
from ..mcp.tool import is_alias
from .catalog import OPTIONS
from .goal_management_prompts import OPERATIONS

BOOLEAN = {"unread", "priority", "exact", "lists", "access_check", "check_in", "format_only"}
INTEGER = {"count", "duration_seconds", "frequency", "target", "max_links"}
REQUIRED = {"create_image": ("query",), "memory": ("terms",), "gmail": ("query", "terms"), "weather": ("period", "date"), "save_memory": ("query",), "clock": ("operation",),
            "past_questions": ("count", "query"), "activities": ("mode",), "weather_city": ("operation",),
            "browser": ("url", "action"), "skill": ("skill",), "unavailable_account_action": ("operation",)}
SCHEDULED_FIELDS = {"new_calendar": {"start_date", "end_date"}, "new_mail": set(), "create_pdf": set(),
                    "weather": set(), "browser": {"action", "url", "max_links"}}
VALUES = {
    ("unavailable_account_action", "operation"): sorted(entry.tool.name for entry in ACTIONS.values()),
    ("browser", "action"): ["open", "links", "search_page"],
    ("weather", "period"): ["current", "forecast", "past"],
    ("weather_city", "operation"): ["set", "clear"],
    ("activities", "mode"): ["current", "latest", "range"],
    ("memory", "file"): ["memory", "now", "soul"],
    ("save_memory", "file"): ["memory", "soul"],
    ("past_questions", "count"): list(range(1, 9)),
    ("past_questions", "before"): ["last_result"],
    ("clock", "kind"): ["timer", "alarm"],
    ("clock", "operation"): ["create", "list", "cancel"],
    ("manage_goal", "operation"): sorted(OPERATIONS),
    ("goal", "frequency"): [0, 15, 60, 1440, 10080],
}


def argument_schema(name, field):
    if values := VALUES.get((name, field)):
        return {"enum": values}
    if field in BOOLEAN:
        return {"type": "boolean"}
    if field in INTEGER:
        return {"type": "integer"}
    if field == "source_lines":
        return {"type": "array", "minItems": 2, "maxItems": 2, "items": {"type": "integer", "minimum": 1}}
    if field == "terms":
        return {"type": "array", "items": {"type": "string"}, "maxItems": 3}
    if field == "arguments":
        return {"type": "object", "additionalProperties": True}
    return {"type": "string"}


def tool_object(name, scheduled, goal_type, goal_frequency, goal_start_mode, source_line_count):
    if is_alias(name):
        fields = ACTIONS[name].tool.schema if name in ACTIONS else {"type": "object", "additionalProperties": True}
        return {"type": "object", "properties": {"name": {"const": name}, "arguments": fields},
                "required": ["name", "arguments"], "additionalProperties": False}
    options = SCHEDULED_FIELDS if scheduled and name in SCHEDULED_FIELDS else OPTIONS
    fields = set(options.get(name, ())) - {"watch_provider"}
    if name not in {"clock", "manage_goal", "pages", "screen", "past_questions", "mail_reminder", "unavailable_account_action"}:
        fields.add("query")
    properties = {"name": {"const": name}} | {field: argument_schema(name, field) for field in sorted(fields)}
    required = [field for field in REQUIRED.get(name, ()) if field in fields]
    if name == "python":
        if source_line_count:
            selection = properties["source_lines"]
            selection["items"]["maximum"] = source_line_count
            properties["source_lines"] = {"anyOf": [selection, {"type": "null"}]}
            required.append("source_lines")
        else:
            del properties["source_lines"]
    if name == "goal" and goal_type:
        properties["start"] = {"type": "string", "pattern": "^[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}$"}
    if name == "goal" and goal_type == "once":
        properties.pop("frequency", None)
        properties.pop("check_in", None)
        properties.pop("target", None)
        required.extend(("query", "start", "timing"))
    if name == "goal" and goal_type == "recurring":
        properties.pop("timing", None)
        properties.pop("check_in", None)
        properties["frequency"] = {"enum": [15, 60, 1440, 10080]}
        required.extend(("query", "frequency", "start"))
    if name == "goal" and goal_type == "check_in":
        properties["check_in"] = {"const": True}
        properties.pop("target", None)
        if goal_start_mode == "implicit":
            properties.pop("start", None)
            properties.pop("timing", None)
        properties.pop("frequency", None)
        required.extend(("query", "check_in"))
    if name == "goal" and goal_type == "mail_watch":
        if goal_start_mode == "delay":
            properties["delay_minutes"] = {"type": "integer", "minimum": 1}
            required.append("delay_minutes")
        if goal_start_mode == "clock":
            required.extend(("start", "timing"))
        else:
            properties.pop("start", None)
            properties.pop("timing", None)
        properties["frequency"] = {"enum": [15, 60, 1440, 10080]}
        properties.pop("check_in", None)
        properties.pop("target", None)
        required.extend(("query", "frequency"))
    if name == "goal" and goal_frequency is not None:
        properties.pop("target", None)
        properties.pop("check_in", None)
        properties["frequency"] = {"const": goal_frequency}
    return {"type": "object", "properties": properties, "required": ["name", *required],
            "additionalProperties": False}


def plan_schema(names, *, scheduled=False, minimum=0, maximum=None, goal_type=None, goal_frequency=None,
                goal_start_mode=None, source_line_count=0):
    limit = min(len(names), maximum or (5 if scheduled else 4))
    return {
        "type": "object", "required": ["tools"], "additionalProperties": False,
        "properties": {"tools": {"type": "array", "minItems": minimum, "maxItems": limit,
                                 "items": {"anyOf": [tool_object(name, scheduled, goal_type, goal_frequency,
                                                                    goal_start_mode, source_line_count)
                                                     for name in sorted(names)]}}},
    }
