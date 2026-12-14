"""Search public indexes and read their organic result pages."""

import re
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, as_completed, wait
from contextlib import contextmanager
from contextvars import ContextVar
from html.parser import HTMLParser
from threading import Lock
from urllib.parse import parse_qs, urlencode, urljoin, urlsplit
from xml.etree import ElementTree

from .store import normalized, search_prefixes
from .web_html import Page, compact, parse_page
from .web_transport import WebReadError, fetch, public_url

MAX_PAGES = 12
PROGRESS = ContextVar("web_progress", default=None)
LITE = "https://lite.duckduckgo.com/lite/"
BING = "https://www.bing.com/search"


def destination(value):
    try:
        parts = urlsplit(urljoin(LITE, value))
        if parts.hostname in {"duckduckgo.com", "lite.duckduckgo.com"} and parts.path == "/l/":
            value = parse_qs(parts.query, max_num_fields=8).get("uddg", [""])[0]
        if value.startswith("http://"):
            value = "https://" + value[7:]
        return public_url(value)
    except (ValueError, WebReadError):
        return None


class LiteResults(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.items = []
        self.part = None
        self.text = []
        self.target = None

    def handle_starttag(self, tag, attrs):
        attributes = dict(attrs)
        classes = (attributes.get("class") or "").split()
        if tag == "a" and "result-link" in classes:
            self.target = destination(attributes.get("href") or "")
            self.part, self.text = "a", []
        elif tag == "td" and "result-snippet" in classes:
            self.part, self.text = "td", []

    def handle_data(self, data):
        if self.part:
            self.text.append(data)

    def handle_endtag(self, tag):
        if tag != self.part:
            return
        text = compact("".join(self.text))
        if tag == "a" and self.target and text:
            self.items.append(Page(text[:150], self.target))
        elif tag == "td" and self.items and not self.items[-1].text:
            page = self.items[-1]
            self.items[-1] = Page(page.title, page.url, text[:650])
        self.part = None


def parse_lite(body):
    parser = LiteResults()
    parser.feed(body)
    parser.close()
    return parser.items


def parse_feed(body):
    if re.search(r"<!\s*(?:DOCTYPE|ENTITY)", body, re.IGNORECASE):
        return []
    try:
        root = ElementTree.fromstring(body)
    except ElementTree.ParseError:
        return []
    results = []
    for item in root.findall("./channel/item")[:16]:
        url = destination(item.findtext("link", ""))
        title = compact(item.findtext("title", ""))
        if url and title:
            summary = compact(item.findtext("description", ""))
            results.append(Page(title[:150], url, summary[:650]))
    return results


class PageReaders:
    """Concurrent lookups share a limit. Release idle threads for the browser after each batch."""

    def __init__(self):
        self.lock = Lock()
        self.pool = None
        self.users = 0

    @contextmanager
    def batch(self):
        with self.lock:
            if self.pool is None:
                self.pool = ThreadPoolExecutor(max_workers=MAX_PAGES, thread_name_prefix="nex-web")
            self.users += 1
        try:
            yield self.pool
        finally:
            with self.lock:
                self.users -= 1
                if self.users == 0:
                    self.pool.shutdown(wait=False, cancel_futures=True)
                    self.pool = None


_READERS = PageReaders()


def index_pages(address, parameters, parse):
    try:
        body = fetch(address + "?" + urlencode(parameters), search=True, timeout=4).content
        return parse(body)
    except WebReadError:
        return []


def diverse_pages(pages, terms):
    hosts = set()
    primary, secondary = [], []
    unique = {}
    for page in pages:
        unique.setdefault(page.url, page)
    words = search_prefixes(terms)

    def relevance(page):
        title = normalized(page.title)
        snippet = normalized(page.text)
        hits = [word for word in words if word in title or word in snippet]
        # An index can return an entire feed for just the first word of a longer query.
        if len(words) >= 3 and hits == words[:1]:
            return -1
        return len(hits) + sum(word in title for word in hits)

    ranked = [(relevance(page), page) for page in unique.values()]
    for score, result in sorted(ranked, key=lambda item: item[0], reverse=True):
        if score < 0 or (words and score == 0):
            continue
        host = urlsplit(result.url).hostname.removeprefix("www.")
        (secondary if host in hosts else primary).append(result)
        hosts.add(host)
    return (primary + secondary)[:MAX_PAGES]


def search(terms, pool):
    jobs = [pool.submit(index_pages, LITE, {"q": terms}, parse_lite),
            pool.submit(index_pages, BING, {"format": "rss", "q": terms}, parse_feed)]
    done, pending = wait(jobs, timeout=4, return_when=FIRST_COMPLETED)
    if pending and done:
        candidates = diverse_pages(next(iter(done)).result(), terms)
        wait(pending, timeout=1.0 if len(candidates) >= 8 else 4)
    pages = diverse_pages([page for job in jobs if job.done() for page in job.result()], terms)
    for job in pending:
        job.cancel()
    if pages:
        return pages
    raise WebReadError("No public search results were available.")


def read_page(url):
    page = parse_page(fetch(url))
    if len(page.text) < 45:
        raise WebReadError("The site didn’t expose enough public text. It may need a browser or a sign-in.")
    return page


def open_result(result):
    try:
        page = read_page(result.url)
    except WebReadError:
        return result, False
    body = page.text
    if result.text and result.text not in body:
        body = result.text + "\n\n" + body
    return Page(result.title or page.title, page.url, body, page.links), True


def lookup(request):
    status = PROGRESS.get()
    if request.url:
        if status:
            status.update(total=1, host=urlsplit(request.url).hostname)
        return [read_page(request.url)]
    with _READERS.batch() as pool:
        return read_results(search(request.terms, pool), pool, status)


def read_results(results, pool, status):
    if status:
        status.update(total=len(results), checked=0, opened=0)
    # Keep citation numbering in ranking order regardless of which hosts finish first.
    tasks = {pool.submit(open_result, result): index for index, result in enumerate(results)}
    pages = list(results)
    opened = 0
    try:
        for count, job in enumerate(as_completed(tasks, timeout=5), start=1):
            page, success = job.result()
            pages[tasks[job]] = page
            opened += int(success)
            if status:
                status.update(checked=count, opened=opened, host=urlsplit(page.url).hostname)
    except TimeoutError:
        for job in tasks:
            job.cancel()
    return pages
