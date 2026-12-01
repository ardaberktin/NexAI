"""Render local speech for authenticated read-aloud and recorder-safe Watch replies."""

import asyncio
import io
import logging
from time import monotonic
from typing import Literal
from uuid import UUID

import numpy as np
import soundfile as sf
from fastapi import HTTPException, Request, Response
from pydantic import BaseModel, Field, ValidationError

from ..http_api import safe_voice_reply
from ..privacy.voice import voice_reply_text
from ..voice_stream import SpeechChunks
from . import OUTPUT_RATE
from .access import workspace_for

MAX_SECONDS = 120
MAX_TEXT = 1800
MAX_REQUEST_BYTES = 24_000


class ReadAloud(BaseModel):
    text: str = Field(min_length=1, max_length=MAX_TEXT)
    language: Literal["en", "tr"]


async def read_aloud_input(request):
    body = bytearray()
    async for chunk in request.stream():
        if len(body) + len(chunk) > MAX_REQUEST_BYTES:
            raise HTTPException(413)
        body.extend(chunk)
    try:
        value = ReadAloud.model_validate_json(body)
    except ValidationError:
        raise HTTPException(422, "Invalid read-aloud text or language.") from None
    if not value.text.strip():
        raise HTTPException(422, "Read-aloud text is empty.")
    return value


def render_reply(speech, text, language):
    output = io.BytesIO()
    frames = 0
    with sf.SoundFile(output, mode="w", samplerate=OUTPUT_RATE, channels=1, format="MP3") as clip:
        def write(sentence, language):
            nonlocal frames
            for pcm in speech.speak(sentence.strip(), language):
                samples = np.frombuffer(pcm, dtype="<i2")
                frames += len(samples)
                if frames > OUTPUT_RATE * MAX_SECONDS:
                    raise ValueError("Reply exceeds the audio limit.")
                clip.write(samples)

        chunks = SpeechChunks(write)
        chunks.add(text, language)
        chunks.flush(language, final=True)
        if not frames:
            raise ValueError("Voice produced no sound.")
    return output.getvalue()


def install_reply_voice(app, authenticate):
    slot = asyncio.Lock()

    async def render(request, text, language):
        if slot.locked():
            raise HTTPException(429)
        async with slot:
            started = monotonic()
            try:
                audio = await asyncio.to_thread(render_reply, workspace_for(request).speech, text, language)
            except (RuntimeError, ValueError, OSError) as exc:
                raise HTTPException(503, "Nex voice is unavailable.") from exc
        logging.getLogger("uvicorn.error").info("Reply voice rendered: bytes=%d seconds=%.2f",
                                               len(audio), monotonic() - started)
        return Response(audio, media_type="audio/mpeg", headers={"Cache-Control": "no-store"})

    @app.post("/v2/speech")
    async def read_aloud(request: Request):
        device = authenticate(request)
        if not device:
            raise HTTPException(401)
        if device not in {"mac", "iphone"}:
            raise HTTPException(403)
        value = await read_aloud_input(request)
        return await render(request, value.text, value.language)

    @app.get("/v2/watch/recordings/{identifier}/voice")
    async def watch_reply_voice(identifier: UUID, request: Request):
        if authenticate(request) != "iphone":
            raise HTTPException(403)
        state = workspace_for(request)
        row = await asyncio.to_thread(state.dialogue.memory.recording, str(identifier))
        if not row or row["device"] != "watch" or row["mode"] != "voice" or row["state"] != "ready":
            raise HTTPException(404)
        reply = row["reply"]
        if not safe_voice_reply(reply) or not (text := voice_reply_text(reply)):
            raise HTTPException(404)
        if len(text) > MAX_TEXT or reply.get("language") not in {"en", "tr"}:
            raise HTTPException(422)
        return await render(request, text, reply["language"])
