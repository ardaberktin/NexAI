"""Bind live browser evidence to real source destinations before writing or verification."""

import asyncio
from urllib.parse import parse_qs, urlsplit

from ..studio.browser import explore
from ..studio.browser_transport import reading_url
from ..studio.stay_results import filtered_stays, stay_provider
from ..web_answers import save_pages
from ..web_html import Page, compact
from ..web_transport import WebReadError, public_url
from .browser_actions import Navigator
from .tools import Evidence


def result_pages(observations, shortlist):
    """Use only the final user's handoff and subsequent steps if control changed."""
    start = max((i for i, page in enumerate(observations) if page.get("resumed")), default=0)
    cards, documents = {}, {}
    latest_search = None
    for state in reversed(observations[start:]):
        url = reading_url(state["url"])
        if stay_provider(url) and "checkin" in parse_qs(urlsplit(url).query):
            latest_search = latest_search or url
            if latest_search != url:
                continue
        title = state["title"] or urlsplit(url).hostname
        if text := state["text"].strip():
            documents.setdefault(url, Page(title, url, text[:4800]))
        if not shortlist:
            continue
        for row in state["links"]:
            try:
                destination = reading_url(row["url"])
            except WebReadError:
                continue
            label = compact(row["text"])[:180]
            detail = compact(row["context"])[:620]
            if not label or not detail or destination == url:
                continue
            if row.get("source") == "dated_result":
                origin = "Provider search result"
            else:
                origin = "Linked from " + title[:130]
            body = f"{label}\n{detail}\n{origin} ({urlsplit(url).hostname})"
            cards.setdefault(destination, (Page(label, destination, body), row.get("source", "link")))
    # Preserve direct source URLs and card scope even if a catalog links to the same listing.
    dated = [pair for pair in cards.values() if pair[1] == "dated_result"]
    if dated:
        return dated[:8]
    return [*list(cards.values())[:8], *((page, "document") for page in list(documents.values())[:2])]


def browser_status(result):
    observations = result["pages"]
    status = {"status": result["status"], "pages_observed": len(observations),
              "handoff": any(page.get("resumed") for page in observations)}
    for state in reversed(observations):
        params = parse_qs(urlsplit(state["url"]).query)
        if stay_provider(state["url"]) and {"checkin", "checkout"} <= params.keys():
            dates = {key: params[key][0] for key in ("checkin", "checkout")}
            if filtered_stays(public_url(state["url"]), **dates):
                status["searched_dates"] = dates
                break
        if state.get("resumed"):
            break
    return status


async def visit_results(store, turn, web, generate):
    """Only server-supplied, numbered public results can initiate a visit."""
    navigator = Navigator(turn, generate)
    result = {"status": "error", "pages": []}
    for page in web.data[:2]:
        try:
            result = await explore(store, public_url(page["url"]), navigator)
        except WebReadError:
            result = {"status": "error", "pages": []}
        if result["status"] != "error" or result["pages"]:
            break
    web.browser_status = browser_status(result)
    if result["status"] == "stopped" or (result["status"] == "timeout" and not result["pages"]):
        web.data, web.sources = [], []
        return web
    entries = result_pages(result["pages"], web.web_coverage == "shortlist")
    if not entries:
        return web
    pages = [page for page, _ in entries]
    sources = ([page.url for page in pages] if turn.private_chat
               else await asyncio.to_thread(save_pages, store, pages))
    rows, seen = [], set()
    for (page, kind), source in zip(entries, sources, strict=True):
        if source not in seen:
            rows.append({"number": len(rows) + 1, "title": page.title, "url": page.url, "excerpt": page.text, "source": kind})
            seen.add(source)
    web.sources = list(dict.fromkeys(sources))
    web.data = rows
    return web


async def visit_explicit(store, turn, url, generate):
    """Keep the explicit browser tool's history and follow-up link semantics."""
    try:
        result = await explore(store, public_url(url), Navigator(turn, generate))
    except WebReadError:
        return None
    if result["status"] in ("stopped", "timeout") and not result["pages"]:
        return Evidence({"status": result["status"]}, engine="browser")
    if not result["pages"]:
        return None
    current = result["pages"][-1]
    data = {"status": result["status"], "url": current["url"], "title": current["title"],
            "excerpt": current["text"][:3600], "links": current["links"][:8], "tainted": True}
    return Evidence(data, [current["url"]], "browser")
