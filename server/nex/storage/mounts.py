"""Identify Nex mounts using the kernel's device, filesystem and mount records."""

import hashlib
import os
from pathlib import Path


def slot(path):
    return hashlib.sha256(os.fsencode(path)).hexdigest()[:32]


def named_mount(target, device=None):
    # Linux escapes path separators such as whitespace in /proc/self/mountinfo.
    encoded = os.fspath(target).replace("\\", r"\134").replace(" ", r"\040")
    encoded = encoded.replace("\t", r"\011").replace("\n", r"\012")
    source = f"nex-{slot(target)}"
    with Path("/proc/self/mountinfo").open() as entries:
        for entry in entries:
            fields = entry.split()
            if fields[4] != encoded or fields[3] != "/":
                continue
            if device is not None and fields[2] != f"{os.major(device)}:{os.minor(device)}":
                continue
            fs, label, opts = fields[fields.index("-") + 1:][:3]
            options = opts.split(",")
            if (fs == "fuse.gocryptfs" and label == source and f"user_id={os.geteuid()}" in options
                    and "allow_other" not in options):
                return True
    return False


def managed(path):
    """Additional hosted accounts share the main mount but never another nested filesystem."""
    try:
        path = Path(path).resolve(strict=True)
        device = path.stat().st_dev
        while path.parent != path and path.parent.stat().st_dev == device:
            path = path.parent
        return named_mount(path, device)
    except (OSError, ValueError, RuntimeError):
        return False
