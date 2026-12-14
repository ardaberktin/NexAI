"""Only saved, static, owner-reviewed bindings reach existing provider integrations."""

from ..accounts.agenda import agenda_evidence
from ..accounts.intent import AccountIntent, search_topic
from ..accounts.read import prepare_account
from ..conversation.weather import hourly
from ..goal_writing import prioritize_mail
from ..mcp import MCPError
from ..mcp.execution import call_profile, execute
from ..mcp.tool import is_alias
from ..recall_dates import time_zone
from ..store import excerpt
from ..tool_dates import date_selection
from ..weather import Weather
from ..weather_intent import WeatherRequest, weather_city
from ..web_answers import news_pages
from ..web_intent import PRIVATE, public_target
from ..web_search import lookup


def connected(read):
    alias = read.name
    _, tool, access, review = call_profile(read.store, alias, scheduled=read.scheduled)
    if not tool.read_only or not access.allows_read:
        raise MCPError("Only read-only tools can supply data.")
    if review:
        review.record(read.store, read.generate(review.messages(), 32))
    result = execute(read.store, {"name": alias, "arguments": read.binding.get("arguments", {})},
                     scheduled=read.scheduled, read_only=True)
    if result.get("status") != "ok":
        raise MCPError("Connected data is unavailable.")
    value = result.get("structured_content", result.get("text"))
    return read.dataset(value if isinstance(value, list) else [value], exhaustive=False)


def research(read):
    if PRIVATE.search(read.query):
        raise ValueError("A public topic is required.")
    if "date" in read.binding or not read.query:
        day = date_selection({"start_date": read.day})[0]
        pages = news_pages(day, time_zone(read.zone), read.anchor, read.query)
    else:
        pages = lookup(public_target(read.query))
    if not pages:
        raise ValueError("No usable web sources.")
    rows = [{"number": i, "title": page.title, "url": page.url, "excerpt": excerpt(page.text, 4000)}
            for i, page in enumerate(pages, 1)]
    return read.dataset(rows, exhaustive=False)


def weather(read):
    city = weather_city(read.query) if read.query else None
    if read.query and not city:
        raise ValueError("Invalid weather location.")
    api = Weather(read.store)
    place, _ = api.locate(WeatherRequest(city), "iphone", read.zone, "en")
    if place is None and not city:
        place = api.saved("mac")
    if place is None:
        raise ValueError("No weather location.")
    report = hourly(place, date_selection({"start_date": read.day})[0], read.zone, "current", read.anchor)
    return read.dataset(report.pop("intervals", []), extra=report)


def account(read):
    selection = date_selection({"start_date": read.day})
    if read.name == "agenda":
        agenda = agenda_evidence(read.store, read.query, read.zone, read.anchor, limit=200, selection=selection)
        if not agenda["items"] and not agenda["checked_sources"]:
            raise ValueError("No agenda source is available.")
        return read.dataset(agenda["items"], exhaustive=False,
                            extra={"unavailable_sources": agenda["unavailable_sources"]})
    intent = AccountIntent(read.name, False, topic=search_topic(read.query) if read.name == "gmail" else "",
                           priority=read.binding.get("priority", False), unread=read.binding.get("unread", False),
                           date_selection=selection, include_body=read.name == "gmail")
    _, rows, error = prepare_account(read.store.root, intent, read.query, read.zone, read.anchor)
    if error:
        raise ValueError("Connected account is unavailable.")
    if read.name != "gmail":
        rows = read.matching(rows)
    elif rows and intent.priority:
        rows = prioritize_mail(rows, {"query": read.query, "local_date": read.day}, read.generate)
        if rows is None:
            raise ValueError("Mail priority is unavailable.")
    return read.dataset(rows, exhaustive=False)


def provider_data(read):
    if is_alias(read.name):
        return connected(read)
    if read.name == "web":
        return research(read)
    if read.name == "weather":
        return weather(read)
    if read.name in {"gmail", "calendar", "agenda", "ticktick"}:
        return account(read)
    raise ValueError("Unknown Page source.")
