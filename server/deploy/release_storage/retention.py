"""Select releases using successful activations, never directory age alone."""

import hashlib
import re
import shutil
import subprocess
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from .references import NAME, process_references, protected_releases


@dataclass(frozen=True)
class Activation:
    path: Path
    previous: Path
    date: datetime
    receipt: Path


def read(directory, name):
    return (directory / name).read_text().strip()


def release_commit(root, path):
    if path.parent != root or path.is_symlink() or not NAME.fullmatch(path.name):
        raise ValueError(f"Invalid release path: {path}")
    if path.is_mount() or not (path / "nex").is_dir():
        raise ValueError(f"Unexpected release layout: {path}")
    commit = read(path, "source-commit")
    if not re.fullmatch("[a-f0-9]{40}", commit) or not commit.startswith(
        path.name.split(".")[2]
    ):
        raise ValueError(f"Source mismatch: {path}")
    return commit


def activations(root):
    records = {}
    for stamp in (root / "deployments").glob("*/activated-utc"):
        receipt = stamp.parent
        if not (receipt / "active-release").is_file():
            continue
        path = Path(read(receipt, "active-release"))
        if (
            not (receipt / "verified-commit").is_file()
            or not (receipt / "previous-release").is_file()
        ):
            continue
        if path.parent != root or not NAME.fullmatch(path.name):
            continue
        if path.exists() and read(receipt, "verified-commit") != release_commit(
            root, path
        ):
            raise ValueError(f"Unverified activation: {receipt}")
        previous = Path(read(receipt, "previous-release"))
        date = datetime.fromisoformat(stamp.read_text().strip())
        if path not in records or date > records[path].date:
            records[path] = Activation(path, previous, date, receipt)
    return records


def verify_source(record):
    """Verify all packaged files on the live version and both rollback targets."""
    if not (record.path / ".venv/bin/python").is_file():
        raise ValueError(f"Missing interpreter: {record.path}")
    manifest = read(record.receipt, "server.sha256")
    for line in manifest.splitlines():
        digest, name = line.split("  ", 1)
        path = record.path / name
        if (
            not path.resolve().is_relative_to(record.path)
            or hashlib.sha256(path.read_bytes()).hexdigest() != digest
        ):
            raise ValueError(f"Source mismatch: {path}")
    if not manifest:
        raise ValueError(f"Missing source checksums: {record.path}")


def history(root, records):
    path = (root / "current").resolve(strict=True)
    retained = []
    seen = set()
    commits = set()
    while len(retained) < 3:
        if path not in records or path in seen:
            raise ValueError("Cannot confirm three distinct successful activations")
        record = records[path]
        seen.add(path)
        # An intervening deployment of the same commit may already be retired.
        if not path.exists() and read(record.receipt, "verified-commit") in commits:
            path = record.previous
            continue
        commit = release_commit(root, path)
        if commit not in commits:
            verify_source(record)
            retained.append(path)
            commits.add(commit)
        path = record.previous
    return retained


def check_running(current):
    for unit in ("nex.service", "nex-live.service"):
        pid = subprocess.check_output(
            ["systemctl", "--user", "show", "-p", "MainPID", "--value", unit], text=True
        ).strip()
        if (
            not pid.isdecimal()
            or Path("/proc", pid, "cwd").resolve(strict=True) != current
        ):
            raise RuntimeError(f"{unit} is not serving the expected release")


def candidates(root, records, retained, protected, abandoned=()):
    cutoff = records[retained[0]].date
    eligible = {
        item.path
        for item in records.values()
        if item.date < cutoff and item.path.exists()
    }
    for name in abandoned:
        path = root / name
        release_commit(root, path)
        if path.stat().st_mtime >= cutoff.timestamp():
            raise ValueError(f"Staging is newer than the current activation: {path}")
        eligible.add(path)
    return sorted(eligible - set(retained) - protected)


def prune(root, apply=False, abandoned=()):
    records = activations(root)
    retained = history(root, records)
    current = retained[0]
    check_running(current)
    protected = protected_releases(root)
    remove = candidates(root, records, retained, protected, abandoned)
    print("Current and rollbacks:", *(p.name for p in retained))
    extra = sorted(p.name for p in protected - set(retained) if p.exists())
    print("Other referenced releases:", *extra)
    for path in remove:
        release_commit(root, path)
        print("Delete" if apply else "Would delete", path.name, flush=True)
        if apply:
            check_running(current)
            if (root / "current").resolve(
                strict=True
            ) != current or path in process_references(root):
                raise RuntimeError("Deployment changed during cleanup")
            shutil.rmtree(path)
    print(f"{len(remove)} release(s) {'deleted' if apply else 'eligible'}")
