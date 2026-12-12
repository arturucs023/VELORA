from __future__ import annotations

import unittest
from pathlib import Path

from curl_cffi.requests.exceptions import RequestException as CurlRequestException

from debrid_pelis.web import (
    animeav1,
    animed23,
    pelisforte,
    pelisgo,
    veranimes,
    verpeliculasonline,
)


class _FailingSession:
    def get(self, *args, **kwargs):
        raise CurlRequestException("fallo de red simulado")

    def post(self, *args, **kwargs):
        raise CurlRequestException("fallo de red simulado")


class CurlCffiExceptionTest(unittest.TestCase):
    def test_pelisgo_wraps_curl_exception(self):
        with self.assertRaises(pelisgo.PelisGoError):
            pelisgo._get(_FailingSession(), "https://example.test/")

    def test_vpo_wraps_curl_exception(self):
        with self.assertRaises(verpeliculasonline.VerPeliculasError):
            verpeliculasonline._get(_FailingSession(), "https://example.test/")

    def test_curl_modules_do_not_use_requests_requestexception(self):
        modules = (
            animeav1,
            animed23,
            pelisforte,
            pelisgo,
            veranimes,
            verpeliculasonline,
        )
        for module in modules:
            source = Path(module.__file__).read_text(encoding="utf-8")
            self.assertNotIn(
                "requests.RequestException",
                source,
                f"{module.__name__} debe usar curl_cffi.requests.exceptions.RequestException",
            )


if __name__ == "__main__":
    unittest.main()
