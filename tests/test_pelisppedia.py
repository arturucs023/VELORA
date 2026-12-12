from __future__ import annotations

import unittest
from pathlib import Path

from debrid_pelis.web import fastream
from debrid_pelis.web import pelisppedia as pp


class PelisPediaTest(unittest.TestCase):
    def test_parse_search_movies_and_series(self):
        page = """
        <li id="post-3843" class="post-3843 movies type-movies status-publish">
          <article class="post dfx fcl movies">
            <header><h2 class="entry-title">Interstellar</h2></header>
            <div class="post-thumbnail or-1">
              <span class="year">2014</span>
            </div>
            <a href="https://pelispedia.is/pelicula/interstellar/" class="lnk-blk"></a>
          </article>
        </li>
        <li id="post-11339" class="post-11339 series type-series status-publish">
          <article class="post dfx fcl movies">
            <header><h2 class="entry-title">Altered Carbon</h2></header>
            <div class="post-thumbnail or-1">
              <span class="year">2018</span>
            </div>
            <a href="https://pelispedia.is/serie/altered-carbon/" class="lnk-blk"></a>
          </article>
        </li>
        """
        results = pp.parse_search_results(page)
        self.assertEqual(len(results), 2)
        self.assertEqual(results[0]["kind"], "movie")
        self.assertEqual(results[0]["title"], "Interstellar")
        self.assertEqual(results[0]["year"], "2014")
        self.assertEqual(results[1]["kind"], "series")
        self.assertIn("/serie/altered-carbon/", results[1]["url"])

    def test_parse_player_options_languages_and_embeds(self):
        page = """
        <ul class="aa-tbs aa-tbs-video">
          <li><a class="btn on" href="#options-0">OPCIÓN <span>1</span>
            <span class="server"> -Latino </span></a></li>
          <li><a class="btn" href="#options-1">OPCIÓN <span>2</span>
            <span class="server"> -Castellano </span></a></li>
          <li><a class="btn" href="#options-2">OPCIÓN <span>3</span>
            <span class="server"> -VOSE </span></a></li>
        </ul>
        <div id="options-0" class="video aa-tb hdd on">
          <iframe src="https://pelispedia.is/?trembed=0&#038;trid=3843&amp;trtype=1"></iframe>
        </div>
        <div id="options-1" class="video aa-tb hdd">
          <iframe data-src="https://pelispedia.is/?trembed=1&#038;trid=3843&amp;trtype=1"></iframe>
        </div>
        <div id="options-2" class="video aa-tb hdd">
          <iframe data-src="https://pelispedia.is/?trembed=2&#038;trid=3843&amp;trtype=1"></iframe>
        </div>
        """
        options = pp.parse_player_options(page)
        self.assertEqual(
            [option["language"] for option in options],
            ["Latino", "Castellano", "VOSE"],
        )
        self.assertIn("trembed=1&trid=3843&trtype=1", options[1]["embed"])
        self.assertTrue(pp._is_castellano("Castellano"))
        self.assertFalse(pp._is_castellano("Español Latino"))
        self.assertTrue(pp._is_vose("VOSE"))

    def test_episode_url(self):
        self.assertEqual(
            pp.episode_url(
                "https://pelispedia.is/serie/altered-carbon/", 2, 1
            ),
            "https://pelispedia.is/capitulo/"
            "altered-carbon-temporada-2-capitulo-1/",
        )
        self.assertEqual(pp.episode_url("", 1, 1), "")

    def test_fastream_unpacks_hls(self):
        fixture = Path(__file__).parent / "fixtures" / "fastream.html"
        page = fixture.read_text(encoding="utf-8")
        stream = fastream.extract_hls(page)
        self.assertTrue(stream.startswith("https://"))
        self.assertIn(".m3u8", stream)
        self.assertTrue(fastream.is_fastream(stream))

    def test_fastream_domain(self):
        self.assertTrue(fastream.is_fastream("https://fastream.to/e/abc"))
        self.assertTrue(
            fastream.is_fastream("https://s40.fastream.to/hls2/x.m3u8")
        )
        self.assertFalse(fastream.is_fastream("https://example.com/x"))


if __name__ == "__main__":
    unittest.main()
