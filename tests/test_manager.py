from __future__ import annotations

import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from debrid_pelis.jobs import JobStore
from debrid_pelis.web import manager as manager_module
from debrid_pelis.web.manager import DownloadManager
from tests.test_core import _RangeHandler


class FakeAllDebrid:
    payload_size = len(_RangeHandler.payload)
    unlock_url = ""

    def __init__(self, api_key=None, timeout=None):
        self.api_key = api_key
        self.timeout = timeout

    def upload_magnets(self, magnets):
        return [
            {
                "magnet": magnets[0],
                "id": 1,
                "name": "Test.Movie.1999.1080p.mkv",
                "size": self.payload_size,
                "ready": False,
            }
        ]

    def magnet_status(self, magnet_id=None, status=None):
        return [
            {
                "id": 1,
                "filename": "Test.Movie.1999.1080p.mkv",
                "size": self.payload_size,
                "status": "Ready",
                "statusCode": 4,
                "downloaded": self.payload_size,
                "downloadSpeed": 0,
                "seeders": 5,
            }
        ]

    def magnet_files(self, magnet_ids):
        return [
            {
                "id": "1",
                "files": [
                    {
                        "n": "Test.Movie.1999.1080p.mkv",
                        "s": self.payload_size,
                        "l": "https://alldebrid.test/f/abc",
                    },
                    {"n": "sample.mkv", "s": 10, "l": "https://alldebrid.test/f/sample"},
                ],
            }
        ]

    def unlock(self, link, password=None):
        return {"link": self.unlock_url, "filesize": self.payload_size}

    def link_infos(self, links, password=None):
        return [
            {
                "link": links[0],
                "filename": "Test.Movie.1999.1080p.mkv",
                "size": self.payload_size,
                "host": "test",
            }
        ]

    def delete_magnet(self, magnet_id):
        return {}


class ManagerTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import http.server
        import threading

        cls.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _RangeHandler)
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()
        cls.url = f"http://127.0.0.1:{cls.server.server_address[1]}/movie.bin"
        FakeAllDebrid.unlock_url = cls.url

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()

    def _manager(self, tmp: str) -> DownloadManager:
        return manager_module.DownloadManager(store=JobStore(Path(tmp) / "jobs.json"))

    def test_download_flow(self):
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(
            manager_module, "AllDebrid", FakeAllDebrid
        ), mock.patch.object(manager_module, "download_dir", lambda: Path(tmp)):
            manager = self._manager(tmp)
            try:
                job_id = manager.add_download(
                    {
                        "magnet": "magnet:?xt=urn:btih:" + "a" * 40,
                        "name": "Test Movie",
                        "filename": "Test.Movie.1999.1080p.mkv",
                        "imdb_id": "tt0000001",
                    }
                )
                deadline = time.time() + 10
                snapshot = None
                while time.time() < deadline:
                    snapshot = manager.snapshot()
                    job = next(item for item in snapshot["jobs"] if item["id"] == job_id)
                    if job["phase"] in ("completado", "error"):
                        break
                    time.sleep(0.1)
                assert snapshot is not None
                job = next(item for item in snapshot["jobs"] if item["id"] == job_id)
                self.assertEqual(job["phase"], "completado", job)
                path = Path(job["path"])
                self.assertTrue(path.is_file())
                self.assertEqual(path.read_bytes(), _RangeHandler.payload)
                self.assertEqual(path.name, "Test.Movie.1999.1080p.mkv")
            finally:
                manager.executor.shutdown(wait=True)

    def test_stream_flow(self):
        played = []

        def fake_play(target, settings):
            played.append(target)
            return "VLC"

        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(
            manager_module, "AllDebrid", FakeAllDebrid
        ), mock.patch.object(manager_module, "download_dir", lambda: Path(tmp)), mock.patch.object(
            manager_module, "play", fake_play
        ):
            manager = self._manager(tmp)
            try:
                stream_id = manager.add_stream(
                    {
                        "magnet": "magnet:?xt=urn:btih:" + "b" * 40,
                        "name": "Test Movie",
                        "filename": "Test.Movie.1999.1080p.mkv",
                    }
                )
                deadline = time.time() + 10
                state = None
                while time.time() < deadline:
                    state = manager.get_stream(stream_id)
                    if state and state["phase"] in ("reproduciendo", "error"):
                        break
                    time.sleep(0.1)
                assert state is not None
                self.assertEqual(state["phase"], "reproduciendo", state)
                self.assertEqual(played, [self.url])
                self.assertFalse((Path(tmp) / "Test.Movie.1999.1080p.mkv").exists())
            finally:
                manager.executor.shutdown(wait=True)

    def test_stream_browser_mode_returns_url_without_vlc(self):
        played = []

        def fake_play(target, settings):
            played.append(target)
            return "VLC"

        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(
            manager_module, "AllDebrid", FakeAllDebrid
        ), mock.patch.object(
            manager_module, "download_dir", lambda: Path(tmp)
        ), mock.patch.object(
            manager_module, "play", fake_play
        ):
            manager = self._manager(tmp)
            try:
                stream_id = manager.add_stream(
                    {
                        "magnet": "magnet:?xt=urn:btih:" + "c" * 40,
                        "name": "Test Movie",
                        "filename": "Test.Movie.1999.1080p.mkv",
                        "browser": True,
                    }
                )
                deadline = time.time() + 10
                state = None
                while time.time() < deadline:
                    state = manager.get_stream(stream_id)
                    if state and state["phase"] in ("listo", "error"):
                        break
                    time.sleep(0.1)
                assert state is not None
                self.assertEqual(state["phase"], "listo", state)
                self.assertEqual(state["stream_url"], self.url)
                self.assertEqual(played, [])
            finally:
                manager.executor.shutdown(wait=True)

    def test_direct_browser_mode_skips_vlc_and_alldebrid(self):
        played = []

        def fake_play(target, settings):
            played.append(target)
            return "VLC"

        class ExplodingAllDebrid:
            def __init__(self, *args, **kwargs):
                raise AssertionError("AllDebrid no debe usarse en una fuente directa")

        target = "http://127.0.0.1:8765/api/stream/proxy/test"
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(
            manager_module, "AllDebrid", ExplodingAllDebrid
        ), mock.patch.object(
            manager_module, "download_dir", lambda: Path(tmp)
        ), mock.patch.object(
            manager_module, "play", fake_play
        ):
            manager = self._manager(tmp)
            try:
                stream_id = manager.add_stream(
                    {"url": target, "direct": True, "browser": True}
                )
                deadline = time.time() + 10
                state = None
                while time.time() < deadline:
                    state = manager.get_stream(stream_id)
                    if state and state["phase"] in ("listo", "error"):
                        break
                    time.sleep(0.1)
                assert state is not None
                self.assertEqual(state["phase"], "listo", state)
                self.assertEqual(state["stream_url"], target)
                self.assertEqual(played, [])
            finally:
                manager.executor.shutdown(wait=True)

    def test_direct_stream_does_not_use_alldebrid(self):
        played = []

        def fake_play(target, settings):
            played.append(target)
            return "VLC"

        class ExplodingAllDebrid:
            def __init__(self, *args, **kwargs):
                raise AssertionError("AllDebrid no debe usarse en una fuente directa")

        target = "http://127.0.0.1:8765/api/online/vidara/test123"
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(
            manager_module, "AllDebrid", ExplodingAllDebrid
        ), mock.patch.object(
            manager_module, "download_dir", lambda: Path(tmp)
        ), mock.patch.object(
            manager_module, "play", fake_play
        ), mock.patch.object(
            manager_module.DownloadManager,
            "_validate_direct",
            lambda self, source: None,
        ):
            manager = self._manager(tmp)
            try:
                stream_id = manager.add_stream(
                    {
                        "url": target,
                        "direct": True,
                        "name": "Serie S01E01",
                    }
                )
                deadline = time.time() + 10
                state = None
                while time.time() < deadline:
                    state = manager.get_stream(stream_id)
                    if state and state["phase"] in ("reproduciendo", "error"):
                        break
                    time.sleep(0.1)
                assert state is not None
                self.assertEqual(state["phase"], "reproduciendo", state)
                self.assertEqual(played, [target])
            finally:
                manager.executor.shutdown(wait=True)


if __name__ == "__main__":
    unittest.main()
