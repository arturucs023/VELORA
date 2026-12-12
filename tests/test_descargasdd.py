from __future__ import annotations

import unittest
from unittest import mock

from debrid_pelis.web import descargasdd as dd


class DescargasDDTest(unittest.TestCase):
    def test_parse_threads(self):
        page = """
        <a href="/threads/el-rey-leon-1994-castellano-1080p.123/">El Rey León (1994) [Castellano][1080p]</a>
        <a href="/threads/el-rey-leon-1994-castellano-1080p.123/post-456">Ir al último mensaje</a>
        <a href="/threads/otra-pelicula-latino.456/">Otra película [Latino]</a>
        """
        threads = dd.parse_threads(page)
        self.assertEqual(len(threads), 2)
        self.assertEqual(threads[0]["id"], "123")
        self.assertEqual(
            threads[0]["url"],
            "https://descargasdd.info/threads/el-rey-leon-1994-castellano-1080p.123/",
        )
        self.assertEqual(threads[1]["id"], "456")

    def test_parse_host_links(self):
        page = """
        <a href="https://1fichier.com/?abc123">Parte 1</a>
        https://www.1fichier.com/?def456
        <a href="https://1fichier.com/?abc123">Repetido</a>
        <a href="https://mega.nz/file/AbC123#xYz789">Mega</a>
        <a href="https://mega.nz/folder/NoFolder">Carpeta</a>
        <a href="https://www.mediafire.com/file/xyz789/pelicula.mkv/file">MediaFire</a>
        """
        links = dd.parse_host_links(page)
        self.assertEqual(
            links,
            [
                "https://1fichier.com/?abc123",
                "https://www.1fichier.com/?def456",
                "https://mega.nz/file/AbC123#xYz789",
                "https://www.mediafire.com/file/xyz789/pelicula.mkv/file",
            ],
        )

    def test_spanish_title(self):
        self.assertTrue(
            dd._spanish_title(
                "La Odisea (2026) [4K UHD SDR][Lat-Cas-Ing][Transfer/1Fichier]"
            )
        )
        self.assertTrue(
            dd._spanish_title(
                "Spider-Man [2026][FullUHD 2160p][Castellano AC3 5.1]"
            )
        )
        self.assertTrue(
            dd._spanish_title("Outlander T1 [WebDL 1080p][Dual + Subs][1Fichier]")
        )
        self.assertTrue(
            dd._spanish_title(
                "La Agencia T.1 [E-AC-3 Español / E-AC-3 Inglés + Subs]"
            )
        )
        self.assertFalse(
            dd._spanish_title("Nickelodeon | Series completas | Latino |[MediaFire]")
        )
        self.assertFalse(
            dd._spanish_title(
                "Spider-Man [2026][BDREMUX][Español_Latino, Inglés][VS]"
            )
        )
        self.assertFalse(dd._spanish_title("Película [VOSE]"))

    def test_thread_rejects_latino_forum_and_audio(self):
        latino_forum = """
        <ul class="p-breadcrumbs"><li>Videoclub Latino</li></ul>
        <div class="bbWrapper">Audio #1: Español Latino AC3 5.1<br>Audio #2: Inglés</div>
        <div class="bbWrapper">firma</div>
        """
        self.assertFalse(
            dd._thread_is_castilian(latino_forum, "La Odisea [Dual]")
        )

        castilian_forum_latino_audio = """
        <ul class="p-breadcrumbs"><li>Videoclub Castellano</li></ul>
        <div class="bbWrapper">Idioma 1: Español Latino<br>Idioma 2: Español Castellano</div>
        <div class="bbWrapper">firma</div>
        """
        self.assertFalse(
            dd._thread_is_castilian(
                castilian_forum_latino_audio, "La Odisea [Lat-Cas-Ing]"
            )
        )

        castilian_forum = """
        <ul class="p-breadcrumbs"><li>Videoclub Castellano</li></ul>
        <div class="bbWrapper">Audio 1: DTS 5.1 Castellano<br>Audio 2: AC3 5.1 Inglés</div>
        <div class="bbWrapper">firma</div>
        """
        self.assertTrue(
            dd._thread_is_castilian(castilian_forum, "La Odisea [Dual]")
        )

        spanish_spain = """
        <div class="bbWrapper">AUDIO: Español de España EAC3 5.1</div>
        <div class="bbWrapper">firma</div>
        """
        self.assertTrue(dd._thread_is_castilian(spanish_spain, "Caldas"))

        ambiguous = """
        <div class="bbWrapper">Audio 1: Español<br>Audio 2: Inglés</div>
        <div class="bbWrapper">firma</div>
        """
        self.assertFalse(dd._thread_is_castilian(ambiguous, "Película [Dual]"))
        self.assertTrue(
            dd._thread_is_castilian(ambiguous, "Película [Castellano]")
        )
        self.assertFalse(
            dd._thread_is_castilian(castilian_forum, "Película [Lat-Cas-Ing]")
        )

    def test_season_ok(self):
        self.assertTrue(dd._season_ok("Serie T.2 [Castellano]", 2))
        self.assertFalse(dd._season_ok("Serie T.1 [Castellano]", 2))
        self.assertTrue(dd._season_ok("Serie [Castellano]", 1))
        self.assertFalse(dd._season_ok("Serie [Castellano]", 2))
        self.assertTrue(dd._season_ok("Caldas [Temporada 1 EAC3 Español]", 1))

    def test_episode_ok(self):
        self.assertTrue(
            dd._episode_ok(
                "Caldas_ El último barco_S01E02_Batida.mkv",
                "Caldas. El último barco [Temporada 1 EAC3 Español]",
                1,
                2,
            )
        )
        self.assertFalse(
            dd._episode_ok(
                "Caldas_ El último barco_S01E02_Batida.mkv",
                "Caldas. El último barco [Temporada 1 EAC3 Español]",
                1,
                3,
            )
        )
        self.assertTrue(
            dd._episode_ok(
                "Outlander Sangre de mi sangre 1x01 1080p.rar",
                "Outlander T1 [Dual][1Fichier]",
                1,
                1,
            )
        )
        self.assertTrue(
            dd._episode_ok(
                "archivo-sin-pista.mkv",
                "Serie T1E02 [Castellano]",
                1,
                2,
            )
        )
        self.assertFalse(
            dd._episode_ok(
                "archivo-sin-pista.mkv",
                "Serie T1 [Castellano]",
                1,
                2,
            )
        )

    def test_select_threads_rejects_latino(self):
        threads = [
            {
                "id": "1",
                "url": "https://descargasdd.info/threads/el-rey-leon-castellano.1/",
                "title": "El Rey León (1994) [Castellano][1080p]",
            },
            {
                "id": "2",
                "url": "https://descargasdd.info/threads/el-rey-leon-latino.2/",
                "title": "El Rey León (1994) [Latino][1080p]",
            },
            {
                "id": "3",
                "url": "https://descargasdd.info/threads/el-rey-leon-lat-cas.3/",
                "title": "El Rey León (1994) [Lat-Cas-Ing][4K][1Fichier]",
            },
        ]
        selected = dd._select_threads(
            threads,
            title="El Rey León",
            original_title="The Lion King",
            alt_titles=[],
            year="1994",
            kind="movie",
            season=1,
            episode=1,
        )
        self.assertEqual({item["id"] for item in selected}, {"1", "3"})

    def test_quality_m1080p(self):
        self.assertEqual(dd._quality("L4Od1s3a.m1080p.IMAX.mkv"), ("1080p", 3))

    def test_filename_lc_is_latino(self):
        self.assertFalse(dd._spanish_filename("S.M.U.N.D 1080p LC P.mkv"))
        self.assertTrue(
            dd._spanish_filename("Pelicula 1080p Castellano LC.mkv")
        )

    def test_source_payload(self):
        source = dd._source(
            {
                "link": "https://1fichier.com/?abc123",
                "filename": "El.Rey.Leon.1994.1080p.mkv",
                "size": 123456,
            },
            thread_title="El Rey León (1994) [Castellano][1080p]",
            thread_url="https://descargasdd.info/threads/el-rey-leon.1/",
            fallback_title="El Rey León",
            index=1,
        )
        self.assertIsNotNone(source)
        self.assertEqual(source["addon"], "DescargasDD")
        self.assertEqual(source["name"], "DescargasDD · 1fichier")
        self.assertEqual(source["quality"], "1080p")
        self.assertEqual(source["size"], 123456)
        self.assertTrue(source["downloadable"])
        self.assertFalse(source["direct"])
        self.assertEqual(source["kind"], "link")
        self.assertEqual(source["language_label"], "ESP")
        self.assertIn("sin cuenta", source["description"])

    def test_source_payload_mega_and_mediafire(self):
        mega = dd._source(
            {
                "link": "https://mega.nz/file/AbC123#xYz789",
                "filename": "El.Rey.Leon.1994.1080p.mkv",
                "size": 987654,
            },
            thread_title="El Rey León (1994) [Castellano][1080p]",
            thread_url="https://descargasdd.info/threads/el-rey-leon.1/",
            fallback_title="El Rey León",
            index=1,
        )
        self.assertIsNotNone(mega)
        self.assertEqual(mega["name"], "DescargasDD · MEGA")
        self.assertEqual(mega["provider"], "MEGA")

        mediafire = dd._source(
            {
                "link": "https://www.mediafire.com/file/xyz/pelicula.mkv/file",
                "filename": "pelicula.mkv",
                "size": 123,
            },
            thread_title="Película [Castellano]",
            thread_url="https://descargasdd.info/threads/pelicula.2/",
            fallback_title="Película",
            index=2,
        )
        self.assertIsNotNone(mediafire)
        self.assertEqual(mediafire["name"], "DescargasDD · MediaFire")

    def test_source_rejects_archive(self):
        source = dd._source(
            {
                "link": "https://1fichier.com/?abc123",
                "filename": "Serie.rar",
                "size": 123,
            },
            thread_title="Serie [Castellano]",
            thread_url="https://descargasdd.info/threads/serie.1/",
            fallback_title="Serie",
            index=1,
        )
        self.assertIsNone(source)

    def test_network_error_is_not_silent(self):
        with mock.patch.object(
            dd, "_search", side_effect=dd.DescargasDDError("sin red")
        ):
            with self.assertRaises(dd.DescargasDDError):
                dd.sources_for("Titulo Sin Red", year="2026", kind="movie")

    def test_empty_search_is_not_an_error(self):
        with mock.patch.object(dd, "_search", return_value=[]):
            self.assertEqual(
                dd.sources_for("Titulo Sin Resultados", year="2026", kind="movie"),
                [],
            )


if __name__ == "__main__":
    unittest.main()
