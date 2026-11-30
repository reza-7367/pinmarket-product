import os
import socket
import tempfile
import threading
import uuid
from pathlib import Path

from django.test import SimpleTestCase, override_settings
from nacl.signing import VerifyKey

from catalog.security.envelope import encode
from catalog.security.product_create import build_product_create_envelope
from catalog.security.signer_client import SignerRejected, request_signature
from catalog.security.signer_daemon import UnixCommandSigner, _validate_envelope
from catalog.security.signing import Ed25519CommandSigner, SignerConfigurationError


class IsolatedSignerBoundaryTests(SimpleTestCase):
    def setUp(self):
        self.seed = bytes(range(32))
        self.signer = Ed25519CommandSigner(key_id="catalog-test-v1", seed=self.seed)

    def _envelope(self):
        return build_product_create_envelope(
            key_id="catalog-test-v1", actor_id=201, category_id=10,
            authority_scope_type=3, authority_scope_id=40, command_id=uuid.uuid4(),
        )

    def test_daemon_rejects_non_product_create_envelopes(self):
        from dataclasses import replace
        envelope = self._envelope()
        invalid = replace(envelope, operation="ROLE_GRANT")
        with self.assertRaises(ValueError):
            _validate_envelope(encode(invalid), self.signer)

    def test_signer_rejects_hardlinked_seed_file(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "seed"
            alias = Path(directory) / "seed-alias"
            path.write_bytes(self.seed)
            os.chmod(path, 0o600)
            os.link(path, alias)
            with self.assertRaises(SignerConfigurationError):
                Ed25519CommandSigner.from_seed_file(key_id="catalog-test-v1", path=str(path))

    def test_daemon_refuses_same_os_identity_for_signer_and_web(self):
        with tempfile.TemporaryDirectory() as directory:
            seed_path = Path(directory) / "seed"
            seed_path.write_bytes(self.seed)
            os.chmod(seed_path, 0o600)
            with self.assertRaises(RuntimeError):
                UnixCommandSigner(
                    socket_path=str(Path(directory) / "sock"), seed_file=str(seed_path),
                    key_id="catalog-test-v1", allowed_uid=os.geteuid(), allowed_gid=os.getegid(),
                )

    def test_unix_socket_signer_round_trip_and_peer_uid_enforcement(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            seed_path = root / "seed"
            seed_path.write_bytes(self.seed)
            os.chmod(seed_path, 0o600)
            socket_path = str(root / "command.sock")
            # Constructor requires a distinct UID. The test then sets the peer
            # UID to this process to exercise the local IPC codec without sudo.
            service = UnixCommandSigner(
                socket_path=socket_path, seed_file=str(seed_path), key_id="catalog-test-v1",
                allowed_uid=os.geteuid() + 1, allowed_gid=os.getegid(),
            )
            service.allowed_uid = os.geteuid()
            service.open()
            thread = threading.Thread(target=service.serve_forever, daemon=True)
            # serve_forever sees an already-open socket and starts accepting.
            thread.start()
            try:
                message = encode(self._envelope())
                with override_settings(CATALOG_SIGNER_SOCKET_PATH=socket_path):
                    signature = request_signature(message)
                VerifyKey(self.signer.public_key).verify(message, signature)
            finally:
                service._stop.set()
                thread.join(timeout=2)
                service.close()

    def test_daemon_rejects_unauthorized_peer(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            seed_path = root / "seed"
            seed_path.write_bytes(self.seed)
            os.chmod(seed_path, 0o600)
            socket_path = str(root / "command.sock")
            service = UnixCommandSigner(
                socket_path=socket_path, seed_file=str(seed_path), key_id="catalog-test-v1",
                allowed_uid=os.geteuid() + 1, allowed_gid=os.getegid(),
            )
            service.open()
            thread = threading.Thread(target=service.serve_forever, daemon=True)
            thread.start()
            try:
                # Authenticate the rejection frame directly. The production
                # client sends its request immediately after connect; an
                # unauthorized peer may be closed before that write completes,
                # which correctly maps to SignerUnavailable rather than a
                # deterministic SignerRejected response.
                with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as client:
                    client.settimeout(2)
                    client.connect(socket_path)
                    response = bytearray()
                    while len(response) < 65:
                        chunk = client.recv(65 - len(response))
                        if not chunk:
                            break
                        response.extend(chunk)
                self.assertEqual(len(response), 65)
                self.assertEqual(response[0], 1)
            finally:
                service._stop.set()
                thread.join(timeout=2)
                service.close()
