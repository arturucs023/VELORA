from __future__ import annotations

import unittest

from debrid_pelis.web import veranimes as va


class VerAnimesTest(unittest.TestCase):
    def test_parse_search_results(self):
        page = """
        <div class="ul x5">
          <article class="li">
            <figure><a href="./anime/sousou-no-frieren-2nd-season">
              <img alt="Sousou no Frieren 2nd Season"></a><span>TV</span></figure>
            <h3 class="h"><a href="./anime/sousou-no-frieren-2nd-season"
              title="Sousou no Frieren 2nd Season">Sousou no Frieren 2nd Season</a></h3>
          </article>
          <article class="li">
            <figure><a href="./anime/sousou-no-frieren">
              <img alt="Sousou no Frieren"></a><span>TV</span></figure>
            <h3 class="h"><a href="./anime/sousou-no-frieren"
              title="Sousou no Frieren">Sousou no Frieren</a></h3>
          </article>
        </div>
        """
        results = va.parse_search_results(page)
        self.assertEqual(len(results), 2)
        self.assertEqual(
            results[0]["url"],
            "https://wwv.veranimes.net/anime/sousou-no-frieren-2nd-season",
        )
        self.assertEqual(results[1]["title"], "Sousou no Frieren")

    def test_parse_options_decodes_and_dedupes(self):
        page = """
        <li star="1" encrypt="68747470733a2f2f766f652e73782f652f646a7466743578357a327671" title="Voe">
          <span>voe</span><span>Opción 1</span></li>
        <li encrypt="68747470733a2f2f6279736573756b696f722e636f6d2f652f66346c6c6574766762753465" title="Byse">
          <span>byse</span><span>Opción 2</span></li>
        <li encrypt="68747470733a2f2f766f652e73782f652f646a7466743578357a327671" title="Voe dup">
          <span>voe</span><span>Opción 3</span></li>
        """
        options = va.parse_options(page)
        self.assertEqual(len(options), 2)
        self.assertEqual(options[0]["url"], "https://voe.sx/e/djtft5x5z2vq")
        self.assertEqual(
            options[1]["url"],
            "https://bysesukior.com/e/f4lletvgbu4e",
        )

    def test_episode_url(self):
        self.assertEqual(
            va.episode_url(
                "https://wwv.veranimes.net/anime/cyberpunk-edgerunners-2", 1
            ),
            "https://wwv.veranimes.net/ver/cyberpunk-edgerunners-2-1",
        )
        self.assertEqual(va.episode_url("", 1), "")

    def test_latino_rejected(self):
        self.assertTrue(
            va._is_latino(
                "Amor sin Variables Latino",
                "https://wwv.veranimes.net/anime/amor-sin-variables-latino",
            )
        )
        self.assertFalse(
            va._is_latino(
                "Sousou no Frieren",
                "https://wwv.veranimes.net/anime/sousou-no-frieren",
            )
        )


if __name__ == "__main__":
    unittest.main()
