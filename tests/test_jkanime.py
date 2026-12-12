from __future__ import annotations

import base64
import json
import unittest

from debrid_pelis.web import jkanime as jk


def _encoded(url: str) -> str:
    return base64.b64encode(url.encode("utf-8")).decode("ascii")


class JKAnimeTest(unittest.TestCase):
    def test_parse_search_results_filters_non_anime(self):
        page = """
        <a href="https://jkanime.net/buscar/">Buscar</a>
        <a href="https://jkanime.net/ore-dake-level-up-na-ken/">Ore dake Level Up na Ken</a>
        <a href="https://jkanime.net/ore-dake-level-up-na-ken-season-2-arise-from-the-shadow/">Ore dake Level Up na Ken Season 2</a>
        <a href="https://jkanime.net/directorio/">Directorio</a>
        """
        results = jk.parse_search_results(page)
        self.assertEqual(len(results), 2)
        self.assertEqual(results[0]["slug"], "ore-dake-level-up-na-ken")
        self.assertEqual(results[1]["slug"], "ore-dake-level-up-na-ken-season-2-arise-from-the-shadow")

    def test_season_filter(self):
        self.assertTrue(jk._season_ok("Ore dake Level Up na Ken", 1))
        self.assertFalse(jk._season_ok("Ore dake Level Up na Ken Season 2", 1))
        self.assertTrue(jk._season_ok("Ore dake Level Up na Ken Season 2", 2))
        self.assertFalse(jk._season_ok("Sousou no Frieren", 2))

    def test_parse_episode_servers(self):
        payload = json.dumps(
            [
                {
                    "remote": _encoded("https://voe.sx/e/abc123"),
                    "slug": "voe",
                    "server": "VOE",
                    "lang": 1,
                    "size": "224 MB",
                },
                {
                    "remote": _encoded("https://bysekoze.com/e/byse123/"),
                    "slug": "byse",
                    "server": "Filemoon",
                    "lang": 1,
                    "size": "224 MB",
                },
                {
                    "remote": _encoded("https://streamwish.to/e/wish123"),
                    "slug": "wish",
                    "server": "Streamwish",
                    "lang": 1,
                    "size": "224 MB",
                },
                {
                    "remote": _encoded("https://voe.sx/e/latino123"),
                    "slug": "latino",
                    "server": "VOE",
                    "lang": 2,
                    "size": "224 MB",
                },
            ]
        )
        page = (
            "<title>Ore dake Level Up na Ken 1 Sub Español Online gratis</title>"
            f"<script>var servers = {payload};</script>"
        )
        servers = jk.parse_episode_servers(page)
        self.assertEqual(len(servers), 2)
        self.assertEqual(servers[0]["server"], "VOE")
        self.assertEqual(servers[1]["server"], "Filemoon")

    def test_rejects_latino_page(self):
        page = "<title>Anime Latino</title><script>var servers = [];</script>"
        self.assertEqual(jk.parse_episode_servers(page), [])

    def test_episode_url(self):
        self.assertEqual(
            jk.episode_url("https://jkanime.net/ore-dake-level-up-na-ken/", 3),
            "https://jkanime.net/ore-dake-level-up-na-ken/3/",
        )


if __name__ == "__main__":
    unittest.main()
