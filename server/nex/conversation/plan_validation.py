"""Validate model-proposed tool operations before any evidence is read or write is dispatched."""

from dataclasses import dataclass
from datetime import date

from ..accounts.write_tools import ACTIONS
from ..activities.recognition import TITLES
from ..conversation_history import MAX_EXCHANGES
from ..goal_schedule import FREQUENCIES
from ..mcp.tool import is_alias, validate_call
from ..news_sources import validate_news_date
from ..tool_dates import clock_bounds, date_selection
from .catalog import CATALOG, OPTIONS, PUBLIC
from .chat_tools import AUTOMATIC
from .goal_management_prompts import OPERATIONS


@dataclass(frozen=True)
class Plan:
    tools: tuple
    error: str = ""
    clarify: bool = False
    clarification_tool: str = ""
    requested_interval_minutes: int | None = None

    @property
    def private(self):
        return self.clarification_tool in {"connected_source", "connected_public_source", "connected_prerequisite",
                                           "recurring_task", "recurring_start"} or any(
            tool["name"] not in PUBLIC for tool in self.tools)

    @property
    def location(self):
        return any(tool["name"] == "weather" and not tool.get("query") for tool in self.tools)

    @property
    def screen(self):
        return any(tool["name"] == "screen" for tool in self.tools)


def validate_fields(name, tool):
    allowed = {"name"} | OPTIONS.get(name, set())
    if name not in {"clock", "pages", "mail_reminder", "unavailable_account_action"}:
        allowed.add("query")
    if tool.keys() - allowed:
        raise ValueError(f"{name} only accepts these fields: {', '.join(sorted(allowed))}.")
    for key, value in tool.items():
        if key in {"unread", "lists", "priority", "access_check", "exact", "check_in", "format_only"}:
            valid = type(value) is bool
        elif key == "source_lines":
            valid = value is None or (isinstance(value, list) and len(value) == 2 and all(type(n) is int for n in value)
                     and 1 <= value[0] <= value[1])
        elif key == "terms":
            valid = (isinstance(value, list) and len(value) <= 3
                     and all(isinstance(term, str) and 1 <= len(term) <= 110 for term in value))
        elif key == "count":
            valid = type(value) is int and 1 <= value <= 8
        elif key == "frequency":
            valid = type(value) is int and value in FREQUENCIES
        elif key == "target":
            valid = type(value) is int and 1 <= value <= MAX_EXCHANGES
        elif key == "duration_seconds":
            valid = type(value) is int and 0 < value <= 2**31 - 1
        elif key == "max_links":
            valid = type(value) is int and 1 <= value <= 20
        elif key == "arguments":
            valid = isinstance(value, dict)
        elif key == "label":
            valid = isinstance(value, str) and len(value) <= 120
        else:
            valid = isinstance(value, str) and len(value) <= (1200 if name == "goal" else 420)
        if not valid:
            raise ValueError("Invalid tool argument.")


def validate_operation(name, tool):
    if name == "browser":
        if not tool.get("url", "").strip().startswith("https://"):
            raise ValueError("browser requires an explicit https:// URL.")
        if "action" in tool and tool["action"] not in {"open", "links", "search_page"}:
            raise ValueError("Unknown browser action.")
    if name == "skill" and not tool.get("skill", "").strip():
        raise ValueError("skill requires a nonempty skill name.")
    if name == "weather" and tool.get("period", "current") not in {"current", "past", "forecast"}:
        raise ValueError("Unknown weather period.")
    if name in {"memory", "save_memory"} and tool.get("file", "memory") not in (
            {"memory", "soul"} if name == "save_memory" else {"now", "memory", "soul"}):
        raise ValueError("Unknown memory file.")
    needs_query = (name == "web" and "date" not in tool) or name in {"save_memory", "create_image"} or (
        name == "goal" and ("target" not in tool or "query" in tool))
    if needs_query and not tool.get("query", "").strip():
        raise ValueError(f"{name} requires a nonempty query.")
    if "goal_query" in tool and not tool["goal_query"].strip():
        raise ValueError("Name or describe the goal to attach the PDF to, or omit goal_query.")
    if "watch_provider" in tool and tool["watch_provider"] != "gmail":
        raise ValueError("Choose a supported watch provider.")
    if name == "weather_city" and (tool.get("operation") not in {"set", "clear"} or
                                   bool(tool.get("query")) != (tool["operation"] == "set")):
        raise ValueError("Choose set with the named city or clear without a city.")
    if name == "web" and "date" in tool:
        validate_news_date(tool["date"])
    if name in {"weather", "daybook", "activities"} and "date" in tool:
        date.fromisoformat(tool["date"])
    if "start_date" in tool or "end_date" in tool:
        date_selection(tool)
    if name == "past_questions" and "before" in tool and tool["before"] != "last_result":
        raise ValueError("Set before to last_result for an earlier quote.")
    if name == "activities":
        if "category" in tool and tool["category"] not in TITLES:
            raise ValueError("Choose a supported activity category.")
        if "mode" in tool and tool["mode"] not in {"current", "range", "latest"}:
            raise ValueError("Select current, range, or latest for activity scope.")
        times = clock_bounds(tool, "UTC")
        dates = date_selection(tool) or tool.get("date")
        if (times and dates) or (tool.get("mode") == "range" and not (dates or times)):
            raise ValueError("Select one date or time range for activities.")
        if tool.get("mode") == "current" and (times or dates):
            raise ValueError("Current activity uses fresh recordings. Use range for a date or time window.")
    if name == "unavailable_account_action" and not any(tool.get("operation") == entry.tool.name for entry in ACTIONS.values()):
        raise ValueError("Choose one of the account write operations.")
    if name == "manage_goal" and ("query" in tool or
            ("operation" in tool and tool["operation"] not in OPERATIONS | {"keep_settings"}) or
            ("format_only" in tool and tool.get("operation") != "edit")):
        raise ValueError("Use a supported manage_goal operation. format_only applies to an edit.")


def validated(tools, *, modes=AUTOMATIC):
    if not isinstance(tools, list) or len(tools) > 4:
        raise ValueError("Expected up to four tools.")
    names = set()
    for tool in tools:
        name = tool.get("name") if isinstance(tool, dict) else None
        if not isinstance(name, str) or (name not in CATALOG and not is_alias(name)):
            raise ValueError('Use objects with a known tool name, such as {"name":"agenda","query":"today"}.')
        if name in names:
            raise ValueError(f"Select {name} only once.")
        names.add(name)
        if is_alias(name):
            validate_call(tool)
            continue
        validate_fields(name, tool)
        validate_operation(name, tool)
    if names & modes.disabled:
        raise ValueError("Omit tools disabled by the user's Chat controls.")
    if missing := modes.required - names:
        raise ValueError(f"Include the tools requested for immediate execution: {', '.join(sorted(missing))}.")
    if modes.required and names <= {"web", "create_image", "pages"}:
        order = ("web", "create_image", "pages")
        return Plan(tuple(sorted(tools, key=lambda tool: order.index(tool["name"]))))
    mail_check_and_watch = names == {"gmail", "goal"} and any(
        tool.get("watch_provider") == "gmail" and "target" not in tool for tool in tools
    )
    exclusive = {"create_image", "screen", "goal", "manage_goal", "pages", "save_memory", "weather_city",
                 "clock", "mail_reminder", "unavailable_account_action"}
    if len(names) > 1 and names & exclusive and not mail_check_and_watch:
        raise ValueError("Request a change or a screen inspection on its own.")
    return Plan(tuple(tools))
