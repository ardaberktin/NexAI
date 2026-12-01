"""Prepare the factual brief for a scheduled report whose delivery changed to inline text."""

from .goal_writing import ask, json_object

CONTENT_BRIEF = """Identify the subject of the owner's report. Give report_subject as a short noun phrase
in the original language. Put the substantive questions, conditions or source restrictions in content_requirements.
The report will appear directly in a message. Leave delivery instructions out of every field.
In supplied_facts copy the owner's actual findings verbatim. Keep stated facts separate from requests.
Use empty lists when there are no requirements or supplied facts."""

BRIEF_SCHEMA = {
    "type": "object", "required": ["report_subject", "content_requirements", "supplied_facts"],
    "additionalProperties": False,
    "properties": {"report_subject": {"type": "string"},
                   "content_requirements": {"type": "array", "maxItems": 12, "items": {"type": "string"}},
                   "supplied_facts": {"type": "array", "maxItems": 12, "items": {"type": "string"}}},
}


def inline_context(generate, context):
    """Keep the stored definition and tool authority intact. Adapt only the report writer's input."""
    sources = {"saved_brief": context["goal"]}
    instructions = CONTENT_BRIEF
    if (earlier := context.get("original_request")) and earlier != sources["saved_brief"]:
        sources["earlier_request"] = earlier
        instructions += "\nUse earlier_request only for compatible details. The saved brief takes precedence."
    for _ in range(2):
        result = json_object(ask(generate, instructions, sources, 520, schema=BRIEF_SCHEMA))
        subject, requirements, facts = (result.get(key) for key in ("report_subject", "content_requirements", "supplied_facts"))
        if (isinstance(subject, str) and subject.strip() and isinstance(requirements, list) and len(requirements) <= 12
                and all(isinstance(item, str) and item.strip() for item in requirements)
                and isinstance(facts, list) and len(facts) <= 12
                and all(isinstance(fact, str) and fact.strip() and any(fact in source for source in sources.values())
                        for fact in facts)):
            writer = {k: v for k, v in context.items() if k not in {"pdf_attachments_enabled", "original_request"}}
            writer.update(goal={"report_subject": subject, "content_requirements": requirements}, delivery="inline message",
                          evidence=context["evidence"] | {"facts_from_owner": facts})
            return writer
        instructions += "\nGive the subject and required information. Copy each supplied fact verbatim from a source field."
    return None
