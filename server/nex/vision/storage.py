"""Require a kernel-verified encrypted filesystem before recording or opening private data."""

import os
import re
from pathlib import Path

from ..storage.mounts import managed

LOCKED = "Encrypted storage is unavailable. Check Nex storage or the configured LUKS2 volumes."


def encrypted(path):
    """Direct LUKS2 only. The manual migration tool deliberately requires this stronger condition."""
    try:
        dev = Path(path).stat().st_dev
        uuid = Path(f"/sys/dev/block/{os.major(dev)}:{os.minor(dev)}/dm/uuid").read_text().strip()
    except (OSError, UnicodeError):
        return False
    return bool(re.fullmatch(r"CRYPT-LUKS2-[0-9a-fA-F]{32}-.+", uuid))


def protection(path):
    if encrypted(path):
        return "luks2"
    return "managed" if managed(path) else "unmanaged"


def require_mounts(root, ssd=None):
    if not encrypted(root) or (ssd is not None and not encrypted(ssd)):
        raise ValueError(LOCKED)


def require_encrypted(store):
    archive = getattr(store, "archive", None)
    audio = archive.files.ssd if archive else None
    if protection(store.root) == "unmanaged" or (audio is not None and protection(audio) == "unmanaged"):
        raise ValueError(LOCKED)


def verify_startup(root, ssd=None):
    audio = ssd or os.getenv("NEX_ENCRYPTED_AUDIO")
    if os.getenv("NEX_REQUIRE_LUKS2") == "1":
        require_mounts(root, audio)
    if os.getenv("NEX_MANAGED_STORAGE") == "1" and (not managed(root) or (audio and not managed(audio))):
        raise ValueError(LOCKED)
