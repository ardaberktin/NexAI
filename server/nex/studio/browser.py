"""Stream an isolated Chromium page throughout observation, decisions and user control."""

import asyncio
import base64
import logging
from contextlib import asynccontextmanager
from contextvars import ContextVar
from pathlib import Path
from threading import Lock
from time import monotonic
from urllib.parse import urlsplit

from ..web_transport import WebReadError, public_url
from .activity import activity
from .browser_dom import VIEWPORT, apply_gesture, observation, perform
from .browser_transport import PageReader, reading_url
from .images import studio_assets

WORKSPACE = ContextVar("browser_workspace", default=None)
LOGGER = logging.getLogger(__name__)
_BROWSER = Lock()
MAX_ACTIONS = 6
# Leave room for the archive, live activity requests and parallel page reads on the host.
BROWSER_ARGS = ["--disable-gpu", "--disable-software-rasterizer", "--renderer-process-limit=1",
                "--num-raster-threads=1", "--disable-threaded-animation", "--disable-threaded-scrolling",
                "--js-flags=--single-threaded"]


@asynccontextmanager
async def open_page(playwright, executable, url):
    browser = await playwright.chromium.launch(
        executable_path=str(Path(__file__).with_name("chromium.sh")),
        env={"NEX_CHROMIUM_DIR": str(executable.parent)}, args=BROWSER_ARGS, timeout=8000,
    )
    try:
        context = await browser.new_context(viewport=VIEWPORT, service_workers="block", accept_downloads=False)
        page = await context.new_page()
        page.set_default_timeout(5000)
        reader = PageReader(page)
        await context.route("**/*", reader.route)
        # Keep user taps on links in the single streamed tab.
        await page.add_init_script("""document.addEventListener('click', event => {
            const link = event.target.closest?.('a[target]');
            if (link) link.target = '_self';
        }, true)""")
        await page.goto(url, wait_until="commit", timeout=9000)
        await settle_redirect(reader)
        yield page, reader
    finally:
        await browser.close()


async def settle_redirect(reader):
    async with asyncio.timeout(12):
        while reader.redirecting:
            await asyncio.sleep(0.1)


async def capture(page, task, last):
    frame = await page.screenshot(type="jpeg", quality=68, timeout=3500)
    host = urlsplit(public_url(page.url)).hostname
    if (host, frame) != last:
        task.update(host=host, frame=base64.b64encode(frame).decode("ascii"))
    return host, frame


async def stream(page, task, *, interactive, browser_error):
    """Keep gestures and screenshots responsive even while waiting for inference."""
    start = monotonic()
    next_scroll = start + 1.6
    last = None
    while True:
        event = task.next_input(finish=not interactive and monotonic() - start > 5)
        if event in (("stop",), ("finish",)):
            return
        if event:
            try:
                task.update(input_error=await apply_gesture(page, event))
            except browser_error:
                task.update(input_error="That control is unavailable on this page.")
        elif not interactive and not task.owner and monotonic() >= next_scroll:
            await page.mouse.wheel(0, 235)
            next_scroll = monotonic() + 1.4
        try:
            last = await capture(page, task, last)
        except (browser_error, WebReadError):
            if page.is_closed():
                raise
            # A pending navigation can briefly make both the frame and URL unavailable.
        await asyncio.sleep(0.20)


async def choose(task, epoch, decide, state):
    """An interrupted model call cannot leave the returned tab waiting on an obsolete plan."""
    task.update(phase="thinking")
    pending = asyncio.create_task(decide(state))
    try:
        while not pending.done() and task.epoch == epoch and not task.stopped:
            await asyncio.wait((pending,), timeout=0.2)
        if task.epoch == epoch and not task.stopped:
            return pending.result()
    finally:
        pending.cancel()
        await asyncio.gather(pending, return_exceptions=True)
    return None


