from __future__ import annotations

import unittest

from debrid_pelis.web import cinelibre as cl


def _format(
    format_id: str,
    *,
    height: int | None = None,
    vcodec: str = "none",
    language: str | None = None,
    note: str = "",
    preference: int | None = None,
) -> dict:
    return {
        "format_id": format_id,
        "protocol": "m3u8_native",
        "url": f"https://example.test/{format_id}.m3u8",
        "height": height,
        "width": 1280 if height else None,
        "vcodec": vcodec,
        "acodec": "none",
        "language": language,
        "format_note": note,
        "language_preference": preference,
        "tbr": 2500 if height else None,
        "http_headers": {"User-Agent": "test"},
    }


class CineLibreTest(unittest.TestCase):
    def test_parse_feed(self):
        payload = {
            "feed": {
                "entry": [
                    {
                        "title": {"$t": "La caza real del Sol (1969)"},
                        "link": [
                            {
                                "rel": "alternate",
                                "type": "text/html",
                                "href": "http://www.cinelibreonline.com/2026/10/la-caza-real-del-sol-1969.html?m=1",
                            }
                        ],
                    },
                    {
                        "title": {"$t": "Página suelta"},
                        "link": [
                            {
                                "rel": "alternate",
                                "type": "text/html",
                                "href": "https://www.cinelibreonline.com/p/peliculas.html",
                            }
                        ],
                    },
                ]
            }
        }
        results = cl.parse_feed(payload)
        self.assertEqual(len(results), 1)
        self.assertEqual(results[0]["title"], "La caza real del Sol (1969)")
        self.assertEqual(
            results[0]["url"],
            "https://www.cinelibreonline.com/2026/10/la-caza-real-del-sol-1969.html",
        )

    def test_youtube_candidates_language_and_parts(self):
        page = """
        <div class="post-body entry-content">
          <a href="https://youtu.be/AAAAAAAAAAA"><img src="x.jpg"></a>
          <span>Ver: <b><a href="https://youtu.be/AAAAAAAAAAA">Constantine and the Cross</a></b></span>
          (versión original en inglés con subtítulos en varios idiomas)
          <div><br></div>
          <a href="https://www.youtube.com/watch?v=BBBBBBBBBBB"><img src="y.jpg"></a>
          <span>Ver: <b><a href="https://www.youtube.com/watch?v=BBBBBBBBBBB">Constantino el grande</a></b></span>
          (versión original en español)
          <div><br></div>
          <span>Ver: <b><a href="https://youtu.be/CCCCCCCCCCC?si=1">Se divorcia ella - Parte 1</a></b></span>
          (versión en español)
          <div><br></div>
          <span>Ver: <b><a href="https://youtu.be/DDDDDDDDDDD?si=2">Se divorcia ella - Parte 2</a></b></span>
          (versión en español)
        </div>
        <div class="post-footer">
          <iframe src="https://www.youtube.com/embed/videoseries?list=PL123"></iframe>
        </div>
        """
        candidates = cl.youtube_candidates(page)
        by_id = {item["video_id"]: item for item in candidates}
        self.assertEqual(set(by_id), {"AAAAAAAAAAA", "BBBBBBBBBBB", "CCCCCCCCCCC", "DDDDDDDDDDD"})
        self.assertEqual(by_id["AAAAAAAAAAA"]["language"], "en")
        self.assertEqual(by_id["BBBBBBBBBBB"]["language"], "es")
        self.assertEqual(by_id["CCCCCCCCCCC"]["part"], 1)
        self.assertEqual(by_id["DDDDDDDDDDD"]["part"], 2)

    def test_select_formats_prefers_spanish_original(self):
        info = {
            "formats": [
                _format("232", height=720, vcodec="avc1.64001F"),
                _format("609", height=720, vcodec="vp09.00.31.08"),
                _format("233-1", language="en-US", note="American English - dubbed-auto"),
                _format("234-3", language="es-US", note="es-US - original", preference=10),
                _format("233-3", language="es-US", note="es-US - original", preference=10),
            ]
        }
        selected = cl.select_formats(info, "es")
        self.assertEqual(selected["language"], "es")
        self.assertEqual(selected["audio"]["format_id"], "234-3")
        self.assertEqual(selected["video"]["format_id"], "232")
        self.assertEqual(selected["height"], 720)

    def test_select_formats_unknown_audio_defaults_to_site_language(self):
        info = {
            "formats": [
                _format("231", height=480, vcodec="avc1.4D401E"),
                _format("233", note="Default, low"),
                _format("234", note="Default, high"),
            ]
        }
        selected = cl.select_formats(info, "es")
        self.assertEqual(selected["language"], "es")
        self.assertEqual(selected["audio"]["format_id"], "234")

    def test_select_formats_rejects_missing_requested_language(self):
        info = {
            "formats": [
                _format("232", height=720, vcodec="avc1.64001F"),
                _format("233-3", language="es-US", note="es-US - original", preference=10),
            ]
        }
        with self.assertRaises(cl.CineLibreError):
            cl.select_formats(info, "en")

    def test_master_playlist(self):
        master = cl.master_playlist(
            "/api/stream/proxy/video",
            "/api/stream/proxy/audio",
            width=1280,
            height=720,
            bandwidth=2800000,
            language="es",
        )
        self.assertTrue(master.startswith("#EXTM3U"))
        self.assertIn('#EXT-X-MEDIA:TYPE=AUDIO,GROUP-ID="aud"', master)
        self.assertIn('NAME="Español"', master)
        self.assertIn('LANGUAGE="es"', master)
        self.assertIn('URI="/api/stream/proxy/audio"', master)
        self.assertIn('RESOLUTION=1280x720', master)
        self.assertIn("/api/stream/proxy/video", master)

    def test_score_year_tolerance_for_exact_title(self):
        self.assertLess(
            cl._score("La caza real del Sol", "1969", "La caza real del Sol (1990)"),
            0,
        )
        self.assertGreater(
            cl._score("La caza real del Sol", "1969", "La caza real del Sol (1969)"),
            0.9,
        )
        self.assertGreater(
            cl._score("La caza real del Sol", "1969", "La caza real del Sol (1971)"),
            0.85,
        )


if __name__ == "__main__":
    unittest.main()
