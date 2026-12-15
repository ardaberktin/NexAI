"""Private microphone transport. No archive, standby, Chat or writing tools."""

import asyncio
import base64
import json
import sqlite3
from time import monotonic

from fastapi import WebSocket, WebSocketDisconnect

from ..privacy import check_in_voice, faces, private_voice
from ..privacy.state import AccessDenied
from ..recall_dates import time_zone
from .private_reply import answer
from .reply_audio import ReplyAudio
from .turn_audio import TurnAudio
from .voice_profiles import MATCH_THRESHOLD

PRESENCE_TIMEOUT = 3.0
CHECK_IN_SILENCE = 10.0


class ConversationSpeaker:
    """Temporary continuity only. Never persist a voiceprint or assign an identity."""

    def __init__(self):
        self.first = None

    def same(self, sample):
        if self.first is None:
            self.first = sample
            return True
        return self.first.shape == sample.shape and float(self.first @ sample) >= MATCH_THRESHOLD


def accepts_audio(settings, voices, audio, speaker=None):
    if settings["voice"] and voices.identify(audio) != "recognized":
        return False
    if settings["speakers"] and not settings["voice"]:
        # The existing voice extractor rejects overlapping speakers, media and
        # insufficient samples. Also check for a change between separate turns.
        vector = voices.vector(audio)
        return vector is not None and (speaker is None or speaker.same(vector))
    return True


async def accepts_presence(settings, store, data):
    if type(data.get("locked")) is not bool or (data["locked"] and not settings["locked"]):
        return False
    if settings["headphones"] and data.get("headphones") is not True:
        return False
    if settings["people"] or settings["face"]:
        jpeg = base64.b64decode(data.get("jpeg", ""), validate=True)
        if not jpeg:
            return False
        seen = await asyncio.to_thread(faces.check, store, jpeg, identify=settings["face"])
        if settings["people"] and seen["count"] != 1:
            return False
        if settings["face"] and not seen["recognized"]:
            return False
    return True


