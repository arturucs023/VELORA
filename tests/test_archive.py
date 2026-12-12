from __future__ import annotations

import unittest
from pathlib import Path

from debrid_pelis.web.archive import PACKAGE_ARCHIVE, Archive, normalize


@unittest.skipUnless(PACKAGE_ARCHIVE.is_file(), "catalog.db de Palantir no disponible")
class ArchiveTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.archive = Archive()

    def test_count(self):
        self.assertGreaterEqual(self.archive.count(), 39000)

    def test_search_spanish(self):
        items, total, _ = self.archive.search("el padrino", sort="rating")
        self.assertGreater(total, 0)
        self.assertEqual(items[0]["name"], "El padrino")
        self.assertEqual(items[0]["type"], "movie")
        self.assertTrue(items[0]["id"].startswith("tmdb:"))

    def test_search_accents(self):
        items, total, _ = self.archive.search(
            "juego de tronos", kind="series", sort="rating"
        )
        self.assertGreater(total, 0)
        self.assertEqual(items[0]["name"].lower(), "juego de tronos")

    def test_categories(self):
        categories = self.archive.categories("movie")
        self.assertTrue(any(item["name"] == "Película" for item in categories))

    def test_normalize(self):
        self.assertEqual(normalize("El Padrino: Parte II"), "el padrino parte ii")


if __name__ == "__main__":
    unittest.main()
