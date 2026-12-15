"""Measure from claiming an uploaded recording through the first playable WAV."""

import io
import json
import subprocess
import wave
from datetime import UTC, datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic
from uuid import uuid4

import numpy as np

from nex.assistant import Assistant
from nex.live import OUTPUT_RATE
from nex.live.english_voice import EnglishVoice
from nex.models import Engines
from nex.recall_dates import time_key
from nex.settings import Settings
from nex.store import Store
from nex.worker import Worker


def record(store, ffmpeg, samples):
    # 160 ms lead-in and 500 ms trailing silence, mono float32 at 24 kHz.
    raw = bytes(15360) + np.asarray(samples, dtype="<f4").tobytes() + bytes(48000)
    audio = store.root / "question.m4a"
    subprocess.run([ffmpeg, "-hide_banner", "-loglevel", "error", "-f", "f32le",
                    "-ar", str(OUTPUT_RATE), "-ac", "1", "-i", "-", "-c:a", "aac", str(audio)],
                   input=raw, check=True)
    key = str(uuid4())
    store.save_recording(key, "mac", time_key(datetime.now(UTC)), len(raw) / (4 * OUTPUT_RATE),
                         "voice", False, "en", audio.read_bytes(), live_thinking_mode="off")
    return key


def measure(worker, key, result):
    # The HTTP voice stream calls the same renderer on its first speech event.
    def publish(identifier, text, language):
        if identifier != key or "first_audio_s" in result:
            return
        result["first_text_s"] = round(monotonic() - start, 4)
        audio = worker.engines.synthesize(text.strip(), language)
        elapsed = monotonic() - start
        if not audio:
            raise ValueError("Missing Piper recording")
        try:
            with wave.open(io.BytesIO(audio), "rb") as wav:
                if not wav.readframes(1):
                    raise ValueError("Empty Piper recording")
        except (wave.Error, EOFError) as error:
            raise ValueError("Invalid Piper recording") from error
        result["first_audio_s"] = round(elapsed, 4)

    worker.voice_streams.publish = publish
    start = monotonic()
    worker.process(worker.claim(voice=True))
    reply = worker.store.recording(key)["reply"]
    if not reply or not reply["text"] or "first_audio_s" not in result:
        raise ValueError("No completed spoken recording reply")
    result["engine"] = reply["engine"]


def run(args, question, report):
    config = json.loads(args.settings.read_text())
    voice = EnglishVoice(args.assets / "live/kokoro-en-v0_19")
    with TemporaryDirectory() as directory:
        root = Path(directory)
        settings = Settings(root)
        settings.assets = args.assets.resolve()
        keys = ("ffmpeg", "piper", "whisper_cli", "whisper_model", "voice_en", "threads")
        settings.update({key: config[key] for key in keys if key in config})
        (root / "live-model").touch()
        engines = Engines(settings, root / "engine", allow_mac=False, live_socket=args.runtime / "hosted-model.sock")
        try:
            engines.piper.warm(settings.read())
            for number in range(1, args.trials + 1):
                with report.trial("recorded", number) as result:
                    store = Store(root / str(number), 0, 2**22)
                    worker = Worker(store, engines, Assistant(store, engines, settings), settings)
                    key = record(store, settings.resolve(config["ffmpeg"]), voice.generate(question))
                    measure(worker, key, result)
        finally:
            engines.piper.close()
            engines.stop()
