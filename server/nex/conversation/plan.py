"""Plan each turn before reading any tool results. Model outputs are untrusted."""
import asyncio
import logging
import re
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta

from ..accounts.intent import validate_scope
from ..accounts.write_tools import ACTIONS
from ..activities.recognition import TITLES
from ..coding.intent import pasted_python
from ..conversation_history import MAX_EXCHANGES, prompt_history
from ..daybook import DayContext
from ..goal_schedule import FREQUENCIES
from ..goal_writing import json_object, model_messages
from ..mcp.planning import choose_connected
from ..mcp.tool import PROMPT as MCP_PROMPT
from ..mcp.tool import catalog_menu, is_alias, planning_context, validate_call
from ..model_context import ModelMessages, constrained_messages, direct_generation
from ..news_sources import validate_news_date
from ..recall_dates import time_zone
from ..store import excerpt
from ..tool_dates import absolute_day, clock_bounds, date_selection
from ..weather_intent import weather_city
from ..web_intent import literal_web_topic
from .calendar_scope import (
    CALENDAR_READS,
    normalize_calendar_dates,
    repair_calendar_scopes,
)
from .catalog import (
    CATALOG,
    CHOOSE_LANGUAGE,
    OPTIONS,
    PLAN_CHECK_IN,
    PLANNING_TOOLS,
    PUBLIC,
    REVIEW_GOAL_EDIT,
    WEATHER_SCOPE,
    planning_instructions,
    schedule_instructions,
)
from .clock import DeviceClock
from .document_routing import (
    CHOOSE_DOCUMENT_ACTION,
    DOCUMENT_ACTION_SCHEMA,
    PDF_READ_TOOLS,
    PDF_RECOVERY_SCHEMA,
    PLAN_PDF,
    PLAN_PDF_GOAL,
    REVIEW_PDF_DELIVERY,
    normalize_source_url,
    repair_document_search,
)
from .goal_authorization import requested_future_action
from .goal_context import (
    continues_deletion,
    goal_references,
    pending_management,
    pending_pdf_action,
)
from .goal_management_prompts import CHOOSE_DELETION_SCOPE, OPERATIONS
from .goal_plans import (
    MCP_GOAL_PLAN,
    GoalPlanError,
    choose_goal_target,
    connected_schedule,
    review_goal_plan,
    validate_goal_action,
)
from .mail_watch_plan import (
    MAIL_WATCH_ROUTES,
    PLAN_MAIL_CHECK_AND_WATCH,
    PLAN_MAIL_WATCH,
    mail_watch_history,
    prepare_mail_watch,
    review_mail_route,
)
from .planning_schema import plan_schema
from .routing_prompt import Route, route_turn
from .schedule_pattern import read_delivery, read_pattern

LOG = logging.getLogger(__name__)
SCHEDULE_TOOLS = {"goal", "manage_goal", "agenda", "calendar", "ticktick", "gmail"}
PREFERENCE_TOOLS = {"save_memory", "weather_city"}


@dataclass
class Turn:
    id: str
    device: str
    text: str
    preference: str
    zone: str
    started: datetime = field(default_factory=lambda: datetime.now(UTC))
    history: tuple = ()
    journal: DayContext | None = None
    spoken: bool = False
    private_chat: bool = False
    exclude: str | None = None
    resolved_language: str | None = None
    device_clock: DeviceClock | None = None
    legacy_mail: dict | None = None
    recalled_chat: dict | None = None
    mcp_tools: dict = field(default_factory=dict)
    attachments: tuple = ()
    agent_loop: bool = False
    goal_titles: tuple = ()
    thinking: bool | None = None

    @property
    def language(self):
        return self.preference if self.preference in ("en", "tr") else self.resolved_language or "en"

    def prompt(self, *, planning=False):
        local = self.device_clock.local_time() if self.device_clock else self.started.astimezone(time_zone(self.zone))
        data = {
            "local_time": local.isoformat(timespec="minutes"),
            "local_time_display": local.strftime("%I:%M %p").lstrip("0"),
            "local_time_zone": self.device_clock.time_zone if self.device_clock else self.zone,
            "local_date": local.date().isoformat(), "tomorrow_date": (local.date() + timedelta(days=1)).isoformat(),
            "language": self.language, "selected_day": self.journal.day if self.journal else None,
            "history": prompt_history(self.history, include_goal_receipts=not planning),
            "question": self.text,
        }
        if len(self.text) > 3600 and (program := pasted_python(self.text)):
            data["question"] = excerpt(self.text, 1800)
            data["pasted_program"] = {"preview_only": True, "source_bytes": len(program.source.encode())}
        if references := goal_references(self.history):
            data["goal_references"] = [
                {"target": index, **description}
                for index, (_, description) in enumerate(references, start=1)
            ]
        if self.legacy_mail:
            data["previous_mail_filter"] = self.legacy_mail
        if self.recalled_chat is not None:
            data["recalled_chat"] = self.recalled_chat
        return data


