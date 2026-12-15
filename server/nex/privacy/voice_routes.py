"""The private voice grant never unlocks settings, the inbox or the workspace."""

from time import time

from . import check_in_voice, faces, private_voice
from .keys import require_session
from .state import AccessDenied


def request(api, method, path, token):
    state, client, store = api.privacy, api.client_identity, api.app.store
    if method == "POST" and path == "open":
        return private_voice.issue(state, client, api.object(1500))
    if method == "POST" and path == "lock":
        api.object(64)
        with state.transaction(write=True) as db:
            private_voice.revoke(db, client.id)
        with store.connect() as db:
            db.execute("DELETE FROM activity_speech WHERE device=?", (client.id,))
        return {"ok": True}
    if method == "GET" and path == "pause":
        if api.headers.get("X-Nex-Check-In") == "1":
            return check_in_voice.pause_state(state)
        now = time()
        return {"pause": private_voice.overlaps(state, now, now)}
    require_session(state, client, token)
    if method == "POST" and path == "check-in":
        return check_in_voice.issue(api, token)
    if path == "settings":
        if method == "PUT":
            body = api.object(1500)
            devices = [client.id]
            if body.get("all") is True:
                with store.hosted_accounts.connect() as db:
                    devices = [r[0] for r in db.execute(
                        "SELECT id FROM devices WHERE user_id=? AND expires>?", (client.account.id, time()))]
                if client.id not in devices:
                    raise AccessDenied("Sign in on this device first.")
            private_voice.configure(state, devices, body.get("policy"))
            with store.connect() as db:
                db.executemany("DELETE FROM activity_speech WHERE device=?", [(device,) for device in devices])
        if method in ("PUT", "GET"):
            with state.transaction() as db:
                return private_voice.policy(db, client.id)
    if path == "face":
        if method == "GET":
            return faces.status(store)
        if method == "POST":
            return faces.update(store, client, api.object(700_000))
    raise AccessDenied("Unknown private voice operation.")
