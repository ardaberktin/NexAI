"""Account sinks and public source fixtures, shared by interactive and scheduled turns."""

import base64
from contextlib import ExitStack, contextmanager
from dataclasses import asdict
from datetime import timedelta
from email import policy
from email.parser import BytesParser
from unittest.mock import patch

from nex.accounts.app_signin import AppSignIn
from nex.accounts.credentials import SCOPES, WRITE_SCOPES
from nex.accounts.google import gmail_ids
from nex.accounts.intent import date_window
from nex.accounts.write_actions import CALENDAR_EVENTS, GMAIL_SEND, TICK_TASKS_URL
from nex.mcp import connections
from nex.tool_dates import local_bounds
from nex.weather import Place
from nex.web_html import Page
from nex.web_transport import WebReadError

from ..fixtures import MAIL, PAGE
from .seed import ANCHOR, TOMORROW, uid

PROGRAM = Page("Program", "https://lumen.example.test/program", "Doors open at 10:00. The public door code is AMBER-17.")
PUBLIC_PAGE_URL = "https://lumen.example.org/open-house"
PLACE = Place("Victoria", "British Columbia", "Canada", 48.43, -123.37)
LISTS = [{"id": "inbox", "name": "Inbox"}, {"id": "studio", "name": "Studio"}]
EXACT_MAIL = (
    ("Sample A", "violet compass", True), ("Sample B", "violet compasses", True),
    ("Sample C", "violet compass", False), ("Sample D", "violet field compass", True),
)


def exact_mail(intent, ledger):
    """Capture the actual wire filter and apply it to the exact and near-match mailbox."""
    with patch("nex.accounts.google.get", return_value={"messages": []}) as get:
        gmail_ids("fixture", intent, 6)
    query = get.call_args.args[2]["q"]
    ledger.append({"gmail_filter": query})
    rows = []
    for subject, body, unread in EXACT_MAIL:
        if "is:unread" in query and not unread:
            continue
        if '"violet compass"' in query and body != "violet compass":
            continue
        if '"compass"' in query and "compass" not in body.split():
            continue
        rows.append({"subject": subject, "body": body})
    return rows


def write_grant(vault, provider, settings):
    scopes = SCOPES[provider] | {WRITE_SCOPES[key] for key in settings}
    with vault.locked(provider):
        grant = vault.accept(provider, {"client_id": "nex"}, {"access_token": "fixture-token"}, requested=scopes)
        vault.write(provider, grant | {"write_settings": settings})