@dataclass(frozen=True)
class Plan:
    tools: tuple
    error: str = ""
    clarify: bool = False
    clarification_tool: str = ""

    @property
    def private(self):
        return any(tool["name"] not in PUBLIC for tool in self.tools)

    @property
    def location(self):
        return any(tool["name"] == "weather" and not tool.get("query") for tool in self.tools)

    @property
    def screen(self):
        return any(tool["name"] == "screen" for tool in self.tools)


def validated(tools):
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
        allowed = {"name"} | OPTIONS.get(name, set())
        if name not in {"clock", "mail_reminder", "unavailable_account_action"}:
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
        needs_query = (name == "web" and "date" not in tool) or name == "save_memory" or (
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
    mail_check_and_watch = names == {"gmail", "goal"} and any(
        tool.get("watch_provider") == "gmail" and "target" not in tool for tool in tools
    )
    exclusive = {"screen", "goal", "manage_goal", "save_memory", "weather_city", "clock", "mail_reminder", "unavailable_account_action"}
    if len(names) > 1 and names & exclusive and not mail_check_and_watch:
        raise ValueError("Request a change or a screen inspection on its own.")
    return Plan(tuple(tools))


def validate_context(turn, plan):
    writes_pdf = any(tool["name"] == "create_pdf" for tool in plan.tools)
    for tool in plan.tools:
        if tool.get("source_lines") and tool["source_lines"][1] > len(turn.text.splitlines()):
            raise ValueError("Select only source lines present in the latest message.")
        if (writes_pdf and tool["name"] == "web" and (query := tool.get("query", "").strip())
                and not literal_web_topic(turn.text, query)):
            raise ValueError("Copy a public topic or the supplied public URL verbatim into the web query.")
        if tool["name"] in CALENDAR_READS:
            validate_scope(tool, turn.zone, turn.started)
        if tool["name"] == "past_questions" and "count" not in tool:
            raise ValueError("Select how many past questions to quote with count, from 1 to 8.")
        if tool["name"] == "activities" and "mode" not in tool:
            raise ValueError("Select an activity mode: current, range or latest.")
        if tool["name"] == "weather":
            period = tool.get("period")
            if period not in {"current", "past", "forecast"}:
                raise ValueError("Weather requires a period field: current, past, or forecast.")
            if period != "current":
                date.fromisoformat(tool.get("date", ""))
        if tool["name"] in {"weather", "weather_city"} and (city := tool.get("query", "")):
            utterances = [turn.text, *(item["text"] for item in turn.history if item["kind"] == "question")]
            named = re.compile(r"(?<!\w)" + re.escape(city.strip()) + r"(?!\w)", re.IGNORECASE)
            if not weather_city(city) or not any(named.search(text) for text in utterances):
                raise ValueError("Omit query for local weather. Only copy a city named by the user.")
    if turn.journal and any(tool["name"] not in {"daybook", "create_pdf"} for tool in plan.tools):
        raise ValueError("Use daybook for journal facts and create_pdf for a requested file.")


async def choose(turn, generate, *, recall=None):
    data = turn.prompt(planning=True) | {"language": turn.preference}
    mcp_route = None
    if turn.mcp_tools:
        matches, workflow, language, required = await choose_connected(generate, turn.mcp_tools, data["question"], data["history"])
        turn.mcp_tools = matches
        if matches and workflow in {"general", "mixed", "schedule", "recurring", "document", "clarify"}:
            if turn.preference == "auto" and language in ("en", "tr"):
                turn.resolved_language = language
            mcp_route = Route(workflow, frozenset(matches) if workflow in {"general", "mixed"} else frozenset(), required_reads=required)
    plan = await select_tools(turn, generate, data, recall=recall, mcp_route=mcp_route)
    if turn.preference == "auto" and turn.resolved_language is None and not plan.error:
        language_data = {"history": data["history"][-4:], "latest_message": data["question"]}
        raw = await generate(model_messages(CHOOSE_LANGUAGE, language_data), 8)
        selected = raw.strip().lower().rstrip(".") if isinstance(raw, str) else None
        if selected in ("en", "tr"):
            turn.resolved_language = selected
    return plan


async def route_with_context(turn, generate, data, recall):
    if turn.journal:
        return Route("general")
    route = await route_turn(turn, generate, data, allow_recall=recall is not None)
    if route.recall_query is not None:
        turn.recalled_chat = await asyncio.to_thread(recall, route.recall_query)
        data["recalled_chat"] = turn.recalled_chat
        route = await route_turn(turn, generate, data)
        if route.exchange is not None:
            match = turn.recalled_chat["exchanges"][route.exchange - 1]
            turn.recalled_chat = data["recalled_chat"] = {"status": "matched", "exchanges": [match]}
    return route


async def select_tools(turn, generate, data, *, recall=None, mcp_route=None):
    route = mcp_route or await route_with_context(turn, generate, data, recall)
    goal_workflows = MAIL_WATCH_ROUTES | OPERATIONS | {"schedule", "recurring", "check_in", "document", "manage"}
    if route.label in goal_workflows or "gmail" in route.tools:
        generate = direct_generation(generate)
    route = await review_mail_route(turn, data, route, generate, connected=mcp_route is not None)
    if route is None:
        return Plan((), "invalid_goal_plan")
    label = route.label
    if label == "mail_reminder" and not turn.journal:
        return Plan(({"name": "mail_reminder"},))
    if label == "general" and not turn.journal and mcp_route is None:
        from .read_planning import scoped_read

        if (scoped := await scoped_read(turn, route.tools, data, generate)) is not None:
            return scoped
    if (not turn.journal and label == "general" and route.tools and not mcp_route
            and route.tools <= {"agenda", "calendar", "ticktick", "weather"}):
        label = await read_delivery(turn.text, generate) or label
    if label in {"answer", "clarify"}:
        return Plan((), clarify=label == "clarify")
    if label == "manage" and pending_pdf_action(turn.history):
        return await select_document(turn, generate, data)
    if label == "manage" and (previous := pending_management(turn.history).get("operation")) in OPERATIONS:
        label = previous
    elif label == "keep" and pending_management(turn.history).get("operation") == "delete":
        if await continues_deletion(turn, generate):
            label = "delete"
    elif label == "delete" and not turn.journal:
        request = {"history": data["history"][-4:], "recent_goal_receipts": data.get("goal_references", ()),
                   "latest_message": turn.text}
        schema = {"type": "object", "properties": {"item_type": {"enum": ["GOAL", "PDF", "OTHER"]}},
                  "required": ["item_type"], "additionalProperties": False}
        raw = await generate(model_messages(CHOOSE_DELETION_SCOPE, request, schema=schema), 25)
        scope = json_object(raw or "").get("item_type") or (raw.strip().upper().rstrip(".") if isinstance(raw, str) else "")
        if scope == "PDF":
            return Plan(({"name": "manage_goal", "operation": "remove_pdf"},))
        if scope == "OTHER":
            return Plan((), clarify=True)
    if not turn.journal and (label == "manage" or label in OPERATIONS):
        tool = {"name": "manage_goal"}
        if label in OPERATIONS:
            tool["operation"] = label
        return Plan((tool,))
    if not turn.journal and label in {"schedule", "recurring", "check_in"}:
        return await select_schedule(turn, generate, data, goal_type=label, connected=mcp_route is not None)
    if not turn.journal and label in MAIL_WATCH_ROUTES:
        return await select_mail_watch(turn, generate, data, route)
    if not turn.journal and label == "clock":
        from .clock_planning import plan_clock

        return await plan_clock(turn, data, generate)
    if label == "document" and not turn.journal:
        return await select_document(turn, generate, data)
    names = {"daybook", "create_pdf"} if turn.journal else route.tools or PLANNING_TOOLS | turn.mcp_tools.keys()
    setting_change = bool(route.tools & PREFERENCE_TOOLS)
    if setting_change:
        names = names | PREFERENCE_TOOLS
    direct_mcp = mcp_route is not None and label in {"general", "mixed"}
    source_for_write = direct_mcp and any(not tool.read_only for _, tool in turn.mcp_tools.values())
    if label == "mixed":
        names = names | (PLANNING_TOOLS - PREFERENCE_TOOLS - {"screen"})
    elif source_for_write:
        names = names | {"gmail", "ticktick", "calendar", "archive", "web"}
    instructions = planning_instructions(names, selected=bool(route.tools) and not source_for_write and label != "mixed")
    if label == "general" and route.tools and route.tools <= {"calendar", "ticktick"}:
        unavailable = [entry.tool.name for alias, entry in ACTIONS.items()
                       if entry.account in names and alias not in turn.mcp_tools]
        if unavailable:
            names = names | {"unavailable_account_action"}
            data = data | {"unavailable_account_writes": unavailable}
            instructions = planning_instructions(names) + ("\nChoose the read tool for a lookup. If the user requests one of unavailable_account_writes, "
                             "return unavailable_account_action with that operation alone. A write request alone "
                             "does not request a search through account data.")
    if direct_mcp:
        instructions += ("\nThe request requires the selected MCP source. The connected server name identifies "
                         "the provider. Use the specific values in the request and history to fill its arguments. "
                         "Changes require the connected write tool. The built-in gmail, calendar and ticktick tools "
                         "only retrieve existing data. Include a lookup when the user requests source material for the action. "
                         "Omit optional arguments that the user did not supply or use JSON null. "
                         "Use an empty tools array only when an essential argument is missing.")
    if label == "mixed":
        instructions += "\nInclude each requested lookup, including the source of data for a subsequent action. Put the read first."
        if route.required_reads:
            data = data | {"required_source_reads": sorted(route.required_reads)}
    if setting_change:
        instructions += ("\nChoose at most one change. Use save_memory with file=soul for reply style, file=memory for personal facts. "
                         "Changing or forgetting the forecast city goes to weather_city. Act only on an explicit request.")
    if turn.journal:
        instructions += "\nThe user selected a journal entry. Use only daybook for facts about this selection."
        data["selected_highlight"] = turn.journal.focus
    source_lines = []
    if "python" in names and not turn.spoken and "pasted_program" not in data and "\n" in turn.text:
        source_lines = turn.text.splitlines()
        data = data | {"message_lines": dict(enumerate(source_lines, 1))}
        instructions += ("\nFor Python, decide whether the user supplied the program to run or asked you to author it. "
                         "For a supplied program, select its exact inclusive line numbers in source_lines, excluding "
                         "prose and delimiters. Use null when the request requires a new program.")
    schema = plan_schema(names, source_line_count=len(source_lines), minimum=1 if route.tools and not (setting_change or direct_mcp) else 0,
                         maximum=1 if setting_change else None)
    plan = await generate_plan(turn, generate, plan_messages(turn, instructions, data, names, schema),
                               available=names if route.tools else None,
                               required_mcp=direct_mcp, mixed=direct_mcp and label == "mixed", required_reads=route.required_reads)
    if direct_mcp and not plan.tools and not plan.error:
        return Plan((), clarify=True)
    names = {tool["name"] for tool in plan.tools}
    if data["history"] and "weather" in names and "agenda" not in names:
        raw = await generate(model_messages(WEATHER_SCOPE, data), 12)
        verdict = raw.strip().upper().rstrip(".") if isinstance(raw, str) else ""
        if verdict == "NO_TOOLS":
            return Plan(())
        if verdict == "REPLAN":
            data = data | {"history": []}
            fallback = PLANNING_TOOLS | turn.mcp_tools.keys()
            messages = plan_messages(turn, planning_instructions(fallback), data, fallback, plan_schema(fallback))
            plan = await generate_plan(turn, generate, messages)
    proposal = next((tool for tool in plan.tools if tool["name"] in {"agenda", "goal"}), None)
    if (proposal and (proposal["name"] == "goal" or not label)
            and "create_pdf" not in names and not turn.journal):
        return await select_schedule(turn, generate, data, proposal, plan.tools)
    return plan


def plan_messages(turn, instructions, data, names, schema):
    context = planning_context(data, turn.mcp_tools, names)
    if context is not data:
        instructions += MCP_PROMPT + "Use the MCP tool identifier as name and put its inputs in arguments."
    return model_messages(instructions, context, schema=schema)


async def select_document(turn, generate, data):
    context = schedule_context(turn, data)
    if pending := pending_pdf_action(turn.history):
        context["pending_pdf_action"] = pending
    read_tools = PDF_READ_TOOLS | {alias for alias, (_, tool) in turn.mcp_tools.items() if tool.read_only}
    schema = DOCUMENT_ACTION_SCHEMA
    if read_tools != PDF_READ_TOOLS:
        schema = schema | {"properties": schema["properties"] | {"sources": {
            "type": "array", "maxItems": 3, "items": {"enum": sorted(read_tools - {"create_pdf"})},
        }}}
        context["mcp_tools"] = catalog_menu({alias: turn.mcp_tools[alias] for alias in read_tools if is_alias(alias)})
    instructions = CHOOSE_DOCUMENT_ACTION
    if "mcp_tools" in context:
        instructions += MCP_PROMPT + "Also consider the attached MCP read tools when choosing sources."
    raw = await generate(model_messages(instructions, context, schema=schema), 125 if turn.mcp_tools else 72)
    raw = raw if isinstance(raw, str) else ""
    decision = json_object(raw)
    action = decision.get("action", raw.strip().upper().rstrip("."))
    if action == "NOW":
        sources = decision.get("sources")
        available = ({"create_pdf"} | {name for name in read_tools if name in sources}
                     if isinstance(sources, list) else read_tools)
        descriptions = "\n".join(
            f"{name}: {description}" for name, description in CATALOG.items() if name in available
        )
        messages = plan_messages(turn, f"{PLAN_PDF}\n{descriptions}", data, available, plan_schema(available, minimum=1))
        return await generate_plan(turn, generate, messages, available=available, required="create_pdf")
    if action in {"REPEAT", "ONCE"}:
        context["document_delivery"] = action
        instructions = PLAN_PDF_GOAL + f"\nThe selected delivery mode is {action}."
        schema = plan_schema({"goal"}, goal_type="recurring" if action == "REPEAT" else None)
        plan = await generate_plan(turn, generate, model_messages(instructions, context, schema=schema),
                                   available={"goal"}, goal_review=context)
        if not plan.error:
            return plan if plan.tools else Plan((), clarify=True)
        prompt = model_messages(REVIEW_PDF_DELIVERY, context, schema=PDF_RECOVERY_SCHEMA)
        action = json_object(await generate(prompt, 35) or "").get("action")
        if action not in {"FORMAT", "REMOVE", "CLARIFY"}:
            return plan
    if action == "REMOVE":
        return Plan(({"name": "manage_goal", "operation": "remove_pdf"},))
    if action in {"FORMAT", "EDIT"}:
        return Plan(({"name": "manage_goal", "operation": "edit", "format_only": action == "FORMAT"},))
    if action == "SKIP" and pending == "REMOVE":
        # Preserve the private cancellation through handoff without replanning it as a public request.
        return Plan(({"name": "manage_goal", "operation": "keep_settings"},))
    if action in {"CLARIFY", "ADVICE", "SKIP"}:
        return Plan((), clarify=action == "CLARIFY")
    return Plan((), "model_unavailable")


async def requested_schedule(context, generate, *, check_in=False):
    pattern = await read_pattern(context, generate)
    if pattern is None:
        return None, Plan((), "model_unavailable")
    if pattern.kind == "no_request":
        return None, Plan((), clarify=True)
    if check_in or pattern.kind in {"once", "unspecified"}:
        authorized = await requested_future_action(context, generate)
        if authorized is None:
            return None, Plan((), "model_unavailable")
        if not authorized:
            return None, Plan((), clarify=True)
    if pattern.unsupported:
        return None, Plan((), "unsupported_goal_schedule")
    return pattern, None


async def select_mail_watch(turn, generate, data, route):
    check_existing = route.label == "mail_check_and_watch"
    context = schedule_context(turn, data) | {
        "mail_watch": True, "check_existing_mail": check_existing,
        "history": mail_watch_history(turn), "goal_references": [],
    }
    instructions = PLAN_MAIL_CHECK_AND_WATCH if check_existing else PLAN_MAIL_WATCH
    names = {"goal", "gmail"} if check_existing else {"goal"}
    pattern, problem = await requested_schedule(context, generate)
    if problem:
        return problem
    frequency = pattern.minutes if pattern.kind == "interval" else 60
    context["watch_start"] = {"implicit": "cadence", "date": "clock"}.get(pattern.first_start, pattern.first_start)
    schema = plan_schema(names, goal_type="mail_watch", goal_start_mode=context["watch_start"], goal_frequency=frequency)
    request = {key: context[key] for key in ("question", "history", "local_time", "goal_time_zone", "watch_start")}
    messages = model_messages(instructions, request, schema=schema)
    plan = await generate_plan(turn, generate, messages, goal_review=context, available=names, pattern=pattern)
    return Plan((), clarify=True) if not plan.tools and not plan.error else plan


async def select_schedule(turn, generate, data, proposal=None, tools=(), *, goal_type=None, connected=False):
    context = schedule_context(turn, data)
    instructions = schedule_instructions(data["local_time"])
    can_edit_goal = context["goal_references"] and (proposal is None or proposal["name"] == "goal")
    if can_edit_goal and (target := await choose_goal_target(context, generate)):
        context["edit_target"] = target
        instructions = REVIEW_GOAL_EDIT
    selected_type = goal_type if "edit_target" not in context else None
    names = SCHEDULE_TOOLS | {tool["name"] for tool in tools}
    available = None
    frequency = pattern = None
    if not connected and "edit_target" not in context and (goal_type or (proposal and proposal["name"] == "goal")):
        pattern, problem = await requested_schedule(context, generate, check_in=goal_type == "check_in")
        if problem:
            return problem
        if (goal_type in {"schedule", "check_in"} and pattern.kind == "once"
                and (pattern.clock or pattern.first_start in {"date", "delay"}) and not context["goal_references"]
                and proposal is None and not tools):
            from .one_time_reminder import plan_personal_reminder

            return await plan_personal_reminder(turn, context, generate)
        if goal_type == "check_in":
            # A check-in is conditional on the user's answer. Its requested delivery clock is not a fixed recurrence.
            pattern = None
        elif pattern.kind == "interval":
            selected_type, frequency = "recurring", pattern.minutes
            names = available = {"goal"}
            instructions = ("Plan the requested repeating task in one goal. Preserve the source, subject and "
                            "constraints in query. Supply its first future occurrence in local time as start. "
                            "Use the supplied calendar dates for weekday references. Return only JSON.")
    if connected and "edit_target" not in context:
        frequency, weekday = await connected_schedule(context, generate)
        if frequency is None:
            return Plan((), clarify=True)
        context["mcp_frequency"] = frequency
        context["mcp_weekday"] = weekday
        context["mcp_sources"] = sorted({server for server, _ in turn.mcp_tools.values()})
        selected_type = "recurring" if frequency else "schedule"
        names, instructions, available = {"goal"}, MCP_GOAL_PLAN, {"goal"}
    elif selected_type == "check_in" and proposal is None:
        names, instructions, available = {"goal"}, PLAN_CHECK_IN, {"goal"}
    review = {
        **context, "first_choice": proposal["name"] if proposal else None, "proposal": proposal,
        "related_tools": [tool for tool in tools if tool is not proposal],
    }
    if proposal and proposal["name"] == "agenda" and date_selection(proposal):
        review["agenda_dates"] = {key: proposal[key] for key in ("start_date", "end_date") if key in proposal}
    schema = plan_schema(names, goal_type=selected_type, goal_frequency=frequency)
    if "mcp_tools" in context:
        instructions += MCP_PROMPT + "For a saved goal, preserve named MCP sources and their purpose in query."
    return await generate_plan(turn, generate, plan_messages(turn, instructions, review, names, schema),
                               goal_review=context, available=available, pattern=pattern)


def schedule_context(turn, data):
    history = prompt_history(turn.history, include_tools=False, include_goal_receipts=False)[-4:] if data["history"] else []
    context = {"local_time": data["local_time"], "goal_time_zone": turn.zone, "tomorrow_date": data["tomorrow_date"],
               "history": history, "goal_references": data.get("goal_references", []), "question": data["question"]}
    if turn.mcp_tools:
        context["mcp_tools"] = catalog_menu(turn.mcp_tools)
    today = date.fromisoformat(data["local_date"])
    days = [today + timedelta(days=offset) for offset in range(1, 8)]
    context["upcoming_weekdays"] = {day.strftime("%A"): day.isoformat() for day in days}
    if "recalled_chat" in data:
        context["recalled_chat"] = data["recalled_chat"]
    return context


async def generate_plan(turn, generate, base, *, goal_review=None, available=None, required=None,
                        required_mcp=False, mixed=False, required_reads=frozenset(), pattern=None):
    if available is not None and not getattr(base, "response_format", None):
        base = constrained_messages(base, plan_schema(available))
    messages = base
    invalid_goal = False
    for _ in range(2):
        raw = await generate(messages, 510 if turn.mcp_tools else 260)
        if not isinstance(raw, str) or not raw.strip():
            break
        try:
            tools = json_object(raw).get("tools")
            if isinstance(tools, list) and len(tools) <= 4:
                tools = [normalize_plan_tool(turn, tool) for tool in tools]
                tools = [tool for index, tool in enumerate(tools) if tool not in tools[:index]]
            if required == "create_pdf":
                tools = normalize_source_url(tools, turn.text)
            if goal_review and goal_review.get("mail_watch"):
                tools = prepare_mail_watch(tools, turn, goal_review["watch_start"])
            if pattern and isinstance(tools, list):
                tools = [pattern.bind(tool, turn, new_goal=True) if isinstance(tool, dict) and tool.get("name") == "goal" else tool
                         for tool in tools]
            plan = validated(tools)
            if any(is_alias(tool["name"]) and tool["name"] not in turn.mcp_tools for tool in plan.tools):
                raise ValueError("Use only MCP tools advertised for this request.")
            if available is not None and any(tool["name"] not in available for tool in plan.tools):
                raise ValueError("Use one of the tools described in this plan or return an empty tools array.")
            if mixed and len(plan.tools) == 1:
                raise ValueError("The selected mixed workflow needs the other requested lookup or action as well.")
            if required_reads and not required_reads.issubset(tool["name"] for tool in plan.tools):
                raise ValueError("Include the user-requested source reads before proposing an external change.")
            if required_mcp and plan.tools and not any(is_alias(tool["name"]) for tool in plan.tools):
                raise ValueError("Include a matching MCP tool to use the connected source.")
            if required and plan.tools and all(tool["name"] != required for tool in plan.tools):
                raise ValueError(f"Include {required} with the read tools needed to complete the request.")
            validate_goal_action(plan.tools, goal_review)
            tools = await repair_calendar_scopes(turn, plan.tools, generate)
            tools = await repair_document_search(turn, tools, generate)
            plan = validated(tools)
            validate_context(turn, plan)
            if goal_review is not None:
                for tool in plan.tools:
                    if tool["name"] == "goal":
                        await review_goal_plan(turn, tool, generate, goal_review)
            return plan
        except ValueError as error:
            invalid_goal |= isinstance(error, GoalPlanError) or bool(goal_review and goal_review.get("mail_watch"))
            LOG.debug("Nex tool plan failed validation (%s)", type(error).__name__)
            messages = ModelMessages(
                [*base, {"role": "assistant", "content": excerpt(raw, 400)},
                 {"role": "user", "content": f'{error} Return a JSON object with a "tools" array.'}],
                getattr(base, "response_format", None),
            )
    if invalid_goal:
        return Plan((), "invalid_goal_plan")
    return Plan((), "model_unavailable")


GOAL_OPTIONAL_FIELDS = frozenset({"start", "timing", "frequency", "check_in", "target", "watch_provider", "delay_minutes"})
GOAL_START_SECONDS = re.compile(r"^([0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}):[0-9]{2}(Z|[+-][0-9]{2}:[0-9]{2})?$")


def normalize_plan_tool(turn, tool):
    if not isinstance(tool, dict):
        return tool
    if tool.get("name") == "goal":
        cleaned = {}
        for key, value in tool.items():
            if key in GOAL_OPTIONAL_FIELDS and value is None:
                continue
            if key in {"start", "timing"} and isinstance(value, str) and not value.strip():
                continue
            if key == "start" and isinstance(value, str) and (match := GOAL_START_SECONDS.fullmatch(value.strip())):
                value = f"{match[1]}{match[2] or ''}"
            cleaned[key] = value
        tool = cleaned
    tool = normalize_calendar_dates(tool, turn.zone, turn.started)
    if (tool.get("name") == "weather" and isinstance(place := tool.get("query"), str)
            and place.strip().casefold() in {"local", "here", "my location", "current location"}):
        tool = {key: value for key, value in tool.items() if key != "query"}
    if tool.get("name") in ("weather", "archive", "past_questions", "activities", "daybook"):
        fields = {key: absolute_day(tool[key], turn.zone, turn.started)
                  for key in ("date", "start_date", "end_date") if key in tool}
        tool = tool | fields
    return tool
