"""A bounded duplex conversation and its relationship to archived turns."""

import asyncio
import logging
import sqlite3
from datetime import UTC, datetime
from time import monotonic
from uuid import uuid4

import httpx

from ..conversation_history import MAX_EXCHANGES, prompt_history, time_key
from ..conversation_intent import check_earlier_audio, earlier_question
from ..conversation_recall import last_recall
from ..model_context import validated_thinking_mode
from ..privacy.failed_routing import save_unrouted
from ..transcription import has_spoken_text
from ..voice_chime import CHIME_PCM
from ..wake import next_wake_body, spoken_wake_body
from . import CHECK_IN_FOLLOW_UP_SECONDS, CHECK_IN_REPLY_SECONDS, OUTPUT_RATE
from .attention import confirm_wake_transcript, possible_request
from .chat_writer import live_answer
from .control import control_payload
from .device_clock import DeviceClockTurn
from .dialogue import Turn, reply
from .pickup_preview import PickupPreview
from .playback_echo import PlaybackEcho
from .reply_audio import ReplyAudio
from .turn_audio import TurnAudio
from .weather_location import WeatherLocationTurn

LOG = logging.getLogger(__name__)


class Session:
    def __init__(self, ws, device, language, zone, wake, speech, dialogue, verifier,
                 *, journal=None, archive_progress=False, gate=None, local_chime=False, opening_chimed=False,
                 thinking_mode="off", early_pickup=False, playback_pause=False, check_in=None):
        self.ws, self.device, self.language, self.zone = ws, device, language, zone
        self.thinking_mode = validated_thinking_mode(thinking_mode)
        self.turn_thinking_mode = self.thinking_mode
        self.wake, self.speech, self.dialogue = wake, speech, dialogue
        self.listening = speech.listen(language)
        self.verifier = verifier
        self.voices = None
        self.weather_location_supported = False
        self.weather_location = None
        self.clock_supported = False
        self.device_clock = None
        self.journal = journal
        self.check_in = check_in
        self.echo = PlaybackEcho(check_in.gate.invitation if check_in else None)
        self.gate = gate = check_in.gate if check_in else gate
        self.local_chime = local_chime
        self.opening_chimed = opening_chimed
        self.chimed_turn = None
        self.candidate_start = None
        self.preview_id = None
        self.preview = None
        if gate and local_chime and early_pickup:
            self.preview = PickupPreview(dialogue, self.preview_context, self.preview_cue)
        attention = getattr(gate, "attention", None)
        self.input = TurnAudio(self.listening, self.start_turn, self.finish_turn,
                               self.progress if archive_progress else None,
                               room_for_turn=(lambda: attention.room) if attention else None,
                               on_partial=self.preview.consider if self.preview else None,
                               on_sustained=self.pause_reply if playback_pause else None,
                               on_words=self.chime_for_words if local_chime and gate is None else None)
        self.playback = None
        self.speech_finished = False
        self.history = []
        self.sending = asyncio.Lock()
        self.closed = False
        self.last_turn = monotonic()
        self.audible_until = self.last_turn
        self.paused_at = None
        self.output_ready = asyncio.Event()
        self.output_ready.set()

    def responding(self):
        return not self.speech_finished and self.playback is not None and not self.playback.done()

    def timed_out(self):
        delay = 45
        if self.check_in:
            delay = 0.5 if self.check_in.ending else (
                CHECK_IN_FOLLOW_UP_SECONDS if self.history else CHECK_IN_REPLY_SECONDS
            )
        return (not self.input.turn_id and not self.responding()
                and monotonic() - max(self.last_turn, self.audible_until) > delay)

    async def receive_audio(self, audio):
        if self.check_in and (not self.check_in.started or self.check_in.ending):
            # Keep the archive sample clock running. Speech before the invitation
            # or after a decline must never be treated as an answer.
            await self.input.receive(audio, archive_only=True)
            if self.playback is None and not self.check_in.ending:
                self.playback = asyncio.create_task(self.check_in.open(self))
            return
        await self.input.receive(audio)

    async def event(self, kind, **data):
        async with self.sending:
            await self.ws.send_json({"kind": kind, **data})

    async def progress(self, end):
        await self.event("progress", end=end)

    def preview_context(self, identifier):
        if self.preview_id == identifier:
            return self.gate.recent, prompt_history(self.history[-4:])
        return None

    async def preview_cue(self, identifier):
        if self.input.turn_id == self.preview_id == identifier:
            self.chimed_turn = identifier
            await self.event("pickup_chime", id=identifier)

    async def start_turn(self, identifier, start):
        self.turn_thinking_mode = self.thinking_mode
        now = monotonic()
        overlap = self.echo.begin(now, self.audible_until)
        # An interruption must still be verified before it can affect a pending or audible reply.
        if self.preview and not overlap and not self.responding() and now >= self.audible_until:
            self.preview_id = identifier
        # VAD activity alone cannot replace a question that Nex is answering.
        if self.gate or overlap or self.responding() or now < self.audible_until:
            self.candidate_start = start
            return
        await self.accept_turn(identifier, start)

    async def accept_turn(self, identifier, start):
        self.last_turn = monotonic()
        await self.interrupt()
        self.dialogue.enter()
        await self.event("turn", id=identifier, start=start)

    async def pause_reply(self, partial):
        # This is reversible. Do not publish a turn or cancel inference on acoustic evidence.
        if self.candidate_start is None or not self.playback or self.paused_at is not None:
            return True
        if not self.responding() and monotonic() >= self.audible_until:
            return True
        if self.echo.defer_pause(partial):
            return False
        self.paused_at = monotonic()
        self.output_ready.clear()
        await self.event("pause_audio")
        return True

    async def resume_reply(self):
        if self.paused_at is None:
            return
        await self.event("resume_audio")
        self.audible_until = monotonic() + max(0, self.audible_until - self.paused_at)
        self.paused_at = None
        self.output_ready.set()

    async def finish_turn(self, identifier, started, end, audio, tentative):
        if self.preview:
            self.preview_id = None
            await self.preview.reset()
        candidate_start, self.candidate_start = self.candidate_start, None
        text = await self.verifier.check(audio, self.language, tentative)
        if self.echo.finish(text):
            text = transcript = ""
        elif self.check_in:
            text = transcript = await self.check_in.resolve(self, text, audio)
        else:
            if self.gate:
                text = await self.gate.resolve(text, audio, self.input.context, self.language,
                                               history=self.history[-4:], room_check=self.input.room_check)
            text, transcript = await self.wake_transcript(text, audio)
        if candidate_start is not None:
            if not has_spoken_text(text):
                await self.resume_reply()
                await self.progress(end)
                return
            await self.accept_turn(identifier, candidate_start)
        if text and not self.check_in:
            await self.chime(identifier)
            self.opening_chimed = False
            if check_earlier_audio(text) and last_recall(self.history):
                alternative = await self.verifier.recover(audio, self.language)
                if earlier_question(alternative):
                    text = transcript = alternative
        await asyncio.to_thread(self.dialogue.memory.save_result, identifier, self.device, transcript=transcript)
        await self.event("turn_end", id=identifier, end=end, transcript=text)
        if not text:
            self.dialogue.leave()
            if self.wake:
                await self.event("not_addressed")
            return
        self.wake = False
        turn = Turn(identifier, self.device, text, self.language, self.zone, started, self.journal,
                    thinking_mode=self.turn_thinking_mode)
        self.start_reply(turn, audio)

    async def wake_transcript(self, text, audio):
        if self.wake:
            text = await confirm_wake_transcript(self.verifier, audio, self.language, text)
        transcript = text
        while (body := spoken_wake_body(text)) is not None:
            text = body
        alternate = next_wake_body(text)
        if self.wake and (alternate == "" or (alternate and possible_request(alternate, allow_question_mark_only=False))):
            text = alternate
        return text, transcript

    async def begin_with_question(self, text, *, audio=None):
        # The opening is already in the ambient journal. Only accepted followups enter the live archive.
        self.input.on_words = None
        identifier = str(uuid4())
        self.last_turn = monotonic()
        self.dialogue.enter()
        await self.event("turn", id=identifier)
        await self.chime(identifier)
        self.opening_chimed = False
        await self.event("turn_end", id=identifier, transcript=text)
        turn = Turn(identifier, self.device, text, self.language, self.zone, datetime.now(UTC), archived=False,
                    thinking_mode=self.thinking_mode)
        self.start_reply(turn, audio)

    async def chime_for_words(self, identifier):
        if self.candidate_start is None:
            await self.chime(identifier)

    async def chime(self, identifier):
        if self.opening_chimed or self.chimed_turn == identifier:
            return
        self.chimed_turn = identifier
        if self.local_chime:
            await self.event("chime", id=identifier)
        else:
            await self.send_audio(CHIME_PCM)

    def start_reply(self, turn, audio):
        self.speech_finished = False
        self.playback = asyncio.create_task(self.respond(turn, audio))

    def control_result(self, raw):
        message = control_payload(raw)
        kind = message.get("kind")
        if kind == "thinking_mode":
            self.thinking_mode = validated_thinking_mode(message.get("mode"))
            return
        if kind == "weather_location_result" and self.weather_location_supported:
            pending = self.weather_location
        elif kind == "clock_result" and self.clock_supported:
            pending = self.device_clock
        else:
            raise ValueError("Unexpected voice control message")
        if pending:
            pending.receive(message)

    async def read_clock(self, identifier):
        pending = DeviceClockTurn(identifier)
        self.device_clock = pending
        try:
            await self.event("clock_request", id=identifier)
            return await pending.wait()
        finally:
            if self.device_clock is pending:
                self.device_clock = None

    async def locate_weather(self, turn):
        pending = WeatherLocationTurn(turn.id)
        self.weather_location = pending
        try:
            await self.event("weather_location_request", id=turn.id)
            turn.location_requested = True
            turn.coordinates = await pending.wait()
        finally:
            if self.weather_location is pending:
                self.weather_location = None

    async def interrupt(self):
        if not self.playback:
            self.audible_until = monotonic()
            return
        task, self.playback = self.playback, None
        if not task.done():
            task.cancel()
        # Join the speech sender before flushing so a late chunk cannot restart playback.
        await asyncio.gather(task, return_exceptions=True)
        self.echo.sent = []
        self.paused_at = None
        self.output_ready.set()
        self.audible_until = monotonic()
        await self.event("stop_audio")

    def remember(self, turn, result):
        if self.history and self.history[-1].get("id") == "a-" + turn.id:
            self.history[-1] = {"kind": "answer", "id": "a-" + turn.id, **result}
            return
        self.history.append({"kind": "question", "id": "q-" + turn.id, "text": turn.text,
                             "started": time_key(turn.started)})
        self.history.append({"kind": "answer", "id": "a-" + turn.id, **result})
        self.history = self.history[-2 * MAX_EXCHANGES:]

    async def announce_speaker(self, turn, audio):
        """The transcript is already visible, but the planner does not yet own this turn."""
        try:
            if self.voices and audio:
                turn.speaker = await asyncio.to_thread(self.voices.identify, bytes(audio))
            await self.event("speaker", id=turn.id, speaker=turn.speaker)
        except (asyncio.CancelledError, Exception):
            if not self.check_in and not turn.journal:
                await asyncio.to_thread(save_unrouted, self.dialogue.memory.privacy, turn.id, turn.device,
                                        turn.text, turn.started.isoformat(), speaker=turn.speaker)
            raise

    async def respond(self, turn, audio):
        output = ReplyAudio(self.speech, self.send_audio)
        self.echo.sent = output.sent
        answer = self.check_in.answer if self.check_in and self.check_in.response else live_answer

        async def drained():
            self.dialogue.priority.audio(output, False)
            if turn.speech_ready.is_set() and output.sent:
                self.speech_finished = True
                self.remember(turn, reply(" ".join(output.sent), turn.language))
                await self.event("speech_end", id=turn.id)

        self.dialogue.priority.audio(output, True)
        speaking = asyncio.create_task(output.play(drained))
        clock = asyncio.create_task(self.read_clock(turn.id)) if self.clock_supported and answer is live_answer else None

        async def clock_reading(identifier):
            return await clock if identifier == turn.id else None

        try:
            await self.announce_speaker(turn, audio)
            history = self.history.copy()
            locate = self.locate_weather if self.weather_location_supported else None
            try:
                result = await answer(self.dialogue, turn, history, output.enqueue,
                                      locate=locate, read_clock=clock_reading if clock else None)
            except asyncio.CancelledError:
                # A follow-up can refer to a sentence that played before the writer finished.
                # Keep only public speech in this call, never commit a partial answer to Chat.
                if turn.streaming_public and output.sent:
                    self.remember(turn, reply(" ".join(output.sent), turn.language))
                raise
            if result["engine"] == "private_request":
                self.history.clear()
                if self.check_in:
                    self.check_in.ending = True
            elif result["text"]:
                self.remember(turn, result)
            output.finish()
            await speaking
            await self.event("reply", id=turn.id, reply=result)
        except (httpx.HTTPError, LookupError, ValueError, TypeError, RuntimeError, OSError, sqlite3.Error) as error:
            # A detached playback task has no HTTP handler to report its errors.
            # Never log transcripts, model output or exception messages.
            LOG.warning("Live reply failed (%s)", type(error).__name__)
            engine = "model_unavailable" if isinstance(error, (httpx.HTTPError, KeyError, ValueError)) else "reply_failed"
            result = reply("", turn.language, engine=engine)
            if not speaking.done():
                output.finish()
                await asyncio.gather(speaking, return_exceptions=True)
            await self.event("reply", id=turn.id, reply=result)
        finally:
            self.dialogue.priority.audio(output, False)
            speaking.cancel()
            if clock:
                clock.cancel()
                await asyncio.gather(clock, return_exceptions=True)
            await asyncio.gather(speaking, return_exceptions=True)
            self.last_turn = monotonic()
            self.dialogue.leave()

    async def send_audio(self, chunk):
        await self.output_ready.wait()
        async with self.sending:
            await self.ws.send_bytes(chunk)
            self.audible_until = max(monotonic(), self.audible_until) + len(chunk) / (2 * OUTPUT_RATE)

    async def close(self):
        self.closed = True
        if self.preview:
            await self.preview.reset()
        if self.playback and not self.playback.done():
            self.playback.cancel()
            await asyncio.gather(self.playback, return_exceptions=True)
        await self.listening.smart.cleanup()
        await self.listening.vad.cleanup()
