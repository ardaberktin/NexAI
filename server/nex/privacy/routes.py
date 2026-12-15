"""Owner-only workspace routes for native app accounts."""

from time import time

from ..live.weather_location import Coordinates
from .keys import SESSION_SECONDS, challenge, require_session, unlock
from .requests import approve, finish, inbox, resolve
from .state import AccessDenied, digest


def route(api, method, path, device, problem, *, threads=False, failures=False, avatar_revision=None):
    state = api.privacy
    client = api.client_identity
    token = api.headers.get("X-Nex-Workspace", "")
    if path.startswith("private-voice/"):
        from .voice_routes import request
        return request(api, method, path.removeprefix("private-voice/"), token)
    if method == "GET" and path == "version":
        return {"version": 1}
    if method == "POST" and path == "challenge":
        data = api.object(1500)
        if data.get("purpose") not in ("unlock", "remember_unlock", "private_voice"):
            require_session(state, client, token)
        return challenge(state, client, data.get("purpose"), data.get("subject", ""))
    if method == "POST" and path == "unlock":
        return unlock(state, client, api.object(3000))
    if method == "POST" and path in ("check-in", "check-in/confirm") and device in ("mac", "iphone"):
        from ..activities.coaching import claim
        from ..activities.playback import confirm
        data = api.object(256)
        unlocked = data.get("unlocked") is True
        if unlocked:
            require_session(state, client, token)
        if path == "check-in/confirm":
            return {"authorized": confirm(api.app.store, client, data.get("id"), data.get("unlocked"))}
        return claim(api.app.store, device, unlocked=unlocked, client=client, revalidate=data.get("revalidate") is True)
    require_session(state, client, token)
    if method == "GET" and path == "session":
        return {"ok": True}
    if method == "POST" and path == "forget":
        with state.transaction(write=True) as db:
            db.execute("UPDATE sessions SET expires=? WHERE token=? AND expires IS NULL",
                       (time() + SESSION_SECONDS, digest(token)))
        return {"ok": True}
    if method == "GET" and path == "inbox":
        return inbox(state, api.app.store, threads=threads, failures=failures,
                     avatar_revision=avatar_revision if device in ("mac", "iphone") else None)
    if method == "POST" and path in {"approve", "resolve"}:
        data = api.object(2500)
        if not api.app.chat_slot.acquire(blocking=False):
            raise problem(429, "Nex is answering another question. Try again shortly.")
        try:
            if path == "resolve":
                resolve(state, device, token, data.get("id"), api.app.assistant, Coordinates.from_reply(data))
            else:
                approve(state, client, data.get("id"), data, api.app.assistant)
        finally:
            api.app.chat_slot.release()
    elif method == "POST" and path == "screen" and device == "mac":
        data = api.object(300_000)
        finish(state, data.get("id"), data.get("answer"), "screen")
    elif method == "POST" and path == "dismiss":
        data = api.object(500)
        with state.transaction(write=True) as db:
            db.execute("DELETE FROM requests WHERE id=? AND state IN ('pending','ready','failed')", (data.get("id"),))
    elif method == "POST" and path == "lock":
        with state.transaction(write=True) as db:
            db.execute("DELETE FROM sessions WHERE token=? AND device=?", (digest(token), device))
    else:
        raise AccessDenied("This private operation is unavailable.")
    return {"ok": True}
