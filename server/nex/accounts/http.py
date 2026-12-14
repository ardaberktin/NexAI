"""A bounded HTTPS client for account reads and OAuth grants."""

import json
import re
from http.client import HTTPException
from urllib.error import HTTPError
from urllib.parse import urlencode, urlsplit
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener

HOSTS = {"gmail.googleapis.com", "www.googleapis.com", "oauth2.googleapis.com",
         "api.ticktick.com", "mcp.ticktick.com"}
MAX_BODY = 2_000_000
TOKEN = re.compile(r"[\x21-\x7e]{1,8192}")


class AccountError(Exception):
    pass


class ReconnectRequired(AccountError):
    """The current grant cannot authorize a new session."""


class AccountHTTPError(AccountError):
    def __init__(self, status, *, invalid_grant=False, rate_limited=False):
        self.status = status
        self.invalid_grant = invalid_grant
        self.rate_limited = rate_limited
        super().__init__(f"The provider returned HTTP {status}.")

    @classmethod
    def from_response(cls, error):
        # Keep only known error categories. Provider bodies can include private data.
        code = None
        with error:
            try:
                body = json.loads(error.read(16_384))
                code = body.get("error") if isinstance(body, dict) else None
            except (HTTPException, OSError, ValueError, RecursionError):
                pass
        limited = False
        if isinstance(code, dict):
            reasons = code.get("errors")
            limited = code.get("status") == "RESOURCE_EXHAUSTED" or (isinstance(reasons, list) and any(
                isinstance(item, dict) and item.get("reason") in ("rateLimitExceeded", "userRateLimitExceeded",
                                                                 "quotaExceeded", "dailyLimitExceeded")
                for item in reasons))
        return cls(error.code, invalid_grant=code == "invalid_grant", rate_limited=limited)


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *_args, **_kwargs):
        return None


def request(url, *, token=None, form=None, payload=None, headers=None, method=None):
    parts = urlsplit(url)
    if parts.scheme != "https" or parts.netloc not in HOSTS:
        raise AccountError("The account endpoint is unavailable.")
    options = {
        "Accept": "application/json", "Accept-Encoding": "identity", "User-Agent": "NexAccounts/1.0",
        **(headers or {}),
    }
    if token:
        if not TOKEN.fullmatch(token):
            raise AccountError("Reconnect this account.")
        options["Authorization"] = "Bearer " + token
    body = None
    if form is not None:
        body = urlencode(form).encode()
        options["Content-Type"] = "application/x-www-form-urlencoded"
    if payload is not None:
        body = json.dumps(payload).encode()
        options["Content-Type"] = "application/json"
    opener = build_opener(ProxyHandler({}), NoRedirect())
    outgoing = Request(url, data=body, headers=options, method=method or ("GET" if body is None else "POST"))
    try:
        with opener.open(outgoing, timeout=9) as response:
            kind = response.headers.get_content_type()
            if kind == "text/event-stream":
                data = read_event(response)
            else:
                data = response.read(MAX_BODY + 1)
                if len(data) > MAX_BODY:
                    raise AccountError("The account response was too large.")
            return (json.loads(data) if data else {}), response.headers
    except HTTPError as error:
        raise AccountHTTPError.from_response(error) from None
    except (HTTPException, OSError, UnicodeError, ValueError, RecursionError):
        if token and outgoing.get_method() == "POST":
            raise AccountError("The provider did not confirm the change. Check the account before retrying.") from None
        raise AccountError("The account service could not be read.") from None


def read_event(response):
    lines, remaining = [], MAX_BODY
    while remaining > 0:
        line = response.readline(remaining + 1)
        if not line:
            break
        remaining -= len(line)
        if line.startswith(b"data:"):
            lines.append(line[5:].strip())
        if not line.strip() and lines:
            data = b"\n".join(lines)
            if b'"id"' in data:
                return data
            lines.clear()
    raise AccountError("The account service did not return a complete response.")
