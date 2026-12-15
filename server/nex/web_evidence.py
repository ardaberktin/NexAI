"""Select relevant page text, including product questions answered directly by a support page."""

import json
import re
from urllib.parse import urlsplit

from .passages import article_passage, matching_passage
from .store import normalized, search_prefixes

PREVIEW_LENGTH = 320
READING_BUDGET = 6800

# These suffixes are the public search terms produced for product availability and release questions.
PRODUCT_QUERY = re.compile(r"^(.+?) (platforms|release date|where to watch|streaming availability|where to buy)"
                           r"(?: on .+)?$", re.IGNORECASE)
HEADINGS = {
    "platforms": r"^(?:(?:on|for) )?(?:what|which) (?:gaming )?(?:platforms?|consoles?|systems?)\b",
    "release date": r"\b(?:release date|when .*(?:launch|release|coming out))\b",
    "where to watch": r"\bwhere .*(?:watch|stream)\b",
    "streaming availability": r"\bwhere .*(?:watch|stream)\b",
    "where to buy": r"\bwhere .*(?:buy|order|purchase)\b",
}
ROMAN = {str(i): numeral for i, numeral in enumerate(
    ("I", "II", "III", "IV", "V", "VI", "VII", "VIII", "IX", "X", "XI", "XII"), 1)}


def mentions_product(subject, text):
    words = re.findall(r"[^\W_]+", subject)
    reference = normalized(text)
    for word in words:
        forms = [re.escape(normalized(word))]
        if word in ROMAN:
            forms.append(ROMAN[word].lower())
        if word.isalpha() and 2 <= len(word) <= 5:
            # Search may use initials where the publisher spells out a product name.
            forms.append(r"\w*\s+".join(re.escape(c) for c in normalized(word)) + r"\w*")
        if not re.search(r"\b(?:" + "|".join(forms) + r")\b", reference):
            return False
    return bool(words)


def product_answer(page, query):
    match = PRODUCT_QUERY.fullmatch(query)
    if not match:
        return None
    lines = [line.strip() for line in page.text.splitlines() if line.strip()]
    heading_pattern = HEADINGS[match[2].lower()]
    for i, heading in enumerate(lines[:-1]):
        if not heading.endswith("?") or len(heading) > 180 or not re.search(heading_pattern, heading, re.IGNORECASE):
            continue
        generic = re.fullmatch(r"(?:what|which) (?:platforms?|consoles?|systems?) "
                               r"(?:are supported|does it support|is it available on)\?", heading, re.IGNORECASE)
        if not mentions_product(match[1], heading) and not (generic and mentions_product(match[1], page.title)):
            continue
        answer = lines[i + 1]
        if 12 <= len(answer) <= 340 and answer.endswith((".", "!")) and "?" not in answer:
            return heading, answer
    return None


def page_evidence(number, page, topic):
    result = {"number": number, "title": page.title, "url": page.url}
    if pair := product_answer(page, topic):
        heading, answer = pair
        result["excerpt"] = heading + "\n" + answer
        url = urlsplit(page.url)
        if (url.hostname or "").split(".")[0] in {"support", "help", "docs"} or "/support/" in url.path:
            result["source_answer"] = answer
    else:
        result["excerpt"] = article_passage(page.text, topic)
    return result


def page_previews(pages, question):
    """Show the planner a broad index before spending the writing budget on selected passages."""
    # Include both the first search and the latest follow-up when the batches are large.
    visible = pages if len(pages) <= 16 else pages[:8] + pages[-8:]
    # Share a preview budget across broad result sets. Only the index is sampled.
    sample = min(215, 1300 // max(1, len(visible)))
    previews = []
    for page in visible:
        text = page["excerpt"]
        preview = {"number": page["number"], "title": page["title"][:115], "excerpt": text[:min(145, sample)]}
        if host := urlsplit(page.get("url", "")).hostname:
            preview["host"] = host
        if len(text) > PREVIEW_LENGTH:
            preview["more"] = matching_passage(text[min(640, len(text) // 3):], question, limit=sample)
            # Let the reader compare the actual detail available beyond an article's headline.
            rows = [line for line in text.splitlines() if " | " in line]
            if len(rows) >= 3:
                preview["more"] = "\n".join(rows[:2])[:max(150, sample)]
            elif sections := [part for part in text.split("\n…\n")[1:] if "\n" in part]:
                preview["more"] = "\n".join(section[:sample // 2] for section in sections[-2:])
            if len(visible) > 6 and preview["more"].strip():
                # Keep one concrete passage from inside each article in a broad index.
                del preview["excerpt"]
        previews.append(preview)
    # Put pages with actual body text before search snippets without hiding either.
    return sorted(previews, key=lambda row: "more" not in row)


def prompt_pages(pages, budget, question):
    """Give the writer useful, verbatim passages while keeping the original citation IDs."""
    if len(json.dumps(pages, ensure_ascii=False)) <= budget:
        return pages
    terms = search_prefixes(question)

    def relevance(page):
        text = normalized(page["excerpt"])
        return (bool(page.get("source_answer")), sum(word in text for word in terms))

    # A follow-up search may supply the best evidence. Rank across all batches.
    ranked = sorted(pages, key=relevance, reverse=True)
    selected = ranked[:max(1, budget // 580)]
    rows = []
    room = budget - 2
    for index, page in enumerate(selected):
        row = {key: value for key, value in page.items() if key != "excerpt"}
        share = room // (len(selected) - index)
        size = len(json.dumps(row, ensure_ascii=False)) + 18
        if size > share - 150:
            row.pop("url", None)
            size = len(json.dumps(row, ensure_ascii=False)) + 18
        if size > share - 90 and rows:
            continue
        passage = article_passage(page["excerpt"], question, limit=max(120, share - size))
        # matching_passage adds ellipses. They are not part of an exact supporting quotation.
        row["excerpt"] = passage.strip("…")
        rows.append(row)
        room -= len(json.dumps(row, ensure_ascii=False)) + 2
    return rows


def direct_answer(evidence, language):
    if language != "en":
        return None
    answers = {page["source_answer"]: page["number"] for page in evidence or () if page.get("source_answer")}
    if len(answers) == 1:
        answer, number = next(iter(answers.items()))
        return f"{answer} [{number}]"
    return None
