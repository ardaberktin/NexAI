"""Read the stay filters and public listing cards embedded in Airbnb search pages."""

import base64
from datetime import date
from html.parser import HTMLParser
from urllib.parse import parse_qs, urlencode, urlsplit

from ..web_html import compact
from ..web_transport import WebReadError, public_url


def stay_provider(url):
    host = (urlsplit(url).hostname or "").removeprefix("www.")
    return host in {"airbnb.com", "airbnb.ca", "airbnb.co.uk", "airbnb.com.au", "airbnb.ie",
                    "airbnb.co.nz", "airbnb.ae", "airbnb.co.in", "airbnb.fr", "airbnb.de", "airbnb.es"}


def stay_search(url):
    """Expose the site's public date filter only for a destination identified by the page."""
    if not stay_provider(url):
        return None
    parts = urlsplit(public_url(url))
    path = parts.path.strip("/").split("/")
    if len(path) == 3 and path[0] == "s" and path[-1] == "homes":
        return parts.geturl()
    if len(path) >= 2 and path[1] == "stays" and path[0]:
        return parts._replace(path="/s/" + path[0] + "/homes").geturl()
    return None


def filtered_stays(search, checkin, checkout):
    try:
        start, end = date.fromisoformat(checkin), date.fromisoformat(checkout)
    except (ValueError, TypeError):
        return None
    if not (start.isoformat() == checkin and end.isoformat() == checkout and 1 <= (end - start).days <= 365):
        return None
    return search + "?" + urlencode({"checkin": checkin, "checkout": checkout})


def child(obj, *keys):
    for key in keys:
        if not isinstance(obj, dict):
            return None
        obj = obj.get(key)
    return obj


def field(obj, *keys):
    value = child(obj, *keys)
    return compact(value)[:200] if isinstance(value, str) else ""


def date_values(obj, depth=0):
    if depth > 12:
        return
    if isinstance(obj, dict):
        if obj.get("key") in ("checkin", "checkout") and obj.get("valueType") == "DATE":
            yield obj["key"], field(obj, "value", "dateValue")
        for value in obj.values():
            yield from date_values(value, depth + 1)
    elif isinstance(obj, list):
        for value in obj:
            yield from date_values(value, depth + 1)


def listing_link(host, item, dates):
    encoded = field(item, "demandStayListing", "id")
    try:
        kind, _, key = base64.b64decode(encoded, validate=True).decode("ascii").partition(":")
    except ValueError:
        return None
    if kind != "DemandStayListing" or not key.isdecimal() or len(key) > 22:
        return None
    name = field(item, "nameLocalized", "localizedStringWithTranslationPreference") or field(item, "subtitle")
    place = field(item, "title")
    if not name or not place:
        return None
    overrides = child(item, "listingParamOverrides")
    if overrides and any(child(overrides, k) != v for k, v in dates.items()):
        return None
    details = [place, *(f"{k}={v}" for k, v in dates.items())]
    price = field(item, "structuredDisplayPrice", "primaryLine", "accessibilityLabel")
    if price:
        details.append(price)
    lines = child(item, "structuredContent", "primaryLine")
    if isinstance(lines, list):
        details.extend(field(line, "body") for line in lines[:3])
    target = f"https://{host}/rooms/{key}?" + urlencode({"check_in": dates["checkin"], "check_out": dates["checkout"]})
    return {"url": target, "text": name, "context": " · ".join(filter(None, details)),
            "source": "dated_result"}


def stay_cards(url, data):
    """Require agreement between the requested dates and the site's active search filters."""
    parts = urlsplit(url)
    params = parse_qs(parts.query)
    batches = child(data, "niobeClientData")
    if not stay_provider(url) or not isinstance(batches, list) or not {"checkin", "checkout"} <= params.keys():
        return
    dates = {key: params[key][0] for key in ("checkin", "checkout")}
    if not filtered_stays(public_url(url), **dates):
        return
    for batch in batches[:24]:
        if not isinstance(batch, list) or len(batch) != 2:
            continue
        search = child(batch[1], "data", "presentation", "staysSearch")
        results = child(search, "results", "searchResults")
        if not isinstance(results, list) or not dates.items() <= dict(date_values(search)).items():
            continue
        for item in results[:24]:
            if link := listing_link(parts.hostname, item, dates):
                yield link


def regional_page(url, html):
    """A regional handoff form may name the public local site. Never submit the form or any of its values."""
    if len(html) > 8192 or not stay_provider(url):
        return None
    reader = RegionalForm()
    reader.feed(html)
    if reader.host and reader.host != urlsplit(url).hostname:
        return urlsplit(url)._replace(netloc=reader.host).geturl()
    return None


class RegionalForm(HTMLParser):
    host = None

    def handle_starttag(self, tag, attrs):
        if tag != "form":
            return
        target = dict(attrs).get("action") or ""
        try:
            parts = urlsplit(public_url(target))
        except WebReadError:
            return
        if stay_provider(target) and parts.path == "/v2/domain_switch/handoff":
            self.host = parts.hostname
