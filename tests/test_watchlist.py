from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from debrid_pelis.web.watchlist import Watchlist, item_key


class WatchlistTest(unittest.TestCase):
    def test_roundtrip_and_counts(self):
        with tempfile.TemporaryDirectory() as tmp:
            watchlist = Watchlist(Path(tmp) / "watchlist.json")
            item = {
                "id": "tmdb:238",
                "type": "movie",
                "name": "El padrino",
                "poster": "https://image.tmdb.org/poster.jpg",
                "year": "1972",
                "rating": "8.9",
                "rating_source": "TMDB",
            }
            saved = watchlist.set(item, "pendiente")
            self.assertEqual(saved["status"], "pendiente")
            self.assertEqual(watchlist.counts()["pendiente"], 1)
            self.assertEqual(watchlist.get("movie", "tmdb:238")["name"], "El padrino")
            self.assertEqual(item_key("movie", "tmdb:238"), "movie:tmdb:238")
            self.assertTrue(watchlist.remove("movie", "tmdb:238"))
            self.assertEqual(watchlist.counts()["pendiente"], 0)

    def test_rejects_invalid_state(self):
        with tempfile.TemporaryDirectory() as tmp:
            watchlist = Watchlist(Path(tmp) / "watchlist.json")
            with self.assertRaises(ValueError):
                watchlist.set(
                    {"id": "tt1", "type": "movie", "name": "Test"}, "otro"
                )


if __name__ == "__main__":
    unittest.main()
