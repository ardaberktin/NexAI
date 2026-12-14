"""Read-only provider checks shared by Settings, ordinary reads and scheduled watches."""

from concurrent.futures import ThreadPoolExecutor

from .credentials import LABELS, PROVIDERS, READ_SCOPES, Credentials
from .google import CALENDAR_URL, GMAIL_URL, get
from .http import AccountError, AccountHTTPError, ReconnectRequired
from .ticktick import TickTick


class ReadFailure(AccountError):
    def __init__(self, account, state):
        self.state = state
        label = LABELS[account]
        super().__init__({
            "reconnect": f"Reconnect {label} in Connected Accounts. Authorization expired or was rejected.",
            "disconnected": f"Connect {label} in Connected Accounts.",
            "denied": f"{label} denied read access. Check account permissions.",
            "unavailable": f"{label} is temporarily unavailable. Retry later.",
        }[state])


def failure_state(error):
    if isinstance(error, ReconnectRequired):
        return "reconnect"
    if isinstance(error, AccountHTTPError) and not error.rate_limited:
        if error.status == 401:
            return "reconnect"
        if error.status == 403:
            return "denied"
    return "unavailable"


def checked_read(vault, account, read):
    authorization = vault.status(authorizing=PROVIDERS[account])[account]
    if authorization != "connected":
        raise ReadFailure(account, authorization)
    for attempt in range(2):
        try:
            result = read()
        except (AccountError, KeyError, ValueError, TypeError, OSError) as exc:
            if (not attempt and isinstance(exc, AccountHTTPError) and exc.status == 401
                    and vault.retry_unauthorized(PROVIDERS[account])):
                continue
            state = failure_state(exc)
            vault.record_check(account, state)
            raise ReadFailure(account, state) from None
        vault.record_check(account, "connected")
        return result


def probe(vault, account):
    if account == "ticktick":
        TickTick.authorized(vault).projects()
        return
    token = vault.token("google", READ_SCOPES[account])
    if account == "gmail":
        result = get(GMAIL_URL, token, {"maxResults": 1, "fields": "resultSizeEstimate"})
        if type(result.get("resultSizeEstimate")) is not int:
            raise AccountError("Invalid Gmail response.")
        return
    for path, kind in (("/users/me/calendarList", "calendar#calendarList"),
                       ("/calendars/primary/events", "calendar#events")):
        result = get(CALENDAR_URL + path, token, {"maxResults": 1, "fields": "kind"})
        if result.get("kind") != kind:
            raise AccountError("Invalid Calendar response.")


def check_connections(root):
    def check(account):
        vault = Credentials(root)
        try:
            checked_read(vault, account, lambda: probe(vault, account))
        except ReadFailure:
            pass  # Each outcome is recorded against the grant actually used.

    with ThreadPoolExecutor(max_workers=len(PROVIDERS)) as pool:
        list(pool.map(check, PROVIDERS))
    return Credentials(root).status()
