from __future__ import annotations

import unittest

from debrid_pelis.web.app import create_app
from debrid_pelis.web.tmdb import TMDB


class FakeTMDB:
    def details(self, kind, tmdb_id):
        if kind == "movie":
            return {
                "id": "tt0133093",
                "type": "movie",
                "tmdb_id": tmdb_id,
                "imdb_id": "tt0133093",
                "name": "Película de prueba",
                "original_name": "Test Movie",
                "description": "Sinopsis en castellano de la película.",
                "description_source": "TMDB",
                "year": "1999",
                "rating": "7.9",
                "rating_source": "TMDB",
                "runtime": "120 min",
                "genres": [],
                "cast": [
                    {
                        "name": "Actor Uno",
                        "id": 11,
                        "url": "https://www.themoviedb.org/person/11",
                        "character": "Neo",
                    }
                ],
                "directors": [
                    {
                        "name": "Directora Uno",
                        "id": 22,
                        "url": "https://www.themoviedb.org/person/22",
                        "character": None,
                    }
                ],
                "poster": None,
                "background": None,
                "seasons": [],
                "metadata_source": "TMDB",
            }
        return {
            "id": "tt0944947",
            "type": "series",
            "tmdb_id": tmdb_id,
            "imdb_id": "tt0944947",
            "name": "Serie de prueba",
            "original_name": "Test Series",
            "description": "Sinopsis en castellano de la serie.",
            "description_source": "TMDB",
            "year": "2011",
            "rating": "8.4",
            "rating_source": "TMDB",
            "runtime": "55 min",
            "genres": [],
            "cast": [
                {
                    "name": "Actor Dos",
                    "id": 33,
                    "url": "https://www.themoviedb.org/person/33",
                    "character": "Jon Snow",
                }
            ],
            "directors": [
                {
                    "name": "Creador Dos",
                    "id": 44,
                    "url": "https://www.themoviedb.org/person/44",
                    "character": None,
                }
            ],
            "poster": None,
            "background": None,
            "seasons": [{"season": 1, "name": "Temporada 1", "episode_count": 1}],
            "metadata_source": "TMDB",
        }

    def find_by_imdb(self, imdb_id, kind=None):
        return (kind or "movie", 603)

    def all_seasons(self, tv_id, numbers):
        return {
            1: [
                {
                    "id": "tmdb:1399:1:1",
                    "season": 1,
                    "episode": 1,
                    "name": "Episodio uno",
                    "overview": "Sinopsis del episodio en castellano.",
                    "thumbnail": None,
                    "released": "2011-04-17",
                }
            ]
        }


class TMDBTest(unittest.TestCase):
    def test_normalize_details(self):
        payload = {
            "title": "El planeta de los simios",
            "original_title": "Planet of the Apes",
            "release_date": "1968-04-03",
            "vote_average": 7.6,
            "runtime": 112,
            "overview": "Sinopsis en castellano.",
            "genres": [{"name": "Ciencia ficción"}, {"name": "Aventura"}],
            "credits": {
                "cast": [
                    {
                        "id": 1234,
                        "name": "Charlton Heston",
                        "character": "George Taylor",
                    }
                ],
                "crew": [
                    {"id": 5678, "name": "Franklin J. Schaffner", "job": "Director"}
                ],
            },
            "alternative_titles": {
                "titles": [
                    {"iso_3166_1": "US", "title": "Planet of the Apes"},
                    {"iso_3166_1": "ES", "title": "El planeta de los simios"},
                ]
            },
            "external_ids": {"imdb_id": "tt0063442"},
            "poster_path": "/poster.jpg",
            "backdrop_path": "/backdrop.jpg",
            "seasons": [{"season_number": 0}, {"season_number": 1, "episode_count": 10}],
        }
        meta = TMDB._normalize_details(payload, "movie", 1)
        self.assertEqual(meta["name"], "El planeta de los simios")
        self.assertEqual(meta["original_name"], "Planet of the Apes")
        self.assertEqual(meta["rating_source"], "TMDB")
        self.assertEqual(meta["rating"], "7.6")
        self.assertEqual(meta["genres"], ["Ciencia ficción", "Aventura"])
        self.assertEqual(meta["imdb_id"], "tt0063442")
        self.assertEqual(meta["alternative_titles"], ["Planet of the Apes"])
        self.assertEqual(
            meta["cast"][0]["url"],
            "https://www.themoviedb.org/person/1234",
        )
        self.assertEqual(meta["cast"][0]["character"], "George Taylor")
        self.assertEqual(
            meta["directors"][0]["url"],
            "https://www.themoviedb.org/person/5678",
        )
        self.assertTrue(meta["poster"].endswith("/w500/poster.jpg"))
        self.assertEqual([item["season"] for item in meta["seasons"]], [1])

    def test_alternative_titles_include_english_translation(self):
        payload = {
            "title": "El viaje de Chihiro",
            "translations": {
                "translations": [
                    {
                        "iso_639_1": "en",
                        "data": {"title": "Spirited Away"},
                    }
                ]
            },
        }
        meta = TMDB._normalize_details(payload, "movie", 129)
        self.assertIn("Spirited Away", meta["alternative_titles"])

    def test_tmdb_detail_route(self):
        app = create_app(forced_tmdb=FakeTMDB())
        client = app.test_client()
        response = client.get("/title/movie/tmdb:603")
        text = response.data.decode("utf-8")
        self.assertEqual(response.status_code, 200)
        self.assertIn("Película de prueba", text)
        self.assertIn("Título original: Test Movie", text)
        self.assertIn("Puntuación 7.9 de 10 en TMDB", text)
        self.assertIn("tt0133093", text)
        self.assertIn("https://www.themoviedb.org/person/11", text)
        self.assertIn("https://www.themoviedb.org/person/22", text)

        series = client.get("/title/series/tmdb:1399")
        series_text = series.data.decode("utf-8")
        self.assertEqual(series.status_code, 200)
        self.assertIn("Serie de prueba", series_text)
        self.assertIn("Episodio uno", series_text)
        self.assertIn("Sinopsis del episodio en castellano.", series_text)


if __name__ == "__main__":
    unittest.main()
