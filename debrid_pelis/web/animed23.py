"""AnimeD23: anime en VOSE (japonés subtitulado al español).

AnimeD23 publica episodios con tres archivos en el mismo ítem de Archive.org:
``Frieren-01.CAST.mp4`` (castellano), ``Frieren-01.LAT.mp4`` (latino) y
``Frieren-01.mp4`` (SUB). Este proveedor usa **solo el archivo base SUB** y lo
etiqueta como ``VOSE``; nunca devuelve CAST ni LAT.

El recorrido es: ficha del anime -> página de episodio -> iframe
``play.animed23.com/multiplayer/options.php`` -> contenedor Mytsumi ->
``videoTabs`` -> player Mytsumi -> MP4 de Archive.org.
"""

from __future__ import annotations

import html
import json
import re
import threading
import time
from typing import Any
from urllib.parse import parse_qs, urlparse

from curl_cffi import requests
from curl_cffi.requests.exceptions import RequestException as CurlRequestException

from .animeav1 import _match_score, _season_ok, _short_title, normalize


BASE_URL = "https://animed23.com"
USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/137.0.0.0 Safari/537.36"
)
TIMEOUT = (5, 16)
CACHE_TTL = 300
EMPTY_TTL = 60
ANIME_LINK_RE = re.compile(
    r'<a[^>]+href="(https://animed23\.com/anime/[^"#?]+/)"[^>]*>(.*?)</a>',
    re.S | re.I,
)
EPISODE_LINK_RE = re.compile(
    r'href="(https://animed23\.com/capitulo/[^"]+-ep-(\d+)/)"', re.I
)
OPTIONS_RE = re.compile(
    r'https://play\.animed23\.com/multiplayer/options\.php\?[^"\']+', re.I
)
CONTAINER_RE = re.compile(r'contenedor\.php\?id=([A-Za-z0-9_-]+)', re.I)
VIDEO_TABS_RE = re.compile(r"const\s+videoTabs\s*=\s*(\[.*?\]);", re.S)
SOURCE_RE = re.compile(r'<source[^>]+src="([^"]+\.mp4)"', re.I)

_cache: dict[tuple[Any, ...], tuple[float, list[dict[str, Any]]]] = {}
_cache_lock = threading.RLock()
_search_cache: dict[str, tuple[float, list[tuple[str, str]]]] = {}


class AnimeD23Error(Exception):
    pass


def _clean(value: str) -> str:
    text = re.sub(r"<[^>]+>", " ", str(value or ""))
    text = html.unescape(text)
    return re.sub(r"\s+", " ", text).strip()


def _session() -> requests.Session:
    session = requests.Session(impersonate="chrome")
    session.headers.update(
        {
            "User-Agent": USER_AGENT,
            "Accept": "text/html,application/xhtml+xml",
            "Accept-Language": "es-ES,es;q=0.9,en;q=0.6",
        }
    )
    return session


def _search(
    session: requests.Session, query: str
) -> list[tuple[str, str]]:
    query = str(query or "").strip()
    if len(query) < 2:
        return []
    key = normalize(query)
    now = time.time()
    with _cache_lock:
        cached = _search_cache.get(key)
        if cached and cached[0] > now:
            return cached[1]
    try:
        response = session.get(
            BASE_URL + "/",
            params={"s": query},
            timeout=TIMEOUT,
            allow_redirects=True,
        )
    except CurlRequestException as exc:
        raise AnimeD23Error(f"No se pudo buscar en AnimeD23: {exc}") from exc
    if response.status_code != 200:
        raise AnimeD23Error(
            f"AnimeD23 respondió HTTP {response.status_code}"
        )
    results: list[tuple[str, str]] = []
    seen: set[str] = set()
    for match in ANIME_LINK_RE.finditer(response.text or ""):
        href = match.group(1)
        if href in seen:
            continue
        seen.add(href)
        title = _clean(match.group(2))
        if title:
            results.append((href, title))
    with _cache_lock:
        _search_cache[key] = (now + CACHE_TTL, results)
    return results


