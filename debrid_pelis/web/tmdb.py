"""Cliente mínimo de TMDB para metadatos en castellano (opcional)."""

from __future__ import annotations

import threading
import time
from concurrent.futures import ThreadPoolExecutor
from typing import Any, Iterable

import requests


API_URL = "https://api.themoviedb.org/3"
IMAGE_URL = "https://image.tmdb.org/t/p"
USER_AGENT = "debrid-pelis/1.2"


class TMDBError(Exception):
    pass


def _image(path: Any, size: str) -> str | None:
    value = str(path or "").strip()
    if not value:
        return None
    return f"{IMAGE_URL}/{size}{value}"


def _person_entry(person: Any) -> dict[str, Any] | None:
    """Normaliza una persona de ``credits`` con su ficha de TMDB."""

    if not isinstance(person, dict):
        return None
    name = str(person.get("name") or "").strip()
    if not name:
        return None
    try:
        person_id = int(person.get("id"))
    except (TypeError, ValueError):
        person_id = 0
    return {
        "name": name,
        "id": person_id or None,
        "url": (
            f"https://www.themoviedb.org/person/{person_id}"
            if person_id
            else None
        ),
        "character": str(person.get("character") or "").strip() or None,
    }


class TMDB:
    def __init__(self, api_key: str, timeout: tuple[float, float] = (8, 22)):
        self.api_key = (api_key or "").strip()
        if not self.api_key:
            raise TMDBError("Falta la API key de TMDB")
        self.timeout = timeout
        self.headers = {"User-Agent": USER_AGENT, "Accept": "application/json"}
        self._cache: dict[str, tuple[float, Any]] = {}
        self._lock = threading.Lock()

    def _get(self, path: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
        query = dict(params or {})
        query["api_key"] = self.api_key
        query.setdefault("language", "es-ES")
        cache_key = path + "?" + "&".join(f"{k}={v}" for k, v in sorted(query.items()))
        now = time.monotonic()
        with self._lock:
            cached = self._cache.get(cache_key)
            if cached and cached[0] > now:
                return cached[1]

        try:
            response = requests.get(
                API_URL + path, params=query, headers=self.headers, timeout=self.timeout
            )
        except requests.RequestException as exc:
            raise TMDBError(f"No se pudo conectar con TMDB: {exc}") from exc
        if response.status_code == 401:
            raise TMDBError("La API key de TMDB no es válida")
        if response.status_code != 200:
            raise TMDBError(f"TMDB respondió HTTP {response.status_code}")
        try:
            payload = response.json()
        except ValueError as exc:
            raise TMDBError("TMDB devolvió una respuesta no válida") from exc
        if not isinstance(payload, dict):
            raise TMDBError("TMDB devolvió una respuesta inesperada")
        with self._lock:
            self._cache[cache_key] = (now + 1800, payload)
        return payload

    # --------------------------------------------------------------- búsqueda

    @staticmethod
    def _card(item: dict[str, Any], kind: str) -> dict[str, Any] | None:
        if not isinstance(item, dict):
            return None
        tmdb_id = item.get("id")
        if not tmdb_id:
            return None
        name = str(item.get("title") or item.get("name") or "").strip()
        if not name:
            return None
        date = str(item.get("release_date") or item.get("first_air_date") or "")
        try:
            vote = float(item.get("vote_average") or 0)
        except (TypeError, ValueError):
            vote = 0.0
        return {
            "id": f"tmdb:{int(tmdb_id)}",
            "type": kind,
            "tmdb_id": int(tmdb_id),
            "name": name,
            "poster": _image(item.get("poster_path"), "w500"),
            "background": _image(item.get("backdrop_path"), "w1280"),
            "releaseInfo": date[:4] if len(date) >= 4 else "",
            "year": date[:4] if len(date) >= 4 else "",
            "rating": f"{vote:.1f}" if vote > 0 else "",
            "rating_source": "TMDB",
            "description": str(item.get("overview") or "").strip(),
            "metadata_source": "TMDB",
            "genre_ids": [
                int(genre)
                for genre in item.get("genre_ids") or []
                if isinstance(genre, (int, str)) and str(genre).isdigit()
            ],
            "original_language": str(item.get("original_language") or "").lower(),
            "vote_count": int(item.get("vote_count") or 0),
            "popularity": float(item.get("popularity") or 0),
        }

    def search(self, query: str, kind: str = "all") -> list[dict[str, Any]]:
        query = (query or "").strip()
        if not query:
            return []
        kinds = ("movie", "series") if kind == "all" else (kind,)
        results: list[dict[str, Any]] = []
        seen: set[str] = set()
        for item_kind in kinds:
            endpoint = "/search/movie" if item_kind == "movie" else "/search/tv"
            payload = self._get(
                endpoint, {"query": query, "include_adult": "false", "page": 1}
            )
            for item in payload.get("results") or []:
                card = self._card(item, item_kind)
                if card is None or card["id"] in seen:
                    continue
                seen.add(card["id"])
                results.append(card)
        return results

    def catalog(
        self, kind: str, category: str = "popular", page: int = 1
    ) -> tuple[list[dict[str, Any]], int]:
        media = "movie" if kind == "movie" else "tv"
        if kind == "movie" and category == "classic_1975":
            endpoint = "/discover/movie"
            params: dict[str, Any] = {
                "primary_release_year": 1975,
                "sort_by": "popularity.desc",
                "vote_count.gte": 20,
            }
        elif category == "top_rated":
            endpoint = f"/discover/{media}"
            params = {
                "sort_by": "vote_average.desc",
                "vote_count.gte": 1000 if kind == "movie" else 500,
            }
        else:
            endpoint = f"/{media}/popular"
            params = {}
        params["page"] = max(int(page), 1)
        payload = self._get(endpoint, params)
        items = [
            card
            for card in (self._card(item, kind) for item in payload.get("results") or [])
            if card is not None
        ]
        try:
            total_pages = max(int(payload.get("total_pages") or 1), 1)
        except (TypeError, ValueError):
            total_pages = 1
        return items, total_pages

    def genres(self, kind: str) -> dict[str, int]:
        endpoint = "/genre/movie/list" if kind == "movie" else "/genre/tv/list"
        payload = self._get(endpoint)
        result: dict[str, int] = {}
        for genre in payload.get("genres") or []:
            if not isinstance(genre, dict):
                continue
            name = str(genre.get("name") or "").strip()
            try:
                genre_id = int(genre.get("id"))
            except (TypeError, ValueError):
                continue
            if name:
                result[name] = genre_id
        return result

    def discover(
        self,
        kind: str,
        params: dict[str, Any] | None = None,
        page: int = 1,
    ) -> tuple[list[dict[str, Any]], int]:
        media = "movie" if kind == "movie" else "tv"
        query = dict(params or {})
        query["page"] = max(int(page), 1)
        payload = self._get(f"/discover/{media}", query)
        items = [
            card
            for card in (self._card(item, kind) for item in payload.get("results") or [])
            if card is not None
        ]
        try:
            total_pages = max(int(payload.get("total_pages") or 1), 1)
        except (TypeError, ValueError):
            total_pages = 1
        return items, total_pages

    def find_by_imdb(self, imdb_id: str, kind: str | None = None) -> tuple[str, int] | None:
        if not str(imdb_id or "").startswith("tt"):
            return None
        payload = self._get(f"/find/{imdb_id}", {"external_source": "imdb_id"})
        movies = payload.get("movie_results") or []
        series = payload.get("tv_results") or []
        if kind == "movie" and movies:
            return "movie", int(movies[0]["id"])
        if kind == "series" and series:
            return "series", int(series[0]["id"])
        if movies:
            return "movie", int(movies[0]["id"])
        if series:
            return "series", int(series[0]["id"])
        return None

    # ---------------------------------------------------------------- detalle

    def details(self, kind: str, tmdb_id: int) -> dict[str, Any]:
        if kind not in ("movie", "series"):
            raise TMDBError("Tipo de título no válido")
        endpoint = "movie" if kind == "movie" else "tv"
        payload = self._get(
            f"/{endpoint}/{int(tmdb_id)}",
            {"append_to_response": "credits,external_ids,videos,alternative_titles,translations"},
        )
        return self._normalize_details(payload, kind, int(tmdb_id))

    @staticmethod
    def _normalize_details(payload: dict[str, Any], kind: str, tmdb_id: int) -> dict[str, Any]:
        name = str(payload.get("title") or payload.get("name") or "").strip()
        original = str(
            payload.get("original_title") or payload.get("original_name") or ""
        ).strip()
        date = str(payload.get("release_date") or payload.get("first_air_date") or "")
        year = date[:4] if len(date) >= 4 else ""
        try:
            vote = float(payload.get("vote_average") or 0)
        except (TypeError, ValueError):
            vote = 0.0
        rating = f"{vote:.1f}" if vote > 0 else ""
        runtime = ""
        if kind == "movie":
            minutes = payload.get("runtime") or 0
            if minutes:
                runtime = f"{int(minutes)} min"
        else:
            times = payload.get("episode_run_time") or []
            if times:
                try:
                    runtime = f"{int(times[0])} min"
                except (TypeError, ValueError):
                    runtime = ""
        genres = [
            str(genre.get("name"))
            for genre in payload.get("genres") or []
            if isinstance(genre, dict) and genre.get("name")
        ]
        credits = payload.get("credits") or {}
        cast: list[dict[str, Any]] = []
        for person in credits.get("cast") or []:
            entry = _person_entry(person)
            if entry:
                cast.append(entry)
            if len(cast) >= 8:
                break
        directors: list[dict[str, Any]] = []
        if kind == "movie":
            for person in credits.get("crew") or []:
                if not isinstance(person, dict):
                    continue
                if str(person.get("job") or "").lower() != "director":
                    continue
                entry = _person_entry(person)
                if entry:
                    directors.append(entry)
                if len(directors) >= 3:
                    break
        else:
            for person in payload.get("created_by") or []:
                entry = _person_entry(person)
                if entry:
                    directors.append(entry)
                if len(directors) >= 3:
                    break
        videos = payload.get("videos") or {}
        trailer_url = ""
        for video in videos.get("results") or []:
            if not isinstance(video, dict):
                continue
            if str(video.get("site") or "").lower() != "youtube":
                continue
            if str(video.get("type") or "").lower() not in ("trailer", "teaser"):
                continue
            key = str(video.get("key") or "").strip()
            if key:
                trailer_url = f"https://www.youtube.com/watch?v={key}"
                break
        external = payload.get("external_ids") or {}
        imdb_id = str(external.get("imdb_id") or "").strip() or None
        alternative_titles: list[str] = []
        alternative_payload = payload.get("alternative_titles") or {}
        alternative_items = (
            alternative_payload.get("titles")
            or alternative_payload.get("results")
            or []
        )
        for item in alternative_items:
            if not isinstance(item, dict):
                continue
            title = str(item.get("title") or "").strip()
            country = str(item.get("iso_3166_1") or "").upper()
            if title and country in ("US", "GB", "AU", "NZ", "IE", "CA"):
                alternative_titles.append(title)
        translations = payload.get("translations") or {}
        for item in translations.get("translations") or []:
            if not isinstance(item, dict):
                continue
            if str(item.get("iso_639_1") or "").lower() != "en":
                continue
            data = item.get("data") or {}
            if not isinstance(data, dict):
                continue
            title = str(data.get("title") or data.get("name") or "").strip()
            if title:
                alternative_titles.append(title)
        alternative_titles = list(dict.fromkeys(alternative_titles))[:6]
        seasons = []
        for season in payload.get("seasons") or []:
            if not isinstance(season, dict):
                continue
            try:
                number = int(season.get("season_number"))
            except (TypeError, ValueError):
                continue
            if number < 1:
                continue
            seasons.append(
                {
                    "season": number,
                    "name": str(season.get("name") or f"Temporada {number}"),
                    "episode_count": int(season.get("episode_count") or 0),
                }
            )
        return {
            "id": imdb_id or f"tmdb:{tmdb_id}",
            "type": kind,
            "tmdb_id": tmdb_id,
            "imdb_id": imdb_id,
            "name": name,
            "original_name": original if original and original != name else None,
            "description": str(payload.get("overview") or "").strip(),
            "description_source": "TMDB" if payload.get("overview") else None,
            "year": year,
            "rating": rating,
            "rating_source": "TMDB",
            "runtime": runtime,
            "genres": genres,
            "cast": cast,
            "directors": directors,
            "alternative_titles": alternative_titles,
            "trailer_url": trailer_url or None,
            "tagline": str(payload.get("tagline") or "").strip() or None,
            "original_language": str(payload.get("original_language") or "").lower(),
            "vote_count": int(payload.get("vote_count") or 0),
            "poster": _image(payload.get("poster_path"), "w500"),
            "background": _image(payload.get("backdrop_path"), "w1280"),
            "seasons": seasons,
            "metadata_source": "TMDB",
        }

    # -------------------------------------------------------------- episodios

    def season(self, tv_id: int, season_number: int) -> list[dict[str, Any]]:
        payload = self._get(
            f"/tv/{int(tv_id)}/season/{int(season_number)}",
        )
        episodes = []
        for episode in payload.get("episodes") or []:
            if not isinstance(episode, dict):
                continue
            try:
                number = int(episode.get("episode_number"))
            except (TypeError, ValueError):
                continue
            episodes.append(
                {
                    "id": f"tmdb:{tv_id}:{season_number}:{number}",
                    "season": int(season_number),
                    "episode": number,
                    "name": str(episode.get("name") or ""),
                    "overview": str(episode.get("overview") or ""),
                    "thumbnail": _image(episode.get("still_path"), "w300"),
                    "released": str(episode.get("air_date") or ""),
                }
            )
        return episodes

    def all_seasons(
        self, tv_id: int, season_numbers: Iterable[int]
    ) -> dict[int, list[dict[str, Any]]]:
        numbers = sorted({int(number) for number in season_numbers if int(number) > 0})
        if not numbers:
            return {}
        result: dict[int, list[dict[str, Any]]] = {}
        with ThreadPoolExecutor(max_workers=min(6, len(numbers))) as pool:
            futures = {
                pool.submit(self.season, tv_id, number): number for number in numbers
            }
            for future, number in futures.items():
                try:
                    result[number] = future.result()
                except TMDBError:
                    result[number] = []
        return {number: episodes for number, episodes in result.items() if episodes}
