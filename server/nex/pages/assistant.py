"""Private Pages workflow shared by Chat, unlocked voice requests and recording workers."""

import asyncio
import json
from uuid import NAMESPACE_URL, uuid4, uuid5

from ..store import excerpt
from ..workspace_features import FeatureDisabled, require_enabled
from ..workspace_schema import WorkspaceConflict, WorkspaceMissing
from .author import configuration, propose_draft
from .definition import encode, text
from .prompts import FILES, OPERATIONS, SELECT, SELECTION, structured
from .records import check_revision
from .storage import Pages

DIRECTORY_WINDOW = 20


def page_request_id(device, identifier):
    return str(uuid5(NAMESPACE_URL, encode(["nex.pages", device, identifier])))


def _recent(pages, turn):
    questions = [page_request_id(turn.device, item["exchange_id"]) for item in reversed(turn.history)
                 if item.get("kind") == "question" and item.get("exchange_id")]
    receipts = pages.receipts(questions)
    return next((receipts[key] for key in questions if key in receipts), None)


def _directory(pages, turn):
    result = pages.list()
    recent = _recent(pages, turn)
    entries = result["items"][:DIRECTORY_WINDOW]
    if recent and all(entry["id"] != recent["id"] for entry in entries):
        entries.insert(0, pages.detail(recent["id"])["summary"])
    directory = []
    for number, item in enumerate(entries, start=1):
        entry = {"target": number, "title": item["title"], "saved": bool(item["revision"]),
                 "has_draft": bool(item["draft_revision"]), "updated": item["updated"]}
        if recent and recent["id"] == item["id"]:
            entry.update(recent_link=True, linked_draft=recent["draft"])
        directory.append(entry)
    return entries, {"directory": directory, "more_titles": len(result["items"]) > DIRECTORY_WINDOW}


def _selection(plan, count):
    if plan["operation"] not in OPERATIONS:
        raise ValueError("Select a listed Page operation.")
    if "target" in plan and (type(plan["target"]) is not int or not 1 <= plan["target"] <= count):
        raise ValueError("Choose a listed target number or search by title.")
    if type(plan.get("draft", False)) is not bool or plan.get("scope", "application") not in (
        "application", "data", "state"
    ):
        raise ValueError("Choose one inspection scope and a boolean draft flag.")
    text(plan.get("query", ""), "query", 512)
    return plan


def _resolve(pages, plan, entries):
    if number := plan.get("target"):
        item = entries[number - 1]
        return item, None
    result = pages.list(plan.get("query", ""))
    choices = result["items"]
    if len(choices) == 1 and (plan["operation"] == "find" or plan.get("query")):
        return choices[0], None
    status = "found" if plan["operation"] == "find" else "clarification_needed"
    return None, {"status": status if choices else "no_match",
                  "titles": [item["title"] for item in choices], "more_titles": bool(result.get("next_cursor"))}


def _current(pages, item):
    current = pages.detail(item["id"])
    # Do not apply a reference resolved against an earlier title or version.
    check_revision(current["summary"], item["revision"], item["draft_revision"])
    return current


async def _author(pages, request, turn, generate, inputs, item=None):
    if item:
        current = await asyncio.to_thread(_current, pages, item)
        document = current["draft"] or current["document"]
        previous = current["conversation"]
        summary = current["summary"]
    else:
        document = {"time_zone": turn.zone}
        previous = []
        summary = {"id": str(uuid4()), "revision": 0, "draft_revision": 0}
    context = turn.prompt()
    history = [*previous[-4:], *context.pop("history")[-4:]]
    if inputs:
        context["evidence"] = inputs
    candidate, message, mode = await propose_draft(
        pages.store, document, turn.text, history, generate, context=context, web="web" not in turn.tool_modes.disabled,
    )
    if mode != "draft":
        if item:
            await asyncio.to_thread(pages.link, request, summary["id"], bool(summary["draft_revision"]))
        return {"status": "clarification_needed" if mode == "clarify" else "advice", "detail": message}

    conversation = [*previous, {"role": "user", "text": excerpt(turn.text, 4000)},
                    {"role": "assistant", "text": message}]
    draft = await asyncio.to_thread(
        pages.write, summary["id"], candidate, summary["revision"], summary["draft_revision"],
        request_id=request, conversation=conversation, prompt=turn.text,
    )
    config = configuration(draft["draft"])
    return {"status": "draft_ready", "title": config["title"], "requires_save": True, "design": message,
            "sources": [item["source"] for item in config["bindings"]],
            "actions": [item["tool"] for item in config["actions"]], "frequency_minutes": config["frequency_minutes"]}


