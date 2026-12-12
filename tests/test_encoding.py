from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from debrid_pelis.config import atomic_write_json
from debrid_pelis.files import safe_name
from debrid_pelis.jobs import JobStore


SPANISH = "Películas y series: acción, ficción, ñandú, ¿qué más?"


class EncodingTest(unittest.TestCase):
    def test_json_roundtrip_utf8(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "data.json"
            atomic_write_json(path, {"texto": SPANISH})
            raw = path.read_bytes()
            self.assertNotIn(b"\xef\xbb\xbf", raw)
            payload = json.loads(raw.decode("utf-8"))
            self.assertEqual(payload["texto"], SPANISH)
            self.assertNotIn("\ufffd", raw.decode("utf-8"))

    def test_jobs_roundtrip_utf8(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "jobs.json"
            store = JobStore(path)
            job = store.add("magnet", "magnet:?xt=urn:btih:" + "a" * 40, SPANISH, 10)
            loaded = JobStore(path)
            self.assertEqual(loaded.get(job.id).name, SPANISH)
            self.assertIn(SPANISH, path.read_text(encoding="utf-8"))

    def test_safe_name_preserves_spanish(self):
        self.assertEqual(safe_name("Película ñandú.mkv"), "Película ñandú.mkv")
        self.assertEqual(safe_name("¿Qué?.mkv"), "¿Qué_.mkv")


if __name__ == "__main__":
    unittest.main()
