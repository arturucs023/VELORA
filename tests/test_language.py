from __future__ import annotations

import unittest

from debrid_pelis.web.language import detect_language
from debrid_pelis.web.sources import _parse_stream


class LanguageTest(unittest.TestCase):
    def test_castilian(self):
        info = detect_language("Película [Castellano AC3 5.1]")
        self.assertEqual((info.code, info.label), ("es", "ESP"))

    def test_spanish_tag(self):
        info = detect_language("Movie 1080p [ESP] \U0001F1EA\U0001F1F8")
        self.assertEqual(info.code, "es")

    def test_latino_is_rejected(self):
        info = detect_language("Movie 1080p Latino \U0001F1F2\U0001F1FD")
        self.assertIsNone(info.code)

    def test_english(self):
        info = detect_language("Movie 1080p English \U0001F1EC\U0001F1E7")
        self.assertEqual((info.code, info.label), ("en", "ENG"))

    def test_other_language_is_rejected(self):
        info = detect_language("Movie 1080p Multi Audio / \U0001F1EB\U0001F1F7")
        self.assertIsNone(info.code)

    def test_any_extra_flag_is_rejected(self):
        info = detect_language("Movie \U0001F1EC\U0001F1E7 / \U0001F1EE\U0001F1F9")
        self.assertIsNone(info.code)

    def test_spanish_subtitles_are_not_spanish_audio(self):
        info = detect_language("Movie (Spanish Subtitles) \U0001F1EA\U0001F1F8")
        self.assertIsNone(info.code)

    def test_english_with_spanish_subtitles_is_english(self):
        info = detect_language("Movie [English] [Spanish Subs]")
        self.assertEqual(info.code, "en")

    def test_stream_with_extra_audio_language_is_rejected(self):
        info = detect_language("Movie\n🔊 Alemán, Inglés\n📡 HLS")
        self.assertIsNone(info.code)

    def test_spanish_stream_language(self):
        info = detect_language("Movie\n🔊 Español\n📡 MP4")
        self.assertEqual(info.code, "es")

    def test_castilian_wins_over_latino(self):
        info = detect_language("Movie [Castellano] [Latino]")
        self.assertEqual(info.code, "es")

    def test_latino_with_english_is_rejected_for_extra_language(self):
        info = detect_language("Movie \U0001F1F2\U0001F1FD / \U0001F1EC\U0001F1E7")
        self.assertIsNone(info.code)

    def test_generic_spanish_does_not_override_latino(self):
        info = detect_language("Show.S01E01.Spanish.Latino.1080p.mkv")
        self.assertIsNone(info.code)

    def test_explicit_castilian_overrides_latino(self):
        info = detect_language("Movie [Castellano] [Latino]")
        self.assertEqual(info.code, "es")

    def test_parse_stream_language(self):
        parsed = _parse_stream(
            {
                "name": "Torrentio",
                "title": "Movie 1080p\n\U0001F1EA\U0001F1F8",
                "infoHash": "a" * 40,
            },
            "Torrentio",
        )
        self.assertIsNotNone(parsed)
        assert parsed is not None
        self.assertEqual(parsed["language"], "es")
        self.assertTrue(parsed["spanish"])
        self.assertFalse(parsed["english"])

    def test_parse_stream_rejects_unknown_by_filter(self):
        parsed = _parse_stream(
            {
                "name": "Torrentio",
                "title": "Movie 1080p\n\U0001F1EB\U0001F1F7",
                "infoHash": "b" * 40,
            },
            "Torrentio",
        )
        self.assertIsNotNone(parsed)
        assert parsed is not None
        self.assertIsNone(parsed["language"])


if __name__ == "__main__":
    unittest.main()
