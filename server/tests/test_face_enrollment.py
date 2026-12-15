"""Exercise account-wide face enrollment without a camera session or real images."""

import base64
import hashlib
from unittest.mock import patch

import numpy as np

from nex.privacy import faces
from test_hosted_accounts import PASSWORD, HostedAccountFixture, signature

FACE = "privacy/private-voice/face"
FRAMES = {
    b"first": np.array([1, 0], dtype="<f4"),
    b"replacement": np.array([0, 1], dtype="<f4"),
}


class FaceEnrollmentTests(HostedAccountFixture):
    def setUp(self):
        super().setUp()
        self.enterContext(patch("nex.vision.storage.encrypted", return_value=True))
        self.enterContext(patch("nex.vision.linux.devices", return_value={}))
        self.enterContext(patch.object(faces, "available", return_value=True))
        self.enterContext(patch.object(faces, "extract", side_effect=self.extract))
        self.mac = self.register_device("mac")
        self.session = self.unlock(self.mac)

    @staticmethod
    def extract(store, jpeg, *, identify):
        return 1, FRAMES[jpeg] if identify else None

    def change(self, login, session, key, frame=None):
        subject, body = "delete", {"action": "delete"}
        if frame is not None:
            subject = "enroll-" + hashlib.sha256(frame).hexdigest()
            body = {"action": "enroll", "jpeg": base64.b64encode(frame).decode()}
        challenge = self.request("POST", "privacy/challenge", login["token"], workspace=session,
                                 body={"purpose": "face", "subject": subject})
        result = self.request("POST", FACE, login["token"], workspace=session,
                              body=body | signature(key, challenge))
        self.assertEqual(result, {"available": True, "enrolled": frame is not None})

    def assert_profile(self, login, session, enrolled):
        status = self.request("GET", FACE, login["token"], workspace=session)
        self.assertEqual(status, {"available": True, "enrolled": enrolled})
        inventory = self.request("GET", "vision/cameras", login["token"], workspace=session)
        self.assertIs(inventory["presence_enabled"], enrolled)

    def test_profile_changes_reach_an_already_unlocked_device(self):
        phone = self.register_device("iphone", key=self.user)
        session = self.unlock(phone, self.user)
        self.assert_profile(phone, session, False)
        self.change(self.mac, self.session, self.key, b"first")
        self.assert_profile(phone, session, True)
        store = self.host.owner.store
        self.assertTrue(faces.observe(store, "phone", b"first")["recognized"])

        self.change(phone, session, self.user, b"replacement")
        self.assert_profile(self.mac, self.session, True)
        self.assertFalse(faces.observe(store, "mac", b"first")["recognized"])
        self.assertTrue(faces.observe(store, "mac", b"replacement")["recognized"])

        self.change(self.mac, self.session, self.key)
        self.assert_profile(phone, session, False)
        self.assertIsNone(faces.observe(store, "phone", b"replacement"))

    def test_other_accounts_manage_independent_profiles(self):
        self.accounts.create("guest", PASSWORD)
        guest = self.login("guest", key=self.user)
        session = self.unlock(guest, self.user)
        self.change(self.mac, self.session, self.key, b"first")
        self.assert_profile(guest, session, False)
        self.change(guest, session, self.user, b"replacement")
        self.assertTrue(faces.observe(self.host.owner.store, "mac", b"first")["recognized"])
        self.change(guest, session, self.user)
        self.assert_profile(self.mac, self.session, True)
        self.assert_profile(guest, session, False)
