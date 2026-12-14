"""Keep narrowly scoped OAuth grants on the server."""

import fcntl
import json
import os
from contextlib import contextmanager
from pathlib import Path
from tempfile import NamedTemporaryFile
from time import time

from .http import TOKEN, AccountError, AccountHTTPError, ReconnectRequired, request

GMAIL = "https://www.googleapis.com/auth/gmail.readonly"
CALENDARS = "https://www.googleapis.com/auth/calendar.calendarlist.readonly"
EVENTS = "https://www.googleapis.com/auth/calendar.events.readonly"
TICK_TASKS = "tasks:read"
SCOPES = {"google": {GMAIL, CALENDARS, EVENTS}, "ticktick": {TICK_TASKS}}
WRITE_SCOPES = {"gmail": "https://www.googleapis.com/auth/gmail.send",
                "calendar": "https://www.googleapis.com/auth/calendar.events.owned",
                "ticktick": "tasks:write"}
PROVIDERS = {"gmail": "google", "calendar": "google", "ticktick": "ticktick"}
ALLOWED_SCOPES = {provider: base | {WRITE_SCOPES[key] for key in PROVIDERS if PROVIDERS[key] == provider}
                  for provider, base in SCOPES.items()}
TOKEN_URLS = {"google": "https://oauth2.googleapis.com/token", "ticktick": "https://api.ticktick.com/oauth/token"}
LABELS = {"gmail": "Gmail", "calendar": "Google Calendar", "ticktick": "TickTick"}
READ_SCOPES = {"gmail": {GMAIL}, "calendar": {CALENDARS, EVENTS}, "ticktick": {TICK_TASKS}}
CHECK_LIFETIME = 300


def connection_state(saved, account, *, authorization=False):
    if not has_scopes(saved, READ_SCOPES[account]):
        return "disconnected"
    expired = saved["expires_at"] <= time()
    if saved.get("invalid_grant") or (expired and not saved.get("refresh_token")):
        return "reconnect"
    if authorization:
        return "connected"
    check = saved.get("checks", {}).get(account, {})
    state = check.get("state", "unchecked")
    if state == "connected" and (expired or not 0 <= time() - check.get("at", 0) < CHECK_LIFETIME):
        return "unchecked"
    return state


def has_scopes(saved, required):
    return required <= set(saved.get("scopes", ()))


def write_settings(saved, provider):
    settings = saved.get("write_settings", {})
    if not isinstance(settings, dict):
        return {}
    return {key: goals for key, goals in settings.items()
            if PROVIDERS.get(key) == provider and type(goals) is bool and has_scopes(saved, {WRITE_SCOPES[key]})}


