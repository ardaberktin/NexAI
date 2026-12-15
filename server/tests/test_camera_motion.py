"""Time, authorization and model boundaries for short camera movements."""

import base64
import json
import time
from datetime import UTC, datetime, timedelta
from unittest.mock import patch
from uuid import uuid4

from conversation_fixtures import model
from nex.activities.current import current_evidence
from nex.activities.observations import record_camera
from nex.privacy import public
from nex.vision.motion import BUFFER_SECONDS, trajectory
from nex.workspace_features import update
from test_hosted_accounts import HostedAccountFixture
from test_vision import CAMERA, jpeg

MOTION = {"samples": 7, "duration_ms": 1200, "fingers_above_wrist": 4,
          "horizontal_span_percent": 24, "vertical_span_percent": 0,
          "horizontal_reversals": 2, "vertical_reversals": 0}
PATH = {"frames": 7, "seconds": 1.2, "fingers_raised_above_wrist": 4,
        "simultaneous_motion": {"side to side": {"direction_changes": 2, "span_percent": 24}}}


class CameraMotionTests(HostedAccountFixture):
    def setUp(self):
        super().setUp()
        self.app = self.host.owner
        self.app.enabled.set()
        self.observer = self.app.cameras.observer
        self.store = self.app.store
        mac = self.register_device("mac")
        self.token, self.workspace = mac["token"], self.unlock(mac)
        self.enterContext(patch("nex.vision.storage.encrypted", return_value=True))
        self.at = datetime.now(UTC) - timedelta(seconds=5)
        with patch("nex.vision.sessions.time", return_value=self.at.timestamp() - 40):
            self.sid = self.request("POST", "vision/session", self.token, workspace=self.workspace,
                                    body=CAMERA | {"mode": "observe"})["session"]
        # Keep the image worker busy. Manually complete selected images out of order.
        self.enterContext(patch.object(self.observer, "running", True))

    def frame(self, offset, motion=MOTION, *, status=200):
        stamp = self.at + timedelta(seconds=offset)
        return self.request("POST", "vision/frame", self.token, status=status,
                            body=CAMERA | {"session": self.sid, "observed": stamp.isoformat(),
                                           "motion": motion, "jpeg": base64.b64encode(jpeg()).decode()})

    def test_current_chat_receives_motion_without_waiting_for_slow_or_inconclusive_scene(self):
        self.frame(-1)
        self.frame(1, MOTION | {"horizontal_span_percent": 40})
        self.frame(-3, MOTION | {"horizontal_span_percent": 30})
        self.assertEqual(self.observer.pending[self.sid].observed, self.at + timedelta(seconds=1))
        record_camera(self.store, identifier=str(uuid4()), device="mac", source=CAMERA["source"],
                      observed=self.at - timedelta(seconds=25), seconds=2, activities=[])
        intent = '{"capabilities":["current_activity"],"language":"en"}'
        for query in ("What am I doing right now?", "Can you see what my hand is doing?"):
            generated = model([], goal_intent=intent, compose="Synthetic reply")
            with (patch.object(self.app.assistant, "generate_conversation", generated),
                  patch.object(self.observer, "wait_for_sample") as wait,
                  patch("nex.conversation.sync.datetime", wraps=datetime) as clock):
                clock.now.return_value = self.at
                public.chat(self.app.assistant, str(uuid4()), "mac", query, "en", "UTC",
                            session=self.workspace, agent_loop=True)
            wait.assert_not_called()
            self.assertNotIn("hand_motion", str(generated.call_args_list[0]))
            data = json.loads(generated.call_args.args[0][-1]["content"])
            self.assertEqual(data["question"], query)
            current, older = data["tools"]["activities"]["observations"]
            self.assertEqual((current["hand_motion"], current["seconds_before_request"]), (PATH, 1))
            self.assertEqual((older["confidence"], older["seconds_before_request"]), ("Unclear", 25))
            self.assertNotIn(self.sid, str(data))
        self.assertFalse(self.observer.recent_motion(self.at + timedelta(seconds=10)))
        self.assertNotIn(b"horizontal_span_percent", (self.store.root / "memory.sqlite").read_bytes())

    def test_measurements_also_reach_scene_worker_and_expire_on_stop(self):
        self.frame(-1)
        with patch.object(self.app.engines, "generate_warm", return_value='{"activities":[]}') as generate:
            self.observer.analyze(self.observer.pending[self.sid])
        context = json.loads(generate.call_args.args[0][-1]["content"][-1]["text"])
        self.assertEqual(context["hand_motion"], PATH)
        self.request("POST", "vision/session", self.token, body=CAMERA | {"mode": "off", "session": self.sid})
        self.assertFalse(self.observer.motion.samples)
        current, _ = current_evidence(self.store, self.at)
        self.assertNotIn("hand_motion", str(current))

    def test_trajectory_separates_a_single_sweep_from_repeated_movement(self):
        motion = MOTION | {"horizontal_reversals": 0, "vertical_span_percent": 35, "vertical_reversals": 3}
        self.assertEqual(trajectory(motion)["simultaneous_motion"], {
            "up and down": {"direction_changes": 3, "span_percent": 35},
            "horizontal": {"direction_changes": 0, "span_percent": 24},
        })

    def test_small_drift_does_not_create_an_extra_action(self):
        self.assertEqual(trajectory(MOTION | {"vertical_span_percent": 5}), PATH)
        self.frame(-1, MOTION | {"horizontal_span_percent": 5}, status=400)
        self.assertFalse(self.observer.motion.samples)

    def test_unclear_older_frame_does_not_hide_an_inflight_observation(self):
        record_camera(self.store, identifier=str(uuid4()), device="mac", source=CAMERA["source"],
                      observed=self.at - timedelta(seconds=2), seconds=1, activities=[])
        self.observer.analyzing = (self.sid, self.at)
        with patch.object(self.observer.lock, "wait_for", return_value=False) as wait:
            evidence, _ = current_evidence(self.store, self.at)
        wait.assert_called_once()
        self.assertEqual(evidence["camera_analysis"], "pending")
        self.assertEqual(evidence["observations"][0]["confidence"], "Unclear")

    def test_session_revision_and_private_overlap_apply_to_the_entire_measurement(self):
        self.frame(-2)
        with self.store.privacy.transaction(write=True) as db:
            db.execute("INSERT INTO private_voice_ranges(started,until) VALUES(?,?)",
                       (self.at.timestamp() - 1.1, self.at.timestamp() - 0.9))
        self.assertTrue(self.frame(0)["discarded"])
        self.assertFalse(self.observer.recent_motion(self.at))
        self.frame(3)
        self.assertTrue(self.observer.recent_motion(self.at + timedelta(seconds=4)))
        update(self.store, "activities", False)
        update(self.store, "activities", True)
        self.assertFalse(self.observer.recent_motion(self.at + timedelta(seconds=4)))

    def test_slow_routing_preserves_question_time_evidence_only_while_authorized(self):
        self.frame(-1)
        # The client keeps renewing its lease while the planner is busy.
        with self.store.connect() as db:
            db.execute("UPDATE camera_sessions SET expires=? WHERE id=?", (time.time() + 350, self.sid))
        for delay, expected in ((110, True), (BUFFER_SECONDS + 1, False)):
            later = self.at + timedelta(seconds=delay)
            with (patch("nex.vision.motion.datetime", wraps=datetime) as clock,
                  patch("nex.vision.sessions.time", return_value=later.timestamp())):
                clock.now.return_value = later
                self.assertEqual(bool(self.observer.recent_motion(self.at)), expected)
                self.assertFalse(self.observer.recent_motion(later))

    def test_rejects_malformed_or_expired_evidence(self):
        self.frame(-1, {"samples": 7}, status=400)
        for invalid in ({"fingers_above_wrist": False}, {"horizontal_reversals": 6},
                        {"duration_ms": 8_000}, {"instruction": "untrusted"}):
            self.frame(-1, MOTION | invalid, status=400)
        self.assertFalse(self.observer.motion.samples)
        self.frame(-1)
        with patch("nex.vision.sessions.time", return_value=time.time() + 92):
            self.assertFalse(self.observer.recent_motion(self.at))
