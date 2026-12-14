"""Let background work yield the shared inference slot without sharing any account data."""

import asyncio


class VoicePriority:
    def __init__(self):
        self.idle = asyncio.Event()
        self.idle.set()
        self.busy = asyncio.Event()
        self.active = set()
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
            self.idle.clear()
            self.busy.set()
        else:
            self.busy.clear()
            self.idle.set()
