"""Expose ordinary public searches and date-bounded news editions as separate local model functions."""

import json
from datetime import date
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field
from pydantic_ai import ToolOutput, UnexpectedModelBehavior, UsageLimitExceeded

from ..goal_writing import json_object, model_messages
from ..model_context import direct_generation
from ..web_intent import PRIVATE, literal_web_topic
from .local_agent import LIMITS, local_agent
from .plan import Plan, validated


class Search(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    query: str = Field(min_length=1, max_length=420, description="Public topic and detail, including a list for countable options.")


class News(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    day: Literal["today", "yesterday"] | date
    topic: str = Field(default="", max_length=420, description="Optional subject, empty for general headlines.")


PLAN_WEB = """Choose the public source requested by the user. Use a news edition for articles or
headlines published on a specified day. For a current news edition use today's date. Use a web search
for specific facts and current information. A time described by an event can differ from the publication
date of its coverage. For a factual question include both the public name and the requested detail
in a concise query. Preserve the version or edition. Do not guess the answer or add an assumed date.
Resolve references only from public conversation. For an explicit search topic or URL, copy it verbatim.
For open-ended searches seek individual matches on the requested service. Keep public constraints.
For a count of distinct options or outcomes, search for the list of all of them and their differences
so the answer can explain what counts. Use the same approach when expanding a previous total.
Respect requests for only a number or for spoiler-free information.
With recalled_chat, copy a contiguous public topic from the latest question alone.
Keep private details out of all public queries."""


async def public_topic(question, generate):
    instructions = ("Select the shortest contiguous text naming the public subject the person explicitly wants "
                    "searched. Copy it verbatim. Return null for a private, missing or ambiguous subject.")
    schema = {"type": "object", "required": ["subject"], "additionalProperties": False,
              "properties": {"subject": {"type": ["string", "null"]}}}
    raw = await generate(model_messages(instructions, {"request": question}, schema=schema), 90)
    subject = json_object(raw or "").get("subject")
    return subject.strip() if isinstance(subject, str) and 0 < len(subject.strip()) <= 420 else None


async def plan_web(context, generate, *, search=None):
    # An ordinary public query can arrive with the routing decision. Use the same
    # validation and dispatch checks. Leave ambiguous inputs to the scoped planner.
    if isinstance(search, str) and 0 < len(search.strip()) <= 420 and not PRIVATE.search(search):
        return validated([{"name": "web", "query": Search(query=search).query}])
    agent = local_agent(direct_generation(generate), PLAN_WEB, [], [
        ToolOutput(News, name="read_news_edition", description="Read dated headlines, optionally filtered by topic."),
        ToolOutput(Search, name="search_public_web", description="Search public pages for factual information."),
    ])
    try:
        result = await agent.run(json.dumps(context, ensure_ascii=False), usage_limits=LIMITS)
    except (UnexpectedModelBehavior, UsageLimitExceeded):
        return Plan((), "model_unavailable")
    choice = result.output
    tool = ({"name": "web", "date": str(choice.day), "query": choice.topic} if isinstance(choice, News)
            else {"name": "web", "query": choice.query})
    if PRIVATE.search(tool["query"]):
        # A generated date or identifier can resemble sensitive data. Try a subject taken
        # solely from the user's request. The existing egress checks still apply at dispatch.
        subject = await public_topic(context["question"], direct_generation(generate))
        if subject and not PRIVATE.search(subject) and literal_web_topic(context["question"], subject):
            tool["query"] = subject
        else:
            return Plan((), clarify=True)
    return validated([tool])
