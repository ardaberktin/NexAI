"""Optional browser certificate on the private listener. Native clients retain the IP certificate."""

import logging
import os
import re
import ssl
import stat
from pathlib import Path

LABEL = re.compile(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?")
LOG = logging.getLogger(__name__)


def browser_certificate():
    hostname = os.environ.get("NEX_SETUP_HOSTNAME", "").lower()
    chain = os.environ.get("NEX_SETUP_CERT", "")
    key = os.environ.get("NEX_SETUP_KEY", "")
    if not (hostname or chain or key):
        return None
    labels = hostname.split(".")
    if (len(hostname) > 253 or len(labels) < 2 or labels[-1].isnumeric()
            or not all(LABEL.fullmatch(label) for label in labels)):
        raise ValueError("Use a DNS hostname without a scheme or port for the Nex setup page.")
    if not Path(key).is_absolute() or not Path(chain).is_absolute():
        raise ValueError("Set absolute certificate chain and private key paths for the Nex setup page.")
    try:
        info = Path(key).stat()
        if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.geteuid() or info.st_mode & 0o077
                or not Path(chain).is_file()):
            raise ValueError("The setup TLS key must be private to the Nex service account.")
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.minimum_version = ssl.TLSVersion.TLSv1_2
        # Never let OpenSSL prompt the service for a password during unattended startup.
        context.load_cert_chain(chain, key, password=lambda: b"")
    except OSError:
        raise ValueError("Check the Nex setup certificate chain and matching, readable private key.") from None
    return hostname, context


def install_browser_certificate(native):
    try:
        config = browser_certificate()
    except ValueError as error:
        LOG.warning("Nex setup hostname disabled. %s", error)
        return None
    if config:
        hostname, browser = config

        def choose(connection, name, _context):
            if name and name.lower() == hostname:
                connection.context = browser

        native.sni_callback = choose
    return config
