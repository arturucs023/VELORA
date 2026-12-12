from __future__ import annotations

import unittest

from debrid_pelis.api import AllDebrid


class MagnetShapeTest(unittest.TestCase):
    def test_status_with_single_magnet_object(self):
        client = AllDebrid("test")
        client._request = lambda *_args, **_kwargs: {"magnets": {"id": 1, "filename": "Peli"}}
        result = client.magnet_status(1)
        self.assertEqual(result, [{"id": 1, "filename": "Peli"}])

    def test_status_with_array(self):
        client = AllDebrid("test")
        payload = {"magnets": [{"id": 1}, {"id": 2}]}
        client._request = lambda *_args, **_kwargs: payload
        self.assertEqual(client.magnet_status(), payload["magnets"])

    def test_files_with_single_magnet_object(self):
        client = AllDebrid("test")
        client._request = lambda *_args, **_kwargs: {"magnets": {"id": 1, "files": []}}
        self.assertEqual(client.magnet_files([1]), [{"id": 1, "files": []}])


if __name__ == "__main__":
    unittest.main()
