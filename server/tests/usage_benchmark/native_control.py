"""Compare a minimal native loop with the library using the production tools, schemas and validators."""

import argparse
import asyncio
import json
from contextlib import ExitStack, contextmanager
from inspect import isawaitable
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from pydantic import ValidationError
from pydantic_ai import ModelRetry, UnexpectedModelBehavior

from nex.conversation.local_agent import local_agent
from nex.model_context import ModelMessages

from .fixtures import restrict_io
from .rig.run import run

SCOPES = ("activity_planning", "agenda_planning", "check_in_request", "clock_planning", "mail_planning",
          "mail_reminder", "one_time_reminder", "reminder_authorization", "weather_planning", "web_planning")


class SchemaCaptured(Exception):
    """Stop the library's schema preparation before any call to the model or a tool."""


class NativeControl:
    def __init__(self, generate, instructions, tools, output_type, *, retries=1):
        self.generate, self.instructions = generate, instructions
        self.functions = {tool.name: tool for tool in tools}
        self.results = {tool.name: tool.output for tool in output_type}
        self.validators = []
        self.retries = retries

        async def capture(messages, _limit):
            self.definitions = messages.tools
            raise SchemaCaptured

        self.schema_source = local_agent(capture, instructions, tools, output_type, retries=retries)

    def output_validator(self, validator):
        self.validators.append(validator)
        return validator

    async def run(self, question, *, usage_limits):
        try:
            await self.schema_source.run(question, usage_limits=usage_limits)
        except SchemaCaptured:
            pass
        messages = [{"role": "system", "content": self.instructions}, {"role": "user", "content": question}]
        executed = errors = 0
        for _ in range(usage_limits.request_limit):
            raw = await self.generate(ModelMessages(messages, tools=self.definitions, direct=True), 320)
            try:
                response = json.loads(raw)
                calls = response["tool_calls"]
                if not calls:
                    raise ValueError
            except (KeyError, TypeError, ValueError) as exc:
                raise UnexpectedModelBehavior("The local endpoint did not issue a native call.") from exc
            messages.append({"role": "assistant", "content": response.get("content") or "", "tool_calls": calls})
            for call in calls:
                name = call["function"]["name"]
                try:
                    args = call["function"]["arguments"]
                    args = json.loads(args) if isinstance(args, str) else args
                    if name in self.results:
                        result = self.results[name].model_validate(args)
                        for validate in self.validators:
                            result = await validate(result)
                        return SimpleNamespace(output=result)
                    if name not in self.functions or executed >= usage_limits.tool_calls_limit:
                        raise UnexpectedModelBehavior("Unknown function or function-call limit reached.")
                    tool = self.functions[name]
                    kwargs = tool.function_schema.validator.validate_python(args)
                    executed += 1
                    value = tool.function(**kwargs)
                    result = await value if isawaitable(value) else value
                    feedback = json.dumps(result, ensure_ascii=False)
                except (ModelRetry, ValidationError, ValueError) as exc:
                    errors += 1
                    if errors > self.retries:
                        raise UnexpectedModelBehavior("Native validation retry limit reached.") from exc
                    feedback = str(exc)[:1200]
                messages.append({"role": "tool", "tool_call_id": call["id"], "content": feedback})
        raise UnexpectedModelBehavior("Native request limit reached.")


@contextmanager
def native_loop():
    with ExitStack() as stack:
        for module in SCOPES:
            stack.enter_context(patch(f"nex.conversation.{module}.local_agent", NativeControl))
        yield


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--socket", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--case", required=True, action="append")
    args = parser.parse_args()
    args.phase = "interactive"
    restrict_io(args.socket.resolve())
    with native_loop():
        asyncio.run(run(args))
