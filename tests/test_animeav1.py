from __future__ import annotations

import unittest

from debrid_pelis.web.animeav1 import (
    _has_other_season,
    _match_score,
    _season_marker,
    parse_sub_embeds,
    zilla_hls_url,
)


class AnimeAV1Test(unittest.TestCase):
    def test_parse_only_sub_embeds(self):
        page = """
        embeds:{SUB:[{server:"HLS",url:"https://player.zilla-networks.com/play/abc123"},{server:"Voe",url:"https://voe.sx/e/xyz789"}],DUB:[{server:"HLS",url:"https://player.zilla-networks.com/play/dub123"}],downloads:{SUB:[]}}
        """
        embeds = parse_sub_embeds(page)
        self.assertEqual([item["server"] for item in embeds], ["HLS", "Voe"])
        self.assertNotIn("dub123", " ".join(item["url"] for item in embeds))

    def test_zilla_hls_url(self):
        self.assertEqual(
            zilla_hls_url(
                "https://player.zilla-networks.com/play/b510e3389bdef7a567b7dc7ddc650ad2"
            ),
            "https://player.zilla-networks.com/m3u8/b510e3389bdef7a567b7dc7ddc650ad2",
        )
        self.assertEqual(zilla_hls_url("https://example.com/play/abc"), "")

    def test_match_score_with_short_title(self):
        self.assertGreaterEqual(
            _match_score(
                "Frieren: Tras finalizar el viaje",
                "Sousou no Frieren",
                "Sousou no Frieren",
                "/media/sousou-no-frieren",
            ),
            0.6,
        )

    def test_season_markers(self):
        self.assertTrue(
            _season_marker(2).search("Sousou no Frieren 2nd Season")
        )
        self.assertTrue(_season_marker(3).search("Anime Season 3"))
        self.assertTrue(_has_other_season("Anime 2nd Season", "/media/x", 1))
        self.assertFalse(_has_other_season("Anime", "/media/x", 1))


if __name__ == "__main__":
    unittest.main()
