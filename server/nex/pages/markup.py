"""Check generated source for common WebKit incompatibilities. WebKit enforces isolation."""

import re
from html.parser import HTMLParser

# Skip ordinary strings and comments when checking for unsupported dialog calls.
_SCRIPT_TOKENS = re.compile(
    r"""//[^\n]*|/\*[\s\S]*?\*/|"(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*'|`(?:\\.|[^`\\])*`"""
    r"|(?P<dialog>(?<![\w$.])(?:window\s*\.\s*)?(?:prompt|alert|confirm)\s*\()"
)


def check_script(source):
    if "<script" in source.lower():
        raise ValueError("Write JavaScript only, without script tags.")
    if any(token.lastgroup == "dialog" for token in _SCRIPT_TOKENS.finditer(source)):
        raise ValueError("WebKit blocks browser dialogs. Use inline inputs, buttons and status text in the Page.")


class _ElementIDs(HTMLParser):
    """Index existing markup without applying generated-file rules to manual edits."""

    def __init__(self):
        super().__init__()
        self.ids = set()

    def handle_starttag(self, tag, attrs):
        value = dict(attrs).get("id")
        if value and len(value) <= 100 and len(self.ids) < 64:
            self.ids.add(value)


def element_ids(html):
    parser = _ElementIDs()
    parser.feed(html)
    parser.close()
    return sorted(parser.ids)


class BodyFragment(HTMLParser):
    """Preserve source spelling, including SVG, when dropping redundant document sections."""

    def __init__(self, source):
        super().__init__(convert_charrefs=False)
        self.source = source
        self.lines = [0] + [i + 1 for i, char in enumerate(source) if char == "\n"]
        self.start, self.end = 0, len(source)
        self.skip = None
        self.removed = []

    def _offset(self):
        line, column = self.getpos()
        return self.lines[line - 1] + column

    def handle_decl(self, decl):
        if not self.skip:
            self.removed.append((self._offset(), self._offset() + len(decl) + 3))

    def handle_starttag(self, tag, attrs):
        if self.skip:
            return
        if tag in {"link", "iframe", "base", "object", "embed"}:
            raise ValueError("Use only self-contained Page controls and content.")
        if any(name.startswith("on") for name, _ in attrs):
            raise ValueError("Handle events with addEventListener in the JavaScript file.")
        if tag in {"head", "script", "style"}:
            # The other two file steps author the stylesheet and logic independently.
            self.skip = (tag, self._offset())
        elif tag in {"html", "body"}:
            self.start = self._offset() + len(self.get_starttag_text())

    def handle_endtag(self, tag):
        if self.skip:
            if self.skip[0] == tag:
                self.removed.append((self.skip[1], self.source.index(">", self._offset()) + 1))
                self.skip = None
        elif tag in {"html", "body"}:
            self.end = min(self.end, self._offset())

    def extract(self):
        self.feed(self.source)
        self.close()
        if self.skip:
            raise ValueError("Close all document sections and supply a body fragment.")
        parts = []
        cursor = self.start
        for start, end in self.removed:
            if cursor <= start < self.end:
                parts.append(self.source[cursor:start])
                cursor = end
        parts.append(self.source[cursor:self.end])
        fragment = "".join(parts)
        if not fragment.strip():
            raise ValueError("Include the Page's HTML controls and content.")
        return fragment
