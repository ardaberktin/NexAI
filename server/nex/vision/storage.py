"""Fail closed unless the live filesystem is backed directly by a LUKS2 mapping."""

import os
import re
from pathlib import Path

LOCKED = "Unlock the LUKS2 archive and audio storage on the Nex server before using this feature."


def encrypted(path):
    try:
        dev = Path(path).stat().st_dev
        uuid = Path(f"/sys/dev/block/{os.major(dev)}:{os.minor(dev)}/dm/uuid").read_text().strip()
    except (OSError, UnicodeError):
        return False
    return bool(re.fullmatch(r"CRYPT-LUKS2-[0-9a-fA-F]{32}-.+", uuid))


def require_mounts(root, ssd=None):
    if not encrypted(root) or (ssd is not None and not encrypted(ssd)):
        raise ValueError(LOCKED)


def require_encrypted(store):
    archive = getattr(store, "archive", None)
    require_mounts(store.root, archive.files.ssd if archive else None)


def verify_startup(root, ssd=None):
    # Set in both service unit drop-ins after migration. The check precedes even SQLite initialization.
    if os.getenv("NEX_REQUIRE_LUKS2") == "1":
        require_mounts(root, ssd or os.getenv("NEX_ENCRYPTED_AUDIO"))
