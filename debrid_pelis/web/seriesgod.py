"""Proveedor online de Seriesgod con reproducción directa en castellano.

Seriesgod (Dooplay) expone los reproductores de cada episodio mediante
``admin-ajax.php``. Solo se aceptan los enlaces de la pestaña ``embed-es``
(Español/España); la pestaña ``embed-mx`` (Latino) se ignora por completo.

El host que se resuelve de forma nativa es Vidara, que entrega un HLS real.
Los demás hosts se dejan fuera hasta tener un extractor fiable.
"""

from __future__ import annotations

import html
import json
import re
import shutil
import subprocess
import threading
import time
import unicodedata
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import urljoin, urlparse

import requests


BASE_URL = "https://www.seriesgod.sbs"
USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)
CACHE_TTL = 600
VIDEO_CACHE_TTL = 240
BYSEKOZE_CACHE_TTL = 240
BYSEKOZE_SCRIPT = Path(__file__).with_name("bysekoze_resolve.js")


class SeriesGodError(Exception):
    pass


def normalize(value: str) -> str:
    text = unicodedata.normalize("NFKD", str(value or ""))
    text = "".join(char for char in text if not unicodedata.combining(char))
    text = text.casefold()
    return re.sub(r"[^a-z0-9]+", " ", text).strip()


def clean_title(value: str) -> str:
    text = re.sub(r"<[^>]+>", " ", str(value or ""))
    text = html.unescape(text)
    text = re.sub(r"\s+", " ", text).strip()
    return text


@dataclass
class SeriesCandidate:
    title: str
    year: str
    url: str


@dataclass
class Episode:
    season: int
    episode: int
    name: str
    url: str


