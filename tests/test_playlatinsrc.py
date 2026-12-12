from __future__ import annotations

import unittest
from unittest import mock

from debrid_pelis.web import playlatinsrc as pl


class PlayLatinSRCTest(unittest.TestCase):
    def test_movie_candidates_only_castellano(self):
        payload = {
            "ok": True,
            "type": "movie",
            "sources": [
                {"name": "dropload.io", "url": "https://x/1", "version": "latino"},
                {"name": "supervideo.tv", "url": "https://x/2", "version": "castellano"},
                {"name": "doodstream.com", "url": "https://x/3", "version": "subtitulado"},
                {"name": "mixdrop.ag", "url": "https://x/4", "version": "Castellano"},
            ],
        }
        candidates = pl._movie_candidates(payload)
        self.assertEqual([item["name"] for item in candidates], ["supervideo.tv", "mixdrop.ag"])

    def test_series_candidates_rejects_latino(self):
        payload = {
            "ok": True,
            "type": "tv",
            "tv": {
                "version": "latino",
                "seasons": [
                    {
                        "season_number": 1,
                        "episodes": [
                            {
                                "episode_number": 1,
                                "sources": [{"name": "voe", "url": "https://x/1"}],
                            }
                        ],
                    }
                ],
            },
        }
        self.assertEqual(pl._series_candidates(payload, 1, 1), [])

    def test_series_candidates_finds_episode(self):
        payload = {
            "ok": True,
            "type": "tv",
            "tv": {
                "version": "castellano",
                "seasons": [
                    {
                        "season_number": 2,
                        "episodes": [
                            {
                                "episode_number": 3,
                                "sources": [
                                    {"name": "supervideo.tv", "url": "https://x/1"},
                                    {"name": "mixdrop.ag", "url": "https://x/2"},
                                ],
                            }
                        ],
                    }
                ],
            },
        }
        candidates = pl._series_candidates(payload, 2, 3)
        self.assertEqual(len(candidates), 2)
        self.assertEqual(pl._series_candidates(payload, 2, 4), [])

    def test_source_payload_series(self):
        source = pl._source_payload(
            {
                "provider": "Mixdrop",
                "stream_type": "MP4",
                "headers": {"Referer": "https://mxdrop.click/"},
                "url": "https://cdn.example/video.mp4",
                "quality": "1080p",
            },
            "Friends",
            "1994",
            "tt0108778",
            season=1,
            episode=2,
            source_page="https://playlatinsrc.co/serial/tt0108778",
        )
        self.assertEqual(source["addon"], "PlayLatinSRC")
        self.assertEqual(source["name"], "PlayLatinSRC · Mixdrop")
        self.assertEqual(source["filename"], "Friends S01E02 [Castellano] · Mixdrop")
        self.assertEqual(source["language"], "es")
        self.assertEqual(source["language_label"], "ESP")
        self.assertTrue(source["direct"])
        self.assertEqual(source["stream_type"], "MP4")
        self.assertEqual(source["source_page"], "https://playlatinsrc.co/serial/tt0108778")

    def test_token_regex(self):
        page = """body: JSON.stringify({ type: 'tv', id: 'tt0108778', token: 'abc123' })"""
        match = pl.TOKEN_RE.search(page)
        self.assertIsNotNone(match)
        self.assertEqual(match.groups(), ("tv", "tt0108778", "abc123"))

    def test_token_parts_accepts_reordered_fields(self):
        page = """body: JSON.stringify({ token: "abc123", id: "tt0108778", type: "tv" })"""
        self.assertEqual(
            pl._token_parts(page), ("tv", "tt0108778", "abc123")
        )

    def test_mixdrop_source(self):
        class FakeResponse:
            status_code = 200
            url = "https://mxdrop.click/e/demo"
            text = "<html>demo</html>"

        class FakeSession:
            def get(self, *args, **kwargs):
                return FakeResponse()

        with mock.patch.object(pl, "_session", return_value=FakeSession()):
            with mock.patch.object(
                pl,
                "unpack_scripts",
                return_value=['MDCore.wurl="//cdn.example/video.mp4?s=1";'],
            ):
                with mock.patch.object(pl, "_probe_mp4", return_value=True):
                    resolved = pl._mixdrop_source("https://mxdrop.click/e/demo")
        self.assertIsNotNone(resolved)
        stream, stream_type, headers = resolved
        self.assertEqual(stream, "https://cdn.example/video.mp4?s=1")
        self.assertEqual(stream_type, "MP4")
        self.assertEqual(headers["Referer"], "https://mxdrop.click/e/demo")


if __name__ == "__main__":
    unittest.main()
