"""Time synthetic English voice requests against an offline Linux model runtime."""

import argparse
import asyncio
import json
import os
import socket
import sys
import traceback
from collections import defaultdict
from contextlib import contextmanager, redirect_stdout
from pathlib import Path
from statistics import median
from subprocess import CalledProcessError

import httpx

from nex.models import ModelError

QUESTION = "What is two plus two?"


def local_only(event, args):
    if event == "socket.getaddrinfo" or (event == "socket.connect" and args[0].family != socket.AF_UNIX):
        raise OSError("The voice benchmark only uses local Unix sockets")


class Report:
    def __init__(self, output):
        self.output = output
        self.times = defaultdict(list)
        self.failed = 0

    def write(self, **fields):
        print(json.dumps(fields), file=self.output, flush=True)

    @contextmanager
    def trial(self, mode, number):
        samples = self.times[mode]
        result = {}
        try:
            yield result
            samples.append(result["first_audio_s"])
        except (ValueError, RuntimeError, OSError, KeyError, CalledProcessError, ModelError, httpx.HTTPError) as error:
            traceback.print_exc()
            self.failed += 1
            result = {"error": type(error).__name__}
        self.write(mode=mode, trial=number, **result)

    def summary(self):
        for mode, samples in self.times.items():
            self.write(mode=mode, successes=len(samples), median_s=median(samples) if samples else None)
        return int(bool(self.failed))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("assets", "settings", "runtime"):
        parser.add_argument("--" + name, type=Path, required=True)
    parser.add_argument("--trials", type=int, default=5, help="repetitions per case")
    args = parser.parse_args()
    if args.trials < 1:
        parser.error("--trials must be positive")
    for name in ("hosted-model.sock", "model.sock"):
        if not (args.runtime / name).is_socket():
            parser.error(f"Missing Unix socket {name} in --runtime")

    # Set these before the live service and model loaders read their environment.
    os.environ.update(NEX_LIVE_RUNTIME=str(args.runtime), HF_HOME=str(args.assets / "live/hf"),
                      HF_HUB_OFFLINE="1", TRANSFORMERS_OFFLINE="1", ORT_DISABLE_TELEMETRY="1")
    sys.addaudithook(local_only)
    report = Report(sys.stdout)
    with redirect_stdout(sys.stderr):
        from . import recorded
        recorded.run(args, QUESTION, report)
        from . import live
        asyncio.run(live.run(args, QUESTION, report))
    return report.summary()


if __name__ == "__main__":
    sys.exit(main())
