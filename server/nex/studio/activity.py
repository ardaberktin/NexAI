"""Ephemeral Chat activity and exclusive control of an active browser."""

from collections import deque
from contextlib import contextmanager
from threading import Condition
from time import monotonic
from uuid import uuid4

_changed = Condition()
_active = {}
LEASE = 12


class Activity:
    def __init__(self, kind):
        self.kind = kind
        self.id = uuid4().hex
        self.revision = 0
        self.fields = {}
        self.inputs = deque()
        self.owner = None
        self.until = 0

    def update(self, **fields):
        with _changed:
            self.fields.update(fields)
            self.revision += 1
            _changed.notify_all()

    def snapshot(self, device):
        return dict(self.fields, kind=self.kind, id=self.id, cursor=f"{self.id}-{self.revision}",
                    controlled=self.owner is not None, mine=self.owner == device)

    def command(self, device, data):
        action = data.get("action")
        with _changed:
            if self.kind != "browser" or not self.fields.get("frame") or self.fields.get("finished"):
                raise ValueError("The browser is no longer active.")
            if self.owner and self.owner != device:
                raise ValueError("Another device is controlling this page.")
            if action == "resume":
                if self.owner != device:
                    raise ValueError("Take control on this device first.")
                self.inputs.append(("resume",))
            else:
                command = validate_input(action, data)
                if len(self.inputs) >= 12:
                    raise ValueError("Wait for the page to respond.")
                self.owner = device
                self.until = monotonic() + LEASE
                if command:
                    self.inputs.append(command)
            self.update()
            return {"ok": True}

    def next_input(self, finish=False):
        with _changed:
            if self.inputs:
                command = self.inputs.popleft()
                if command[0] != "resume":
                    return command
                self.until = 0
                self.inputs.clear()
            if self.owner and monotonic() >= self.until:
                self.owner = None
                self.update()
            if finish and not self.owner:
                self.update(finished=True)
                return ("finish",)
            return None


def validate_input(action, data):
    if action == "take":
        return None
    if action == "tap":
        point = (data.get("x"), data.get("y"))
        if all(type(n) in (int, float) and 0 <= n <= 1 for n in point):
            return (action, *point)
    if action == "scroll" and type(delta := data.get("delta")) in (float, int) and -2 <= delta <= 2:
        return (action, delta)
    if action == "back":
        return (action,)
    raise ValueError("Choose a valid page gesture.")


@contextmanager
def activity(store, kind):
    item = Activity(kind)
    with _changed:
        _active.setdefault(store.root, {})[item.id] = item
        _changed.notify_all()
    try:
        yield item
    finally:
        with _changed:
            items = _active[store.root]
            del items[item.id]
            if not items:
                del _active[store.root]
            _changed.notify_all()


def observe(store, device, cursor=None, timeout=8):
    deadline = monotonic() + timeout
    with _changed:
        while True:
            items = _active.get(store.root, {})
            item = max(items.values(), key=lambda task: task.kind == "browser", default=None)
            data = item.snapshot(device) if item else {"cursor": "idle"}
            if cursor != data["cursor"]:
                return data
            remaining = deadline - monotonic()
            if remaining <= 0:
                return {"cursor": cursor, "unchanged": True}
            _changed.wait(remaining)


def control(store, device, data):
    with _changed:
        item = _active.get(store.root, {}).get(str(data.get("id")))
        if not item:
            raise ValueError("This browser session has ended.")
        return item.command(device, data)
