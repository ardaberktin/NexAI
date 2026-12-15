"""Constrain web paragraphs and lists to visible pages and render app-owned citations."""

from ..web_grounding import CITATION, supported_numbers

MAX_ITEMS = 20
LIST_ENTRY = {
    "type": "object", "additionalProperties": False, "required": ["name", "detail"],
    "properties": {"name": {"type": "string"}, "detail": {"type": "string"}},
}


def claim_schema(pages, *, quotation, limit=6, include_items=True, explain_each=False, candidate=None):
    properties = {"page": {"enum": list(pages)}}
    if candidate:
        properties["candidate"] = candidate
    if quotation:
        properties["quotation"] = {"type": "string"}
    if explain_each:
        properties["total"] = {"type": ["integer", "null"], "minimum": 0}
        properties["coverage"] = {"enum": ["complete", "partial"]}
    if include_items:
        properties["items"] = {"type": "array", "maxItems": MAX_ITEMS, "items": LIST_ENTRY}
    properties["sentence"] = {"type": "string"}
    claim = {"type": "object", "additionalProperties": False, "required": list(properties), "properties": properties}
    return {"type": "object", "additionalProperties": False, "required": ["claims"],
            "properties": {"claims": {"type": "array", "maxItems": limit, "items": claim}}}


def render_items(items, passage):
    # A single finding belongs in the summary. Reserve bullets for distinct alternatives.
    if not isinstance(items, list) or len(items) == 1 or len(items) > MAX_ITEMS:
        return None
    names = set()
    lines = []
    for entry in items:
        if not isinstance(entry, dict):
            return None
        name, detail = entry.get("name"), entry.get("detail")
        if any(not isinstance(s, str) or len(s.splitlines()) > 1 or CITATION.search(s) for s in (name, detail)):
            return None
        name, detail = name.strip(), detail.strip()
        if not name or name.casefold() in names:
            return None
        names.add(name.casefold())
        lines.append(f"\n- {name} — {detail}" if detail else f"\n- {name}")
    text = "".join(lines)
    return text if not text or supported_numbers(text, passage) else None


def consistent_breakdown(claim, items):
    """Check the model's declared scope without parsing the person's question or generated prose."""
    total = claim.get("total")
    if total is not None and (type(total) is not int or total < len(items)):
        return False
    if claim.get("coverage") == "partial":
        return "total" in claim
    if claim.get("coverage") != "complete" or total is None:
        return False
    # A single result is described in the opening sentence.
    if total <= 1:
        return not items
    return len(items) == total and all(entry["detail"].strip() for entry in items)


def render_claims(result, pages, *, quotation, approvals=(), explain_each=False):
    claims = result.get("claims")
    if not isinstance(claims, list) or not 1 <= len(claims) <= (1 if explain_each else 6):
        return None
    sentences = []
    for item in claims:
        if not isinstance(item, dict) or type(number := item.get("page")) is not int or number not in pages:
            return None
        words, text = item.get("quotation"), item.get("sentence")
        if quotation and (not isinstance(words, str) or not words.strip() or words not in pages[number]["excerpt"]):
            return None
        if not isinstance(text, str) or not text.strip() or CITATION.search(text):
            return None
        items = item.get("items", [])
        details = render_items(items, pages[number]["excerpt"])
        if details is None or (items and approvals):
            return None
        if explain_each and not consistent_breakdown(item, items):
            return None
        sentences.append(f"{text.strip()} [{number}]{details}")
    answer = "\n\n".join(sentences)
    if approvals:
        question = result.get("approval_question")
        if not isinstance(question, str) or not question.strip() or CITATION.search(question):
            return None
        answer += "\n\n" + question.strip()
    return answer
