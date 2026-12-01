"""Read inflected cardinal numbers in a time expression selected by the local model."""

import re
from functools import cache

from num2words import num2words


def lower(word):
    return word.replace("I", "ı").replace("İ", "i").lower()


def numeral_forms(number):
    from turkic_suffix_library import Turkish

    word = num2words(number, lang="tr")
    # The ordinal exposes the numeral's stem before a vowel (dört → dördüncü).
    # Consonant-initial case endings attach to the original numeral (dörtte).
    vowel_stem = num2words(number, lang="tr", to="ordinal")[:len(word)]
    return (word, str(Turkish(vowel_stem).dative()), str(Turkish(vowel_stem).accusative()),
            str(Turkish(vowel_stem).genitive()), str(Turkish(word).locative()), str(Turkish(word).ablative()),
            str(Turkish(vowel_stem).possessive(person=3).dative()),
            str(Turkish(vowel_stem).possessive(person=3).locative()),
            str(Turkish(vowel_stem).possessive(person=3).ablative()))


@cache
def hour_lemmas():
    forms = {}
    for number in range(24):
        tens, units = divmod(number, 10)
        # Only the last word in a compound takes the case ending.
        prefix = num2words(tens * 10, lang="tr") if tens and units else ""
        ending = numeral_forms(units if prefix else number)
        for form in ending:
            forms[prefix + form] = prefix + ending[0]
    return forms


def clock_words(quote, names):
    dictionary = hour_lemmas()
    words = list(re.finditer(r"[^\W\d_]+|\d+", quote))
    tokens = (lower(match.group()) for match in words)
    roots = [dictionary.get(word, word) for word in tokens]
    numbers = {}
    index = 0
    while index < len(words):
        token = words[index]
        root = roots[index]
        end = token.end()
        # A Turkish hour has at most two cardinal words. Keep the complete expression so
        # the two in "on ikiye" cannot corroborate two o'clock.
        if index + 1 < len(words) and quote[end:words[index + 1].start()].isspace():
            pair = root + roots[index + 1]
            if pair in names:
                index += 1
                root, end = pair, words[index].end()
        if root in names:
            numbers[lower(quote[token.start():end])] = names[root]
        elif root.isdecimal() and len(root) <= 2:
            numbers[root] = int(root)
        index += 1
    return numbers
