"""Listen on each recording device without occupying the interactive conversation slot."""

import asyncio
import logging
import re
from time import monotonic

from fastapi import WebSocket, WebSocketDisconnect

from ..wake import spoken_wake_body
from .access import workspace_for
from .pickup_preview import PickupPreview
from .turn_audio import TurnAudio

LOG = logging.getLogger(__name__)
# An explicit wake phrase can reserve a cue without waiting for the model.
WAKE_PREFIX = re.compile(
    r"^(?:(?:hey|selam|merhaba)[\s,]+(?:nex|neks|next|necks)\b|hey[\s,]+nax\b|(?:nex|neks)[\s,.:!?-])",
    re.IGNORECASE,
)


class Standby:
    def __init__(self, state, ws, device, language, *, wake_chime=False, early_pickup=False):
        self.state, self.ws = state, ws
        self.device, self.language = device, language
        self.listener = state.speech.listen(language)
        self.wake_chime = wake_chime
        self.wake_token = None
        self.tickets = state.attention.tickets
        self.preview = None
        if early_pickup and wake_chime:
            self.preview = PickupPreview(state.attention.dialogue, self.preview_context, self.heard_request)
        self.onset = monotonic()
        self.input = TurnAudio(self.listener, self.started, self.finished, None, room_for_turn=self.room_for_turn,
                               on_words=self.heard_name if wake_chime else None, matches_words=WAKE_PREFIX.match,
                               on_partial=self.preview.consider if self.preview else None)
        self.accepted = False

    def room_for_turn(self):
        # A named wake usually skips the room gate. If the final text changes,
        # attention still performs its usual check on demand.
        if self.state.active.locked() or self.input.heard_words:
            return None
        return self.state.attention.room

    async def started(self, _identifier, start):
        self.onset = monotonic()

    def preview_context(self, _identifier):
        attention = self.state.attention
        if self.state.active.locked() or self.tickets.pending or attention.busy.locked():
            return None
        return attention.recent_speech(self.device), []

    async def heard_request(self, identifier):
        if self.input.turn_id == identifier:
            await self.reserve_cue(named=False)

    async def heard_name(self, _identifier):
        await self.reserve_cue(named=True)

    async def reserve_cue(self, *, named):
        if self.tickets.waking(self.device, self.wake_token):
            return
        self.wake_token = self.tickets.reserve_wake(self.device, self.state.active)
        if self.wake_token and not self.already_cued():
            cue = {"kind": "wake_chime", "wake_token": self.wake_token}
            if self.preview:
                cue["named"] = named
            await self.ws.send_json(cue)
            LOG.debug("Voice pickup named=%s onset_to_cue_ms=%.0f", named, (monotonic() - self.onset) * 1000)

    def already_cued(self):
        return self.preview is not None and self.tickets.last_cue >= self.onset

    def release_wake(self):
        if self.tickets.waking(self.device, self.wake_token):
            self.tickets.decline(self.device, self.wake_token)
        self.wake_token = None

    async def finished(self, _identifier, _started, end, audio, text):
        endpoint = monotonic()
        if self.preview:
            await self.preview.reset()
        if self.wake_chime and spoken_wake_body(text) is not None:
            await self.heard_name(_identifier)
        ticket = await self.state.attention.check(
            self.device, self.language, bytes(audio), self.state.active,
            context=self.input.context, streaming_text=text, wake_token=self.wake_token, room_check=self.input.room_check,
        )
        if self.wake_chime and not ticket:
            await self.keep_wake_during_pause(_identifier)
        named = ticket is not None and self.tickets.pending.named
        try:
            decision = {"kind": "decision", "ticket": ticket, "named": named}
            if self.preview:
                decision["end"] = end
            if ticket and self.already_cued():
                decision["already_chimed"] = True
            await self.ws.send_json(decision)
            self.accepted = ticket is not None
            LOG.debug("Voice pickup accepted=%s endpoint_to_decision_ms=%.0f",
                      self.accepted, (monotonic() - endpoint) * 1000)
        finally:
            if ticket and not self.accepted:
                self.tickets.decline(self.device, ticket)

    async def keep_wake_during_pause(self, identifier):
        until, explicit = self.state.attention.pending_wake.get(self.device, (0, False))
        remaining = until - monotonic()
        if explicit and remaining > 0:
            await self.heard_name(identifier)
            if self.tickets.waking(self.device, self.wake_token):
                self.tickets.expire_after(remaining)
        else:
            self.release_wake()

    async def receive(self):
        message = await asyncio.wait_for(self.ws.receive(), 20)
        if message["type"] == "websocket.disconnect":
            raise WebSocketDisconnect(message.get("code", 1000))
        if getattr(self.state, "private_voice_active", False) is True:
            await self.ws.close(code=1000)
            raise WebSocketDisconnect(1000)
        if (packet := message.get("bytes")) is not None:
            await self.input.receive(packet)
        elif self.preview and message.get("text") == "wake_hint":
            # A hint is only for the current audio. Final attention still checks the full turn.
            if self.input.turn_id:
                await self.heard_name(self.input.turn_id)
        elif self.preview and (message.get("text") or "").startswith("cue_played:"):
            token = message["text"].removeprefix("cue_played:")
            if token == self.wake_token and self.tickets.waking(self.device, token):
                self.tickets.last_cue = monotonic()
        elif self.preview and (message.get("text") or "").startswith("cue_skipped:"):
            if message["text"].removeprefix("cue_skipped:") == self.wake_token:
                self.release_wake()
        else:
            raise ValueError("Unexpected standby control")

    async def run(self):
        try:
            await self.listener.prime_vad()
            welcome = {"kind": "ready", "privacy_version": 1}
            if self.preview:
                welcome["early_pickup"] = True
            await self.ws.send_json(welcome)
            while not self.accepted:
                await self.receive()
        finally:
            if self.preview:
                await self.preview.reset()
            self.release_wake()
            await self.listener.smart.cleanup()
            await self.listener.vad.cleanup()


def install_standby(app, authenticate):
    devices = set()

    @app.websocket("/v2/listen")
    @app.websocket("/v1/listen")
    async def listen(ws: WebSocket):
        device = authenticate(ws)
        language = ws.query_params.get("language", "auto")
        state = workspace_for(ws)
        slot = (id(state), device)
        if not device or slot in devices or language not in {"auto", "en", "tr"}:
            await ws.close(code=1008)
            return
        devices.add(slot)
        try:
            await ws.accept()
            await Standby(state, ws, device, language, wake_chime=ws.query_params.get("wake_chime") == "1",
                          early_pickup=ws.query_params.get("early_pickup") == "1").run()
            await ws.close(code=1000)
        except WebSocketDisconnect:
            pass
        except (KeyError, TypeError, ValueError, TimeoutError):
            await ws.close(code=1008)
        finally:
            devices.discard(slot)
