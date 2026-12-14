"""Network-first enrollment only on the verified owner path. All records and keys are synthetic."""

import json
import os
import subprocess
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from http.client import HTTPSConnection
from unittest import TestCase
from unittest.mock import patch

from nex.hosted import tailnet
from nex.hosted.onboarding import Onboarding
from nex.hosted.setup import setup_secret
from nex.network import TAILSCALE_INTERFACE, TailnetEndpoint
from test_hosted_accounts import PASSWORD, HostedAccountFixture, public_key

IP = "100.64.12.15"
PEER = "100.64.12.16"
HOST = IP + ":8765"
ORIGIN = "https://" + HOST
STATUS = "auth/setup-status"
BROWSER = "/setup/status"


class OperatorTests(TestCase):
    def setUp(self):
        self.enterContext(patch.dict(os.environ))
        os.environ.pop("NEX_SETUP_USER_ID", None)
        self.host = {"UserID": 987, "TailscaleIPs": [IP]}
        self.status = {"BackendState": "Running", "Self": self.host}
        self.node = {"User": 987, "Addresses": [PEER + "/32"]}
        self.profile = {"ID": 987}
        self.whois = {"Node": self.node, "UserProfile": self.profile}

    def authorized(self):
        return tailnet.matches_owner(self.status, self.whois, IP, PEER)

    def test_numeric_owner_and_tagged_server_configuration(self):
        self.assertTrue(self.authorized())
        self.host["Tags"] = ["tag:service"]
        self.assertFalse(self.authorized())
        os.environ["NEX_SETUP_USER_ID"] = "987"
        self.assertTrue(self.authorized())
        self.node["Tags"] = ["tag:client"]
        self.assertFalse(self.authorized())
        for value in ("", "owner", "-987", "0", "987.0"):
            with self.subTest(value=value), self.assertRaises(ValueError), patch.dict(os.environ, NEX_SETUP_USER_ID=value):
                tailnet.configured_user()

    def test_same_identity_and_direct_address_are_both_required(self):
        for obj, key, value in (
            (self.status, "BackendState", "Stopped"), (self.host, "AltSharerUserID", 987),
            (self.host, "TailscaleIPs", [PEER]), (self.host, "UserID", True),
            (self.node, "User", 123), (self.node, "Expired", True), (self.node, "Sharer", 987),
            (self.node, "Addresses", ["100.64.0.0/10"]), (self.profile, "ID", "987"),
        ):
            with self.subTest(key=key), patch.dict(obj, {key: value}):
                self.assertFalse(self.authorized())

    def test_limited_local_lookups_and_failures(self):
        with patch.object(tailnet, "_lookup", side_effect=[self.status, self.whois]) as lookup:
            self.assertFalse(tailnet.setup_peer(IP, ("127.0.0.1", 1000)))
            self.assertTrue(tailnet.setup_peer(IP, (PEER, 1000)))
            self.assertEqual(lookup.call_count, 2)
            lookup.assert_called_with("whois", "--json", PEER + ":1000")
        with patch("subprocess.run") as run:
            run.return_value.stdout = b"[]"
            self.assertFalse(tailnet.setup_peer(IP, (PEER, 1000)))
            run.side_effect = subprocess.TimeoutExpired("tailscale", 2)
            self.assertFalse(tailnet.setup_peer(IP, (PEER, 1000)))