class SeriesGod:
    def __init__(self) -> None:
        self.session = requests.Session()
        self.session.headers.update(
            {
                "User-Agent": USER_AGENT,
                "Accept-Language": "es-ES,es;q=0.9,en;q=0.6",
            }
        )
        self._lock = threading.RLock()
        self._search_cache: dict[str, tuple[float, list[SeriesCandidate]]] = {}
        self._series_cache: dict[str, tuple[float, list[Episode]]] = {}
        self._episode_cache: dict[str, tuple[float, list[dict[str, str]]]] = {}
        self._video_cache: dict[str, tuple[float, dict[str, Any]]] = {}
        self._bysekoze_cache: dict[
            str, tuple[float, dict[str, Any] | None]
        ] = {}
        self._episode_url_cache: dict[str, tuple[float, str | None]] = {}

    # ------------------------------------------------------------- búsqueda
    def search(self, query: str) -> list[SeriesCandidate]:
        query = str(query or "").strip()
        if len(query) < 2:
            return []
        key = normalize(query)
        now = time.time()
        with self._lock:
            cached = self._search_cache.get(key)
            if cached and cached[0] > now:
                return cached[1]

        try:
            response = self.session.get(
                BASE_URL + "/", params={"s": query}, timeout=(4, 10)
            )
        except requests.RequestException as exc:
            raise SeriesGodError(f"No se pudo buscar en Seriesgod: {exc}") from exc
        if response.status_code != 200:
            raise SeriesGodError(f"Seriesgod respondió HTTP {response.status_code}")

        candidates: list[SeriesCandidate] = []
        for article in re.findall(r"<article>(.*?)</article>", response.text, re.S):
            link = re.search(
                r'href="(https://www\.seriesgod\.sbs/ver-serie/[^"]+)"', article
            )
            title = re.search(
                r'<div class="title"><a[^>]*>(.*?)</a>', article, re.S
            )
            year = re.search(r'<span class="year">(\d{4})</span>', article)
            if not link or not title:
                continue
            candidates.append(
                SeriesCandidate(
                    title=clean_title(title.group(1)),
                    year=year.group(1) if year else "",
                    url=link.group(1),
                )
            )
        with self._lock:
            self._search_cache[key] = (now + CACHE_TTL, candidates)
        return candidates

    def find_series(self, title: str, year: str = "") -> SeriesCandidate | None:
        wanted = normalize(title)
        if not wanted:
            return None
        try:
            candidates = self.search(title)
        except SeriesGodError:
            return None
        if not candidates:
            return None

        def base_title(candidate: SeriesCandidate) -> str:
            return re.split(r"\s+\(", candidate.title, maxsplit=1)[0].strip()

        def year_matches(candidate: SeriesCandidate) -> bool:
            return bool(year and candidate.year and candidate.year == str(year))

        exact = [
            candidate
            for candidate in candidates
            if normalize(base_title(candidate)) == wanted
        ]
        if exact:
            return next(
                (candidate for candidate in exact if year_matches(candidate)),
                exact[0],
            )

        prefix = [
            candidate
            for candidate in candidates
            if normalize(base_title(candidate)).startswith(wanted)
            and year_matches(candidate)
        ]
        if prefix:
            return prefix[0]
        return None

    # ------------------------------------------------------- serie/episodios
    def episodes(self, series_url: str) -> list[Episode]:
        now = time.time()
        with self._lock:
            cached = self._series_cache.get(series_url)
            if cached and cached[0] > now:
                return cached[1]

        try:
            response = self.session.get(series_url, timeout=(4, 10))
        except requests.RequestException as exc:
            raise SeriesGodError(f"No se pudo abrir la serie: {exc}") from exc
        if response.status_code != 200:
            raise SeriesGodError(f"Seriesgod respondió HTTP {response.status_code}")

        text = response.text
        starts = [match.start() for match in re.finditer(r"<div class='se-c'>", text)]
        result: list[Episode] = []
        for index, start in enumerate(starts):
            end = starts[index + 1] if index + 1 < len(starts) else len(text)
            block = text[start:end]
            season_match = re.search(r"<span class='se-t se-o'>(\d+)</span>", block)
            if not season_match:
                continue
            season = int(season_match.group(1))
            for item in re.findall(r"<li>(.*?)</li>", block, re.S):
                number_match = re.search(r"data-id='(\d+)'", item)
                link_match = re.search(
                    r"<div class='episodiotitle'><a href='([^']+)'[^>]*>(.*?)</a>",
                    item,
                    re.S,
                )
                if not number_match or not link_match:
                    continue
                result.append(
                    Episode(
                        season=season,
                        episode=int(number_match.group(1)),
                        name=clean_title(link_match.group(2)),
                        url=urljoin(BASE_URL, link_match.group(1)),
                    )
                )
        result.sort(key=lambda item: (item.season, item.episode))
        with self._lock:
            self._series_cache[series_url] = (now + CACHE_TTL, result)
        return result

    # --------------------------------------------------------------- player
    def episode_options(self, episode_url: str) -> list[dict[str, str]]:
        now = time.time()
        with self._lock:
            cached = self._episode_cache.get(episode_url)
            if cached and cached[0] > now:
                return cached[1]

        try:
            response = self.session.get(episode_url, timeout=(4, 10))
        except requests.RequestException as exc:
            raise SeriesGodError(f"No se pudo abrir el episodio: {exc}") from exc
        if response.status_code != 200:
            raise SeriesGodError(f"Seriesgod respondió HTTP {response.status_code}")

        text = response.text
        post_match = re.search(r"postid-(\d+)", text)
        block_match = re.search(r"<div id='embed-es'[^>]*>(.*?)</div>", text, re.S)
        if not post_match or not block_match:
            return []
        post = post_match.group(1)
        options: list[dict[str, str]] = []
        for item in re.findall(
            r"<li[^>]*class='dooplay_player_option[^']*'[^>]*>.*?</li>",
            block_match.group(1),
            re.S,
        ):
            attrs = dict(re.findall(r"data-(type|post|nume)='([^']*)'", item))
            host_match = re.search(r"<span class='title'>(.*?)</span>", item)
            if not attrs.get("nume") or not attrs.get("post"):
                continue
            options.append(
                {
                    "host": clean_title(host_match.group(1)) if host_match else "",
                    "post": attrs.get("post", post),
                    "nume": attrs.get("nume", ""),
                    "type": attrs.get("type", "tv"),
                }
            )
        with self._lock:
            self._episode_cache[episode_url] = (now + CACHE_TTL, options)
        return options

    def embed_url(
        self, episode_url: str, option: dict[str, str]
    ) -> str:
        try:
            response = self.session.post(
                BASE_URL + "/wp-admin/admin-ajax.php",
                data={
                    "action": "doo_player_ajax",
                    "post": option["post"],
                    "nume": option["nume"],
                    "type": option["type"],
                },
                headers={
                    "Referer": episode_url,
                    "X-Requested-With": "XMLHttpRequest",
                    "Origin": BASE_URL,
                },
                timeout=(4, 10),
            )
        except requests.RequestException as exc:
            raise SeriesGodError(f"No se pudo resolver el reproductor: {exc}") from exc
        if response.status_code != 200:
            raise SeriesGodError(f"Reproductor HTTP {response.status_code}")
        try:
            payload = response.json()
        except ValueError as exc:
            raise SeriesGodError("Respuesta de reproductor no válida") from exc
        url = str(payload.get("embed_url") or "").strip()
        if not url.startswith("http"):
            raise SeriesGodError("El reproductor no devolvió un enlace")
        return url

    # --------------------------------------------------------------- vidara
    def resolve_vidara_filecode(self, filecode: str) -> dict[str, Any]:
        filecode = str(filecode or "").strip()
        if not re.fullmatch(r"[A-Za-z0-9_-]{4,80}", filecode):
            raise SeriesGodError("Código de vídeo no válido")
        now = time.time()
        with self._lock:
            cached = self._video_cache.get(filecode)
            if cached and cached[0] > now:
                return cached[1]

        headers = {
            "User-Agent": USER_AGENT,
            "Accept": "application/json, text/plain, */*",
            "Content-Type": "application/json",
            "Origin": "https://vidara.to",
            "Referer": f"https://vidara.to/e/{filecode}",
        }
        try:
            response = requests.post(
                "https://vidara.to/api/stream",
                json={
                    "filecode": filecode,
                    "device": "web",
                    "codecs": ["h264"],
                },
                headers=headers,
                timeout=(4, 10),
            )
        except requests.RequestException as exc:
            raise SeriesGodError(f"Vidara no respondió: {exc}") from exc
        if response.status_code != 200:
            raise SeriesGodError(f"Vidara respondió HTTP {response.status_code}")
        try:
            payload = response.json()
        except ValueError as exc:
            raise SeriesGodError("Vidara devolvió una respuesta no válida") from exc
        url = str(payload.get("streaming_url") or "").strip()
        if not url.startswith("https://"):
            raise SeriesGodError("Vidara no devolvió un HLS")
        payload["streaming_url"] = url
        with self._lock:
            self._video_cache[filecode] = (now + VIDEO_CACHE_TTL, payload)
        return payload

    def vidara_filecode(self, embed_url: str) -> str:
        path = urlparse(embed_url).path.rstrip("/")
        code = path.rsplit("/", 1)[-1] if path else ""
        if not code:
            raise SeriesGodError("Enlace de Vidara no válido")
        return code

    def resolve_bysekoze(self, embed_url: str) -> dict[str, Any] | None:
        """Resuelve Bysekoze con el helper Node (captcha PoW + AES-GCM)."""

        embed_url = str(embed_url or "").strip()
        if not embed_url.startswith("http"):
            return None
        now = time.time()
        with self._lock:
            cached = self._bysekoze_cache.get(embed_url)
            if cached and cached[0] > now:
                return cached[1]

        node = shutil.which("node")
        if not node or not BYSEKOZE_SCRIPT.exists():
            with self._lock:
                self._bysekoze_cache[embed_url] = (now + 120, None)
            return None

        resolved: dict[str, Any] | None = None
        try:
            completed = subprocess.run(
                [node, str(BYSEKOZE_SCRIPT), embed_url],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=25,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            if completed.returncode == 0 and completed.stdout.strip():
                payload = json.loads(completed.stdout)
                if payload.get("ok") and payload.get("sources"):
                    resolved = payload
        except (OSError, subprocess.TimeoutExpired, ValueError):
            resolved = None

        with self._lock:
            self._bysekoze_cache[embed_url] = (
                now + (BYSEKOZE_CACHE_TTL if resolved else 60),
                resolved,
            )
        return resolved

    @staticmethod
    def _bysekoze_quality(item: dict[str, Any]) -> tuple[str, int]:
        label = str(item.get("label") or "").strip().lower()
        if re.fullmatch(r"\d{3,4}p", label):
            quality = label
        else:
            try:
                height = int(item.get("height") or 0)
            except (TypeError, ValueError):
                height = 0
            quality = (
                "2160p"
                if height >= 2000
                else "1080p"
                if height >= 1000
                else "720p"
                if height >= 700
                else "480p"
                if height >= 400
                else ""
            )
        rank = {"2160p": 4, "1080p": 3, "720p": 2, "480p": 1}.get(quality, 0)
        return quality, rank

    def _vidara_source(
        self,
        candidate: SeriesCandidate,
        selected: Episode,
        season: int,
        episode: int,
        resolver_url: str,
    ) -> dict[str, Any] | None:
        options = self.episode_options(selected.url)
        vidara_options = [
            option for option in options if "vidara" in option["host"].casefold()
        ]
        for option in vidara_options:
            try:
                embed = self.embed_url(selected.url, option)
                filecode = self.vidara_filecode(embed)
                resolved = self.resolve_vidara_filecode(filecode)
            except SeriesGodError:
                continue
            remote_title = str(resolved.get("title") or "")
            quality = (
                "1080p"
                if "1080" in remote_title
                else "720p"
                if "720" in remote_title
                else "480p"
                if "480" in remote_title
                else "1080p"
            )
            return {
                "addon": "Seriesgod",
                "name": "Vidara · Seriesgod",
                "title": f"{candidate.title} · T{season:02d}E{episode:02d}",
                "description": f"{selected.name} · Castellano [ESP]",
                "filename": (
                    f"{candidate.title} S{season:02d}E{episode:02d} "
                    f"[ESP].m3u8"
                ),
                "quality": quality,
                "quality_rank": 3 if quality == "1080p" else 2,
                "size": 0,
                "seeders": None,
                "provider": "Vidara",
                "spanish": True,
                "english": False,
                "language": "es",
                "language_label": "ESP",
                "url": resolver_url.format(filecode=filecode),
                "kind": "direct",
                "direct": True,
                "downloadable": False,
                "resolved_title": str(resolved.get("title") or ""),
            }
        return None

    def _bysekoze_source(
        self,
        candidate: SeriesCandidate,
        selected: Episode,
        season: int,
        episode: int,
    ) -> dict[str, Any] | None:
        options = self.episode_options(selected.url)
        bysekoze_options = [
            option
            for option in options
            if "bysekoze" in option["host"].casefold()
            or "filemoon" in option["host"].casefold()
        ]
        for option in bysekoze_options:
            try:
                embed = self.embed_url(selected.url, option)
                resolved = self.resolve_bysekoze(embed)
            except SeriesGodError:
                continue
            if not resolved:
                continue
            items = [
                item
                for item in resolved.get("sources") or []
                if isinstance(item, dict) and str(item.get("url") or "").startswith("http")
            ]
            if not items:
                continue
            item = max(
                items,
                key=lambda candidate_item: self._bysekoze_quality(candidate_item)[1],
            )
            stream = str(item.get("url") or "")
            mime = str(item.get("mime_type") or "").lower()
            stream_type = "HLS" if "mpegurl" in mime or ".m3u8" in stream.lower() else "MP4"
            quality, rank = self._bysekoze_quality(item)
            try:
                size = int(item.get("size_bytes") or 0)
            except (TypeError, ValueError):
                size = 0
            return {
                "addon": "Seriesgod",
                "name": "Bysekoze · Seriesgod",
                "title": f"{candidate.title} · T{season:02d}E{episode:02d}",
                "description": f"{selected.name} · Castellano [ESP] · Bysekoze",
                "filename": (
                    f"{candidate.title} S{season:02d}E{episode:02d} "
                    f"[ESP].{'m3u8' if stream_type == 'HLS' else 'mp4'}"
                ),
                "quality": quality,
                "quality_rank": rank,
                "size": size,
                "seeders": None,
                "provider": "Bysekoze",
                "spanish": True,
                "english": False,
                "language": "es",
                "language_label": "ESP",
                "url": stream,
                "headers": {"Referer": "https://bysekoze.com/"},
                "stream_type": stream_type,
                "kind": "direct",
                "direct": True,
                "downloadable": False,
                "resolved_title": str(item.get("label") or quality),
            }
        return None

    # --------------------------------------------------------------- fuente
    def find_episode_url(
        self, candidate: SeriesCandidate, season: int, episode: int
    ) -> str | None:
        """Construye la URL de un episodio que no aparece en la ficha de serie."""

        slug = candidate.url.rstrip("/").rsplit("/", 1)[-1]
        base = re.sub(r"-\d{4}(?:-online)?$", "", slug)
        base = re.sub(r"-online$", "", base)
        key = f"{base}:{season}:{episode}"
        now = time.time()
        with self._lock:
            cached = self._episode_url_cache.get(key)
            if cached and cached[0] > now:
                return cached[1]

        found: str | None = None
        for suffix in (f"-{season}x{episode}/", f"-{season}x{episode}"):
            url = f"{BASE_URL}/ver-episode/{base}{suffix}"
            try:
                response = self.session.get(
                    url, timeout=(4, 10), allow_redirects=True
                )
            except requests.RequestException:
                continue
            if response.status_code == 200 and (
                "embed-es" in response.text or "postid-" in response.text
            ):
                found = url
                break
        with self._lock:
            self._episode_url_cache[key] = (now + CACHE_TTL, found)
        return found

    def episode_sources(
        self,
        title: str,
        year: str,
        season: int,
        episode: int,
        resolver_url: str,
    ) -> list[dict[str, Any]]:
        candidate = self.find_series(title, year)
        if candidate is None:
            return []
        episodes = self.episodes(candidate.url)
        selected = next(
            (
                item
                for item in episodes
                if item.season == int(season) and item.episode == int(episode)
            ),
            None,
        )
        if selected is None:
            fallback = self.find_episode_url(
                candidate, int(season), int(episode)
            )
            if fallback:
                selected = Episode(
                    season=int(season),
                    episode=int(episode),
                    name=f"T{int(season):02d}E{int(episode):02d}",
                    url=fallback,
                )
        if selected is None:
            return []

        sources: list[dict[str, Any]] = []
        vidara = self._vidara_source(
            candidate, selected, int(season), int(episode), resolver_url
        )
        if vidara is not None:
            sources.append(vidara)
        bysekoze = self._bysekoze_source(
            candidate, selected, int(season), int(episode)
        )
        if bysekoze is not None:
            sources.append(bysekoze)
        return sources

    def episode_source(
        self,
        title: str,
        year: str,
        season: int,
        episode: int,
        resolver_url: str,
    ) -> dict[str, Any] | None:
        sources = self.episode_sources(
            title, year, season, episode, resolver_url
        )
        return sources[0] if sources else None
