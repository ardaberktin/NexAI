"""Public, source-linked result cards from a browser document's structured metadata."""

import json
from html.parser import HTMLParser
from urllib.parse import urljoin, urlsplit

from ..web_html import compact
from ..web_transport import WebReadError
from .browser_transport import reading_url
from .stay_results import stay_cards, stay_provider


def items(value):
    if isinstance(value, list):
        for item in value[:40]:
            yield from items(item)
    if isinstance(value, dict):
        if value.get("@type") == "ListItem":
            yield value.get("item") or value
        for key in ("@graph", "itemListElement"):
            if isinstance(value.get(key), list):
                yield from items(value[key])


def linked_card(url, item):
    if not isinstance(item, dict):
        return None
    name, target = item.get("name"), item.get("url")
    if not isinstance(name, str) or not isinstance(target, str) or not name.strip() or not target:
        return None
    host = urlsplit(url).hostname
    if target.startswith(host + "/"):
        target = "https://" + target
    try:
        destination = reading_url(urljoin(url, target))
    except (WebReadError, ValueError):
        return None
    if urlsplit(destination).hostname != host or destination == url:
        return None
    description = item.get("description")
    context = compact(description)[:450] if isinstance(description, str) else ""
    return {"url": destination, "text": compact(name)[:160], "context": context, "source": "catalog"}


class CardReader(HTMLParser):
    def __init__(self, url):
        super().__init__()
        self.url = url
        self.kind = None
        self.links = []

    def handle_starttag(self, tag, attrs):
        if tag == "script":
            self.kind = dict(attrs).get("type")

    def handle_endtag(self, tag):
        if tag == "script":
            self.kind = None

    def handle_data(self, data):
        if len(self.links) >= 32:
            return
        try:
            if self.kind == "application/ld+json":
                for item in items(json.loads(data)):
                    if link := linked_card(self.url, item):
                        self.links.append(link)
                        if len(self.links) >= 32:
                            break
            elif self.kind == "application/json" and stay_provider(self.url):
                self.links.extend(stay_cards(self.url, json.loads(data)))
        except (ValueError, RecursionError):
            # Embedded metadata is optional. Never fail a visit on a malformed block.
            return


def document_links(url, html):
    reader = CardReader(url)
    try:
        reader.feed(html)
        reader.close()
    except (AssertionError, ValueError, RecursionError):
        return []
    return reader.links[:32]
