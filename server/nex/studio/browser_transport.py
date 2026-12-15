"""Mediate all Chromium traffic as bounded, anonymous, pinned public HTTPS reads."""

import asyncio
import http.client
import re
from datetime import date
from html import escape
from time import monotonic
from urllib.parse import parse_qsl, urlencode, urljoin, urlsplit

from ..web_intent import PRIVATE
from ..web_transport import (
    HTML_TYPES,
    REDIRECTS,
    SLOTS,
    WebReadError,
    body_bytes,
    open_response,
    public_url,
)
from .stay_results import regional_page

DATES = {"date", "checkin", "checkout", "check_in", "check_out", "checkin_date", "checkout_date",
         "start_date", "end_date", "startdate", "enddate", "arrival", "departure"}
NUMBERS = {"guests", "adults", "children", "rooms", "page", "limit", "offset", "price_min", "price_max"}
TERMS = {"q", "s", "query", "search", "location", "destination", "city", "keyword", "keywords", "term", "where"}
JSON = {"application/json"}
MEDIA = {
    "document": HTML_TYPES, "stylesheet": {"text/css"},
    "image": {"image/png", "image/jpeg", "image/webp", "image/gif", "image/avif"},
    "font": {"font/woff", "font/woff2", "application/font-woff"},
    "script": {"text/javascript", "application/javascript"}, "fetch": JSON, "xhr": JSON,
}
POLICY = "connect-src 'self'; form-action 'self'; object-src 'none'; frame-src 'none'; worker-src 'none'"
FAILURES = (ValueError, WebReadError, OSError, http.client.HTTPException)


def public_text(value):
    return (isinstance(value, str) and 1 <= len(value) <= 200 and value.strip() != ""
            and value.isprintable() and not PRIVATE.search(value))


def valid_filter(name, value):
    if name in DATES:
        try:
            return date.fromisoformat(value).isoformat() == value
        except ValueError:
            return False
    if name in NUMBERS:
        return re.fullmatch("[0-9]{1,6}", value) is not None
    return name in TERMS and public_text(value) and not any(c in value for c in "/\\&%#?")


def reading_url(value):
    """Retain only typed public search filters. Never forward arbitrary query strings or fragments."""
    base = public_url(value)
    params = {}
    for name, item in parse_qsl(urlsplit(value).query):
        if len(params) < 12 and valid_filter(name.lower(), item):
            params.setdefault(name, item)
    return base + "?" + urlencode(params) if params else base


def resource(url, kind):
    deadline = monotonic() + (7 if kind == "document" else 5)
    limit = 4_194_304 if kind in {"document", "script", "stylesheet"} else 1_048_576
    connection, response = open_response(urlsplit(url), deadline, accept=", ".join(sorted(MEDIA[kind])))
    try:
        if kind == "document" and response.status in REDIRECTS and (location := response.headers.get("Location")):
            return {"status": 302, "headers": {"Location": reading_url(urljoin(url, location))}}
        mime = response.headers.get_content_type()
        if (response.status != 200 or mime not in MEDIA[kind]
                or response.headers.get("Content-Encoding", "identity") != "identity"
                or response.headers.get("Content-Disposition", "").lower().startswith("attachment")):
            raise WebReadError("Unsupported resource.")
        body = body_bytes(response, connection, deadline, limit=limit + 1)
        if len(body) > limit:
            raise WebReadError("Resource exceeds browser limits.")
        headers = {"X-Content-Type-Options": "nosniff"}
        if kind == "document":
            headers["Content-Security-Policy"] = POLICY
            body = body.decode(response.headers.get_content_charset() or "utf-8", errors="replace")
            if regional := regional_page(url, body):
                return {"status": 302, "headers": {"Location": reading_url(regional)}}
            mime += "; charset=utf-8"
        elif response.headers.get("Access-Control-Allow-Origin") == "*":
            headers["Access-Control-Allow-Origin"] = "*"
        return {"body": body, "content_type": mime, "headers": headers}
    finally:
        response.close()
        connection.close()


def read_resource(url, kind):
    if not SLOTS.acquire(timeout=1):
        raise WebReadError("Too many concurrent reads.")
    try:
        return resource(url, kind)
    finally:
        SLOTS.release()


def redirect_document(location):
    # Chromium follows a fulfilled 302 outside the route handler. A fresh document
    # navigation keeps every hop subject to the same public GET and byte budgets.
    target = escape(reading_url(location), quote=True)
    return {
        "content_type": "text/html; charset=utf-8",
        "headers": {"Content-Security-Policy": "default-src 'none'", "Referrer-Policy": "no-referrer"},
        "body": f'<!doctype html><meta http-equiv="refresh" content="0; url={target}">',
    }


class PageReader:
    def __init__(self, page):
        self.page = page
        self.remaining = 240
        self.documents = 12
        self.document_bytes = 12 * 1024 * 1024
        self.assets = {}
        self.bytes_left = 40 * 1024 * 1024
        self.slots = asyncio.Semaphore(5)
        self.redirecting = False
        self.url = None
        self.links = []

    def allowed(self, request, url):
        kind = request.resource_type
        if request.method != "GET" or kind not in MEDIA:
            return False
        if request.frame != self.page.main_frame:
            return False
        if kind == "document":
            return self.documents > 0 and self.document_bytes > 0
        if not self.url:
            return False
        if kind in {"xhr", "fetch"}:
            return urlsplit(self.url).hostname == urlsplit(url).hostname
        return True  # Static assets may live on a separate public CDN.

    async def read(self, url, kind):
        if kind == "document":
            # Reserve navigation capacity even when a page requests many images or scripts.
            self.documents -= 1
            response = await asyncio.to_thread(read_resource, url, kind)
            self.redirecting = response.get("status") == 302
            if self.redirecting:
                self.url, self.links = None, []
                return redirect_document(response["headers"]["Location"])
            if body := response.get("body"):
                from .browser_cards import document_links

                self.document_bytes -= len(body)
                if self.document_bytes < 0:
                    raise WebReadError("Browser document budget exhausted.")
                links = await asyncio.to_thread(document_links, url, body)
                self.url, self.links = url, links
            return response
        key = (kind, url)
        if key in self.assets:
            return self.assets[key]
        async with self.slots:
            if self.remaining <= 0 or self.bytes_left <= 0:
                raise WebReadError("Browser resource budget exhausted.")
            self.remaining -= 1
            response = await asyncio.to_thread(read_resource, url, kind)
            self.bytes_left -= len(response["body"])
            if self.bytes_left < 0:
                raise WebReadError("Browser resource budget exhausted.")
            if kind in {"script", "stylesheet", "font"}:
                self.assets[key] = response
            return response

    async def route(self, route):
        request = route.request
        try:
            url = reading_url(request.url)
            if not self.allowed(request, url):
                return await route.abort()
            response = await self.read(url, request.resource_type)
        except (*FAILURES, LookupError):
            return await route.abort()
        await route.fulfill(**response)