def _inspect(pages, request, turn, plan, item):
    current = _current(pages, item)
    document = current["document"]
    summary = current["summary"]
    if plan["operation"] == "refresh":
        if not summary["revision"]:
            status = "save_required"
        elif any(binding["source"] in turn.tool_modes.disabled for binding in json.loads(document["bindings_json"])):
            return {"status": "disabled", "tool": "web"}
        else:
            current = pages.change(item["id"], "refresh", summary["revision"], summary["draft_revision"], request)
            status = "refresh_queued" if current["refreshing"] else "no_sources"
            return {"status": status, "title": summary["title"], "last_refresh": current["refreshed"]}
    else:
        status = "found" if plan["operation"] == "find" else "inspected"
    draft = not summary["revision"] or (plan.get("draft", False) and current["draft"] is not None)
    pages.link(request, item["id"], draft)
    if draft:
        document = current["draft"]
    result = {"status": status, "title": document["title"], "draft": draft, "revision": summary["revision"]}
    if status != "inspected":
        return result
    result.update(last_refresh=current["refreshed"], issues=current["issues"], refreshing=current["refreshing"])
    scope = plan.get("scope", "application")
    if scope == "state":
        result["state_excerpt"] = excerpt(current["state_json"], 2500)
    elif scope == "data":
        # Keep the provider's completeness and counts even when samples need to be shortened.
        snapshot = json.loads(current["data_json"])
        keys = ("updated", "status", "total", "offset", "has_more", "complete")
        result["saved_snapshot"] = {
            key: {field: dataset.get(field) for field in keys}
                 | {"items_excerpt": excerpt(encode(dataset["items"]), 1500 // len(snapshot))}
            for key, dataset in snapshot.items()
        }
    else:
        result["configuration"] = excerpt(encode(configuration(document)), 1200)
        result["source_excerpts"] = {file: excerpt(document[file], 480) for file in FILES}
    return result


async def run_pages(store, turn, generate, inputs=None):
    """Only called after private approval. Completed operations replay their durable link."""
    request = page_request_id(turn.device, turn.id)
    pages = Pages(store)
    try:
        await asyncio.to_thread(require_enabled, store, "pages")
        if link := await asyncio.to_thread(pages.receipt, request):
            return {"status": "already_handled", "title": link["title"], "draft": link["draft"]}
        if turn.journal:
            entries, directory = [], {"scope": "Create from the selected Daybook date only."}
        else:
            entries, directory = await asyncio.to_thread(_directory, pages, turn)
        plan = await structured(generate, SELECT, turn.prompt() | directory, SELECTION, 180,
                                lambda value: _selection(value, len(entries)))
        if plan["operation"] == "clarify":
            return {"status": "clarification_needed", "titles": [entry["title"] for entry in entries]}
        if turn.journal and (turn.journal.source or plan["operation"] != "create"):
            return {"status": "unsupported_selection", "scope": "Daybook"}
        if plan["operation"] == "create":
            return await _author(pages, request, turn, generate, inputs)
        item, outcome = await asyncio.to_thread(_resolve, pages, plan, entries)
        if not item:
            return outcome
        if plan["operation"] == "edit":
            return await _author(pages, request, turn, generate, inputs, item)
        return await asyncio.to_thread(_inspect, pages, request, turn, plan, item)
    except FeatureDisabled:
        return {"status": "workspace_feature_disabled", "feature": "pages"}
    except WorkspaceConflict:
        return {"status": "conflict", "changed": False}
    except WorkspaceMissing:
        return {"status": "no_match"}
    except ValueError as error:
        return {"status": "invalid_proposal", "detail": str(error)[:400]}
    except RuntimeError:
        return {"status": "model_unavailable"}