class PrivateSession:
    def __init__(self, ws, state, grant, language, zone):
        self.ws, self.state, self.grant = ws, state, grant
        self.language, self.zone = language, zone
        self.dialogue = state.dialogue
        self.listener = state.speech.listen(language)
        self.input = TurnAudio(self.listener, self.started, self.finished, None)
        self.history = []
        self.speaker = ConversationSpeaker()
        self.pending = None
        self.expires = 0
        self.suspended = False
        self.ever_ready = False
        self.sending = asyncio.Lock()
        self.receiving = asyncio.Lock()
        self.must_stop = False
        self.check_in = isinstance(grant, check_in_voice.CheckInGrant)
        self.idle_until = None

    async def event(self, kind):
        async with self.sending:
            await self.ws.send_json({"kind": kind})

    async def interrupt(self):
        if self.pending:
            self.pending.cancel()
            await asyncio.gather(self.pending, return_exceptions=True)
            self.pending = None

    async def pause(self):
        self.expires = 0
        await self.interrupt()
        if self.check_in and self.ever_ready:
            raise AccessDenied("Private check-in ended.")
        if self.ever_ready and not self.grant.settings["resume"]:
            raise AccessDenied("Resume manually.")
        if not self.suspended:
            self.suspended = True
            await self.event("paused")
            async with self.receiving:
                # Forget the partial turn and any buffered microphone samples at this boundary.
                self.listener.smart.clear()
                self.listener.stream = None
                self.listener.retry_audio = None
                self.input = TurnAudio(self.listener, self.started, self.finished, None)

    async def started(self, identifier, start):
        # Any new speech immediately ends audible private playback.
        self.idle_until = None
        await self.interrupt()
        await self.event("turn")

    async def finished(self, identifier, started, end, audio, tentative):
        if self.check_in:
            self.idle_until = monotonic() + CHECK_IN_SILENCE
        if monotonic() >= self.expires or not tentative.strip():
            await self.event("unrecognized")
            return
        self.pending = asyncio.create_task(self.respond(started, bytes(audio), tentative.strip()))

    async def respond(self, started, audio, text):
        self.dialogue.enter()
        try:
            if not await asyncio.to_thread(accepts_audio, self.grant.settings, self.state.voices, audio,
                                           self.speaker):
                self.must_stop = not self.grant.settings["resume"]
                await self.event("locked" if self.must_stop else "unverified")
                return
            await asyncio.to_thread(self.grant.check, interaction=True)
            await self.event("thinking")
            reply = await answer(self.dialogue, text, self.history, self.language, self.zone, started)
            if reply:
                result, language = reply
                output = ReplyAudio(self.state.speech, self.send_audio)
                output.enqueue(result, language)
                output.finish()
                await output.play()
                self.history = [*self.history[-5:], {"request": text, "response": result}]
            await self.event("listening")
        except AccessDenied:
            self.must_stop = True
            await self.event("locked")
        except (ValueError, RuntimeError, OSError, sqlite3.Error):
            await self.event("unavailable")
        finally:
            if self.check_in and self.idle_until is not None:
                self.idle_until = monotonic() + CHECK_IN_SILENCE
            self.dialogue.leave()

    async def send_audio(self, chunk):
        await asyncio.to_thread(self.grant.check)
        if monotonic() >= self.expires:
            raise AccessDenied("Presence expired.")
        async with self.sending:
            await self.ws.send_bytes(chunk)

    async def monitor(self):
        while True:
            await asyncio.sleep(0.4)
            if self.must_stop:
                raise AccessDenied("Manual resume required.")
            await asyncio.to_thread(self.grant.check)
            if self.idle_until is not None and monotonic() >= self.idle_until and (
                    not self.pending or self.pending.done()):
                await self.event("check_in_ended")
                return
            if monotonic() >= self.expires:
                await self.pause()

    async def listen(self):
        while True:
            packet = await asyncio.wait_for(self.ws.receive(), 10)
            if packet["type"] == "websocket.disconnect":
                return
            raw = packet.get("bytes")
            if raw is not None:
                async with self.receiving:
                    ready = not self.check_in or self.grant.playback_finished
                    if ready and not self.must_stop and monotonic() < self.expires:
                        await self.input.receive(raw)
                continue
            await self.control(json.loads(packet["text"]))

    async def control(self, control):
        if self.check_in and control == {"kind": "check_in_finished"} and not self.grant.playback_finished:
            if monotonic() >= self.expires:
                raise AccessDenied("Check-in presence expired.")
            self.grant.playback_finished = True
            # Add only the actual, fully spoken greeting. There was no preceding user turn.
            self.history.append({"response": self.grant.opening})
            self.idle_until = monotonic() + CHECK_IN_SILENCE
            return
        if not isinstance(control, dict) or control.get("kind") != "presence":
            raise ValueError("Expected a private presence event.")
        if self.check_in:
            if control.get("locked") is not False:
                raise AccessDenied("Private check-in locked.")
            if self.idle_until is not None and control.get("speaking") is True:
                self.idle_until = monotonic() + CHECK_IN_SILENCE
        sample = monotonic()
        if not await accepts_presence(self.grant.settings, self.dialogue.memory, control):
            await self.pause()
        elif monotonic() < sample + PRESENCE_TIMEOUT:
            self.expires = sample + PRESENCE_TIMEOUT
            if self.suspended or not self.ever_ready:
                self.suspended = False
                self.ever_ready = True
                await self.event("listening")

    async def run(self):
        tasks = []
        try:
            await self.listener.prime_vad()
            await self.event("private_ready")
            tasks = [asyncio.create_task(self.listen()), asyncio.create_task(self.monitor())]
            done, _ = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
            for task in done:
                await task
        finally:
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
            await self.interrupt()
            self.history.clear()
            self.speaker.first = None
            await self.listener.smart.cleanup()
            await self.listener.vad.cleanup()


def install_private_voice(app):
    @app.websocket("/v2/private-live")
    async def private_live(ws: WebSocket):
        state, client = ws.scope.get("nex.workspace"), ws.scope.get("nex.client")
        if not client or client.role not in ("iphone", "mac") or state.active.locked():
            await ws.close(code=1008)
            return
        async with state.active:
            await ws.accept()
            grant = None
            try:
                start = await asyncio.wait_for(ws.receive_json(), 5)
                language = start.get("language")
                if language not in ("auto", "en", "tr"):
                    raise ValueError("Unsupported language")
                zone = time_zone(start.get("zone", "UTC"))
                memory = state.dialogue.memory
                if "check_in_ticket" in start:
                    grant = await asyncio.to_thread(check_in_voice.begin, memory, client, start["check_in_ticket"])
                else:
                    grant = await asyncio.to_thread(private_voice.begin, memory.privacy, client, start.get("ticket"))
                if grant.settings["face"] or grant.settings["people"]:
                    status = await asyncio.to_thread(faces.status, memory)
                    if not status["available"] or (grant.settings["face"] and not status["enrolled"]):
                        await ws.send_json({"kind": "face_unavailable"})
                        return
                if (grant.settings["voice"] or grant.settings["speakers"]) and state.voices.room is None:
                    await ws.send_json({"kind": "speaker_unavailable"})
                    return
                state.private_voice_active = True
                await PrivateSession(ws, state, grant, language, zone).run()
            except WebSocketDisconnect:
                return
            except (AccessDenied, ValueError, TypeError, AttributeError, KeyError, TimeoutError):
                await ws.close(code=1008)
            finally:
                state.private_voice_active = False
                if grant:
                    await asyncio.to_thread(grant.close)
