"""Model instructions for an ordinary web response and its coverage-specific variants."""

BREAKDOWN = """
Use the most complete documented account. Give its count and scope first in sentence, including a
spoiler warning before revealing plot details. Set total to the number of distinct members it counts,
or null if unknown. With complete coverage put every member in items, one per entry. Give its name
and explain what makes it different in detail using a specific condition, effect or example from the
source. Group totals, labels alone and repeated names do not explain individual members. Preserve
the difference between distinct outcomes and minor variants. Never merge conflicting counts.
Use partial coverage only for incomplete evidence or a set too large to list. In that case state
the limitation in sentence, give the specific examples you can verify and identify what is missing.
Count documented primary options separately from small variants or unconfirmed possibilities.
Use concise phrases for each distinguishing detail. Use the source's own labels and conditions.
Do not pad an incomplete set with guesses."""


def draft_instructions(instructions, coverage, retry):
    instructions += """
When the person wants candidates, identify specific options from the requested provider with
their distinguishing details. A market statistic or a category page cannot replace an option."""
    if coverage == "explain_each":
        return instructions + BREAKDOWN + "\nReturn one source-bound claim. The app adds the citation."
    if coverage == "brief":
        return instructions + "\nHonor the requested limits in a short cited answer. The app adds the citation."
    task = instructions + """
Return JSON claims. Lead with the most informative source and attribute its finding in sentence.
If totals differ, explain what your primary source counts. Avoid stacking incomparable totals.
In items, list the individual names and distinguishing details found on that same page. When counting
distinct things, use each distinct option's name and put its distinguishing feature or condition in
detail. A consequence of an option belongs in detail, never as another option. Leave detail empty
when absent. Keep the total in sentence only. Each list needs at least two different entries.
For a single fact use just sentence and leave items empty. Label a partial list as examples.
If a constraint cannot be checked, give the most useful supported finding, explain the gap in
sentence and ask for any essential missing detail. Never infer current availability from a listing.
Do not repeat the same point across pages.
Use only the page field for citations. The app adds citation markers. Omit the current date unless requested."""
    if retry:
        task += """
The previous answer failed verification. Choose the single most informative page. For a breakdown,
explain its scope and use its own names and descriptions in items. Otherwise keep items empty.
Leave out other sources, unsupported dates and comparisons. State what remains unverified."""
    return task
