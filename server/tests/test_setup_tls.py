"""The optional browser hostname must never change the pinned native certificate."""

import os
import socket
import ssl
import subprocess
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest import TestCase
from unittest.mock import patch

from nex.hosted.setup_tls import browser_certificate, install_browser_certificate


def identity(folder, common_name, alt):
    cert, key = folder / f"{common_name}.crt", folder / f"{common_name}.key"
    subprocess.run(
        ["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "1",
         "-keyout", key, "-out", cert, "-subj", "/CN=" + common_name, "-addext", "subjectAltName=" + alt],
        capture_output=True, check=True, timeout=12,
    )
    key.chmod(0o600)
    return cert, key


def receive_certificate(server, name, cert):
    # An unmodified system-verifying client augmented only with this test's private CA.
    client = ssl.create_default_context(cafile=str(cert))
    left, right = socket.socketpair()
    left.settimeout(4)
    right.settimeout(4)

    def accept():
        with server.wrap_socket(left, server_side=True):
            pass

    with left, right, ThreadPoolExecutor(max_workers=1) as executor:
        done = executor.submit(accept)
        with client.wrap_socket(right, server_hostname=name) as connection:
            result = connection.getpeercert(binary_form=True)
        done.result()
        return result


class BrowserCertificateTests(TestCase):
    def test_private_ip_and_browser_present_independent_trusted_identities(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            address = "100.64.51.52"
            name = "host.tailnet.ts.net"
            ip_cert, ip_key = identity(root, address, "IP:" + address)
            dns_cert, dns_key = identity(root, name, "DNS:" + name)
            server = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
            server.load_cert_chain(ip_cert, ip_key)
            with patch.dict(os.environ, NEX_SETUP_HOSTNAME=name, NEX_SETUP_CERT=str(dns_cert), NEX_SETUP_KEY=str(dns_key)):
                self.assertEqual(install_browser_certificate(server)[0], name)
                dns_key.chmod(0o644)
                with self.assertRaises(ValueError):
                    browser_certificate()
            for target, cert in [(address, ip_cert), (name, dns_cert), (address, ip_cert)]:
                self.assertEqual(receive_certificate(server, target, cert), ssl.PEM_cert_to_DER_cert(cert.read_text()))

    def test_absent_or_incomplete_configuration(self):
        with patch.dict(os.environ, clear=True):
            self.assertIsNone(browser_certificate())
            for value in ("https://example.org", "host", "host.example.org:8765", "host.example.org"):
                with (self.subTest(value=value), patch.dict(os.environ, NEX_SETUP_HOSTNAME=value),
                      self.assertRaises(ValueError)):
                    browser_certificate()
