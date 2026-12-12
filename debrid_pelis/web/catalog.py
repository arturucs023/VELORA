"""Catálogo de metadatos vía Cinemeta (el addon público de Stremio)."""

from __future__ import annotations

import threading
import time
from typing import Any
from urllib.parse import quote

import requests


CINEMETA_BASE = "https://v3-cinemeta.strem.io"
USER_AGENT = "debrid-pelis/1.0"


class CatalogError(Exception):
    pass


def poster_url(imdb_id: str, size: str = "medium") -> str:
    return f"https://images.metahub.space/poster/{size}/{imdb_id}/img"


def background_url(imdb_id: str, size: str = "medium") -> str:
    return f"https://images.metahub.space/background/{size}/{imdb_id}/img"


def _first_year(value: Any) -> str:
    text = str(value or "")
    for token in text.replace("–", "-").replace("—", "-").split("-"):
        token = token.strip()
        if len(token) >= 4 and token[:4].isdigit():
            return token[:4]
    return text[:4] if text[:4].isdigit() else ""


def _fix_poster(url: str, imdb_id: str) -> str:
    url = str(url or "")
    if not url:
        return poster_url(imdb_id)
    return url.replace("/poster/small/", "/poster/medium/")


def _fix_background(url: str, imdb_id: str) -> str:
    url = str(url or "")
    if not url:
        return background_url(imdb_id)
    return url.replace("/background/small/", "/background/medium/")


class Cinemeta:
    def __init__(self, timeout: tuple[float, float] = (10, 25)):
        self.timeout = timeout
        self.headers = {"User-Agent": USER_AGENT, "Accept": "application/json"}
        self._cache: dict[str, tuple[float, Any]] = {}
        self._lock = threading.Lock()

    def _get_json(self, path: str, ttl: float) -> dict[str, Any]:
        now = time.monotonic()
        with self._lock:
            cached = self._cache.get(path)
            if cached and cached[0] > now:
                return cached[1]

        try:
            response = requests.get(
                CINEMETA_BASE + path, timeout=self.timeout, headers=self.headers
            )
        except requests.RequestException as exc:
            raise CatalogError(f"No se pudo conectar con el catálogo: {exc}") from exc
        if response.status_code != 200:
            raise CatalogError(f"El catálogo respondió HTTP {response.status_code}")
        try:
            payload = response.json()
        except ValueError as exc:
            raise CatalogError("El catálogo devolvió una respuesta no válida") from exc
        if not isinstance(payload, dict):
            raise CatalogError("El catálogo devolvió una respuesta inesperada")

        with self._lock:
            self._cache[path] = (now + ttl, payload)
        return payload

    # ------------------------------------------------------------- catálogo

    def catalog(self, kind: str, catalog_id: str = "top", extra: str = "") -> list[dict[str, Any]]:
        path = f"/catalog/{kind}/{catalog_id}"
        if extra:
            path += "/" + extra
        path += ".json"
        payload = self._get_json(path, ttl=900)
        metas = payload.get("metas")
        if not isinstance(metas, list):
            return []
        cards = []
        for meta in metas:
            card = self._card(meta, kind)
            if card:
                cards.append(card)
        return cards

    def search(self, query: str, kind: str) -> list[dict[str, Any]]:
        query = (query or "").strip()
        if not query:
            return []
        extra = "search=" + quote(query, safe="")
        return self.catalog(kind, "top", extra=extra)

    def meta(self, kind: str, imdb_id: str) -> dict[str, Any] | None:
        if kind not in ("movie", "series") or not imdb_id.startswith("tt"):
            return None
        path = f"/meta/{kind}/{quote(imdb_id, safe='')}.json"
        payload = self._get_json(path, ttl=1800)
        meta = payload.get("meta")
        if not isinstance(meta, dict):
            return None
        return self._detail(meta, kind, imdb_id)

    # ------------------------------------------------------------ normalizar

    @staticmethod
    def _card(meta: Any, kind: str) -> dict[str, Any] | None:
        if not isinstance(meta, dict):
            return None
        imdb_id = str(meta.get("imdb_id") or meta.get("id") or "")
        if not imdb_id.startswith("tt"):
            return None
        name = str(meta.get("name") or "").strip()
        if not name:
            return None
        return {
            "id": imdb_id,
            "type": kind,
            "name": name,
            "poster": _fix_poster(str(meta.get("poster") or ""), imdb_id),
            "background": _fix_background(str(meta.get("background") or ""), imdb_id),
            "releaseInfo": str(meta.get("releaseInfo") or ""),
            "year": _first_year(meta.get("releaseInfo")),
            "rating": str(meta.get("imdbRating") or ""),
            "description": str(meta.get("description") or ""),
        }

    @staticmethod
    def _detail(meta: dict[str, Any], kind: str, imdb_id: str) -> dict[str, Any]:
        videos = []
        for video in meta.get("videos") or []:
            if not isinstance(video, dict):
                continue
            season = video.get("season")
            episode = video.get("episode")
            try:
                season_int = int(season)
                episode_int = int(episode)
            except (TypeError, ValueError):
                continue
            videos.append(
                {
                    "id": str(video.get("id") or f"{imdb_id}:{season_int}:{episode_int}"),
                    "season": season_int,
                    "episode": episode_int,
                    "name": str(video.get("name") or ""),
                    "overview": str(video.get("overview") or ""),
                    "released": str(video.get("released") or ""),
                    "thumbnail": str(video.get("thumbnail") or ""),
                }
            )
        genres = meta.get("genres") or meta.get("genre") or []
        if isinstance(genres, str):
            genres = [genres]
        cast = meta.get("cast") or []
        if isinstance(cast, str):
            cast = [cast]
        return {
            "id": imdb_id,
            "type": kind,
            "name": str(meta.get("name") or ""),
            "poster": _fix_poster(str(meta.get("poster") or ""), imdb_id),
            "background": _fix_background(str(meta.get("background") or ""), imdb_id),
            "logo": str(meta.get("logo") or ""),
            "description": str(meta.get("description") or ""),
            "releaseInfo": str(meta.get("releaseInfo") or ""),
            "year": _first_year(meta.get("releaseInfo")),
            "rating": str(meta.get("imdbRating") or ""),
            "runtime": str(meta.get("runtime") or ""),
            "genres": [str(item) for item in genres if item],
            "cast": [str(item) for item in cast if item],
            "videos": videos,
        }