def _select_media(
    title: str,
    original_title: str,
    kind: str,
    season: int,
    alt_titles: list[str] | None = None,
) -> tuple[str, str] | None:
    queries = [
        _short_title(title),
        original_title,
        title,
        _short_title(original_title),
    ]
    session = _session()
    seen_queries: set[str] = set()
    candidates: dict[str, float] = {}
    labels: dict[str, str] = {}
    for query in queries:
        query = str(query or "").strip()
        key = normalize(query)
        if not key or key in seen_queries:
            continue
        seen_queries.add(key)
        try:
            results = _search(session, query)
        except AnimeD23Error:
            continue
        for href, label in results:
            score = _match_score(title, original_title, label, href)
            if score <= candidates.get(href, 0):
                continue
            candidates[href] = score
            labels[href] = label

    ranked = sorted(candidates.items(), key=lambda item: item[1], reverse=True)
    for href, score in ranked:
        if score < 0.6:
            continue
        label = labels.get(href, "")
        if not _season_ok(kind, season, label, href):
            continue
        return href, label

    alias_results: list[tuple[int, float, str, str]] = []
    seen_aliases: set[str] = set()
    for query in (alt_titles or [])[:6]:
        query = str(query or "").strip()
        key = normalize(query)
        if not key or key in seen_aliases:
            continue
        seen_aliases.add(key)
        try:
            results = _search(session, query)
        except AnimeD23Error:
            continue
        if not results:
            continue
        href, label = results[0]
        score = _match_score(title, original_title, label, href)
        alias_results.append((len(results), score, href, label))
    alias_results.sort(key=lambda item: (item[0], -item[1]))
    for count, score, href, label in alias_results:
        if not _season_ok(kind, season, label, href):
            continue
        if count <= 2 or score >= 0.3:
            return href, label
    for _count, _score, href, label in alias_results:
        if _season_ok(kind, season, label, href):
            return href, label
    return None


def _episode_url(
    session: requests.Session, media_url: str, episode: int, kind: str
) -> str:
    try:
        response = session.get(media_url, timeout=TIMEOUT, allow_redirects=True)
    except CurlRequestException:
        return ""
    if response.status_code != 200:
        return ""
    wanted = max(1, int(episode))
    for match in EPISODE_LINK_RE.finditer(response.text or ""):
        if int(match.group(2)) == wanted:
            return match.group(1)
    if kind == "movie":
        wanted = 1
        for match in EPISODE_LINK_RE.finditer(response.text or ""):
            if int(match.group(2)) == wanted:
                return match.group(1)
    slug = urlparse(media_url).path.rstrip("/").rsplit("/", 1)[-1]
    guess = f"{BASE_URL}/capitulo/{slug}-ep-{wanted}/"
    try:
        check = session.get(guess, timeout=TIMEOUT, allow_redirects=True)
    except CurlRequestException:
        return ""
    return guess if check.status_code == 200 else ""


def parse_video_tabs(page_html: str) -> list[dict[str, Any]]:
    match = VIDEO_TABS_RE.search(page_html or "")
    if not match:
        return []
    try:
        tabs = json.loads(match.group(1))
    except ValueError:
        return []
    return [tab for tab in tabs if isinstance(tab, dict)]


def _is_sub_mp4(url: str) -> bool:
    name = urlparse(url).path.rsplit("/", 1)[-1].casefold()
    return name.endswith(".mp4") and ".cast." not in name and ".lat." not in name


