"""Read inflected cardinal numbers in a time expression selected by the local model."""

import re


def lower(word):
    return word.replace("I", "ı").replace("İ", "i").lower()


def clock_words(quote, names):
    from simplemma.strategies.dictionaries import LOW_MEMORY_DICTIONARY_FACTORY

    dictionary = LOW_MEMORY_DICTIONARY_FACTORY.get_dictionary("tr")
    words = list(re.finditer(r"[^\W\d_]+|\d+", quote))
    roots = []
    for match in words:
        word = lower(match.group())
        roots.append(word if word in names else dictionary.get(word, word))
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