async def drive(page, reader, task, decide, pages, browser_error):
    step = 0
    epoch = 0
    outcome = "opened"
    earliest_finish = monotonic() + 5
    while not task.stopped:
        while task.owner:
            await asyncio.sleep(0.1)
        resumed = epoch != task.epoch
        epoch = task.epoch
        task.update(phase="reading")
        try:
            await page.wait_for_load_state("domcontentloaded", timeout=8500)
        except browser_error:
            if page.is_closed():
                raise
        await asyncio.sleep(1.2 if step == 0 or resumed or outcome == "waited" else 0.7)
        if task.epoch != epoch or task.owner or task.stopped:
            continue
        await settle_redirect(reader)
        state = await observation(page, reader)
        state.update(step=step, remaining=MAX_ACTIONS - step, resumed=resumed, outcome=outcome, epoch=epoch)
        if task.epoch != epoch or task.owner or task.stopped:
            continue
        if resumed:
            pages.clear()
        pages.append(state)
        if outcome == "applied" and any(link.get("source") == "dated_result" for link in state["links"]):
            earliest_finish = max(earliest_finish, monotonic() + 3)
        if step < MAX_ACTIONS:
            action = await choose(task, epoch, decide, state)
            if action is None:
                continue
        else:
            action = {"action": "finish"}
        finish = action.get("action") == "finish"
        if finish and step < MAX_ACTIONS:
            await asyncio.sleep(max(0, earliest_finish - monotonic()))
        if not task.accept_decision(epoch, finish=finish):
            continue
        if finish:
            return
        try:
            outcome = await perform(page, action, state,
                                    active=lambda token=epoch: task.epoch == token and not task.stopped)
        except (browser_error, WebReadError, ValueError):
            outcome = "action_failed"
        step += 1


async def interact(page, reader, task, decide, pages, browser_error):
    video = asyncio.create_task(stream(page, task, interactive=True, browser_error=browser_error))
    agent = asyncio.create_task(drive(page, reader, task, decide, pages, browser_error))
    try:
        done, _ = await asyncio.wait((agent, video), return_when=asyncio.FIRST_COMPLETED)
        for future in done:
            future.result()
    finally:
        for future in (agent, video):
            future.cancel()
        await asyncio.gather(agent, video, return_exceptions=True)
        # A deadline or interruption during handoff can preempt the next observation.
        # No earlier result is eligible once the user has changed the tab.
        if pages and pages[-1]["epoch"] != task.epoch:
            pages.clear()


async def run_browser(store, url, decide, pages):
    executable = next((studio_assets(store) / "browser").glob("chromium_headless_shell-*/**/chrome-headless-shell"), None)
    if not executable:
        return "unavailable"
    try:
        from playwright.async_api import Error, async_playwright
    except ImportError:
        return "unavailable"
    if not _BROWSER.acquire(blocking=False):
        return "busy"
    try:
        with activity(store, "browser") as task:
            task.update(host=urlsplit(url).hostname, interactive=decide is not None, phase="loading")
            async with asyncio.timeout(90), async_playwright() as playwright, open_page(playwright, executable, url) as opened:
                page, reader = opened
                if decide is not None:
                    await interact(page, reader, task, decide, pages, Error)
                    return "stopped" if task.stopped else "ok"
                await stream(page, task, interactive=False, browser_error=Error)
                await page.wait_for_load_state("domcontentloaded", timeout=6500)
                return public_url(page.url), (await page.content())[:1_200_000]
    except TimeoutError:
        return "timeout"
    except (Error, OSError, WebReadError) as exc:
        LOGGER.info("Browser unavailable (%s)", type(exc).__name__)
        return "error"
    finally:
        _BROWSER.release()


async def explore(store, url, decide):
    """Return observations from one bounded, shared tab. Decisions never receive user input events."""
    pages = []
    status = await run_browser(store, reading_url(url), decide, pages)
    return {"status": status, "pages": [] if status == "stopped" else pages}


def browse(store, url):
    """Preserve single-page inspection and the caller's structured HTTPS fallback."""
    result = asyncio.run(run_browser(store, public_url(url), None, []))
    return result if isinstance(result, tuple) else None
