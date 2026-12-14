"""Author a validated draft one file at a time, without writing or executing it."""

import json
from datetime import datetime
from html.parser import HTMLParser

from ..model_context import direct_generation
from ..recall_dates import time_zone
from .author_edits import edit_file
from .definition import MAX_SOURCE, encode, text, validate
from .planning import capabilities, check_capabilities
from .prompts import AUTHOR, DESIGN, FILES, GUIDANCE, MANIFEST, SOURCE, structured


class BodyFragment(HTMLParser):
    """Quality checks on generated fragments. WebKit enforces isolation separately."""

    def handle_starttag(self, tag, attrs):
        if tag in {"script", "style", "link", "iframe", "base", "object", "embed", "html", "head", "body"}:
            raise ValueError("Write only HTML body contents. Use the other files for CSS and JavaScript.")
        if any(name.startswith("on") for name, _ in attrs):
            raise ValueError("Handle events with addEventListener in the JavaScript file.")


def _source(file, value):
    source = text(value["source"], file, MAX_SOURCE)
    if source.strip().startswith("```"):
        raise ValueError("Omit Markdown fences.")
    if file == "html":
        if not source.strip():
            raise ValueError("Include the Page's HTML controls and content.")
        parser = BodyFragment()
        parser.feed(source)
        parser.close()
    elif file == "css" and ("@import" in source.lower() or "<style" in source.lower()):
        raise ValueError("Write CSS only, without imports or style tags.")
    elif file == "javascript" and "<script" in source.lower():
        raise ValueError("Write JavaScript only, without script tags.")
    return source


def configuration(document):
    return {key: document[key] for key in ("title", "icon", "frequency_minutes", "time_zone") if key in document} | {
        "bindings": json.loads(document.get("bindings_json", "[]")),
        "actions": json.loads(document.get("actions_json", "[]")),
    }


def _proposal(value, previous, menu, question, selected_day):
    mode = value["mode"]
    message = text(value["message"], "message", 3000).strip()
    if not message or mode not in ("draft", "answer", "clarify"):
        raise ValueError("Choose a valid mode and include a short message.")
    if mode != "draft":
        return previous, message, mode
    files = value.get("files", [])
    if not isinstance(files, list) or any(item not in FILES for item in files) or len(set(files)) != len(files):
        raise ValueError("Provide an array of unique file names.")
    if not any(previous.get(key) for key in FILES) and set(files) != set(FILES):
        raise ValueError("Generate html, css and javascript for the new Page.")
    if files and "brief" in value and not text(value["brief"], "brief", 2600).strip():
        raise ValueError("Give a compact brief so each file uses the same design and state keys.")
    changes = {key: value[key] for key in ("title", "icon", "frequency_minutes") if key in value}
    changes.update({key + "_json": encode(value[key]) for key in ("bindings", "actions") if key in value})
    candidate = validate(previous | changes)
    check_capabilities(candidate, previous, menu, question, selected_day=selected_day)
    return candidate, message, mode


def _preview(source, limit):
    if len(source) <= limit:
        return source
    return {"start": source[:limit // 2], "end": source[-limit // 2:], "omitted": len(source) - limit}


def _selected(menu, config):
    result = {}
    for field, group, key in (("bindings", "sources", "source"), ("actions", "action_tools", "tool")):
        for item in config[field]:
            name = item[key]
            if name in menu[group]:
                result[name] = menu[group][name]
    return result


async def propose_draft(store, document, question, history, generate, *, diagnostic="", web=True, context=None):
    """Return the proposed document, the model's message and the chosen mode."""
    generate = direct_generation(generate)
    conversation = [{"role": item["role"], "text": (item.get("text") or item.get("content", ""))[:650]}
                    for item in history[-6:]]
    context = context or {}
    menu = await capabilities(store, question, conversation, generate, web=web)
    if context.get("selected_day"):
        menu = {"sources": {key: value for key, value in menu["sources"].items() if key == "daybook"},
                "action_tools": {}}
    inputs = context | {"question": question, "history": conversation, "diagnostic": diagnostic[:1000],
                        "current": configuration(document),
                        "current_files": {key: _preview(document.get(key, ""), 1200) for key in FILES}, **menu}

    def check(plan):
        return plan, _proposal(plan, document, menu, question, context.get("selected_day"))

    plan, result = await structured(generate, DESIGN, inputs, MANIFEST, 1000, check)
    candidate, message, mode = result
    if mode != "draft":
        return result
    config = configuration(candidate)
    # Some local decoders omit the optional brief. Keep the model's design message
    # alongside the original request and the other files when that happens.
    brief = plan.get("brief", message)
    for file in FILES:
        if file not in plan.get("files", []):
            continue
        data = {"question": question, "brief": brief, "file": file,
                "diagnostic": inputs["diagnostic"], "configuration": config,
                "related_files": {key: _preview(candidate[key], 3000 if key == "html" else 1200)
                                  for key in FILES if key != file}}
        if file == "javascript":
            data["contracts"] = _selected(menu, config)

        def check_source(value, key=file):
            return _source(key, value)

        source = candidate[file]
        if len(source.encode()) > 8000:
            candidate[file] = await edit_file(generate, GUIDANCE, data, source, check_source)
        else:
            candidate[file] = await structured(generate, AUTHOR, data | {"current_source": source},
                                               SOURCE, 2400, check_source)
    return validate(candidate), message, mode


async def author_draft(store, document, question, history, generate, *, diagnostic=""):
    zone = time_zone(document.get("time_zone", "UTC"))
    context = {"local_time": datetime.now(zone).isoformat(timespec="minutes"), "local_time_zone": zone.key}
    candidate, message, _ = await propose_draft(store, document, question, history, generate,
                                                diagnostic=diagnostic, context=context)
    return candidate, message
