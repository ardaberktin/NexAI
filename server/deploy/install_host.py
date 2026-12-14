"""Fresh-host systemd user install. Never adopt an existing archive or replace local units."""

import argparse
import os
import pwd
import re
import shutil
import sqlite3
import subprocess
import sys
from pathlib import Path

SOURCE = Path(__file__).resolve().parent.parent
HOME = Path.home()
HOST = HOME / ".local/share/nex-server"
SERVER = HOST / "server"
PYTHON = HOST / "venv/bin/python"
DATA = HOST.parent / "nex-data"
UNITS = HOME / ".config/systemd/user"
MARKER = HOST / ".managed-v1"
SETUP = HOST / "setup.env"
NAMES = ("nex-storage.service", "nex.service", "nex-live.service")
SETTINGS = ("NEX_SETUP_HOSTNAME", "NEX_SETUP_CERT", "NEX_SETUP_KEY", "NEX_SETUP_USER_ID")
PACKAGES = ("python3.12-venv", "bubblewrap", "ca-certificates", "curl", "openssl", "fuse3", "gocryptfs")


def require(condition, message):
    if not condition:
        raise ValueError(message)


def output(*args):
    return subprocess.check_output(args, text=True).strip()


def userctl(*args):
    subprocess.run(["systemctl", "--user", *args], check=True)


def check_host():
    require(sys.platform == "linux" and os.getuid() != 0 and HOME == Path(pwd.getpwuid(os.getuid()).pw_dir),
            "Run as the non-root Linux service user in their login session.")
    require(Path(os.environ.get("XDG_CONFIG_HOME", HOME / ".config")) == HOME / ".config",
            "The bundled units use the default ~/.config systemd user directory.")
    require(Path("/usr/bin/tailscale").is_file(), "Install Tailscale and join your private network first.")
    require(output("/usr/bin/tailscale", "ip", "-4") and Path("/sys/class/net/tailscale0").is_dir(),
            "Connect Tailscale in kernel networking mode first.")
    require(output("systemctl", "--user", "show", "-p", "Version", "--value"),
            "Run from a login session with a systemd user manager.")
    with sqlite3.connect(":memory:") as db:
        db.execute("CREATE VIRTUAL TABLE search USING fts5(body)")


def check_fresh():
    paths = [HOST, DATA, DATA.with_name(DATA.name + ".encrypted"), HOME / ".config/nex/storage"]
    paths += [UNITS / (name + suffix) for name in NAMES for suffix in ("", ".d")]
    for path in paths:
        require(not os.path.lexists(path), f"Existing path at {path}. This installer only initializes fresh hosts.")
    for name in NAMES:
        result = subprocess.run(["systemctl", "--user", "show", name, "-p", "LoadState", "--value"],
                                capture_output=True, text=True, check=False)
        require(result.stdout.strip() == "not-found", f"Check for an existing {name} before installing.")


def setup_environment():
    values = {key: os.environ[key] for key in SETTINGS if key in os.environ}
    for key, value in values.items():
        require(re.fullmatch(r"[A-Za-z0-9/_@+. -]+", value), f"Use a plain hostname, user ID or path for {key}.")
        if key in ("NEX_SETUP_CERT", "NEX_SETUP_KEY"):
            require(Path(value).is_absolute(), f"Use an absolute path for {key}.")
    require(len(values.keys() & set(SETTINGS[:3])) in (0, 3),
            "Set NEX_SETUP_HOSTNAME, NEX_SETUP_CERT and NEX_SETUP_KEY together.")
    return "".join(f"{key}='{value}'\n" for key, value in values.items())


def prerequisites(check):
    missing = []
    for package in PACKAGES:
        result = subprocess.run(["dpkg-query", "-W", "-f=${Status}", package],
                                capture_output=True, text=True, check=False)
        if result.stdout != "install ok installed":
            missing.append(package)
    if missing:
        require(not check, "Missing Ubuntu packages: " + " ".join(missing))
        print("Installing host packages:", *missing, flush=True)
        subprocess.run(["sudo", "apt-get", "install", "--no-install-recommends", "--no-remove", "-y", *missing],
                       check=True)
    require(os.access("/dev/fuse", os.R_OK | os.W_OK), "Allow this user to access /dev/fuse.")
    require(re.search(r"\bgocryptfs v?(?:[2-9]|\d{2,})\.", output("gocryptfs", "-version")),
            "Use gocryptfs 2 or later.")
    uid = str(os.getuid())
    if output("loginctl", "show-user", uid, "-p", "Linger", "--value") != "yes":
        require(not check, "User services need lingering to start at boot. Installation enables it.")
        print("Enabling startup after reboot for this user account.", flush=True)
        subprocess.run(["sudo", "loginctl", "enable-linger", uid], check=True)


