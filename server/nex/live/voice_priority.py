"""Let background work yield the shared inference slot without sharing any account data."""

import asyncio


class VoicePriority:
    def __init__(self):
        self.idle = asyncio.Event()
        self.idle.set()
        self.busy = asyncio.Event()
        self.active = set()
        self.rendering = set()
        self.text_busy = asyncio.Event()
        self.text_calls = 0

    def text_activity(self, delta):
        self.text_calls += delta
        if self.text_calls:
            self.text_busy.set()
        else:
            self.text_busy.clear()

    def update(self, owner, active):
        if active:
            self.active.add(owner)
        else:
            self.active.discard(owner)
        if self.active:
            self.busy.set()
        else:
            self.busy.clear()
        self.update_idle()

    def audio(self, owner, pending):
        # Keep background jobs queued during synthesis without preempting the
        # current writer. Only a new voice decision should interrupt that writer.
        if pending:
            self.rendering.add(owner)
        else:
            self.rendering.discard(owner)
        self.update_idle()

    def update_idle(self):
        if self.active or self.rendering:
            self.idle.clear()
        else:
            self.idle.set()
