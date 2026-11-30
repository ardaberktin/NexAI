"""Verify the sources a due goal needs before it can prepare an external write."""

from ..goal_writing import ask, json_object
from .destination_reads import (
    conflicting_destinations,
    destination_message,
    needs_destination_read,
)
from .lookup_requirement import (
    lookup_message,
    origin_kind,
    origin_message,
    public_lookup_message,
    resolve_lookup,
)
from .request_scope import (
    LOOKUP_SOURCES,
    PRIVATE_SOURCES,
    SCHEMA,
    SCOPE,
    SOURCES,
    quoted,
)


def required_sources(generate, goal, selected, connected=None):
    data = {"request": goal, "history": []}
    services = [{"service": server, "read_tool": tool.name} for alias, (server, tool) in (connected or {}).items()
                if alias in selected and tool.read_only]
    if services:
        data["registered_read_services"] = services
    scope = json_object(ask(generate, SCOPE, data, 140, schema=SCHEMA))
    category = scope.get("lookup_source")
    if category not in (*LOOKUP_SOURCES, "none"):
        return None
    if ((category == "connected_service" and not services)
            or (category in SOURCES and scope.get("lookup_words") is None)):
        raw = generate(lookup_message(goal, SOURCES, services), 90) if generate else None
        category, words = resolve_lookup(raw, goal, SOURCES, services)
        if category == "unclear":
            return None
        scope["lookup_words"] = words
    if category == "public_web":
        origin = origin_kind(generate(origin_message(goal), 8)) if generate else None
        if origin == "PRIVATE":
            raw = generate(lookup_message(goal, PRIVATE_SOURCES, services), 90)
            category, scope["lookup_words"] = resolve_lookup(raw, goal, PRIVATE_SOURCES, services)
            if category in {"none", "unclear"}:
                return None
        elif origin != "PUBLIC":
            return None
    if category != "public_web" and selected & {"web", "browser"}:
        raw = generate(public_lookup_message(goal), 90) if generate else None
        if not quoted(json_object(raw or "").get("words"), goal):
            selected = selected - {"web", "browser"}
    source = SOURCES.get(category)
    if source is None and category != "none":
        return None if category == "unclear" and scope.get("lookup_words") else selected
    if source and not quoted(scope.get("lookup_words"), goal):
        return None
    for destination in conflicting_destinations(selected, selected, source):
        words = scope["lookup_words"]
        raw = generate(destination_message(goal, source, destination, words), 90) if generate else None
        needed = needs_destination_read(raw, goal, words)
        if needed is None:
            return None
        if not needed:
            selected = selected - {destination}
    return selected | {source} if source else selected
