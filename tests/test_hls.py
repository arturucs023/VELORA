from __future__ import annotations

import unittest

from debrid_pelis.web.app import create_app
from debrid_pelis.web.hls import (
    HlsProxyError,
    decode_url,
    encode_url,
    rewrite_playlist,
)


class HlsProxyTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = create_app()

    def test_encode_decode_allowed_host(self):
        url = "https://s1-s1001604.97bf1.com/hls/abc/master.m3u8?token=1"
        self.assertEqual(decode_url(encode_url(url)), url)

    def test_rejects_foreign_host(self):
        with self.assertRaises(HlsProxyError):
            decode_url(encode_url("https://example.com/private.m3u8"))

    def test_rewrite_playlist(self):
        with self.app.test_request_context("/"):
            text = (
                "#EXTM3U\n"
                "#EXT-X-MEDIA:TYPE=AUDIO,URI=\"https://m1.s1q2105.com/audio/index.m3u8\"\n"
                "#EXT-X-STREAM-INF:BANDWIDTH=1\n"
                "index_720.m3u8\n"
            )
            result = rewrite_playlist(
                text, "https://s1.97bf1.com/hls/abc/master.m3u8?token=1"
            )
        self.assertIn("/api/online/hls/", result)
        self.assertNotIn("https://m1.s1q2105.com", result)
        self.assertNotIn("index_720.m3u8\n", result)


if __name__ == "__main__":
    unittest.main()
