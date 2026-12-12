from __future__ import annotations

import subprocess
import tempfile
import unittest
from pathlib import Path

from debrid_pelis.web import transcode


class TranscodeTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import imageio_ffmpeg

        cls.tmp = tempfile.TemporaryDirectory()
        cls.ffmpeg = imageio_ffmpeg.get_ffmpeg_exe()
        cls.mkv = Path(cls.tmp.name) / "sample.mkv"
        cls.avi = Path(cls.tmp.name) / "sample.avi"
        base = [
            cls.ffmpeg,
            "-hide_banner",
            "-loglevel",
            "error",
            "-y",
            "-f",
            "lavfi",
            "-i",
            "testsrc=size=320x240:rate=25",
            "-f",
            "lavfi",
            "-i",
            "sine=frequency=440",
            "-t",
            "2",
        ]
        subprocess.run(
            base
            + ["-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", str(cls.mkv)],
            check=True,
            timeout=30,
        )
        subprocess.run(
            base
            + ["-c:v", "mpeg4", "-c:a", "libmp3lame", str(cls.avi)],
            check=True,
            timeout=30,
        )

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_mkv_copy_mode(self):
        data = transcode.start(path=str(self.mkv), title="MKV")
        try:
            self.assertEqual(data["mode"], "copy")
            self.assertEqual(data["video_codec"], "h264")
            playlist, content_type = transcode.file_path(
                data["id"], "index.m3u8"
            )
            self.assertEqual(content_type, "application/vnd.apple.mpegurl")
            text = playlist.read_text(encoding="utf-8")
            self.assertIn("#EXTM3U", text)
            self.assertIn("init.mp4", text)
        finally:
            transcode.stop(data["id"])

    def test_avi_transcode_mode(self):
        data = transcode.start(path=str(self.avi), title="AVI")
        try:
            self.assertEqual(data["mode"], "transcode")
            self.assertEqual(data["video_codec"], "mpeg4")
            init, content_type = transcode.file_path(data["id"], "init.mp4")
            self.assertEqual(content_type, "video/mp4")
            self.assertTrue(init.is_file())
        finally:
            transcode.stop(data["id"])

    def test_missing_input(self):
        with self.assertRaises(transcode.TranscodeError):
            transcode.start(path=str(Path(self.tmp.name) / "missing.mkv"))


if __name__ == "__main__":
    unittest.main()
