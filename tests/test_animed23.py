from __future__ import annotations

import unittest

from debrid_pelis.web.animed23 import (
    _is_sub_mp4,
    parse_video_tabs,
)


class AnimeD23Test(unittest.TestCase):
    def test_parse_video_tabs(self):
        page = """
        const videoTabs = [{"id":1,"tab_name":"Moon","url":"https://filemoon.to/e/abc"},{"id":2,"tab_name":"Mytsumi","url":"https://mytsumi.com/multiplayer/mytsumiplay/player.php?data=xyz"}];
        const downloadsByQuality = {};
        """
        tabs = parse_video_tabs(page)
        self.assertEqual([tab["tab_name"] for tab in tabs], ["Moon", "Mytsumi"])
        self.assertIn("mytsumiplay/player.php", tabs[1]["url"])

    def test_only_sub_mp4_is_accepted(self):
        base = "https://archive.org/download/frieren-01/Frieren-01.mp4"
        self.assertTrue(_is_sub_mp4(base))
        self.assertFalse(
            _is_sub_mp4(
                "https://archive.org/download/frieren-01/Frieren-01.CAST.mp4"
            )
        )
        self.assertFalse(
            _is_sub_mp4(
                "https://archive.org/download/frieren-01/Frieren-01.LAT.mp4"
            )
        )
        self.assertFalse(_is_sub_mp4("https://example.com/player"))


if __name__ == "__main__":
    unittest.main()
