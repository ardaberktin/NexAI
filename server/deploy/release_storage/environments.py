"""Build immutable Python environments, independent of any release lifetime."""

import hashlib
import os
import re
import shutil
import subprocess
import sys
import sysconfig
import tempfile
from pathlib import Path

from .retention import release_commit

TORCH = "torch==2.7.1+cpu"


def specifications(source):
    files = sorted(
        path
        for pattern in ("requirements*.txt", "deploy/*requirements*.txt")
        for path in source.glob(pattern)
    )
    if not files or not (source / "deploy/live-requirements.txt").is_file():
        raise ValueError("Incomplete release requirements")
    return files


def fingerprint(source):
    digest = hashlib.sha256()
    for item in (
        "v1",
        sys.version,
        sysconfig.get_platform(),
        str(Path(sys.executable).resolve()),
        TORCH,
    ):
        digest.update(item.encode() + b"\0")
    for path in specifications(source):
        digest.update(str(path.relative_to(source)).encode() + b"\0")
        digest.update(hashlib.sha256(path.read_bytes()).digest())
    return digest.hexdigest()


def relocate(bin_dir, destination):
    """Repair copied console scripts and activation files, including legacy launchers."""
    for script in bin_dir.iterdir():
        if (
            script.is_symlink()
            or not script.is_file()
            or script.stat().st_size > 1024**2
        ):
            continue
        data = script.read_bytes()
        if b"\0" in data:
            continue
        fixed = re.sub(
            rb"/[^\s'\"=]+/(?:\.venv|venv)(?=/bin/|['\"\s]|$)",
            lambda _: os.fsencode(destination),
            data,
        )
        if fixed != data:
            script.write_bytes(fixed)


def freeze(directory):
    for parent, dirs, files in os.walk(directory, topdown=False):
        for name in files:
            path = Path(parent, name)
            if not path.is_symlink():
                path.chmod(path.stat().st_mode & ~0o222)
        if Path(parent) != directory:
            Path(parent).chmod(0o500)


def install(uv, source, directory):
    python = directory / "bin/python"
    subprocess.run([uv, "venv", "--python", sys.executable, directory], check=True)
    command = [uv, "pip", "install", "--python", python, "--link-mode", "copy"]
    subprocess.run(
        [*command, "--index", "https://download.pytorch.org/whl/cpu", TORCH], check=True
    )
    requirements = [arg for path in specifications(source) for arg in ("-r", path)]
    subprocess.run([*command, *requirements], check=True)


def build(root, source, current, destination):
    uv = root.parent / "nex-live/uv"
    with tempfile.TemporaryDirectory(dir=destination.parent) as scratch:
        directory = Path(scratch, "venv")
        if fingerprint(current) == destination.name:
            # Bootstrap from an already tested deployment. Never chmod hard-linked originals.
            shutil.copytree(
                current / ".venv",
                directory,
                symlinks=True,
                ignore=shutil.ignore_patterns("__pycache__", "*.pyc"),
            )
        else:
            install(uv, source, directory)
        python = directory / "bin/python"
        subprocess.run([uv, "pip", "check", "--python", python], check=True)
        subprocess.run(
            [python, "-IB", "-c", "import sys; assert sys.prefix != sys.base_prefix"],
            check=True,
        )
        relocate(directory / "bin", destination)
        (directory / ".requirements-sha256").write_text(destination.name)
        freeze(directory)
        directory.rename(destination)
        destination.chmod(0o500)


def prepare(root, target=None):
    current = (root / "current").resolve(strict=True)
    release_commit(root, current)
    source = current if target is None else target.absolute()
    release_commit(root, source)
    env = source / ".venv"
    if target is not None and (source == current or env.exists() or env.is_symlink()):
        raise ValueError("Only prepare an empty staging environment")
    pool = root / "environments"
    pool.mkdir(mode=0o700, exist_ok=True)
    destination = pool / fingerprint(source)
    if not destination.exists():
        build(root, source, current, destination)
    if (
        destination.is_symlink()
        or destination.stat().st_mode & 0o222
        or (destination / ".requirements-sha256").read_text() != destination.name
        or not (destination / "bin/python").is_file()
    ):
        raise ValueError("Invalid cached environment")
    if target is not None:
        env.symlink_to(destination, target_is_directory=True)
    return destination