def _sub_mp4(session: requests.Session, episode_url: str) -> str:
    try:
        episode = session.get(
            episode_url, timeout=TIMEOUT, allow_redirects=True
        )
    except CurlRequestException:
        return ""
    if episode.status_code != 200:
        return ""
    options_match = OPTIONS_RE.search(episode.text or "")
    if not options_match:
        return ""
    options_url = html.unescape(options_match.group(0))
    token = parse_qs(urlparse(options_url).query).get("value", [""])[0]
    if not token:
        return ""
    try:
        options = session.get(
            options_url,
            timeout=TIMEOUT,
            allow_redirects=True,
            headers={"Referer": episode_url},
        )
    except CurlRequestException:
        return ""
    container_match = CONTAINER_RE.search(options.text or "")
    if not container_match:
        return ""
    container_url = (
        "https://mytsumi.com/multiplayer/contenedor.php?id="
        + container_match.group(1)
    )
    try:
        container = session.get(
            container_url,
            timeout=TIMEOUT,
            allow_redirects=True,
            headers={"Referer": options_url},
        )
    except CurlRequestException:
        return ""
    tabs = parse_video_tabs(container.text or "")
    player_url = ""
    for tab in tabs:
        url = str(tab.get("url") or "")
        if "mytsumiplay/player.php" in url:
            player_url = url
            break
    if not player_url:
        return ""
    try:
        player = session.get(
            player_url,
            timeout=TIMEOUT,
            allow_redirects=True,
            headers={"Referer": container_url},
        )
    except CurlRequestException:
        return ""
    source_match = SOURCE_RE.search(player.text or "")
    if not source_match:
        return ""
    mp4 = html.unescape(source_match.group(1)).strip()
    return mp4 if _is_sub_mp4(mp4) else ""


def _probe_mp4(session: requests.Session, url: str) -> bool:
    try:
        response = session.get(
            url,
            timeout=(6, 20),
            headers={"Range": "bytes=0-2047"},
            allow_redirects=True,
        )
    except CurlRequestException:
        return False
    ok = response.status_code in (200, 206)
    response.close()
    return ok


def sources_for(
    title: str,
    original_title: str = "",
    alt_titles: list[str] | None = None,
    year: str = "",
    kind: str = "series",
    season: int | None = None,
    episode: int | None = None,
) -> list[dict[str, Any]]:
    title = str(title or "").strip()
    original_title = str(original_title or "").strip()
    alt_titles = [str(item or "").strip() for item in (alt_titles or [])]
    if not title:
        return []
    season_number = max(1, int(season or 1))
    episode_number = max(1, int(episode or 1))
    key = (
        normalize(title),
        normalize(original_title),
        tuple(normalize(item) for item in alt_titles),
        str(year or ""),
        kind,
        season_number,
        episode_number,
    )
    now = time.time()
    with _cache_lock:
        cached = _cache.get(key)
        if cached and cached[0] > now:
            return cached[1]

    selected = _select_media(
        title, original_title, kind, season_number, alt_titles
    )
    sources: list[dict[str, Any]] = []
    if selected:
        media_url, _label = selected
        session = _session()
        episode_url = _episode_url(
            session, media_url, episode_number, kind
        )
        if episode_url:
            mp4 = _sub_mp4(session, episode_url)
            if mp4 and _probe_mp4(session, mp4):
                display = (
                    f"{title} S{season_number:02d}E{episode_number:02d}"
                    if kind == "series"
                    else title
                )
                sources.append(
                    {
                        "addon": "AnimeD23",
                        "name": "AnimeD23 · Mytsumi",
                        "title": display,
                        "description": (
                            "Japonés subtitulado al español [VOSE] · "
                            "Mytsumi · MP4"
                        ),
                        "filename": f"{display} [VOSE].mp4",
                        "quality": "",
                        "quality_rank": 0,
                        "size": 0,
                        "seeders": None,
                        "provider": "Mytsumi",
                        "spanish": False,
                        "english": False,
                        "language": "vose",
                        "language_label": "VOSE",
                        "url": mp4,
                        "headers": {"Referer": "https://mytsumi.com/"},
                        "stream_type": "MP4",
                        "direct": True,
                        "downloadable": False,
                        "kind": "direct",
                        "source_page": episode_url,
                    }
                )
    with _cache_lock:
        _cache[key] = (
            now + (CACHE_TTL if sources else EMPTY_TTL),
            sources,
        )
        if len(_cache) > 200:
            for cache_key, (expiry, _value) in list(_cache.items()):
                if expiry <= now:
                    _cache.pop(cache_key, None)
    return sources