class Credentials:
    def __init__(self, root):
        self.root = Path(root) / "accounts"
        self._used = {}

    @contextmanager
    def locked(self, provider):
        self.root.mkdir(mode=0o700, parents=True, exist_ok=True)
        fd = os.open(self.root / (provider + ".lock"), os.O_CREAT | os.O_RDWR, 0o600)
        with os.fdopen(fd, "rb") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            yield

    def read(self, provider):
        try:
            value = json.loads((self.root / (provider + ".json")).read_text())
            if not isinstance(value, dict):
                return {}
            scopes = set(value.get("scopes", ()))
            valid = (scopes and scopes <= ALLOWED_SCOPES[provider] and isinstance(value.get("expires_at"), (int, float))
                     and isinstance(value.get("access_token"), str) and TOKEN.fullmatch(value["access_token"]))
            return value if valid else {}
        except (OSError, ValueError, TypeError):
            return {}

    def write(self, provider, value):
        with NamedTemporaryFile(mode="w", dir=self.root, prefix=".grant-", delete=False) as file:
            name = Path(file.name)
            try:
                json.dump(value, file)
                file.flush()
                os.fsync(file.fileno())
                os.replace(name, self.root / (provider + ".json"))
            finally:
                name.unlink(missing_ok=True)

    def remove(self, provider):
        (self.root / (provider + ".json")).unlink(missing_ok=True)

    def accept(self, provider, client, response, *, prior=None, requested=None):
        access = response.get("access_token") if isinstance(response, dict) else None
        if not isinstance(access, str) or not TOKEN.fullmatch(access):
            raise AccountError("The provider did not return an access token.")
        raw_scope = response.get("scope")
        expected = (prior or {}).get("scopes", requested if requested is not None else SCOPES[provider])
        scopes = set(raw_scope.split()) if isinstance(raw_scope, str) else set(expected)
        if not scopes or not scopes <= set(expected):
            raise AccountError("The provider returned broader permissions. Nex discarded the grant.")
        value = dict(client) | {"access_token": access, "scopes": sorted(scopes)}
        refresh = response.get("refresh_token") or (prior or {}).get("refresh_token")
        if isinstance(refresh, str) and TOKEN.fullmatch(refresh):
            value["refresh_token"] = refresh
        try:
            lifetime = int(response.get("expires_in", 3600))
        except (TypeError, ValueError):
            lifetime = 3600
        value["expires_at"] = time() + lifetime
        return value

    def token(self, provider, scopes):
        with self.locked(provider):
            access = self.token_locked(provider, self.read(provider), scopes)
            self._used[provider] = (access, time())
            return access

    def token_locked(self, provider, saved, scopes):
        if saved.get("invalid_grant") or not has_scopes(saved, scopes):
            raise ReconnectRequired("This account needs authorization.")
        if saved["expires_at"] > time() + (40 if saved.get("refresh_token") else 0):
            return saved["access_token"]
        refresh = saved.get("refresh_token")
        if not refresh:
            raise ReconnectRequired("The account session expired.")
        client = {key: saved[key] for key in ("client_id", "client_secret") if key in saved}
        try:
            response, _ = request(TOKEN_URLS[provider], form={
                **client, "grant_type": "refresh_token", "refresh_token": refresh,
            })
            updated = self.accept(provider, client, response, prior=saved)
        except AccountError as exc:
            if isinstance(exc, AccountHTTPError) and exc.invalid_grant:
                self.write(provider, saved | {"invalid_grant": True})
                raise ReconnectRequired("Authorization expired or was revoked. Reconnect in Settings.") from None
            checks = {name: {"state": "unavailable", "at": time()} for name, key in PROVIDERS.items() if key == provider}
            self.write(provider, saved | {"checks": checks})
            raise AccountError("The provider could not refresh access right now.") from None
        updated["write_settings"] = write_settings(saved, provider)
        updated["checks"] = saved.get("checks", {})
        self.write(provider, updated)
        if not has_scopes(updated, scopes):
            raise ReconnectRequired("Nex did not receive the requested account permissions.")
        return updated["access_token"]

    def record_check(self, account, state):
        provider = PROVIDERS[account]
        if provider not in self._used:
            return
        with self.locked(provider):
            saved = self.read(provider)
            access, started = self._used[provider]
            prior = saved.get("checks", {}).get(account, {})
            if saved.get("access_token") != access or saved.get("invalid_grant") or prior.get("at", 0) > started:
                return  # A sign-in, sign-out or token rotation superseded this request.
            self.record_locked(provider, saved, account, state, started)

    def record_locked(self, provider, saved, account, state, started=None):
        checks = saved.get("checks", {}) | {account: {"state": state, "at": started or time()}}
        self.write(provider, saved | {"checks": checks})

    def retry_unauthorized(self, provider):
        with self.locked(provider):
            saved = self.read(provider)
            if not saved.get("refresh_token") or saved.get("invalid_grant"):
                return False
            if provider in self._used and saved["access_token"] == self._used[provider][0]:
                self.write(provider, saved | {"expires_at": 0})
            return True

    def write_access(self):
        return write_settings(self.read("google"), "google") | write_settings(self.read("ticktick"), "ticktick")

    def status(self, *, authorizing=None):
        records = {provider: self.read(provider) for provider in SCOPES}
        return {name: connection_state(records[key], name, authorization=key == authorizing)
                for name, key in PROVIDERS.items()}
