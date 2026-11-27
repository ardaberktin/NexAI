"""Send authenticated HTTP requests over an isolated socket pair; optionally drop a committed reply."""

import json
import socket
from http.client import HTTPConnection, RemoteDisconnected
from threading import BoundedSemaphore, Thread
from types import SimpleNamespace

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec

from conversation_fixtures import unlock
from nex.hosted.auth import Accounts, insert_user, issue_device
from nex.http_api import API
from nex.privacy.state import digest

from .seed import ZONE


class ChatTransport:
    def __init__(self, rig):
        self.rig = rig
        accounts = Accounts(rig.store.root)
        key = ec.generate_private_key(ec.SECP256R1()).public_key().public_bytes(
            serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)
        with accounts.connect(write=True) as db:
            owner = insert_user(db, "matrix-owner", (bytes(16), bytes(32)), owner=True)
            self.token = issue_device(db, owner, "matrix-owner", True, "mac", key)["token"]
        self.session = unlock(rig.store)
        with rig.store.privacy.transaction(write=True) as db:
            db.execute("INSERT INTO session_devices VALUES(?,?)",
                       (digest(self.session), accounts.authenticate(self.token).id))
        app = SimpleNamespace(store=rig.store, assistant=rig.assistant, chat_slot=BoundedSemaphore(1),
                              chat_followups=rig.history, privacy=rig.store.privacy)
        self.server = SimpleNamespace(admin=False, hosted=SimpleNamespace(accounts=accounts, workspace=lambda _: app),
                                      app=app)

    def post(self, identifier, prompt, *, lose=False):
        class RecordingAPI(API):
            def send(handler, body, *args, **kwargs):
                if lose:
                    self.rig.sources.ledger.append({"response_dropped": True, "http_status": args[0] if args else 200,
                                                    "goal_count": len(self.rig.state()["goals"])})
                    return
                return super().send(body, *args, **kwargs)

        server_side, client_side = socket.socketpair()
        def handle():
            with server_side:
                RecordingAPI(server_side, ("127.0.0.1", 0), self.server)
        thread = Thread(target=handle)
        thread.start()
        client = HTTPConnection("fixture")
        client.sock = client_side
        try:
            body = json.dumps({"id": identifier, "text": prompt, "language": "auto", "time_zone": ZONE})
            client.request("POST", "/v2/chat", body=body, headers={"Authorization": "Bearer " + self.token,
                           "Content-Type": "application/json", "X-Nex-Workspace": self.session})
            response = client.getresponse()
            value = json.loads(response.read())
            self.rig.sources.ledger.append({"request_id": identifier, "http_status": response.status})
            return value
        except RemoteDisconnected:
            if not lose:
                raise
            self.rig.sources.ledger.append({"request_id": identifier, "client": "RemoteDisconnected"})
            return None
        finally:
            client.close()
            thread.join()
