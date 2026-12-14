"""Only a bound recording lease can upload while the workspace is locked."""

import base64

from ..privacy.keys import require_session
from ..privacy.state import AccessDenied
from . import sessions, video
from .storage import require_encrypted


def decoded(body, field):
    value = body.get(field)
    if not isinstance(value, str):
        raise TypeError("Missing camera media.")
    return base64.b64decode(value, validate=True)


def route(api, method, action, query, problem):
    client = api.client_identity
    if not client or client.role not in ("mac", "iphone"):
        raise AccessDenied("Sign in on Mac or iPhone to manage cameras.")
    cameras, store = api.app.cameras, api.app.store
    call = method, action
    if call in (("POST", "frame"), ("POST", "presence")):
        body = api.object(512_000)
        result = cameras.frame(client, body, decoded(body, "jpeg"), presence=action == "presence")
    elif call == ("POST", "heartbeat"):
        require_encrypted(store)
        sid = api.object(1024).get("session")
        row = sessions.authorized(store, client.id, sid, renew=True)
        if sessions.LINUX.fullmatch(row["source"]):
            camera = cameras.running.get(row["source"])
            if not camera or camera.session["id"] != sid or camera.stop.is_set():
                raise AccessDenied("The server camera has stopped.")
        result = {"ok": True}
    elif call == ("PUT", "segments"):
        body = api.object(17_000_000)
        if not isinstance(body.get("source"), str) or sessions.LINUX.fullmatch(body["source"]):
            raise ValueError("Choose a local camera source.")
        result = video.save(store, client.id, body, decoded(body, "video"))
    else:
        selection = api.object(2048) if call == ("POST", "session") else None
        if not selection or selection.get("mode") != "off" or not selection.get("session"):
            require_session(api.privacy, client, api.headers.get("X-Nex-Workspace", ""))
        if selection is not None:
            result = cameras.select(client, selection)
        elif call == ("GET", "cameras"):
            result = cameras.inventory(client.account.owner)
        elif call == ("PUT", "retention"):
            result = video.policy(store, api.object(1024)) | {"ok": True}
        elif call == ("GET", "segments"):
            result = {"items": video.segments(store, query)}
        elif action.startswith("segments/") and method in ("GET", "POST"):
            result = video.access(store, action.removeprefix("segments/"), delete=method == "POST")
            if result is None:
                raise problem(404, "Video unavailable or expired.")
            if isinstance(result, bytes):
                api.send(result, mime="video/mp4")
                return
        else:
            raise problem(404, "Unknown camera operation.")
    api.send(result)
