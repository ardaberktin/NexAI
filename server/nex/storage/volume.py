"""One encrypted backing directory and a separately held, randomly generated host key."""

import hashlib
import os
import secrets
import shutil
import stat
import subprocess
from contextlib import contextmanager
from pathlib import Path
from time import monotonic, sleep

from ..audio_files import sync_directory
from .mounts import named_mount, slot


def require(condition, message):
    if not condition:
        raise ValueError(message)


def private(path, *, directory=True):
    info = path.lstat()
    valid = stat.S_ISDIR(info.st_mode) if directory else stat.S_ISREG(info.st_mode) and info.st_nlink == 1
    require(valid and info.st_uid == os.geteuid() and not info.st_mode & 0o077,
            "Nex storage and key paths must be private to the service user.")


def create_file(path, contents):
    with open(path, "xb", opener=lambda name, flags: os.open(name, flags, 0o600)) as output:
        output.write(contents)
        output.flush()
        os.fsync(output.fileno())
    sync_directory(path.parent)


def tool(name, override=None):
    path = os.getenv(override) if override else None
    path = path or shutil.which(name)
    require(path and os.path.isabs(path) and os.access(path, os.X_OK), f"Install {name} before starting storage.")
    return path


class Volume:
    def __init__(self, root, keys):
        self.root = Path(root).absolute()
        self.home = self.root.with_name(self.root.name + ".encrypted")
        self.cipher = self.home / "cipher"
        self.config = self.cipher / "gocryptfs.conf"
        self.keys = Path(keys).absolute() / slot(self.root)
        self.key = self.keys / "unlock"
        self.seal = self.keys / "volume.sha256"
        self.ready = self.keys / "initialized"
        self.process = None

    def validate(self):
        require(self.root.parent.resolve() == self.root.parent and self.keys.parent.resolve() == self.keys.parent,
                "Use absolute local storage and key paths without symlinks.")
        for folder in (self.root, self.home, self.cipher, self.keys.parent, self.keys):
            private(folder)
        for path in (self.key, self.seal, self.config):
            private(path, directory=False)
        require(self.key.stat().st_size == 65 and self.seal.read_bytes() == self.fingerprint(),
                "Restore the matching encryption configuration and server key.")

    def fingerprint(self):
        return hashlib.sha256(self.config.read_bytes()).hexdigest().encode()

    def command(self):
        return [tool("gocryptfs", "NEX_GOCRYPTFS"), "-quiet", "-nosyslog", "-passfile", self.key]

    def create(self):
        """First boot only. Never generate replacement keys for existing or incomplete data."""
        require(not any(os.path.lexists(p) for p in (self.home, self.keys, self.root)),
                "Storage already exists. Use the migration workflow for an existing archive.")
        self.keys.parent.mkdir(parents=True, mode=0o700, exist_ok=True)
        private(self.keys.parent)
        self.root.mkdir(mode=0o700)
        self.home.mkdir(mode=0o700)
        self.cipher.mkdir(mode=0o700)
        self.keys.mkdir(mode=0o700)
        create_file(self.key, (secrets.token_hex(32) + "\n").encode())
        # The initialization command can print recovery material. Never inherit its output.
        subprocess.run([*self.command(), "-init", self.cipher], stdin=subprocess.DEVNULL,
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=True, timeout=60)
        self.config.chmod(0o600)
        sync_directory(self.cipher)
        create_file(self.seal, self.fingerprint())
        for directory in (self.home, self.home.parent, self.keys.parent):
            sync_directory(directory)

    def mark_ready(self):
        if not self.ready.exists():
            create_file(self.ready, self.fingerprint())

    def open(self):
        unmount = tool("fusermount3")
        if named_mount(self.root):
            # A killed FUSE daemon can leave a detached mount after a power or process failure.
            import errno
            try:
                self.root.stat()
            except OSError as exc:
                if exc.errno != errno.ENOTCONN:
                    raise
                subprocess.run([unmount, "-u", self.root], check=True, timeout=15)
            else:
                raise ValueError("Nex storage is already in use.")
        self.validate()
        require(not self.root.is_mount() and not any(self.root.iterdir()), "Refusing to hide existing files.")
        self.process = subprocess.Popen(
            [*self.command(), "-fg", "-fsname", f"nex-{slot(self.root)}", self.cipher, self.root],
            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        )
        deadline = monotonic() + 60
        while self.process.poll() is None and monotonic() < deadline:
            if named_mount(self.root) and self.root.is_mount():
                private(self.root)
                return
            sleep(0.1)
        raise ValueError("Could not open encrypted storage. Check the matching key, FUSE and gocryptfs.")

    def close(self):
        if not self.process:
            return
        if named_mount(self.root):
            subprocess.run([tool("fusermount3"), "-u", self.root], timeout=15, check=True)
        try:
            self.process.wait(timeout=10)
        except subprocess.TimeoutExpired:
            self.process.terminate()
            self.process.wait(timeout=10)
        self.process = None

    @contextmanager
    def mounted(self):
        try:
            self.open()
            yield self.root
        finally:
            self.close()
