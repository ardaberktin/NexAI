"""Bound the visible page context and execute only typed browser operations."""

from ..web_transport import WebReadError
from .activity import validate_input
from .browser_transport import public_text, reading_url

VIEWPORT = {"width": 800, "height": 500}
SELECTOR = 'a[href],button,input,[role="button"]'

# Re-evaluate the same description on the actual element before dispatch. Index alone
# is not a stable reference when a page re-renders while the model is deciding.
DESCRIBE = r"""
(element, id) => {
    if (!element.checkVisibility({visibilityProperty: true}) || element.disabled) return null;
    const form = element.form;
    if (form && (form.method !== 'get' || form.querySelector('input[type="password"]'))) return null;
    const tag = element.tagName;
    let kind = 'button';
    if (tag === 'INPUT') {
        if (element.readOnly || !['search','text'].includes(element.type)
            || !['','off','on'].includes(element.autocomplete)) return null;
        kind = 'search';
    }
    const clean = text => (text || '').replace(/\s+/g, ' ').trim();
    const rect = element.getBoundingClientRect();
    const visible = rect.width > 0 && rect.height > 0 && rect.bottom > 0 && rect.top < innerHeight;
    const label = clean(element.getAttribute('aria-label') || element.innerText ||
        element.placeholder || element.labels?.[0]?.innerText || element.querySelector('img')?.alt || element.name);
    if (tag !== 'A') return {id, kind, visible, label:label.slice(0,140)};
    let context = clean(element.innerText);
    let node = element.parentElement;
    for (let i=0; node && i<5; i++, node=node.parentElement) {
        const text = clean(node.innerText);
        if (text.length > 600) break;
        if ([...node.querySelectorAll('a[href]')].some(a => a.href !== element.href)) break;
        if (text.length > context.length) context = text;
    }
    return {id, kind:'link', visible, label:(label || context).slice(0,140),
            url:element.href.slice(0,2000), context:context.slice(0,600)};
}
"""
SNAPSHOT = r"""selector => {
    const describe = """ + DESCRIBE + r""";
    const items = Array.from(document.querySelectorAll(selector)).slice(0,400)
        .map((element, i) => describe(element, i+1)).filter(Boolean)
        .sort((a,b) => Number(b.visible)-Number(a.visible));
    const main = document.querySelector('main,[role="main"]') || document.body;
    let viewport = '';
    if (main) {
        const walker = document.createTreeWalker(main, NodeFilter.SHOW_TEXT);
        const range = document.createRange();
        for (let i=0; i<1600 && viewport.length<1800 && walker.nextNode(); i++) {
            const node = walker.currentNode;
            if (!node.data.trim() || node.parentElement.closest('script,style,textarea,template')) continue;
            range.selectNodeContents(node);
            const rect = range.getBoundingClientRect();
            if (rect.height > 0 && rect.bottom > 0 && rect.top < innerHeight &&
                rect.right > 0 && rect.left < innerWidth && node.parentElement.checkVisibility({visibilityProperty:true})) {
                viewport += node.data.trim().slice(0,600) + '\n';
            }
        }
    }
    return {title:document.title.slice(0,220), text:(main?.innerText || '').slice(0,14000), viewport, items};
}"""


def parsed_items(items, links):
    controls = []
    targets = {}
    seen = {link["url"] for link in links}
    for item in items:
        label = item["label"]
        if item["kind"] == "link":
            try:
                url = reading_url(item["url"])
            except WebReadError:
                continue
            targets[item["id"]] = url
            if url not in seen and (label or item["context"]) and len(links) < 48:
                links.append({"url": url, "text": label, "context": item["context"]})
                seen.add(url)
        if len(controls) < 44 and (label or item["kind"] == "search"):
            controls.append({key: item[key] for key in ("id", "kind", "label")})
    return controls, targets


async def observation(page, reader):
    url = reading_url(page.url)
    data = await page.evaluate(SNAPSHOT, SELECTOR)
    links = list(reader.links) if url == reader.url else []
    controls, targets = parsed_items(data.pop("items"), links)
    return dict(data, url=url, links=links, controls=controls, targets=targets)


async def apply_gesture(page, event):
    match event:
        case ("tap", x, y):
            await page.mouse.click(x * (VIEWPORT["width"] - 1), y * (VIEWPORT["height"] - 1))
        case ("scroll", delta):
            await page.mouse.wheel(0, delta * VIEWPORT["height"])
        case ("back",):
            await page.go_back(wait_until="commit", timeout=7000)
        case ("type", _) | ("enter",):
            field = await page.query_selector("input:focus")
            info = await field.evaluate(DESCRIBE, 0) if field else None
            if not info or info["kind"] != "search":
                return "Select a public search field first."
            if event[0] == "type":
                await field.fill(event[1], timeout=2500)
            else:
                await field.press("Enter", timeout=2500)
    return None


async def perform(page, action, state, *, active):
    name = action.get("action")
    if reading_url(page.url) != state["url"]:
        return "page_changed"
    if name in ("back", "scroll"):
        await apply_gesture(page, validate_input(name, action))
    elif name == "wait":
        return "waited"
    elif name == "open":
        # The caller binds this to an observed URL and authorized filters.
        await page.goto(reading_url(action.get("url")), wait_until="commit", timeout=9000)
    elif name in ("click", "search"):
        return await use_control(page, action, state, active)
    else:
        return "unsupported_action"
    return "applied"


async def use_control(page, action, state, active):
    key = action.get("id")
    expected = next((item for item in state["controls"] if item["id"] == key), None)
    if type(key) is not int or not expected:
        return "unknown_control"
    element = await page.locator(SELECTOR).nth(key - 1).element_handle(timeout=1800)
    current = await element.evaluate(DESCRIBE, key)
    if not active():
        return "interrupted"
    if not current or any(current[k] != v for k, v in expected.items()):
        return "control_changed"
    if action["action"] == "search":
        if current["kind"] != "search" or not public_text(action.get("text")):
            return "invalid_search"
        await element.fill(action["text"], timeout=2500)
        if not active():
            return "interrupted"
        await element.press("Enter", timeout=2500)
    elif current["kind"] == "link":
        url = reading_url(current["url"])
        if url != state["targets"].get(key):
            return "control_changed"
        await page.goto(url, wait_until="commit", timeout=9000)
    else:
        await element.click(timeout=2500)
    return "applied"
