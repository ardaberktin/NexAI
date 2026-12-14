"""First owner enrollment on the HTTPS listener bound to the host's Tailscale interface."""

from pathlib import Path

from ..network import TAILSCALE_INTERFACE, TailnetEndpoint
from ..privacy.state import AccessDenied
from ..vision import storage
from .setup import claim_owner, create_browser_owner, owner_exists
from .setup_tls import install_browser_certificate
from .tailnet import setup_peer

WEB = {
    "/setup/": ("setup.html", "text/html; charset=utf-8"),
    "/setup/setup.js": ("setup.js", "text/javascript; charset=utf-8"),
    "/setup/nex.css": ("nex.css", "text/css; charset=utf-8"),
}
WEB_DIR = Path(__file__).resolve().parents[1] / "web"
DENIED = "Connect directly from a device belonging to the server’s Tailscale owner."
UNPROTECTED = "Enable managed storage or mount the encrypted archive and audio volumes before creating the owner."


class Onboarding:
    def __init__(self, address, hosted, tls, interface):
        self.ip, self.port = address
        self.hosted = hosted
        self.enabled = interface == TAILSCALE_INTERFACE and tls is not None
        self.browser = install_browser_certificate(tls) if self.enabled else None

    def protection(self):
        mode = storage.protection(self.hosted.root)
        if self.hosted.ssd_audio and storage.protection(self.hosted.ssd_audio) not in {"managed", "luks2"}:
            return "unmanaged"
        return mode if mode in {"managed", "luks2"} else "unmanaged"

    def authority(self, api):
        # The browser hostname is valid only on the socket that negotiated its certificate.
        host = self.ip
        if self.browser and api.connection.context is self.browser[1]:
            host = self.browser[0]
        return f"{host}:{self.port}"

    def direct(self, api):
        return (self.enabled and api.headers.get_all("Host") == [self.authority(api)]
                and not any(header in api.headers for header in ("Forwarded", "X-Forwarded-For", "X-Real-IP")))

    def trusted_app(self, api):
        return (self.direct(api) and "Origin" not in api.headers and "Authorization" not in api.headers
                and setup_peer(self.ip, api.client_address))

    def status(self, api):
        unavailable = {"can_create_owner": False}
        if not self.trusted_app(api):
            return unavailable
        with self.hosted.accounts.connect() as db:
            if owner_exists(db):
                return unavailable
        mode = self.protection()
        return {"can_create_owner": mode != "unmanaged", "storage": mode}

    def claim(self, api, body):
        # A supplied single-use setup credential always takes the original, strict path.
        peer = api.client_address[0]
        if "setup" in body:
            return claim_owner(self.hosted.accounts, body, peer)
        if not self.trusted_app(api):
            raise AccessDenied(DENIED)
        if self.protection() == "unmanaged":
            raise AccessDenied(UNPROTECTED)
        return claim_owner(self.hosted.accounts, body, peer, tailnet_owner=True)

    def browser_request(self, api, method, path):
        if not self.direct(api) or api.path != path:
            raise AccessDenied(DENIED)
        if method == "GET" and path in {"/", "/setup"}:
            path = "/setup/"
        if method == "GET" and path in WEB:
            name, mime = WEB[path]
            api.send((WEB_DIR / name).read_bytes(), mime=mime)
            return
        origin = "https://" + self.authority(api)
        if (path != "/setup/status" or method not in {"POST", "GET"}
                or (method == "POST" and api.headers.get_all("Origin") != [origin])
                or not setup_peer(self.ip, api.client_address)):
            raise AccessDenied(DENIED)
        accounts = self.hosted.accounts
        identity = self.hosted.root / "tailnet-tls" / self.ip
        link = TailnetEndpoint(self.ip, identity).server_link()
        mode = self.protection()
        if method == "GET":
            with accounts.connect() as db:
                claimed = owner_exists(db)
            api.send({"owner_exists": claimed, "server_link": link, "storage": mode})
            return
        if mode == "unmanaged":
            raise AccessDenied(UNPROTECTED)
        try:
            name = create_browser_owner(accounts, api.object(8_000), api.client_address[0])
        except AccessDenied as exc:
            api.send({"error": str(exc)}, 409)
            return
        api.send({"username": name, "server_link": link}, 201)
