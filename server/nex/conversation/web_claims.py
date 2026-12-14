"""Constrain web paragraphs and lists to visible pages and render app-owned citations."""

from ..web_grounding import CITATION, supported_numbers

MAX_ITEMS = 20


def claim_schema(pages, *, quotation, limit=6, include_items=True):
    properties = {"page": {"enum": list(pages)}}
    if quotation:
        properties["quotation"] = {"type": "string"}
    if include_items:
        properties["items"] = {"type": "array", "maxItems": MAX_ITEMS, "items": {"type": "string"}}
    properties["sentence"] = {"type": "string"}
    claim = {"type": "object", "additionalProperties": False, "required": list(properties), "properties": properties}
    return {"type": "object", "additionalProperties": False, "required": ["claims"],
            "properties": {"claims": {"type": "array", "maxItems": limit, "items": claim}}}


def valid_item(entry):
    return isinstance(entry, str) and bool(entry.strip()) and len(entry.splitlines()) == 1 and not CITATION.search(entry)


def render_claims(result, pages, *, quotation, approvals=()):
    claims = result.get("claims")
    if not isinstance(claims, list) or not 1 <= len(claims) <= 6:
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
        if not isinstance(items, list) or len(items) > MAX_ITEMS or (items and approvals) or any(
            not valid_item(entry) for entry in items
        ):
            return None
        if len(items) == 1 and text.strip().casefold().endswith(items[0].strip().casefold()):
            return None
        details = "".join(f"\n- {entry.strip()}" for entry in items)
        if items and not supported_numbers(details, pages[number]["excerpt"]):
            return None
        sentences.append(f"{text.strip()} [{number}]{details}")
    answer = "\n\n".join(sentences)
    if approvals:
        question = result.get("approval_question")
        if not isinstance(question, str) or not question.strip() or CITATION.search(question):
            return None
        answer += "\n\n" + question.strip()
    return answer
