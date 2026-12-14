"""Let background work yield the shared inference slot without sharing any account data."""

import asyncio


class VoicePriority:
    def __init__(self):
        self.idle = asyncio.Event()
        self.idle.set()
        self.busy = asyncio.Event()
        self.active = set()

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
