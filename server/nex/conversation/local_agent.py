"""Pydantic AI function tools over Nex's existing local, context-budgeted model transport."""

import json

from pydantic_ai import Agent, UnexpectedModelBehavior, UsageLimits
from pydantic_ai.messages import (
    ModelRequest,
    ModelResponse,
    RetryPromptPart,
    SystemPromptPart,
    TextPart,
    ToolCallPart,
    ToolReturnPart,
    UserPromptPart,
)
from pydantic_ai.models.function import FunctionModel

from ..goal_writing import model_messages
from ..model_context import ModelMessages


def chat_messages(history):
    """Encode the text and tool parts used by Nex. Keep tool responses paired with the model's call ID."""
    messages = []
    for message in history:
        if isinstance(message, ModelRequest):
            for part in message.parts:
                if isinstance(part, (SystemPromptPart, UserPromptPart)):
                    role = "system" if isinstance(part, SystemPromptPart) else "user"
                    messages.append({"role": role, "content": part.content})
                elif isinstance(part, ToolReturnPart):
                    messages.append({"role": "tool", "tool_call_id": part.tool_call_id, "content": part.model_response_str()})
                elif isinstance(part, RetryPromptPart):
                    reply = {"role": "user", "content": part.model_response()}
                    if part.tool_name:
                        reply.update(role="tool", tool_call_id=part.tool_call_id)
                    messages.append(reply)
        else:
            calls = [{"id": part.tool_call_id, "type": "function",
                      "function": {"name": part.tool_name, "arguments": part.args_as_json_str()}}
                     for part in message.parts if isinstance(part, ToolCallPart)]
            reply = {"role": "assistant", "content": message.text or ""}
            if calls:
                reply["tool_calls"] = calls
            messages.append(reply)
    return messages


def native_response(raw):
    try:
        message = json.loads(raw)
    except (ValueError, TypeError):
        return None
    if not isinstance(message, dict) or not message.get("tool_calls"):
        return None
    parts = [TextPart(message["content"])] if isinstance(message.get("content"), str) and message["content"] else []
    try:
        for call in message["tool_calls"]:
            function = call["function"]
            if (not isinstance(call["id"], str) or not call["id"] or not isinstance(function["name"], str)
                    or not isinstance(function["arguments"], (dict, str))):
                raise ValueError
            parts.append(ToolCallPart(function["name"], function["arguments"], call["id"]))
    except (ValueError, TypeError, KeyError) as exc:
        raise UnexpectedModelBehavior("The local model returned an invalid native tool call.") from exc
    return ModelResponse(parts=parts)


async def text_tool_response(generate, instructions, history, definitions):
    # Older local relays only return message.content. Pydantic still validates and dispatches the selected tool.
    names = [entry["function"]["name"] for entry in definitions]
    schema = {"type": "object", "additionalProperties": False, "required": ["name", "arguments"],
              "properties": {"name": {"enum": names}, "arguments": {"type": "object"}}}
    task = instructions + "\nSelect the next function and its arguments as JSON. Use its declared parameter schema."
    payload = {"conversation": [item for item in history if item["role"] != "system"], "functions": definitions}
    try:
        call = json.loads(await generate(model_messages(task, payload, schema=schema), 320))
        if call["name"] not in names or not isinstance(call["arguments"], dict):
            raise ValueError
        return ModelResponse(parts=[ToolCallPart(call["name"], call["arguments"])])
    except (ValueError, TypeError, KeyError) as exc:
        raise UnexpectedModelBehavior("The local model returned an invalid structured tool choice.") from exc


def local_agent(generate, instructions, tools, output_type, *, retries=1):
    native = True

    async def complete(history, info):
        nonlocal native
        definitions = [{"type": "function", "function": {"name": tool.name, "description": tool.description or "",
                                                         "parameters": tool.parameters_json_schema}}
                       for tool in (*info.function_tools, *info.output_tools)]
        messages = chat_messages(history)
        if native:
            raw = await generate(ModelMessages(messages, tools=definitions, direct=True), 320)
            if response := native_response(raw):
                return response
            native = False
        return await text_tool_response(generate, instructions, messages, definitions)

    agent = Agent(FunctionModel(complete, model_name="nex-local"), system_prompt=instructions,
                  tools=tools, output_type=output_type, retries=retries)
    # Private tool inputs and results must stay local even if the host enabled global tracing.
    agent.instrument = False
    return agent


LIMITS = UsageLimits(request_limit=4, tool_calls_limit=3)
