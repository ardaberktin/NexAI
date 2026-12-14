"""Build the local model's menu from authorized metadata. Drafts never call a provider."""

import asyncio
import json

from ..accounts.credentials import Credentials
from ..accounts.write_tools import ACTIONS
from ..mcp.connections import catalog
from ..mcp.planning import SHORTLIST, selected, shortlist_requests
from ..mcp.tool import is_alias
from ..web_intent import PRIVATE, literal_web_topic
from ..workspace_features import settings
from .definition import SOURCES, encode
from .prompts import structured


def _fields(schema):
    fields = schema.get("properties")
    if not isinstance(fields, dict):
        return {}
    required = schema.get("required")
    required = required if isinstance(required, list) else []
    return {
        name: {"type": str(field.get("type", "string"))[:40], "required": name in required}
        for name, field in list(fields.items())[:24] if isinstance(field, dict) and len(name) <= 80
    }


def menu(store, web=True):
    features = settings(store)
    accounts = Credentials(store.root).status()
    available = {key for key, status in accounts.items() if status in {"connected", "unchecked"}}
    sources = {name: description for name, description in SOURCES.items()
               if features.get(name, True) and (name not in accounts or name in available)}
    if not available & {"calendar", "ticktick"}:
        sources.pop("agenda", None)
    if not web:
        sources.pop("web", None)
    return sources, catalog(store)


async def capabilities(store, question, history, generate, *, web=True):
    sources, tools = await asyncio.to_thread(menu, store, web)
    # Use the same bounded shortlist as Chat when a connected account has a large tool catalog.
    if batches := shortlist_requests(tools, question, context=history[-2:]):
        choices = {}
        for batch, data, schema in batches:
            value = await structured(generate, SHORTLIST, data, schema, 160, lambda value: value)
            choices.update(selected(encode(value), batch, tools))
        tools = choices
    actions = {}
    for alias, (provider, tool) in tools.items():
        details = {"provider": provider[:60], "name": tool.name, "purpose": tool.description[:140],
                   "fields": _fields(tool.schema)}
        if tool.read_only:
            sources[alias] = details
        else:
            actions[tool.name if alias in ACTIONS else alias] = details
    return {"sources": sources, "action_tools": actions}


def _literal(value, question):
    term = value if isinstance(value, str) else encode(value)
    return literal_web_topic(question, term) and not PRIVATE.search(term)


def _check_arguments(args, fields, question):
    if set(args) - fields.keys() or any(key not in args for key, spec in fields.items() if spec["required"]):
        raise ValueError("Match the declared input fields of the connected source.")
    for value in args.values():
        if not _literal(value, question):
            raise ValueError("Use literal user-supplied values for connected source arguments.")


def check_capabilities(plan, previous, menu, question, *, selected_day=None):
    """An existing approved declaration can survive a style edit even if temporarily unavailable."""
    old = json.loads(previous.get("bindings_json", "[]"))
    for binding in json.loads(plan["bindings_json"]):
        if binding in old:
            continue
        source = binding["source"]
        if source not in menu["sources"]:
            raise ValueError("Select an available source or ask about the missing connection.")
        if is_alias(source):
            _check_arguments(binding.get("arguments", {}), menu["sources"][source]["fields"], question)
        query = binding.get("query", "")
        if source in {"web", "weather", "gmail", "calendar", "agenda", "ticktick"}:
            if query and not _literal(query, question):
                raise ValueError("Use only a literal public term from the latest request for a network query.")
            if not query and source == "web" and "date" not in binding:
                raise ValueError("A public research topic is needed.")
        if selected_day and (source != "daybook" or binding.get("date") != selected_day):
            raise ValueError("Use only the selected Daybook date as a new source.")
    previous_actions = json.loads(previous.get("actions_json", "[]"))
    for action in json.loads(plan["actions_json"]):
        if action not in previous_actions and (action["tool"] not in menu["action_tools"] or selected_day):
            raise ValueError("Use an available action or explain what permission or tool is missing.")