def prepare(environment):
    HOST.mkdir(mode=0o700, parents=True)
    try:
        SERVER.mkdir()
        for folder in ("nex", "deploy"):
            shutil.copytree(SOURCE / folder, SERVER / folder,
                            ignore=shutil.ignore_patterns("__pycache__", "*.pyc", ".DS_Store"))
        for item in SOURCE.glob("requirements*.txt"):
            shutil.copy2(item, SERVER)
        subprocess.run([sys.executable, "-m", "venv", HOST / "venv"], check=True)
        subprocess.run([PYTHON, "-m", "pip", "install", "-r", "requirements-assistant.txt",
                        "-r", "requirements-camera.txt"], cwd=SERVER, check=True)
        validation = ("from nex.hosted.setup_tls import browser_certificate\n"
                      "from nex.hosted.tailnet import configured_user\nbrowser_certificate()\nconfigured_user()")
        subprocess.run([PYTHON, "-B", "-c", validation], cwd=SERVER, check=True)
        SETUP.write_text(environment)
        MARKER.touch(exist_ok=False)
    except (OSError, subprocess.CalledProcessError, KeyboardInterrupt):
        # This directory was created exclusively above. No units, keys or data have been created yet.
        shutil.rmtree(HOST)
        raise


def unit_files():
    deploy = SERVER / "deploy"
    for name in NAMES[:2]:
        yield UNITS / name, (deploy / name).read_text()
    for name in NAMES[1:]:
        yield UNITS / f"{name}.d/10-managed-storage.conf", (deploy / "managed-storage.conf").read_text()
    yield UNITS / "nex.service.d/15-setup.conf", "[Service]\nEnvironmentFile=%h/.local/share/nex-server/setup.env\n"


def install_units():
    for path, content in unit_files():
        path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        if os.path.lexists(path):
            require(not path.is_symlink() and path.is_file() and path.read_text() == content,
                    f"Local unit settings changed. Preserving {path}.")
        else:
            with path.open("x") as stream:
                stream.write(content)
    userctl("daemon-reload")
    userctl("enable", "--now", *NAMES[:2])


def links():
    for name in NAMES[:2]:
        userctl("is-active", "--quiet", name)
    require(DATA.is_mount(), "Storage is not mounted. Check nex-storage.service.")
    link = subprocess.check_output([PYTHON, "-B", "-m", "nex", "--data", DATA, "account", "server-link"],
                                   cwd=SERVER, text=True).strip()
    print("Paste this server link into Nex on Mac or iPhone from the authorized Tailscale account:")
    print(link)
    for line in SETUP.read_text().splitlines():
        if line.startswith("NEX_SETUP_HOSTNAME="):
            host = line.split("=", 1)[1].strip("'")
            print(f"Browser setup: https://{host}:8765/setup/")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    flags = parser.add_mutually_exclusive_group()
    flags.add_argument("--check", action="store_true", help="check prerequisites or an installed server without changes")
    flags.add_argument("--links", action="store_true", help="show an installed server's setup links")
    args = parser.parse_args()
    os.umask(0o077)
    check_host()
    if MARKER.is_file():
        require(not HOST.is_symlink() and not MARKER.is_symlink() and HOST.stat().st_uid == os.getuid()
                and HOST.stat().st_mode & 0o077 == 0, "Check installation directory permissions.")
    else:
        require(not args.links, "Install the managed server first.")
        check_fresh()
        environment = setup_environment()
        prerequisites(args.check)
        if args.check:
            print("Host is ready for a fresh Nex installation.")
            return
        prepare(environment)
    if not args.check and not args.links:
        install_units()
    links()


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, sqlite3.Error, subprocess.CalledProcessError) as exc:
        sys.exit(f"Nex setup stopped. {exc}")
