"""Verify the direct TCP peer using only the local Tailscale daemon."""

import ipaddress
import json
import os
import subprocess
from threading import BoundedSemaphore

from ..network import TAILNET

_LOOKUPS = BoundedSemaphore(3)


def configured_user():
    value = os.environ.get("NEX_SETUP_USER_ID")
    if value is None:
        return None
    if not value.isascii() or not value.isdecimal() or len(value) > 19 or not 0 < int(value) < 2**63:
        raise ValueError("NEX_SETUP_USER_ID must be a positive numeric Tailscale user ID.")
    return int(value)


def _lookup(*args):
    result = subprocess.run(
        ["/usr/bin/tailscale", *args], capture_output=True, stdin=subprocess.DEVNULL, check=True, timeout=2,
    )
    payload = json.loads(result.stdout)
    if not isinstance(payload, dict):
        raise TypeError("Tailscale identity unavailable.")
    return payload


def _identity(user):
    return type(user) is int and 0 < user < 2**63


def matches_owner(status, whois, local, peer):
    """Do not grant setup to a tagged, shared or routed client, even for a matching display name."""
    host, node, profile = status.get("Self"), whois.get("Node"), whois.get("UserProfile")
    if not all(isinstance(item, dict) for item in (host, node, profile)):
        return False
    if (status.get("BackendState") != "Running" or host.get("Expired") or host.get("AltSharerUserID")
            or node.get("Tags") or node.get("Sharer") or node.get("Expired")):
        return False
    local_addresses, peer_addresses = host.get("TailscaleIPs"), node.get("Addresses")
    if (not isinstance(local_addresses, list) or local not in local_addresses
            or not isinstance(peer_addresses, list) or f"{peer}/32" not in peer_addresses):
        return False
    expected = configured_user()
    if expected is None:
        if host.get("Tags"):
            return False
        expected = host.get("UserID")
    user = node.get("User")
    return (_identity(expected) and _identity(user) and _identity(profile.get("ID"))
            and expected == user == profile["ID"])


def setup_peer(local, address):
    if not _LOOKUPS.acquire(blocking=False):
        return False
    try:
        peer, port = address
        if ipaddress.IPv4Address(peer) not in TAILNET or ipaddress.IPv4Address(local) not in TAILNET:
            return False
        status = _lookup("status", "--json", "--peers=false")
        whois = _lookup("whois", "--json", f"{peer}:{port}")
        return matches_owner(status, whois, local, peer)
    except (OSError, TypeError, ValueError, subprocess.SubprocessError):
        return False
    finally:
        _LOOKUPS.release()
