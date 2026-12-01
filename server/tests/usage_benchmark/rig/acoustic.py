"""Render known utterances on macOS, then measure the deployed speech engines on Linux."""

import argparse
import asyncio
import hashlib
import json
import re
import subprocess
import tempfile
import wave
from pathlib import Path
from time import monotonic

from ..scorecard import matrix


def prompts():
    return [row for row in matrix() if row["prompt"] and set(row["surfaces"].split()) & {"live", "recorded"}
            and not (row["case"] == "recorded-recovery" and row["turn"] == "2")]


def render(folder):
    folder.mkdir(parents=True, exist_ok=True)
    for row in prompts():
        name = row["case"] + "-" + row["turn"]
        language = "tr" if name == "dialogue-language-1" else "en"
        voice = "Yelda" if language == "tr" else "Samantha"
        subprocess.run(["/usr/bin/say", "-v", voice, "-r", "165", "--file-format=WAVE",
                        "--data-format=LEI16@16000", "-o", str(folder / (name + ".wav")), row["prompt"]], check=True)


def render_local(folder, assets):
    """Write short, reproducible-input WAVs with the same English and Turkish voices used by Live."""
    import numpy as np

    from nex.live.speech import INPUT_RATE, OUTPUT_RATE, Speech

    folder.mkdir(parents=True, exist_ok=True)
    speech = Speech(assets / "live")
    for row in prompts():
        name = row["case"] + "-" + row["turn"]
        language = "tr" if name == "dialogue-language-1" else "en"
        pcm = b"".join(speech.speak(row["prompt"], language))
        samples = np.frombuffer(pcm, dtype="<i2").astype(np.float32)
        positions = np.arange(0, len(samples) - 1, OUTPUT_RATE / INPUT_RATE)
        resampled = np.interp(positions, np.arange(len(samples)), samples)
        with wave.open(str(folder / (name + ".wav")), "wb") as output:
            output.setparams((1, 2, INPUT_RATE, 0, "NONE", "not compressed"))
            output.writeframes(np.clip(np.rint(resampled), -32768, 32767).astype("<i2").tobytes())


def tokens(s):
    return re.findall(r"[^\W_]+", s.casefold())


def edits(a, b):
    previous = list(range(len(b) + 1))
    for i, x in enumerate(a, start=1):
        current = [i]
        for j, y in enumerate(b, start=1):
            current.append(min(previous[j] + 1, current[-1] + 1, previous[j-1] + (x != y)))
        previous = current
    return previous[-1]


async def recognize(folder, assets, output):
    from nex.live.speech import Speech
    from nex.live.verify import Verifier

    speech = Speech(assets / "live")
    with tempfile.TemporaryDirectory() as scratch, output.open("x") as observations:
        verifier = Verifier(assets, Path(scratch))
        for row in prompts():
            key = row["case"] + "-" + row["turn"]
            with wave.open(str(folder / (key + ".wav"))) as audio:
                assert (audio.getnchannels(), audio.getframerate(), audio.getsampwidth()) == (1, 16000, 2)
                raw = audio.readframes(audio.getnframes())
            if not raw or not any(raw):
                raise ValueError("Empty or silent synthetic clip: " + key)
            started = monotonic()
            fast = speech.transcribe_candidate(raw, "auto")
            value = await verifier.check(raw, "auto", fast)
            result = {"case": row["case"], "turn": row["turn"], "prompt": row["prompt"], "candidate": fast,
                      "transcript": value, "ms": round((monotonic() - started) * 1000), "samples": len(raw)//2,
                      "sha256": hashlib.sha256(raw).hexdigest(), "reference_words": len(tokens(row["prompt"])),
                      "word_edits": edits(tokens(row["prompt"]), tokens(value))}
            print(json.dumps(result, ensure_ascii=False), file=observations, flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("operation", choices=("render", "render-local", "recognize"))
    parser.add_argument("folder", type=Path)
    parser.add_argument("--assets", type=Path)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    if args.operation == "render":
        render(args.folder)
    elif args.operation == "render-local":
        if not args.assets:
            parser.error("Local synthesis needs staged Live speech assets")
        render_local(args.folder, args.assets)
    else:
        if not args.assets or not args.output:
            parser.error("Recognition needs installed speech assets and a new evidence path")
        asyncio.run(recognize(args.folder, args.assets, args.output))


if __name__ == "__main__":
    main()
