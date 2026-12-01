"""Run the sandbox rows on Linux with the production bubblewrap commands."""

import argparse
import asyncio
import socket
import sys
import tempfile
from contextlib import ExitStack
from dataclasses import asdict
from pathlib import Path
from unittest.mock import patch

from nex.coding.sandbox import run_python, sandbox_command
from nex.skills_sandbox import persistent_sandbox_command, run_persistent_python

from .providers import Sources
from .run import run

CASES = ["python-result", "python-paste", "skill-approved", "skill-unapproved"]


def guard(model, root):
    def validate(event, args):
        if event == "socket.connect" and (args[0].family != socket.AF_UNIX or args[1] != str(model)):
            raise PermissionError("Only the model socket is permitted")
        if event in {"socket.getaddrinfo", "os.system", "os.posix_spawn"}:
            raise PermissionError("No network or other subprocesses in the evaluation")
        if event == "subprocess.Popen":
            binary, command, _cwd, env = args
            if binary != "/usr/bin/bwrap" or env != {}:
                raise PermissionError("Only the Nex Python sandbox may run")
            if tuple(command) == sandbox_command():
                return
            work = Path(command[command.index("--bind") + 1]).resolve()
            if not work.is_relative_to(root) or work.name != "sandbox_files":
                raise PermissionError("Skill must run in the disposable workspace")
            inputs = command[command.index("NEX_SKILL_INPUT") + 1]
            if tuple(command) != persistent_sandbox_command(work, input_json=inputs):
                raise PermissionError("Unexpected skill sandbox command")
    sys.addaudithook(validate)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--socket", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--case", action="append", choices=CASES)
    args = parser.parse_args()
    args.socket = args.socket.resolve()
    args.case, args.phase = args.case or CASES, "interactive"
    installed = Sources.installed
    def traced(sources):
        stack = ExitStack()
        stack.enter_context(installed(sources))
        async def python(code):
            result = await run_python(code)
            sources.ledger.append({"executed": code, "sandbox": asdict(result)})
            return result
        async def skill(root, code, **options):
            result = await run_persistent_python(root, code, **options)
            sources.ledger.append({"skill_input": options.get("input_data"), "sandbox": asdict(result)})
            return result
        stack.enter_context(patch("nex.coding.answers.run_python", python))
        stack.enter_context(patch("nex.skills_sandbox.run_persistent_python", skill))
        return stack
    with tempfile.TemporaryDirectory(prefix="nex-linux-rig-") as scratch:
        tempfile.tempdir = scratch
        guard(args.socket, Path(scratch))
        with patch.object(Sources, "installed", traced):
            asyncio.run(run(args))


if __name__ == "__main__":
    main()
