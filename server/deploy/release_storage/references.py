"""Locate release dependencies without following links or reading user archives."""

import os
import re
from pathlib import Path

NAME = re.compile(r"\.release\.[a-f0-9]{7,40}\.[a-zA-Z0-9]{8}")


def targets(root, source):
    """Recognize absolute deployment paths in launchers, mappings and unit files."""
    for name in NAME.finditer(source):
        if source[: name.start()].endswith(
            (
                f"{root}/",
                "%h/.local/share/nex/",
                "$HOME/.local/share/nex/",
                "~/.local/share/nex/",
            )
        ):
            yield root / name.group()


def process_references(root):
    for process in Path("/proc").glob("[0-9]*"):
        try:
            if process.stat().st_uid != os.getuid():
                continue
            for link in (process / "cwd", process / "exe", *(process / "fd").iterdir()):
                try:
                    yield from targets(root, os.readlink(link))
                except FileNotFoundError:
                    continue
            with (process / "maps").open(errors="replace") as stream:
                for line in stream:
                    yield from targets(root, line)
        except (FileNotFoundError, ProcessLookupError, PermissionError):
            # Short-lived processes and restricted kernel mappings.
            continue


def _environment_files(directory):
    with os.scandir(directory) as entries:
        for entry in entries:
            if entry.is_symlink():
                yield Path(entry.path)
            elif entry.is_dir(follow_symlinks=False):
                yield from _environment_files(Path(entry.path))
            elif entry.is_file(follow_symlinks=False) and (
                entry.name == "pyvenv.cfg"
                or entry.name.endswith((".pth", ".egg-link", ".service"))
                or entry.name.startswith("__editable__")
                or directory.name in {"bin", "Scripts"}
                or ("systemd" in directory.parts and entry.name.endswith(".conf"))
            ):
                yield Path(entry.path)


def _references(root, path):
    if path.is_symlink():
        # A venv's Python can itself be a symlink to /usr/bin/python3.
        # Preserve the intermediate release path as well as the final target.
        raw = os.path.abspath(path.parent / os.readlink(path))
        yield from targets(root, raw)
        yield from targets(root, str(path.resolve()))
    elif path.is_file():
        # Skip binaries and compiled entry points. Never execute a launcher.
        with path.open("rb") as stream:
            header = stream.read(4096)
            if b"\0" not in header:
                text = (header + stream.read()).decode(errors="replace")
                yield from targets(root, text)
                if path.suffix in {".pth", ".egg-link"}:
                    for line in text.splitlines():
                        if ".release." in line and not line.startswith(
                            ("#", "import ")
                        ):
                            yield from targets(
                                root, os.path.abspath(path.parent / line.strip())
                            )


def environment_references(root, directories):
    """Keep cross-release links, including those from environments outside Nex."""
    for directory in directories:
        if not directory.is_dir():
            continue
        for path in _environment_files(directory):
            for release in _references(root, path):
                if not path.is_relative_to(release):
                    yield release


def protected_releases(root):
    home = Path.home()
    directories = [
        home / ".local",
        home / ".config/systemd/user",
        home / "tools",
        home / ".venvs",
    ]
    configured = root / ".environment-roots"
    if configured.exists():
        for line in configured.read_text().splitlines():
            directory = Path(line.strip())
            if not directory.is_absolute() or not directory.is_dir():
                raise ValueError(f"Cannot check environment directory: {directory}")
            directories.append(directory)
    protected = set(environment_references(root, directories)) | set(
        process_references(root)
    )
    for entry in Path("/proc/self/mountinfo").read_text().splitlines():
        mount = Path(entry.split()[4])
        if mount.is_relative_to(root):
            protected.update(
                path for path in root.glob(".release.*") if mount.is_relative_to(path)
            )
    return protected
