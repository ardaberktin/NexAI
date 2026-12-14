"""Mount before the archive and voice units. Never ask a user for a disk password."""

import argparse
import fcntl
import os
import resource
import signal
import socket
import subprocess
import sys
import threading
from contextlib import ExitStack, contextmanager
from pathlib import Path

from ..initialize import initialize
from ..network import TailnetEndpoint
from .volume import Volume, private, require


def notify():
    address = os.environ.get("NOTIFY_SOCKET")
    if address:
        if address.startswith("@"):
            address = "\0" + address[1:]
        with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as channel:
            channel.connect(address)
            channel.sendall(b"READY=1")


def volumes(root, audio, keys):
    result = [Volume(root, keys)]
    if audio:
        result.append(Volume(audio, keys))
    paths = [p for v in result for p in (v.root, v.home)] + [Path(keys).absolute()]
    for i, path in enumerate(paths):
        require(path.parent.resolve() == path.parent, "Choose storage paths without symlinks.")
        for other in paths[:i]:
            require(not path.is_relative_to(other) and not other.is_relative_to(path),
                    "Choose separate local data and key directories.")
    return result


@contextmanager
def locked(items):
    folder = items[0].keys.parent
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    private(folder)
    with (folder / "storage.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield


def bootstrap(volume):
    if volume.ready.exists():
        private(volume.ready, directory=False)
        require(volume.ready.read_bytes() == volume.fingerprint() and (volume.root / "access.json").is_file(),
                "Existing encrypted archive is incomplete. Restore the matching backup.")
    else:
        initialize(volume.root, 48, 2)
        volume.mark_ready()
    TailnetEndpoint.current(volume.root).provision()


def serve(items, stop):
    with locked(items), ExitStack() as stack:
        for volume in items:
            if not os.path.lexists(volume.home):
                volume.create()
            stack.enter_context(volume.mounted())
        bootstrap(items[0])
        notify()
        while not stop.wait(1):
            if any(v.process.poll() is not None for v in items):
                raise ValueError("An encrypted filesystem stopped unexpectedly.")


def main():
    os.umask(0o077)
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", required=True, type=Path)
    parser.add_argument("--audio", type=Path)
    parser.add_argument("--migrate", action="store_true", help="import stopped archives and retain originals")
    args = parser.parse_args()
    stop = threading.Event()
    for sig in (signal.SIGINT, signal.SIGTERM):
        signal.signal(sig, lambda *_: stop.set())
    try:
        keys = os.environ.get("NEX_STORAGE_KEYS", Path.home() / ".config/nex/storage")
        items = volumes(args.data, args.audio, keys)
        if args.migrate:
            from .upgrade import migrate
            with locked(items):
                migrate(items, stop)
        else:
            serve(items, stop)
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        message = str(error) if isinstance(error, ValueError) else type(error).__name__
        sys.exit(f"Could not start Nex storage. {message}")


if __name__ == "__main__":
    main()
