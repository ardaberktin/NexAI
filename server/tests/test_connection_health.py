"""Verify live account checks without contacting any real provider."""

import json
import tempfile
import unittest
from io import BytesIO
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.parse import parse_qs, urlsplit

from nex.accounts.credentials import GMAIL, Credentials
from nex.accounts.health import check_connections
from nex.accounts.http import AccountError, AccountHTTPError, request
from nex.accounts.intent import AccountIntent
from nex.accounts.read import prepare_account
from test_hosted_accounts import HostedAccountFixture


def authorize(vault, provider, *, expired=False, token="synthetic"):
    grant = vault.accept(provider, {"client_id": "test"}, {
        "access_token": token, "refresh_token": "fixture-refresh", "expires_in": -1 if expired else 3600,
    })
    with vault.locked(provider):
        vault.write(provider, grant)


def google_metadata(url, *, token):
    parts = urlsplit(url)
    fields = parse_qs(parts.query)["fields"]
    if parts.path.endswith("/messages"):
        assert fields == ["resultSizeEstimate"]
        return {"resultSizeEstimate": 0}, {}
    assert fields == ["kind"]
    return {"kind": "calendar#events" if parts.path.endswith("/events") else "calendar#calendarList"}, {}


class ProviderHealthTests(unittest.TestCase):
    def setUp(self):
        self.root = self.enterContext(tempfile.TemporaryDirectory())
        self.vault = Credentials(self.root)

    def test_invalid_grant_is_shared_persistent_and_reset_only_by_new_sign_in(self):
        for provider in ("google", "ticktick"):
            authorize(self.vault, provider, expired=True)
        raw = b'{"error":"invalid_grant","error_description":"private detail"}'
        with patch("nex.accounts.http.build_opener") as opener:
            def reject(*args, **kwargs):
                raise HTTPError("https://example.test", 400, "", {}, BytesIO(raw))
            opener.return_value.open.side_effect = reject
            self.assertEqual(set(check_connections(self.root).values()), {"reconnect"})
            self.assertEqual(set(check_connections(self.root).values()), {"reconnect"})
            self.assertEqual(opener.return_value.open.call_count, 2)
        self.assertNotIn("private detail", str(self.vault.read("google")))
        authorize(self.vault, "google", token="new")
        with patch("nex.accounts.google.request", side_effect=google_metadata):
            self.assertEqual(check_connections(self.root),
                             {"calendar": "connected", "gmail": "connected", "ticktick": "reconnect"})

    def test_refresh_outage_keeps_grant_and_normal_read_recovers(self):
        authorize(self.vault, "ticktick", expired=True)
        with patch("nex.accounts.credentials.request", side_effect=AccountError("timeout")):
            self.assertEqual(check_connections(self.root)["ticktick"], "unavailable")
        self.assertIn("refresh_token", self.vault.read("ticktick"))
        with (patch("nex.accounts.credentials.request", return_value=({"access_token": "renewed"}, {})),
              patch("nex.accounts.ticktick.request", return_value=([], {}))):
            result = prepare_account(self.root, AccountIntent("ticktick", False, lists=True), "", "UTC")
        self.assertEqual(result, ("TickTick", [], ""))
        self.assertEqual(self.vault.status()["ticktick"], "connected")

    def test_401_retries_read_once_and_403_does_not_revoke_other_google_service(self):
        authorize(self.vault, "google")
        with (patch("nex.accounts.credentials.request", return_value=({"access_token": "renewed"}, {})) as refresh,
              patch("nex.accounts.google.request", side_effect=[AccountHTTPError(401), ({}, {}), AccountHTTPError(403)])):
            for question in ("Show unread Gmail", "Any messages in my inbox?"):
                _, _, error = prepare_account(self.root, AccountIntent("gmail", False), question, "UTC")
                if error:
                    self.assertIn("denied", error)
            refresh.assert_called_once()
        self.assertEqual(self.vault.status()["gmail"], "denied")
        self.assertEqual(self.vault.status()["calendar"], "unchecked")

    def test_late_result_does_not_overwrite_replacement_grant(self):
        authorize(self.vault, "google")
        self.vault.token("google", {GMAIL})
        authorize(self.vault, "google", token="fresh")
        self.vault.record_check("gmail", "denied")
        self.assertEqual(self.vault.status()["gmail"], "unchecked")

    def test_quota_and_transport_errors_are_retryable(self):
        raw = b'{"error":{"errors":[{"reason":"userRateLimitExceeded"}]}}'
        with patch("nex.accounts.http.build_opener") as opener:
            opener.return_value.open.side_effect = HTTPError("https://example.test", 403, "", {}, BytesIO(raw))
            with self.assertRaises(AccountHTTPError) as error:
                request("https://gmail.googleapis.com/")
        self.assertTrue(error.exception.rate_limited)
        authorize(self.vault, "ticktick")
        for failure in (error.exception, AccountHTTPError(429), AccountHTTPError(503), AccountError("timeout")):
            with patch("nex.accounts.ticktick.request", side_effect=failure):
                self.assertEqual(check_connections(self.root)["ticktick"], "unavailable")


class ConnectionRouteTests(HostedAccountFixture):
    def test_unlocked_check_probes_each_service_and_polling_only_reads_cached_outcomes(self):
        device = self.register_device("iphone")
        session = self.unlock(device)
        for provider in ("google", "ticktick"):
            authorize(self.host.owner.sign_in.vault, provider)
        token = device["token"]
        with (patch("nex.accounts.google.request", side_effect=google_metadata) as google,
              patch("nex.accounts.ticktick.request", return_value=([{"name": "private project"}], {})) as tick):
            self.request("POST", "accounts/check", token, body={}, status=403)
            self.assertNotIn("connections", self.request("GET", "status", token))
            before = self.request("GET", "status", token, workspace=session)
            self.assertEqual(set(before["connections"].values()), {"unchecked"})
            google.assert_not_called()
            tick.assert_not_called()
            result = self.request("POST", "accounts/check", token, workspace=session, body={})
            self.assertEqual(set(result["connections"].values()), {"connected"})
            self.assertNotIn("private project", json.dumps(result))
            self.assertNotIn("fixture-refresh", json.dumps(result))
            self.assertEqual(self.request("GET", "status", token, workspace=session)["connections"], result["connections"])
            self.assertEqual((google.call_count, tick.call_count), (3, 1))
            tick.side_effect = AccountHTTPError(403)
            result = self.request("POST", "accounts/check", token, workspace=session, body={})
            self.assertEqual(result["connections"]["ticktick"], "denied")
            self.assertEqual((google.call_count, tick.call_count), (6, 2))
