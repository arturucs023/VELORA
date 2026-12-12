from __future__ import annotations

import http.server
import os
import tempfile
import threading
import unittest
from pathlib import Path

from debrid_pelis import ui
from debrid_pelis.download import DirectLinkError, Downloader
from debrid_pelis.files import (
    FileEntry,
    flatten_files,
    plan_targets,
    prepare_dest,
    safe_name,
    select_entries,
)
from debrid_pelis.web import library as library_mod
from debrid_pelis.web.sources import _parse_stream


class FilesTest(unittest.TestCase):
    def test_safe_name_windows(self):
        self.assertEqual(safe_name('Movie: "Special"?*'), "Movie_ _Special___")
        self.assertEqual(safe_name("   "), "archivo")
        self.assertTrue(safe_name("CON.mkv").startswith("_"))

    def test_flatten_tree(self):
        tree = [
            {"n": "Movie.mkv", "s": 100, "l": "https://alldebrid.com/f/1"},
            {
                "n": "Subs",
                "e": [
                    {"n": "Spanish.srt", "s": 10, "l": "https://alldebrid.com/f/2"},
                ],
            },
        ]
        entries = flatten_files(tree)
        self.assertEqual(len(entries), 2)
        self.assertEqual(entries[1].path, ("Subs", "Spanish.srt"))
        self.assertEqual(entries[1].size, 10)

    def test_selection(self):
        entries = [
            FileEntry(("movie.mkv",), 500, "a"),
            FileEntry(("sample.mkv",), 20, "b"),
            FileEntry(("subs.srt",), 1, "c"),
        ]
        self.assertEqual(len(select_entries(entries)), 2)
        self.assertEqual(len(select_entries(entries, subs=True)), 3)
        self.assertEqual(len(select_entries(entries, all_files=True)), 3)

    def test_plan_single_file_is_flat(self):
        entries = [FileEntry(("folder", "movie.mkv"), 100, "a")]
        targets = plan_targets(Path("C:/out"), "Job", entries)
        self.assertEqual(targets[0][1], Path("C:/out/movie.mkv"))

    def test_prepare_dest(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "movie.mkv"
            path.write_bytes(b"x" * 10)
            self.assertEqual(prepare_dest(path, 10), (path, True))
            new_path, skipped = prepare_dest(path, 5)
            self.assertFalse(skipped)
            self.assertNotEqual(new_path, path)
            self.assertTrue(new_path.name.startswith("movie (2)"))


class UiTest(unittest.TestCase):
    def test_sizes(self):
        self.assertEqual(ui.human_size(0), "0 B")
        self.assertEqual(ui.human_size(1024), "1.0 KB")
        self.assertEqual(ui.human_size(1024**3), "1.0 GB")
        self.assertEqual(ui.human_size(None), "?")

    def test_duration(self):
        self.assertEqual(ui.human_duration(65), "1m 05s")
        self.assertEqual(ui.human_duration(3660), "1h 01m")


class SourcesTest(unittest.TestCase):
    def test_parse_torrentio_stream(self):
        stream = {
            "name": "Torrentio\n1080p",
            "title": (
                "The.Movie.1999.1080p.BluRay.x264-GRP\n"
                "\U0001F464 12 \U0001F4BE 2.5 GB \u2699\uFE0F 1337x"
            ),
            "infoHash": "ABCDEF1234567890ABCDEF1234567890ABCDEF12",
            "fileIdx": 1,
            "behaviorHints": {"filename": "The.Movie.1999.mkv"},
        }
        parsed = _parse_stream(stream, "Torrentio")
        self.assertIsNotNone(parsed)
        assert parsed is not None
        self.assertEqual(parsed["quality"], "1080p")
        self.assertEqual(parsed["seeders"], 12)
        self.assertAlmostEqual(parsed["size"], int(2.5 * 1024**3))
        self.assertEqual(parsed["filename"], "The.Movie.1999.mkv")
        self.assertEqual(parsed["kind"], "magnet")
        self.assertTrue(parsed["magnet"].startswith("magnet:?xt=urn:btih:"))

    def test_parse_autoscraper_stream(self):
        parsed = _parse_stream(
            {
                "name": "⭐ 1080p\n⚡ Directo",
                "description": "🔊 Español\n💾 2.7 GB · 📡 MP4\n🎬 Directo: Cinefilia",
                "url": "https://cdn.example.com/movie.mp4?token=1",
                "behaviorHints": {
                    "filename": "Pelicula.mp4",
                    "videoSize": 2675560546,
                    "proxyHeaders": {"request": {"Referer": "https://example.com/"}},
                },
            },
            "Auto-Scraper",
        )
        self.assertIsNotNone(parsed)
        assert parsed is not None
        self.assertTrue(parsed["direct"])
        self.assertEqual(parsed["kind"], "direct")
        self.assertEqual(parsed["language"], "es")
        self.assertEqual(parsed["stream_type"], "MP4")
        self.assertIn("Referer", parsed["headers"])

    def test_parse_direct_url(self):
        parsed = _parse_stream(
            {
                "name": "Addon",
                "title": "Movie 1080p",
                "url": "https://example.com/video.mp4",
            },
            "Addon",
        )
        self.assertIsNotNone(parsed)
        assert parsed is not None
        self.assertEqual(parsed["kind"], "direct")
        self.assertTrue(parsed["direct"])
        self.assertFalse(parsed["downloadable"])
        self.assertEqual(parsed["url"], "https://example.com/video.mp4")


class LibraryTest(unittest.TestCase):
    def _touch(self, path: Path, size: int = 6 * 1024 * 1024):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"")
        os.truncate(path, size)

    def test_movie_parse(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            path = root / "The.Movie.1999.1080p.BluRay.x264.mkv"
            self._touch(path)
            media = library_mod._parse_file(path, path.relative_to(root), root)
            self.assertIsNotNone(media)
            assert media is not None
            self.assertEqual(media.kind, "movie")
            self.assertEqual(media.title, "The Movie")
            self.assertEqual(media.year, "1999")

    def test_series_parse(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            path = root / "Show.Name.S01E02.1080p.mkv"
            self._touch(path)
            media = library_mod._parse_file(path, path.relative_to(root), root)
            self.assertIsNotNone(media)
            assert media is not None
            self.assertEqual(media.kind, "series")
            self.assertEqual(media.title, "Show Name")
            self.assertEqual((media.season, media.episode), (1, 2))

    def test_series_folder_fallback(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            path = root / "Show (2019)" / "Season 1" / "S01E03.mkv"
            self._touch(path)
            media = library_mod._parse_file(path, path.relative_to(root), root)
            self.assertIsNotNone(media)
            assert media is not None
            self.assertEqual(media.title, "Show")
            self.assertEqual(media.year, "2019")


class _RangeHandler(http.server.BaseHTTPRequestHandler):
    payload = bytes(range(256)) * 4096
    last_range: str | None = None

    def do_GET(self):  # noqa: N802
        if self.path == "/missing":
            self.send_response(404)
            self.end_headers()
            return
        range_header = self.headers.get("Range")
        type(self).last_range = range_header
        if range_header:
            start = int(range_header.split("=")[1].split("-")[0])
            body = self.payload[start:]
            self.send_response(206)
            self.send_header(
                "Content-Range", f"bytes {start}-{len(self.payload) - 1}/{len(self.payload)}"
            )
        else:
            body = self.payload
            self.send_response(200)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Content-Type", "application/octet-stream")
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *_args):
        pass


class DownloaderTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _RangeHandler)
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()
        cls.url = f"http://127.0.0.1:{cls.server.server_address[1]}/video.bin"

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()

    def test_full_download_and_resume(self):
        with tempfile.TemporaryDirectory() as tmp:
            dest = Path(tmp) / "video.bin"
            Downloader().download(self.url, dest, len(_RangeHandler.payload))
            self.assertEqual(dest.read_bytes(), _RangeHandler.payload)

            resumed = Path(tmp) / "resume.bin"
            part = resumed.with_name(resumed.name + ".part")
            part.write_bytes(_RangeHandler.payload[:5000])
            _RangeHandler.last_range = None
            Downloader().download(self.url, resumed, len(_RangeHandler.payload))
            self.assertEqual(resumed.read_bytes(), _RangeHandler.payload)
            self.assertEqual(_RangeHandler.last_range, "bytes=5000-")
            self.assertFalse(part.exists())

    def test_bad_url_raises(self):
        with tempfile.TemporaryDirectory() as tmp:
            url = f"http://127.0.0.1:{self.server.server_address[1]}/missing"
            with self.assertRaises(DirectLinkError):
                Downloader().download(url, Path(tmp) / "x", 10)


if __name__ == "__main__":
    unittest.main()
