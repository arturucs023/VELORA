from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest import mock

from debrid_pelis.web import app as app_module


class LocalMediaTest(unittest.TestCase):
    def test_range_request(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "sample.mp4"
            path.write_bytes(b"0123456789")
            with mock.patch.object(app_module, "library_dirs", lambda: [folder]):
                app = app_module.create_app()
                client = app.test_client()
                response = client.get(
                    "/api/local/media",
                    query_string={"path": str(path)},
                    headers={"Range": "bytes=0-3"},
                )
            self.assertEqual(response.status_code, 206)
            self.assertEqual(response.data, b"0123")
            self.assertEqual(
                response.headers.get("Content-Range"), "bytes 0-3/10"
            )
            response.close()

    def test_rejects_path_outside_library(self):
        with tempfile.TemporaryDirectory() as folder:
            outside = Path(folder) / "outside.mp4"
            outside.write_bytes(b"1234")
            allowed = Path(folder) / "library"
            allowed.mkdir()
            with mock.patch.object(
                app_module, "library_dirs", lambda: [str(allowed)]
            ):
                app = app_module.create_app()
                client = app.test_client()
                response = client.get(
                    "/api/local/media",
                    query_string={"path": str(outside)},
                )
            self.assertEqual(response.status_code, 400)


if __name__ == "__main__":
    unittest.main()