class TailnetSetupTests(HostedAccountFixture):
    def setUp(self):
        super().setUp()
        self.operator = self.enterContext(patch("nex.hosted.onboarding.setup_peer", return_value=True))
        self.protection = self.enterContext(patch("nex.hosted.onboarding.storage.protection", return_value="managed"))
        self.server.onboarding = Onboarding((IP, 8765), self.host, self.tls, TAILSCALE_INTERFACE)
        self.identity = TailnetEndpoint(IP, self.host.root / "tailnet-tls" / IP)
        self.identity.provision()
        self.profile = {"username": "nora", "password": PASSWORD}
        self.enroll = self.profile | {"device": "iphone", "public": public_key(self.key)}

    def call(self, path, body=None, *, status=200, **headers):
        return self.request("POST" if body else "GET", path, body=body, status=status,
                            headers={"Host": HOST} | headers)

    def test_status_claim_login_and_no_second_claim(self):
        self.assertEqual(self.call(STATUS), {"can_create_owner": True, "storage": "managed"})
        self.call("auth/setup", self.enroll | {"setup": "bad"}, status=403)
        owner = self.call("auth/setup", self.enroll)
        self.assertTrue(owner["owner"])
        self.assertEqual(self.call(STATUS), {"can_create_owner": False})
        self.call("auth/setup", self.enroll, status=403)
        self.assertEqual(self.login("nora")["account_id"], owner["account_id"])

    def test_browser_returns_only_the_public_link_to_verified_owner(self):
        private = setup_secret(self.accounts)
        self.assertIn(b"Create your owner account", self.call("/setup/"))
        self.assertIn(b"/setup/status", self.call("/setup/setup.js"))
        self.assertIn(b"setup-page", self.call("/setup/nex.css"))
        expected = {"owner_exists": False, "server_link": self.identity.server_link(), "storage": "managed"}
        self.assertEqual(self.call(BROWSER), expected)
        created = self.call(BROWSER, self.profile, status=201, Origin=ORIGIN)
        self.assertEqual(created, {"server_link": expected["server_link"], "username": "nora"})
        self.assertEqual(self.call(BROWSER), expected | {"owner_exists": True})
        self.call("auth/setup", self.enroll | {"setup": private}, status=403)
        self.assertTrue(self.login("nora")["owner"])

    def test_untrusted_peer_never_learns_claim_status_and_post_rechecks(self):
        self.assertTrue(self.call(STATUS)["can_create_owner"])
        self.operator.return_value = False
        self.assertEqual(self.call(STATUS), {"can_create_owner": False})
        self.call(BROWSER, status=403)
        self.call("auth/setup", self.enroll, status=403)
        self.call(BROWSER, self.profile, status=403, Origin=ORIGIN)
        self.accounts.create("nora", PASSWORD, owner=True)
        self.assertEqual(self.call(STATUS), {"can_create_owner": False})

    def test_reject_cross_site_setup_or_forwarded_identity(self):
        self.call(BROWSER, self.profile, status=403)
        self.call(BROWSER, self.profile, status=403, Origin="https://example.test")
        self.call("auth/setup", self.enroll, status=403, Origin=ORIGIN)
        self.call(BROWSER, status=403, Host="example.test")
        self.call(BROWSER, status=403, **{"X-Forwarded-For": PEER})
        self.operator.assert_not_called()
        self.assertFalse(self.accounts.list())

    def test_both_stores_must_be_protected(self):
        self.host.ssd_audio = self.host.root.parent / "buffer"
        self.protection.side_effect = lambda path: "luks2" if path == self.host.root else "unmanaged"
        self.assertEqual(self.call(STATUS), {"can_create_owner": False, "storage": "unmanaged"})
        self.call(BROWSER, self.profile, status=403, Origin=ORIGIN)
        self.call("auth/setup", self.enroll, status=403)
        self.protection.side_effect = None
        self.protection.return_value = "luks2"
        self.assertTrue(self.call(STATUS)["can_create_owner"])

    def test_browser_and_native_claim_race_produces_one_owner(self):
        def try_claim(browser):
            path = BROWSER if browser else "/v2/auth/setup"
            options = {"Host": HOST, "Content-Type": "application/json"}
            if browser:
                options["Origin"] = ORIGIN
            with closing(HTTPSConnection("localhost", self.server.server_port, timeout=6, context=self.trust)) as client:
                client.request("POST", path, json.dumps(self.profile if browser else self.enroll), options)
                response = client.getresponse()
                response.read()
                return response.status

        with ThreadPoolExecutor(max_workers=2) as pool:
            results = tuple(pool.map(try_claim, (True, False)))
        self.assertIn(results, {(201, 403), (409, 200)})
        self.assertEqual(len(self.accounts.list()), 1)
