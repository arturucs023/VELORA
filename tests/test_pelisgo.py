from __future__ import annotations

import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from debrid_pelis.web import pelisgo


class PelisGoTest(unittest.TestCase):
    def test_parse_search_results(self):
        page = """
        <a href="/movies/la-odisea"><div class="poster">
          <img alt="La Odisea" src="x.jpg">
          <span class="year">2026</span>
        </div></a>
        <a href="/series/breaking-bad"><div class="poster">
          <img alt="Breaking Bad" src="z.jpg">
          <span class="year">2008</span>
        </div></a>
        <a href="/movies/interstellar"><div class="poster">
          <img alt="Interestelar" src="y.jpg">
          <span class="year">2014</span>
        </div></a>
        """
        results = pelisgo.parse_search_results(page)
        self.assertEqual(len(results), 3)
        self.assertEqual(results[0]["url"], "https://pelisgo.online/movies/la-odisea")
        self.assertEqual(results[0]["title"], "La Odisea")
        self.assertEqual(results[0]["year"], "2026")
        self.assertEqual(results[0]["kind"], "movie")
        self.assertEqual(results[1]["title"], "Breaking Bad")
        self.assertEqual(results[1]["kind"], "series")
        self.assertEqual(results[2]["title"], "Interestelar")

    def test_content_id_regex(self):
        page = '<div contentId\\":\\"cmx6j7u1p05w4fe5ljsujx959\\"></div>'
        match = pelisgo.CONTENT_ID_RE.search(page)
        self.assertIsNotNone(match)
        self.assertEqual(match.group(1), "cmx6j7u1p05w4fe5ljsujx959")

    def test_parse_series_seasons(self):
        payload = json.dumps(
            {
                "serieId": "cmnxjqz7z0a5now4ldfqr2cmd",
                "serieSlug": "breaking-bad",
                "serieTitle": "Breaking Bad",
                "seasons": [
                    {
                        "id": "season-1",
                        "number": 1,
                        "episodes": [
                            {
                                "id": "cmnxjvw1p0a6wow4lg8pm90f1",
                                "number": 1,
                                "title": "Principio del fin",
                            }
                        ],
                    }
                ],
            }
        )
        page = (
            "<script>self.__next_f.push([1,"
            + json.dumps(payload)
            + "])</script>"
        )
        seasons = pelisgo.parse_series_seasons(page)
        self.assertEqual(len(seasons), 1)
        self.assertEqual(seasons[0]["number"], 1)
        self.assertEqual(
            pelisgo.find_episode(seasons, 1, 1)["id"],
            "cmnxjvw1p0a6wow4lg8pm90f1",
        )
        self.assertIsNone(pelisgo.find_episode(seasons, 1, 2))

    def test_series_requires_season_and_episode(self):
        self.assertEqual(
            pelisgo.sources_for("Breaking Bad", kind="series"), []
        )
        self.assertEqual(
            pelisgo.sources_for("Breaking Bad", kind="series", season=1), []
        )

    def test_missing_cloudflare_cookie_raises(self):
        missing = Path(tempfile.gettempdir()) / "pelisgo-no-existe.json"
        with mock.patch.object(pelisgo, "CONFIG_PATH", missing):
            with mock.patch.dict(
                os.environ,
                {"PELISGO_CF_CLEARANCE": "", "PELISGO_UA": ""},
                clear=False,
            ):
                with self.assertRaises(pelisgo.CloudflareError):
                    pelisgo._cookie_config()


if __name__ == "__main__":
    unittest.main()
