"""Plan, copy or verify a stopped Nex archive. Never format, switch mounts or erase the source."""

import argparse
import fcntl
import hashlib
import json
import os
import shutil
import sqlite3
import subprocess
from contextlib import closing, contextmanager
from pathlib import Path

from .storage import require_mounts


def paths(archive, audio):
    roots = {"archive": archive.resolve(strict=True)}
    if audio:
        roots["audio"] = audio.resolve(strict=True)
    if not (archive / "accounts.sqlite").is_file() or not (archive / "memory.sqlite").is_file():
        raise ValueError("Select the existing Nex archive.")
    if any(not path.is_dir() for path in roots.values()):
        raise ValueError("Choose existing directories.")
    return roots


def independent(paths):
    for index, source in enumerate(paths):
        for other in paths[:index]:
            if source.is_relative_to(other) or other.is_relative_to(source):
                raise ValueError("Choose independent source and destination directories.")


@contextmanager
def stopped(archive):
    # Reuse both services' own lock. Do not start copying if either still has the archive open.
    with (archive / ".workspace.lock").open("rb") as handle:
        fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield


def summary(root):
    count = size = 0
    for current, _, files in os.walk(root, onerror=fail):
        for name in files:
            item = Path(current) / name
            if not item.is_symlink():
                size += item.stat().st_size
                count += 1
    return count, size


def fail(error):
    raise error


def manifest(root):
    result = {}
    for current, folders, files in os.walk(root, onerror=fail):
        for name in folders + files:
            item = Path(current) / name
            relative = item.relative_to(root)
            if item.is_symlink():
                value = ("link", os.readlink(item))
            elif item.is_dir():
                value = ("directory", item.stat().st_mode)
            elif item.is_file():
                with item.open("rb") as handle:
                    value = ("file", item.stat().st_mode, hashlib.file_digest(handle, "sha256").digest())
            else:
                raise ValueError("Stop the services and remove transient sockets before migration.")
            result[relative] = value
    return result


def verify(source, target):
    if manifest(source) != manifest(target):
        raise ValueError("Archive comparison failed. Keep the previous archive in place.")
    for path in target.rglob("*.sqlite"):
        if path.is_symlink():
            raise ValueError("Database must be inside encrypted storage.")
        with closing(sqlite3.connect(path.as_uri() + "?mode=ro&immutable=1", uri=True)) as db:
            if db.execute("PRAGMA integrity_check").fetchall() != [("ok",)]:
                raise ValueError("SQLite integrity check failed. Do not activate the copy.")


def copy_or_check(roots, targets, *, copy):
    independent([*roots.values(), *targets.values()])
    with stopped(roots["archive"]):
        for name, source in roots.items():
            destination = targets[name]
            require_mounts(destination.parent)
            if copy:
                if destination.exists() or destination.is_symlink():
                    raise ValueError("Use an absent destination directory on the unlocked volume.")
                if shutil.disk_usage(destination.parent).free <= summary(source)[1] + 2**31:
                    raise ValueError("Not enough free space for the copy and reserve.")
                shutil.copytree(source, destination, symlinks=True)
                destination.chmod(0o700)
            require_mounts(destination)
            verify(source, destination)
            print(f"Verified {name} copy and database integrity.")


def backup(roots, repository, restore):
    independent([*roots.values(), repository, restore])
    require_mounts(restore.parent)
    if restore.exists() or restore.is_symlink() or not (repository / "config").is_file():
        raise ValueError("Use an initialized local restic repository and an absent restore folder.")
    # Prompt at the local terminal. Exclude inherited repository, cloud, password and cache settings.
    command = ["restic", "--no-cache", "-r", str(repository)]
    options = {"env": {"PATH": os.environ["PATH"], "HOME": str(Path.home())}}
    with stopped(roots["archive"]):
        report = subprocess.run([*command, "backup", "--json", *map(str, roots.values())],
                                stdout=subprocess.PIPE, check=True, **options)
        snapshot = json.loads(report.stdout.splitlines()[-1])["snapshot_id"]
        subprocess.run([*command, "check", "--read-data"], check=True, **options)
        subprocess.run([*command, "restore", snapshot, "--target", str(restore)], check=True, **options)
        for source in roots.values():
            verify(source, restore / source.relative_to("/"))
    print("Restored and verified the new backup.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("operation", choices=("plan", "copy", "verify", "backup"))
    parser.add_argument("--archive", type=Path, required=True)
    parser.add_argument("--audio", type=Path)
    parser.add_argument("--target", type=Path)
    parser.add_argument("--audio-target", type=Path)
    parser.add_argument("--repository", type=Path)
    args = parser.parse_args()
    os.umask(0o077)
    try:
        roots = paths(args.archive, args.audio)
        independent(list(roots.values()))
        if args.operation == "plan":
            for name, path in roots.items():
                count, size = summary(path)
                print(f"{name} has {count} files, {size} bytes. Allow additional capacity for growth.")
            require_mounts(*roots.values())
            print("All selected locations use LUKS2.")
        elif args.operation == "backup":
            if not args.target or not args.repository or not args.repository.is_absolute():
                parser.error("Supply --target and a local absolute --repository path.")
            backup(roots, args.repository.resolve(), args.target.resolve())
        else:
            if not args.target or bool(args.audio) != bool(args.audio_target):
                parser.error("Supply a --target and an --audio-target for a separate audio store.")
            targets = {"archive": args.target.resolve()}
            if args.audio_target:
                targets["audio"] = args.audio_target.resolve()
            copy_or_check(roots, targets, copy=args.operation == "copy")
    except BlockingIOError:
        parser.exit(1, "Stop both Nex services before copying or verifying the archive.\n")
    except (ValueError, OSError, sqlite3.Error, subprocess.SubprocessError) as exc:
        parser.exit(1, (str(exc) if isinstance(exc, ValueError) else type(exc).__name__) + "\n")


if __name__ == "__main__":
    main()
