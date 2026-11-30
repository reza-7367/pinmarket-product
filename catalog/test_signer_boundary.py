import os
import socket
import tempfile
import threading
import time
import uuid
from pathlib import Path
from unittest.mock import patch

from django.test import SimpleTestCase, override_settings
from nacl.signing import VerifyKey

from catalog.security.envelope import encode
from catalog.security.product_create import build_product_create_envelope
from catalog.security.signer_client import SignerRejected, request_signature
from catalog.security.signer_daemon import UnixCommandSigner
from catalog.security.signing import Ed25519CommandSigner


class IsolatedSignerBoundaryTests(SimpleTestCase):
    def setUp(self):
        self.seed = bytes(range(32))
        self.signer = Ed25519CommandSigner(key_id="catalog-test-v1", seed=self.seed)

    def _envelope(self):
        return build_product_create_envelope(
            key_id="catalog-test-v1", actor_id=201, category_id=10,
            authority_scope_type=3, authority_scope_id=40, command_id=uuid.uuid4(),
        )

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
                message = encode(self._envelope())
                with override_settings(CATALOG_SIGNER_SOCKET_PATH=socket_path):
                    with self.assertRaises(SignerRejected):
                        request_signature(message)
            finally:
                service._stop.set()
                thread.join(timeout=2)
                service.close()
