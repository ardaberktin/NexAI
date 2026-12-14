import re
from collections import Counter, deque
from itertools import groupby

from .store import excerpt, normalized, search_prefixes

TOKEN = re.compile(r"[^\W_]+")


def table_passage(lines, query, limit):
    """Keep a relevant table together with its headings, nearby qualifications and context."""
    terms = search_prefixes(query)
    best = None
    for is_table, group in groupby(enumerate(lines), lambda pair: " | " in pair[1]):
        if not is_table:
            continue
        rows = list(group)
        start, end = rows[0][0], rows[-1][0] + 1
        block = "\n".join(lines[max(0, start - 1):end + 1])
        if len(rows) < 3 or len(block) > limit * 3 // 4:
            continue
        content = normalized(block)
        score = sum(term in content for term in terms)
        if score and (best is None or score > best[0]):
            best = score, start, block
    if not best:
        return None
    _, start, block = best
    before = "\n".join(lines[:max(0, start - 1)])
    context = matching_passage(before, query, limit=limit - len(block) - 3)
    return context + "\n…\n" + block if context else block


def article_passage(text, query, limit=5400):
    """Keep section names and nearby details that fall outside the densest match."""
    if len(text) <= limit or limit < 1800:
        return matching_passage(text, query, limit)
    lines = text.splitlines()
    if table := table_passage(lines, query, limit):
        return table
    main = matching_passage(text, query, limit=limit * 3 // 5)
    sections = []
    for index, line in enumerate(lines):
        # Do not promote a short sentence from the preceding section to a new heading.
        if not 3 <= len(line) <= 85 or line in main or line.endswith((".", "!", "?", "…", "。", "！", "？")):
            continue
        # A short label followed by a paragraph often introduces a distinct option.
        following = lines[index + 1] if index + 1 < len(lines) else ""
        sections.append((line, following if len(following) > 85 and following not in main else ""))
    if not sections:
        return matching_passage(text, query, limit)
    room = limit - len(main)
    sections = sections[:min(20, room // 90)]
    remaining = room - sum(len(name) + 4 for name, _ in sections)
    share = min(200, remaining // max(1, sum(bool(detail) for _, detail in sections)))
    for name, detail in sections:
        main += "\n…\n" + name
        if detail and share >= 40:
            main += "\n" + excerpt(detail, share - 1)
    return main


def matching_passage(text, query, limit=460):
    if len(text) <= limit:
        return text
    terms = search_prefixes(query)
    if not terms:
        return excerpt(text, limit)
    window = deque()
    counts = Counter()
    best = ()
    best_rank = (0, 0)
    # Leave space for the surrounding words and for an ellipsis at either edge.
    for token in TOKEN.finditer(text):
        word = normalized(token.group())
        matches = [term for term in terms if word.startswith(term)]
        if not matches:
            continue
        window.append((token.start(), token.end(), matches))
        counts.update(matches)
        while len(window) > 1 and token.end() - window[0][0] > limit - 90:
            _, _, expired = window.popleft()
            for term in expired:
                counts[term] -= 1
                if counts[term] == 0:
                    del counts[term]
        rank = (len(counts), len(window))
        if rank > best_rank:
            best, best_rank = (window[0][0], token.end()), rank
    if not best:
        return excerpt(text, limit)
    first, last = best
    width = limit - 2
    start = min(max(0, first - max(24, (width - (last - first)) // 2)), len(text) - width)
    end = start + width
    # Avoid partial words when there is a boundary outside the actual match.
    if start and not text[start - 1].isspace():
        start += next((i for i, char in enumerate(text[start:first]) if char.isspace()), 0)
    if end < len(text) and not text[end].isspace():
        space = text.rfind(" ", last, end)
        if space != -1:
            end = space
    return ("…" if start else "") + text[start:end].strip() + ("…" if end < len(text) else "")
