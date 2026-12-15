"""Private Pages API. Calls arrive after device authentication and workspace unlock."""

import asyncio
import json

from ..accounts.write_tools import ACTIONS
from ..privacy.keys import signing_device
from ..workspace_features import require_enabled
from . import planning
from .actions import ActionRequests
from .author import author_draft
from .definition import encode, text, validate
from .records import check_revision, detail, find, fingerprint, identifier, replay
from .storage import Pages

ROOT = "/v1/workspace/pages"


def _catalog(store):
    available, tools = planning.menu(store, True)
    sources = [{"name": name, "description": description} for name, description in available.items()]
    actions = []
    for alias, (server, tool) in tools.items():
        entries = sources if tool.read_only else actions
        entries.append({"name": tool.name if alias in ACTIONS else alias,
                        "description": f"{server} · {tool.name} · {tool.description}", "schema_json": encode(tool.schema)})
    return {"sources": sources, "actions": actions}


def _ask(app, pages, page_id, data, problem):
    question = text(data.get("question"), "question", 8000).strip()
    if not question:
        raise ValueError("Enter a question or describe a change.")
    diagnostic = text(data.get("diagnostic", ""), "diagnostic", 4000)
    raw = data.get("document")
    if isinstance(raw, dict) and not raw.get("title"):
        raw = raw | {"title": "Untitled Page"}
    doc = validate(raw)
    rev, draft, request_id = data.get("revision"), data["draft_revision"], data["request_id"]
    signature = fingerprint(page_id, rev, draft, doc, question, diagnostic)
    with pages.store.connect() as db:
        db.execute("BEGIN")
        row = find(db, page_id, required=False)
        if target := replay(db, request_id, "draft", signature):
            return detail(find(db, target))
        check_revision(row, rev, draft)
        history = json.loads(row["conversation"]) if row else []

    async def generate(messages, tokens):
        return await asyncio.to_thread(app.engines.generate_page, messages, tokens)

    if not app.chat_slot.acquire(blocking=False):
        raise problem(429, "The local model is busy. Try again shortly.")
    try:
        candidate, answer = asyncio.run(author_draft(pages.store, doc, question, history, generate,
                                                     diagnostic=diagnostic))
    except ValueError as exc:
        raise problem(422, "The generated Page failed validation. Retry or describe a simpler first version.") from exc
    finally:
        app.chat_slot.release()
    history += [{"role": "user", "text": question}, {"role": "assistant", "text": answer}]
    return pages.write(page_id, candidate, rev, draft, request_id=request_id, conversation=history,
                       signature=signature, pending_prompt="")


def _change(api, pages, page_id, method, problem):
    data = api.object(3_000_000 if method == "PUT" else 1024)
    data["request_id"] = identifier(data.get("request_id"))
    if type(data.get("draft_revision")) is not int:
        raise ValueError("Include the draft revision.")
    operation = data.get("operation")
    revision, draft = data.get("revision"), data["draft_revision"]
    if method == "POST":
        return pages.change(page_id, operation, revision, draft, data["request_id"])
    if operation == "ask":
        return _ask(api.app, pages, page_id, data, problem)
    if operation not in ("draft", "save"):
        raise ValueError("Choose a valid Page edit.")
    return pages.write(page_id, data.get("document"), revision, draft, request_id=data["request_id"],
                       save=operation == "save", pending_prompt=data.get("pending_prompt") if operation == "draft" else None)


def _version(query):
    value = query.get("version")
    if value is None:
        return None
    if not value.isascii() or not value.isdecimal() or len(value) > 18:
        raise ValueError("Invalid Page version.")
    return int(value)


def request(api, method, path, query, device, problem):
    if device not in ("mac", "iphone"):
        raise problem(403, "Use a signed-in Mac or iPhone to access Pages.")
    store = api.app.store
    require_enabled(store, "pages")
    pages = Pages(store)
    if method == "GET" and path == ROOT:
        return pages.list(query.get("q", ""), query.get("cursor"), version=_version(query))
    if method == "GET" and path == ROOT + "/catalog":
        return _catalog(store)
    page, *tail = path.removeprefix(ROOT + "/").split("/")
    page_id = identifier(page)
    if not tail and method == "GET":
        return pages.detail(page_id, version=_version(query))
    if tail == ["state"] and method == "PUT":
        data = api.object(1_600_000)
        return pages.save_state(page_id, data.get("revision"), data.get("state_revision"), data.get("state_json"))
    try:
        if not tail and method in ("POST", "PUT"):
            return _change(api, pages, page_id, method, problem)
        if tail[:1] == ["actions"] and method == "POST":
            actions = ActionRequests(store, signing_device(api.client_identity), api.app.engines.generate_page)
            if len(tail) == 1:
                return actions.propose(page_id, api.object(100_000))
            if len(tail) == 2:
                data = api.object(512)
                return actions.decide(page_id, data.get("revision"), identifier(tail[1]), data.get("decision"))
    except RuntimeError as exc:
        raise problem(503, "Local Page processing is unavailable. Try again shortly.") from exc
    raise problem(404, "Unknown Pages operation.")
