"""Validate model-extracted arguments against complete words in the original messages."""

import re
import unicodedata


def folded(value):
    return unicodedata.normalize("NFC", value).casefold()


def quotes_text(quote, source):
    if not isinstance(quote, str) or not (quote := quote.strip()):
        return False
    words = folded(quote)
    start = r"(?<!\w)" if re.match(r"\w", words[0]) else ""
    end = r"(?!\w)" if re.match(r"\w", words[-1]) else ""
    return re.search(start + re.escape(words) + end, folded(source)) is not None
