import json
import socket
import ssl
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from nex.initialize import initialize
from nex.network import TAILSCALE_INTERFACE, InterfaceBinding, TailnetEndpoint


class TailnetEndpointTests(unittest.TestCase):
    def test_uses_tailscale_address_and_preserves_identity(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            result = subprocess.CompletedProcess([], 0, stdout="100.64.10.20\n")
            with patch("nex.network.subprocess.run", return_value=result):
                endpoint = TailnetEndpoint.current(root)

            self.assertEqual(endpoint.address, "100.64.10.20")
            self.assertEqual(endpoint.identity, root / "tailnet-tls" / endpoint.address)
            endpoint.provision()
            original = endpoint.certificate.read_bytes()
            context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
            context.load_cert_chain(endpoint.certificate, endpoint.key)
            endpoint.provision()

            self.assertEqual(endpoint.certificate.read_bytes(), original)
            self.assertEqual(endpoint.key.stat().st_mode & 0o077, 0)

    def test_refuses_addresses_outside_the_tailnet_range(self):
        for address in ("192.168.0.2", "127.0.0.1", "100.128.0.1", ""):
            result = subprocess.CompletedProcess([], 0, stdout=address)
            with (self.subTest(address=address), patch("nex.network.subprocess.run", return_value=result),
                  self.assertRaises(ValueError)):
                TailnetEndpoint.current(Path("/unused"))


class InterfaceBindingTests(unittest.TestCase):
    def test_keeps_current_binding_and_waits_for_replacement_to_be_ready(self):
        address = "100.64.10.20"
        listener = Mock()
        with (patch.object(socket, "SO_BINDTODEVICE", 25, create=True),
              patch.object(socket, "if_nametoindex", return_value=4) as interface_index,
              patch.object(socket, "socket") as make_socket):
            binding = InterfaceBinding.bind(listener, TAILSCALE_INTERFACE)
            listener.setsockopt.assert_called_once_with(socket.SOL_SOCKET, socket.SO_BINDTODEVICE, b"tailscale0\0")
            self.assertFalse(binding.replacement_ready(address))

            interface_index.side_effect = OSError("Interface removed")
            self.assertFalse(binding.replacement_ready(address))
            make_socket.assert_not_called()

            interface_index.side_effect = None
            interface_index.return_value = 16
            probe = make_socket.return_value.__enter__.return_value
            probe.bind.side_effect = OSError("Address not assigned")
            self.assertFalse(binding.replacement_ready(address))

            probe.reset_mock(side_effect=True)
            self.assertTrue(binding.replacement_ready(address))
            probe.setsockopt.assert_called_once_with(socket.SOL_SOCKET, socket.SO_BINDTODEVICE, b"tailscale0\0")
            probe.bind.assert_called_once_with((address, 0))
            probe.listen.assert_not_called()
            self.assertEqual(make_socket.return_value.__exit__.call_count, 2)


class ArchiveInitializationTests(unittest.TestCase):
    def test_creates_private_credentials_once(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder) / "archive"
            initialize(root, 48, 2)
            access = root / "access.json"
            first = access.read_bytes()
            config = json.loads(first)
            self.assertEqual(config["audio_quota_bytes"], 48 * 2**30)
            self.assertEqual(config["min_free_bytes"], 2 * 2**30)
            self.assertEqual(set(config["keys"]), {"admin"})
            self.assertGreaterEqual(len(config["keys"]["admin"]), 40)
            for path in (root, root / "assets", access):
                self.assertEqual(path.stat().st_mode & 0o077, 0)
            initialize(root, 72, 6)
            self.assertEqual(access.read_bytes(), first)

    def test_refuses_a_shared_archive_directory(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder) / "shared"
            root.mkdir(mode=0o755)
            root.chmod(0o755)
            with self.assertRaisesRegex(ValueError, "chmod 700"):
                initialize(root, 48, 2)
            self.assertFalse((root / "access.json").exists())
