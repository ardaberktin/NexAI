"""Run the real Swift setup transport against a disposable loopback HTTPS server."""

import base64
import hashlib
import ssl
import subprocess
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path


class SetupHandler(BaseHTTPRequestHandler):
    def do_GET(self):
        self.server.requests.append(self.path)
        body = b"x" * (4097 if self.path == "/oversize" else 4096)
        if self.path == "/redirect":
            self.send_response(302)
            self.send_header("Location", "/v2/auth/setup-status")
            body = b""
        else:
            self.send_response(200)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


def certificate(directory):
    config = directory / "openssl.cnf"
    config.write_text("""[req]
prompt = no
distinguished_name = subject
x509_extensions = tls
[subject]
CN = 127.0.0.1
[tls]
subjectAltName = IP:127.0.0.1
extendedKeyUsage = serverAuth
""")
    cert, key = directory / "cert.pem", directory / "key.pem"
    subprocess.run([
        "openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "1",
        "-sha256", "-config", config, "-keyout", key, "-out", cert,
    ], check=True, stderr=subprocess.PIPE)
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain(cert, key)
    der = ssl.PEM_cert_to_DER_cert(cert.read_text())
    return context, base64.b64encode(hashlib.sha256(der).digest()).decode()


def check(directory):
    apple = Path(__file__).resolve().parents[1]
    binary = directory / "setup-tls-check"
    subprocess.run([
        "xcrun", "--sdk", "macosx", "swiftc", "-warnings-as-errors", "-o", binary, "tests/SetupTLSCheck.swift",
        "Nex/HostedAccount.swift", "Nex/NexServerSetup.swift", "Nex/Connection.swift", "Nex/Types.swift",
    ], check=True, cwd=apple)
    context, pin = certificate(directory)
    with ThreadingHTTPServer(("127.0.0.1", 0), SetupHandler) as server:
        server.requests = []
        server.socket = context.wrap_socket(server.socket, server_side=True)
        worker = threading.Thread(target=server.serve_forever, daemon=True)
        worker.start()
        try:
            address = f"https://127.0.0.1:{server.server_port}"
            subprocess.run([binary, address, pin], check=True, timeout=30)
        finally:
            server.shutdown()
            worker.join()
        # Neither a bad pin nor an untrusted discovery certificate may send a GET.
        if server.requests != ["/v2/auth/setup-status", "/oversize", "/redirect"]:
            raise AssertionError(f"Unexpected HTTP requests: {server.requests}")
    print("Setup TLS checks passed")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as temporary:
        check(Path(temporary))
