from __future__ import annotations

import unittest

from debrid_pelis.web.pelisforte import (
    match_score,
    normalize,
    parse_castellano_options,
    slug_parts,
)


class PelisForteParserTest(unittest.TestCase):
    def test_normalize_removes_accents(self):
        self.assertEqual(
            normalize("La hip\u00f3tesis del amor"),
            "la hipotesis del amor",
        )

    def test_slug_parts_with_id(self):
        self.assertEqual(
            slug_parts(
                "https://www2.pelisforte.se/pelicula/"
                "los-imprevistos-del-amor-2014-1795718203"
            ),
            ("los-imprevistos-del-amor", "2014"),
        )

    def test_slug_parts_without_id(self):
        self.assertEqual(
            slug_parts(
                "https://www2.pelisforte.se/pelicula/mata-batin-2-2019"
            ),
            ("mata-batin-2", "2019"),
        )

    def test_match_score_for_translated_sequel(self):
        score = match_score("Vengadores: Endgame", "vengadores-4-endgame")
        self.assertGreaterEqual(score, 0.6)

    def test_match_score_rejects_unrelated(self):
        score = match_score("El reino", "el-rey-leon-2-el-reino-de-simba")
        self.assertLess(score, 0.6)

    def test_only_castellano_options_are_kept(self):
        page = """
        <div class="video-options">
          <a href="#options-0">OPCI\u00d3N 1 Byse -Espa\u00f1ol Latino</a>
          <a href="#options-1">OPCI\u00d3N 2 Vidara -Castellano</a>
          <a href="#options-2">OPCI\u00d3N 3 Okhd -Subtitulado</a>
          <div id="options-0"><iframe data-src="https://mp4.nu/?h=latino"></iframe></div>
          <div id="options-1"><iframe data-src="https://mp4.nu/?h=castellano"></iframe></div>
          <div id="options-2"><iframe data-src="https://mp4.nu/?h=subtitulado"></iframe></div>
        </div>
        """
        options = parse_castellano_options(page)
        self.assertEqual(len(options), 1)
        self.assertEqual(options[0]["server"], "Vidara")
        self.assertIn("castellano", options[0]["url"])

    def test_option_without_iframe_is_ignored(self):
        page = """
        <a href="#options-0">OPCI\u00d3N 1 Vidara -Castellano</a>
        <div id="options-0"></div>
        """
        self.assertEqual(parse_castellano_options(page), [])


if __name__ == "__main__":
    unittest.main()