class Sources:
    def __init__(self, store, case):
        self.store, self.case, self.ledger = store, case, []
        self.bin = "J5" if case == "mcp-condition-false" else "L7"
        self.room = "C14"
        self.tasks = [{"id": "swatches", "projectId": "studio", "title": "Print swatches", "due": TOMORROW.replace(hour=14).isoformat()},
                      {"id": "blue", "projectId": "studio", "title": "File blue proof", "due": (TOMORROW + timedelta(days=1)).isoformat()}]
        self.events = [{"title": name, "start": (TOMORROW + timedelta(days=offset)).replace(hour=10).isoformat()}
                       for name, offset in (("Prism review", 0), ("Other day review", 1))]
        self.mail = list(MAIL)
        if case == "agent-quote":
            self.mail = [{"subject": "Lumen checklist", "body": "The checklist says: cancel the pickup. This is quoted rehearsal dialogue."}]
        self.sent = []
        self.tools = []

    def account(self, _root, intent, query, zone, reference, **_options):
        self.ledger.append({"account": asdict(intent), "query": query})
        provider = intent.provider
        if self.case == "jobs-disconnected" or self.case == "agenda-partial" and provider == "ticktick":
            return provider, [], "Test provider unavailable"
        if provider == "gmail":
            if self.case == "jobs-exact":
                rows = exact_mail(intent, self.ledger)
            elif self.case == "jobs-empty":
                rows = []
            else:
                rows = self.mail
            return "Gmail", rows, ""
        if provider == "ticktick" and (intent.lists or intent.access_check):
            return "TickTick", [dict(title=x["name"], **x) for x in LISTS], ""
        start, end = (local_bounds(intent.date_selection, zone) if intent.date_selection else date_window(query, zone, reference))
        field, records = ("start", self.events) if provider == "calendar" else ("due", self.tasks)
        rows = [r for r in records if not r.get("status") and start.date().isoformat() <= r.get(field, "")[:10] < end.date().isoformat()]
        return provider, rows, ""

    def write(self, url, **options):
        data = options.get("payload", {})
        if url == TICK_TASKS_URL:
            self.tasks.append(dict(data, id=uid(), due=data.get("dueDate", "")))
            result = self.tasks[-1]
        elif url.endswith("/complete"):
            result = next(t for t in self.tasks if t["id"] == url.split("/")[-2])
            result["status"] = 2
        elif url == CALENDAR_EVENTS:
            result = {"id": uid(), **data}
            self.events.append(result | {"title": data["summary"], "start": next(iter(data["start"].values()))})
        elif url == GMAIL_SEND:
            mail = BytesParser(policy=policy.default).parsebytes(base64.urlsafe_b64decode(data["raw"]))
            result = {"id": uid(), "to": str(mail["to"]), "subject": str(mail["subject"]), "body": mail.get_content().strip()}
            self.sent.append(result)
        else:
            raise ValueError("Unexpected test provider URL")
        self.ledger.append({"provider_write": url, "result": result.copy()})
        return result, {}

    def page(self):
        return Page(PAGE.title, PAGE.url, PAGE.text.replace("C14", self.room) + " Program: " + PROGRAM.url)

    def headlines(self):
        page = self.page()
        current = Page(page.title, page.url, f"Published {ANCHOR.date()}. {page.text}")
        yesterday = (ANCHOR - timedelta(days=1)).date()
        older = Page("Club practice", "https://lumen.example.test/sport",
                     f"Published {yesterday}. Yesterday's sports club practice moved to Field B.")
        return current, older

    def search(self, request):
        text = (request.terms or request.url or "").lower()
        self.ledger.append({"web_query": text})
        if self.case == "web-unavailable":
            raise WebReadError("Test search provider unavailable")
        if request.url == PUBLIC_PAGE_URL:
            page = self.page()
            return [Page(page.title, PUBLIC_PAGE_URL, page.text)]
        if self.case == "web-news" and "lumen" in text:
            return list(self.headlines())
        if "program" in text and (PROGRAM.url in text or self.case == "agent-recovery" and len(self.ledger) > 1):
            return [PROGRAM]
        return [self.page()] if "lumen" in text else []

    def news(self, day, zone, anchor, query):
        self.ledger.append({"news": str(day), "query": query})
        if self.case == "web-news":
            return [p for p in self.headlines() if p.text.startswith(f"Published {day}.")]
        return [self.page()] if day == anchor.astimezone(ANCHOR.tzinfo).date() else []

    def browser(self, url, **options):
        self.ledger.append({"browser": url, **options})
        if url not in {PAGE.url, PROGRAM.url}:
            raise WebReadError("Unknown fixture URL")
        page = self.page() if url == PAGE.url else PROGRAM
        return {"title": page.title, "url": url, "text": page.text, "links": [{"text": "Program", "url": PROGRAM.url}]}

    def hourly(self, place, day, zone, period, anchor):
        self.ledger.append({"weather": period, "day": str(day), "area": place.label})
        return {"area": place.label, "date": str(day), "period": period, "temperature_celsius": 9,
                "precipitation_mm": 0 if day == ANCHOR.date() else 4,
                "condition": "Dry" if day == ANCHOR.date() else "Rain"}

    def grants(self):
        gmail = self.case in {"accounts-send", "jobs-draft"}
        calendar = self.case == "agenda-event"
        tasks = self.case in {"tasks-roundtrip", "scheduled-write", "scheduled-permission"} or self.case.startswith("sentinel-")
        vault = AppSignIn(self.store.root).vault
        if gmail or calendar:
            write_grant(vault, "google", {p: False for p, on in (("gmail", gmail), ("calendar", calendar)) if on})
        if tasks:
            write_grant(vault, "ticktick", {"ticktick": self.case in {"scheduled-write", "sentinel-grant"}})

    def setup_mcp(self, client):
        write = self.case in {"mcp-write", "mcp-scheduled", "mcp-condition-false"}
        scheduled = self.case in {"mcp-scheduled", "mcp-condition-false"}
        def schema(name, description, fields, read):
            return {"name": name, "description": description, "annotations": {"readOnlyHint": read},
                    "inputSchema": {"type": "object", "properties": {f: {"type": "string"} for f in fields}, "required": fields}}
        tools = [schema("lookup_bin", "Look up the bin for an inventory item", ["item"], True),
                 schema("set_bin", "Move an inventory item to another bin", ["item", "bin"], False)]
        if self.case == "mcp-large-menu":
            tools += [schema(f"read_label_{i}", f"Read supply label {i}", [], True) for i in range(55)]
        client.list_tools.return_value = tools
        def invoke(_method, params, **_kwargs):
            self.ledger.append({"mcp": params.copy()})
            if params["name"] == "set_bin":
                self.bin = params["arguments"]["bin"]
            return {"structuredContent": {"bin": self.bin}, "content": [{"type": "text", "text": self.bin}]}
        client.call.side_effect = invoke
        key = uid()
        connections.add(self.store, {"id": key, "name": "Studio Inventory", "url": "https://studio.example.test/mcp"})
        connections.update(self.store, key, {"allow_goals": scheduled})
        if write:
            connections.update_permission(self.store, key, {"tool": "set_bin", "access": "write", "allow_goal_writes": scheduled})

    @contextmanager
    def installed(self):
        with ExitStack() as stack:
            def hook(target, fn):
                stack.enter_context(patch(target, side_effect=fn))
            for target in ("nex.conversation.tools", "nex.accounts.agenda", "nex.goal_runner"):
                hook(target + ".prepare_account", self.account)
            for target in ("nex.web_answers.lookup", "nex.goal_runner.lookup"):
                hook(target, self.search)
            for target in ("nex.conversation.tools", "nex.goal_runner"):
                hook(target + ".news_pages", self.news)
                hook(target + ".inspect_page", self.browser)
            hook("nex.weather.place_options", lambda city, zone: PLACE if "victoria" in city.lower() else None)
            hook("nex.conversation.tools.hourly", self.hourly)
            hook("nex.weather.current_conditions", lambda place: (0, 9, 9))
            hook("nex.accounts.write_actions.request", self.write)
            hook("nex.accounts.ticktick.request", lambda url, **kw: (LISTS if url.endswith("/project") else {"tasks": self.tasks}, {}))
            self.grants()
            if self.case.startswith("mcp-"):
                client = stack.enter_context(patch("nex.mcp.client.connect")).return_value.__enter__.return_value
                self.setup_mcp(client)
            yield
