from __future__ import annotations

import os
import socket
import threading
import unittest
from unittest import mock

from debrid_pelis import proxy


class ProxyTest(unittest.TestCase):
    def test_socks5_handshake(self):
        server = socket.socket()
        server.bind(("127.0.0.1", 0))
        server.listen(1)
        port = server.getsockname()[1]

        def serve():
            try:
                connection, _address = server.accept()
                with connection:
                    if connection.recv(3) == b"\x05\x01\x00":
                        connection.sendall(b"\x05\x00")
            finally:
                server.close()

        thread = threading.Thread(target=serve, daemon=True)
        thread.start()
        self.assertTrue(proxy._socks5_ready(port, timeout=1))
        thread.join(timeout=2)

    def test_activate_socks_proxy(self):
        with mock.patch.dict(os.environ, {}, clear=True):
            proxy.activate_proxy("socks5h://127.0.0.1:9150")
            self.assertEqual(
                os.environ["ALL_PROXY"], "socks5h://127.0.0.1:9150"
            )
            self.assertIn("api.alldebrid.com", os.environ["NO_PROXY"])
            self.assertIn("127.0.0.1", os.environ["NO_PROXY"])
            self.assertNotIn("HTTP_PROXY", os.environ)

    def test_activate_http_proxy(self):
        with mock.patch.dict(os.environ, {}, clear=True):
            proxy.activate_proxy("http://127.0.0.1:8080")
            self.assertEqual(
                os.environ["HTTPS_PROXY"], "http://127.0.0.1:8080"
            )
            self.assertEqual(os.environ["HTTP_PROXY"], "http://127.0.0.1:8080")

    def test_detect_tor_proxy(self):
        with mock.patch.object(
            proxy, "_candidate_ports", return_value=[9999, 9150]
        ):
            with mock.patch.object(
                proxy, "_socks5_ready", side_effect=[False, True]
            ):
                self.assertEqual(
                    proxy.detect_tor_proxy(), "socks5h://127.0.0.1:9150"
                )

    def test_detect_mullvad_proxy(self):
        with mock.patch.object(
            proxy, "_socks5_ready", return_value=True
        ) as ready:
            self.assertEqual(
                proxy.detect_mullvad_proxy(), "socks5h://10.64.0.1:1080"
            )
            ready.assert_called_once_with(1080, host="10.64.0.1")
        with mock.patch.object(proxy, "_socks5_ready", return_value=False):
            self.assertIsNone(proxy.detect_mullvad_proxy())


if __name__ == "__main__":
    unittest.main()
