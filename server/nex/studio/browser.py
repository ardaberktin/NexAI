"""Render public pages in an offline Chromium, with bounded, pinned HTTPS reads."""

import asyncio
import base64
import http.client
import logging
from contextvars import ContextVar
from pathlib import Path
from threading import Lock
from time import monotonic
from urllib.parse import urlsplit

from ..web_transport import WebReadError, body_bytes, fetch, open_response, public_url
from .activity import activity
from .images import studio_assets

WORKSPACE = ContextVar("browser_workspace", default=None)
VIEWPORT = {"width": 800, "height": 500}
MEDIA = {"stylesheet": {"text/css"}, "image": {"image/png", "image/jpeg", "image/webp", "image/gif"},
         "script": {"text/javascript", "application/javascript"}}
LOGGER = logging.getLogger(__name__)
_BROWSER = Lock()
# Leave room for the archive, live activity requests and parallel page reads on the host.
BROWSER_ARGS = ["--disable-gpu", "--disable-software-rasterizer", "--renderer-process-limit=1",
                "--num-raster-threads=1", "--disable-threaded-animation", "--disable-threaded-scrolling",
                "--js-flags=--single-threaded"]


def resource(url, kind):
    deadline = monotonic() + 3
    connection, response = open_response(urlsplit(url), deadline, accept=", ".join(sorted(MEDIA[kind])))
    try:
        mime = response.headers.get_content_type()
        if response.status != 200 or mime not in MEDIA[kind]:
            raise WebReadError("Unsupported resource.")
        return body_bytes(response, connection, deadline), mime
    finally:
        response.close()
        connection.close()


class PageReader:
    def __init__(self, page):
        self.page = page
        self.remaining = 36
        self.slots = asyncio.Semaphore(5)
        self.url = None

    async def route(self, route):
        request = route.request
        try:
            url = public_url(request.url)
            kind = request.resource_type
            if request.method != "GET" or self.remaining <= 0:
                return await route.abort()
            self.remaining -= 1
            if kind == "document" and request.frame == self.page.main_frame:
                doc = await asyncio.to_thread(fetch, url, timeout=6)
                self.url = doc.url
                if self.url != url:
                    return await route.fulfill(status=302, headers={"Location": self.url})
                return await route.fulfill(body=doc.content, content_type=doc.content_type + "; charset=utf-8",
                                           headers={"Content-Security-Policy": "connect-src 'none'; form-action 'none'; "
                                                    "object-src 'none'; frame-src 'none'; worker-src 'none'"})
            if kind in MEDIA and self.url and urlsplit(self.url).hostname == urlsplit(url).hostname:
                async with self.slots:
                    content, mime = await asyncio.to_thread(resource, url, kind)
                return await route.fulfill(content_type=mime, body=content)
        except (ValueError, WebReadError, OSError, http.client.HTTPException):
            pass
        await route.abort()


async def apply_gesture(page, event):
    match event:
        case ("tap", x, y):
            await page.mouse.click(x * (VIEWPORT["width"] - 1), y * (VIEWPORT["height"] - 1))
        case ("scroll", delta):
            await page.mouse.wheel(0, delta * VIEWPORT["height"])
        case ("back",):
            await page.go_back(wait_until="commit", timeout=7000)


async def stream(page, task):
    start = monotonic()
    next_scroll = start + 1.6
    last_frame = None
    while True:
        event = task.next_input(finish=monotonic() - start > 5)
        if event == ("finish",):
            break
        if event:
            await apply_gesture(page, event)
        elif not task.owner and monotonic() >= next_scroll:
            await page.mouse.wheel(0, 235)
            next_scroll = monotonic() + 1.4
        await asyncio.sleep(0.20)
        frame = await page.screenshot(type="jpeg", quality=68, timeout=3500)
        if frame != last_frame:
            task.update(host=urlsplit(public_url(page.url)).hostname, frame=base64.b64encode(frame).decode("ascii"))
            last_frame = frame
    await page.wait_for_load_state("domcontentloaded", timeout=6500)
    return public_url(page.url), (await page.content())[:1_200_000]


async def visit(playwright, executable, url, task):
    async with asyncio.timeout(75):
        browser = await playwright.chromium.launch(
            executable_path=str(Path(__file__).with_name("chromium.sh")),
            env={"NEX_CHROMIUM_DIR": str(executable.parent)}, args=BROWSER_ARGS, timeout=8000,
        )
        try:
            context = await browser.new_context(viewport=VIEWPORT, service_workers="block", accept_downloads=False)
            page = await context.new_page()
            reader = PageReader(page)
            await context.route("**/*", reader.route)
            await page.goto(url, wait_until="commit", timeout=9000)
            return await stream(page, task)
        finally:
            await browser.close()


def browse(store, url):
    executable = next((studio_assets(store) / "browser").glob("chromium_headless_shell-*/**/chrome-headless-shell"), None)
    if not executable:
        return None
    try:
        from playwright.async_api import Error, async_playwright
    except ImportError:
        return None

    async def run(task):
        async with async_playwright() as playwright:
            return await visit(playwright, executable, url, task)

    # A concurrent visit still gets the structured, public HTTPS reader.
    if not _BROWSER.acquire(blocking=False):
        return None
    try:
        with activity(store, "browser") as task:
            task.update(host=urlsplit(url).hostname)
            return asyncio.run(run(task))
    except (Error, OSError, RuntimeError, TimeoutError, WebReadError) as exc:
        LOGGER.info("Browser unavailable (%s)", type(exc).__name__)
        return None
    finally:
        _BROWSER.release()
