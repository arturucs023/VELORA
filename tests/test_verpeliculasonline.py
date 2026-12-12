from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from debrid_pelis.web import verpeliculasonline as vpo


class VerPeliculasOnlineTest(unittest.TestCase):
    def test_parse_search_only_result_items(self):
        page = """
        <aside><a href="https://verpeliculasonline.net/pelicula/spider-man/">
        Spider-Man</a></aside>
        <div class="result-item"><article>
          <div class="image"><a href="https://verpeliculasonline.net/pelicula/whalefall-la-caida-de-la-ballena/">
            <img alt="Whalefall" /></a></div>
          <div class="details">
            <div class="title"> <a href="https://verpeliculasonline.net/pelicula/whalefall-la-caida-de-la-ballena/">
              Whalefall / La caída de la ballena</a></div>
            <div class="meta"> <span class="year">2026</span></div>
          </div>
        </article></div>
        """
        results = vpo.parse_search_results(page)
        self.assertEqual(len(results), 1)
        self.assertEqual(results[0]["year"], "2026")
        self.assertIn("la-caida-de-la-ballena", results[0]["url"])
        self.assertIn("Whalefall", results[0]["title"])

    def test_parse_player_options_and_spanish_choice(self):
        page = """
        <ul id="playeroptionsul">
          <li id="player-option-1" class="dooplay_player_option"
              data-type="movie" data-post="57077" data-nume="1">
            <span class="title">Español</span>
            <span class="server">voe.sx</span>
          </li>
          <li id="player-option-2" class="dooplay_player_option"
              data-type="movie" data-post="57077" data-nume="2">
            <span class="title">Latino</span>
            <span class="server">voe.sx</span>
          </li>
          <li id="player-option-3" class="dooplay_player_option"
              data-type="movie" data-post="57077" data-nume="3">
            <span class="title">Subtitulada</span>
            <span class="server">voe.sx</span>
          </li>
        </ul>
        """
        options = vpo.parse_player_options(page)
        self.assertEqual(
            [option["language"] for option in options],
            ["Español", "Latino", "Subtitulada"],
        )
        selected = vpo.spanish_option(options)
        self.assertIsNotNone(selected)
        self.assertEqual(selected["nume"], "1")
        self.assertEqual(selected["post"], "57077")

    def test_spanish_option_rejects_latino_only(self):
        options = [
            {"type": "movie", "post": "1", "nume": "1", "language": "Latino", "server": "voe.sx"},
            {
                "type": "movie",
                "post": "1",
                "nume": "2",
                "language": "Español Latino",
                "server": "voe.sx",
            },
        ]
        self.assertIsNone(vpo.spanish_option(options))

    def test_voe_language_and_quality(self):
        self.assertTrue(
            vpo._voe_language_ok(
                "Whalefall (2026) [1080p][Castellano][VerPeliculasOnline.net].mp4"
            )
        )
        self.assertFalse(
            vpo._voe_language_ok(
                "Whalefall (2026) [1080p][Latino][VerPeliculasOnline.net].mp4"
            )
        )
        self.assertFalse(
            vpo._voe_language_ok(
                "Whalefall (2026) [1080p][Subtitulada][VerPeliculasOnline.net].mp4"
            )
        )
        self.assertEqual(
            vpo._quality_from_title("Peli [1080p][Castellano].mp4"),
            ("1080p", 3),
        )
        self.assertEqual(
            vpo._quality_from_title("Peli [720p].mp4"), ("720p", 2)
        )
        self.assertEqual(vpo._quality_from_title("Peli.mp4"), ("", 0))

    def test_cookie_config_from_environment(self):
        with mock.patch.dict(
            os.environ,
            {
                "VERPELICULAS_CF_CLEARANCE": "cf_clearance=abc123",
                "VERPELICULAS_UA": "UA-Test",
            },
            clear=False,
        ):
            clearance, user_agent = vpo._cookie_config()
        self.assertEqual(clearance, "abc123")
        self.assertEqual(user_agent, "UA-Test")

    def test_missing_cloudflare_cookie_raises(self):
        missing = Path(tempfile.gettempdir()) / "vpo-no-existe.json"
        with mock.patch.object(vpo, "CONFIG_PATH", missing):
            with mock.patch.dict(
                os.environ,
                {
                    "VERPELICULAS_CF_CLEARANCE": "",
                    "VERPELICULAS_UA": "",
                },
                clear=False,
            ):
                with self.assertRaises(vpo.CloudflareError):
                    vpo._cookie_config()


if __name__ == "__main__":
    unittest.main()
