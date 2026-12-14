"""Exercise camera consent, live overlap and replay through the same pinned HTTPS entry points as Apple."""

import base64
import io
import json
import time
from datetime import UTC, datetime, timedelta
from unittest.mock import patch
from uuid import uuid4

from PIL import Image

from nex.activities.jobs import record_device_context, record_screen
from nex.store import now
from nex.vision import video
from nex.workspace_features import update
from test_hosted_accounts import HostedAccountFixture

CAMERA = {"source": "a" * 64, "name": "External camera"}
MP4 = b"\0\0\0\x18ftypisom" + b"disposable-video-contents" * 30


def jpeg(color="green"):
    output = io.BytesIO()
    Image.new("RGB", (512, 384), color).save(output, "JPEG")
    return output.getvalue()


class CameraTransport(HostedAccountFixture):
    def setUp(self):
        super().setUp()
        self.mac = self.register_device("mac")
        self.token = self.mac["token"]
        self.unlock_token = self.unlock(self.mac)
        self.app = self.host.owner
        self.app.enabled.set()
        self.store = self.app.store
        self.encrypted = self.enterContext(patch("nex.vision.storage.encrypted", return_value=True))

    def start(self, mode="observe", *, status=200):
        return self.request("POST", "vision/session", self.token, body=CAMERA | {"mode": mode},
                            workspace=self.unlock_token, status=status).get("session")

    def stop(self, session):
        return self.request("POST", "vision/session", self.token, body=CAMERA | {"session": session, "mode": "off"})

    def frame(self, session, *, status=200, token=None):
        return self.request("POST", "vision/frame", token or self.token, status=status,
                            body=CAMERA | {"session": session, "observed": now(),
                                           "jpeg": base64.b64encode(jpeg()).decode()})

    def clip(self, session):
        return CAMERA | {"id": str(uuid4()), "session": session, "observed": now(), "duration": 1.5,
                         "video": base64.b64encode(MP4).decode()}

    def test_authorization_does_not_expand_workspace_access(self):
        self.request("GET", "vision/cameras", status=401)
        self.request("POST", "vision/session", self.token, body=CAMERA | {"mode": "record"}, status=403)
        self.encrypted.return_value = False
        self.start(status=400)
        self.encrypted.return_value = True
        sid = self.start()
        iphone = self.register_device("iphone")
        self.frame(sid, token=iphone["token"], status=403)
        self.request("GET", "vision/segments", self.token, status=403)
        self.request("PUT", "vision/segments", self.token, body=self.clip(sid), status=403)
        self.request("POST", "vision/heartbeat", self.token, body={"session": sid})
        self.stop(sid)
        self.frame(sid, status=403)
        sid = self.start()
        update(self.store, "activities", False)
        update(self.store, "activities", True)
        self.frame(sid, status=403)

    def test_independent_simultaneous_leases_and_expiration(self):
        first = self.start()
        second = self.request("POST", "vision/session", self.token, workspace=self.unlock_token,
                              body={"source": "b" * 64, "name": "Second camera", "mode": "record"})["session"]
        self.assertNotEqual(first, second)
        self.frame(second, status=403)
        self.stop(first)
        self.request("POST", "vision/heartbeat", self.token, body={"session": second})
        with patch("nex.vision.sessions.time", return_value=time.time() + 130):
            self.request("POST", "vision/heartbeat", self.token, body={"session": second}, status=403)
        with patch("nex.vision.linux.devices", return_value={}):
            self.request("POST", "vision/session", self.token, workspace=self.unlock_token, status=400,
                         body={"source": "linux:video999", "name": "Disconnected", "mode": "observe"})

    def test_presence_can_run_without_an_activity_or_saved_frame(self):
        sid = self.start()
        with (patch("nex.vision.service.faces.observe") as presence,
              patch.object(self.app.cameras.observer, "submit") as submit):
            body = CAMERA | {"session": sid, "observed": now(), "jpeg": base64.b64encode(jpeg()).decode()}
            self.request("POST", "vision/presence", self.token, body=body)
            presence.assert_called_once()
            submit.assert_not_called()
        self.assertFalse((self.store.root / "vision").exists())

    def test_retry_after_stop_encryption_replay_deletion_and_conflict(self):
        sid = self.start("record")
        clip = self.clip(sid)
        self.stop(sid)
        for _ in range(2):
            self.request("PUT", "vision/segments", self.token, body=clip)
        listing = self.request("GET", "vision/segments", self.token, workspace=self.unlock_token)
        self.assertEqual([item["id"] for item in listing["items"]], [clip["id"]])
        path = "vision/segments/" + clip["id"]
        self.request("GET", path, self.token, status=403)
        self.assertEqual(self.request("GET", path, self.token, workspace=self.unlock_token), MP4)
        self.assertNotIn(MP4, (self.store.root / "vision/video.sqlite").read_bytes())
        self.assertEqual((self.store.root / "vision/key").stat().st_mode & 0o777, 0o600)
        self.request("PUT", "vision/segments", self.token, body=clip | {"duration": 1.1}, status=409)
        self.request("POST", path, self.token, workspace=self.unlock_token, body={})
        self.request("PUT", "vision/segments", self.token, body=clip)
        self.request("GET", path, self.token, workspace=self.unlock_token, status=404)

    def test_private_conversation_drops_video_and_screen_even_on_retry(self):
        sid = self.start("record")
        with self.store.privacy.transaction(write=True) as db:
            db.execute("INSERT INTO private_voice_ranges(started,until) VALUES(?,?)", (time.time()-5, time.time()+5))
        self.assertTrue(self.frame(sid)["discarded"])
        saved = self.request("PUT", "vision/segments", self.token, body=self.clip(sid))
        self.assertTrue(saved["discarded"])
        self.assertFalse((self.store.root / "vision").exists())
        screen = self.request("PUT", "context/screen", self.token, workspace=self.unlock_token,
                              body={"observed": now(), "summary": "Private fixture"})
        self.assertTrue(screen["discarded"])
        with self.store.connect() as db:
            self.assertIsNone(db.execute("SELECT * FROM activity_screen_samples").fetchone())
        self.start(status=403)

    def test_evidence_reaches_local_model_without_frame_retention(self):
        sid = self.start()
        when = datetime.now(UTC) - timedelta(seconds=2)
        record_screen(self.store, when, "Synthetic document")
        record_device_context(self.store, "mac", when, "Player", True)
        self.store.save_recording(str(uuid4()), "mac", when.isoformat(), 1.0, "ambient", False, "auto", MP4)
        with self.store.connect() as db:
            db.execute("UPDATE recordings SET transcript='Synthetic speech'")
            db.execute("UPDATE activity_clips SET audio_context=?,sounds=?",
                       (json.dumps({"owner_speaking": False}), json.dumps(["Music"])))
        result = json.dumps({"activities": [
            {"category": "study", "confidence": "likely", "detail": "Reading material"},
            {"category": "eating", "confidence": "observed", "detail": "Taking a bite"},
        ]})
        observer = self.app.cameras.observer
        with patch.object(self.app.engines, "generate_warm", return_value=result) as generate, \
                patch.object(observer, "submit", side_effect=observer.analyze):
            self.frame(sid)
        request = generate.call_args.args[0]
        self.assertTrue(generate.call_args.kwargs["observation"])
        self.assertFalse(request.thinking)
        parts = request[-1]["content"]
        self.assertTrue(parts[0]["image_url"]["url"].startswith("data:image/jpeg;base64,"))
        context = json.loads(parts[1]["text"])
        self.assertEqual(context["screen"], "Synthetic document")
        self.assertTrue(context["devices"]["mac"]["media_playing"])
        self.assertEqual(context["room"][0]["speech"], "Synthetic speech")
        self.assertFalse(context["room"][0]["speaker_profile"]["owner_speaking"])
        with self.store.connect() as db:
            self.assertEqual({r[0] for r in db.execute("SELECT category FROM activity_samples")}, {"eating", "study"})
        self.assertFalse((self.store.root / "vision").exists())
        self.assertNotIn(b"data:image/", (self.store.root / "memory.sqlite").read_bytes())

    def test_stop_during_inference_discards_delayed_result(self):
        sid = self.start()
        observer = self.app.cameras.observer

        def generating(*_args, **_kwargs):
            self.stop(sid)
            return json.dumps({"activities": [{"category": "tv", "detail": "Fixture"}]})

        with patch.object(self.app.engines, "generate_warm", side_effect=generating), \
                patch.object(observer, "submit", side_effect=observer.analyze):
            self.frame(sid, status=403)
        with self.store.connect() as db:
            self.assertIsNone(db.execute("SELECT * FROM activity_samples").fetchone())

    def test_shortening_retention_removes_video_and_prevents_replay(self):
        sid = self.start("record")
        clip = self.clip(sid)
        self.request("PUT", "vision/segments", self.token, body=clip)
        with patch("nex.vision.video.time", return_value=time.time() + 7200):
            self.request("PUT", "vision/retention", self.token, workspace=self.unlock_token,
                         body={"video_hours": 1, "quota_mb": 64})
        self.assertFalse(video.segments(self.store, {}))
        self.assertIsNone(video.access(self.store, clip["id"]))
