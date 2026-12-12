"""Fuentes directas en castellano de TubePelis.

TubePelis separa su catálogo por idioma. Solo se aceptan fichas cuya propia
página declara ``Español Castellano``; las fichas ``Español Latino`` se
descartan. El reproductor útil es Doodstream (MP4 directo). Bysekoze se omite
porque su CDN rota a dominios que no resuelven de forma fiable.
"""

from __future__ import annotations

import base64
import copy
import html
import re
import threading
import time
import unicodedata
from typing import Any
from urllib.parse import quote_plus, unquote

import requests

from .playlatinsrc import _doodstream_source


BASE_URL = "https://www.tubepelis.com"
USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/137.0.0.0 Safari/537.36"
)
TIMEOUT = (5, 16)
CACHE_TTL = 300
EMPTY_TTL = 60

TITLE_RE = re.compile(r"<title>(.*?)</title>", re.S | re.I)
MOVIE_LINK_RE = re.compile(
    r'href="(https://www\.tubepelis\.com/pelicula/[^"]+\.html)"', re.I
)
PLAYER_RE = re.compile(r"reproductor\.php\?v=([^\"'&\s]+)", re.I)
YEAR_RE = re.compile(r"\((\d{4})\)")

_cache: dict[str, tuple[float, list[dict[str, Any]]]] = {}
_cache_lock = threading.RLock()


class TubePelisError(Exception):
    pass


def normalize(value: str) -> str:
    text = unicodedata.normalize("NFKD", str(value or ""))
    text = "".join(char for char in text if not unicodedata.combining(char))
    text = text.casefold()
    return re.sub(r"[^a-z0-9]+", " ", text).strip()


def _session() -> requests.Session:
    session = requests.Session()
    session.headers.update(
        {
            "User-Agent": USER_AGENT,
            "Accept": "text/html,application/xhtml+xml",
            "Accept-Language": "es-ES,es;q=0.9,en;q=0.8",
        }
    )
    return session


def _slug_from_url(url: str) -> str:
    path = url.split("?", 1)[0].rstrip("/")
    name = path.rsplit("/", 1)[-1]
    if name.endswith(".html"):
        name = name[:-5]
    return name


def _matches_title(title: str, slug: str) -> bool:
    wanted = set(normalize(title).split())
    candidate = set(normalize(slug).split())
    if not wanted or not candidate:
        return False
    return wanted <= candidate or candidate <= wanted


def _find_castellano_page(
    session: requests.Session, title: str, year: str
) -> tuple[str, str] | None:
    search_url = f"{BASE_URL}/buscar/?q={quote_plus(title)}"
    try:
        search = session.get(search_url, timeout=TIMEOUT)
    except requests.RequestException as exc:
        raise TubePelisError(f"No se pudo buscar en TubePelis: {exc}") from exc
    if search.status_code != 200:
        raise TubePelisError(f"TubePelis respondió HTTP {search.status_code}")

    links: list[str] = []
    for link in MOVIE_LINK_RE.findall(search.text):
        if link not in links:
            links.append(link)

    candidates = [
        link for link in links if _matches_title(title, _slug_from_url(link))
    ]
    for link in candidates:
        try:
            page = session.get(link, timeout=TIMEOUT)
        except requests.RequestException:
            continue
        if page.status_code != 200:
            continue
        title_match = TITLE_RE.search(page.text)
        page_title = html.unescape(title_match.group(1)) if title_match else ""
        lowered = page_title.casefold()
        if "español castellano" not in lowered:
            continue
        if "español latino" in lowered:
            continue
        if year:
            years = YEAR_RE.findall(page_title)
            if years and year not in years:
                continue
        return link, page.text
    return None


def _decode_player(raw: str) -> str:
    value = unquote(raw)
    try:
        return base64.b64decode(value).decode("utf-8", "replace").strip()
    except Exception:  # noqa: BLE001 - un enlace mal formado se ignora
        return ""


def movie_sources(
    title: str, year: str = ""
) -> list[dict[str, Any]]:
    title = str(title or "").strip()
    year = str(year or "").strip()
    if not title:
        return []
    key = f"{normalize(title)}|{year}"
    now = time.time()
    with _cache_lock:
        cached = _cache.get(key)
        if cached and cached[0] > now:
            return copy.deepcopy(cached[1])

    session = _session()
    try:
        found = _find_castellano_page(session, title, year)
    except TubePelisError:
        raise
    if found is None:
        with _cache_lock:
            _cache[key] = (now + EMPTY_TTL, [])
        return []

    page_url, page_html = found
    quality = "1080p" if re.search(r"Full\s*HD\s*1080p", page_html, re.I) else ""
    sources: list[dict[str, Any]] = []
    seen: set[str] = set()
    for raw in PLAYER_RE.findall(page_html):
        embed = _decode_player(raw)
        if not embed or embed in seen:
            continue
        seen.add(embed)
        lowered = embed.casefold()
        if not any(host in lowered for host in ("doodstream", "playmogo")):
            continue
        resolved = _doodstream_source(embed)
        if resolved is None:
            continue
        stream, stream_type, headers = resolved
        sources.append(
            {
                "addon": "TubePelis",
                "name": "TubePelis · Doodstream",
                "title": f"{title} ({year})" if year else title,
                "description": "Castellano [ESP] · Doodstream · MP4",
                "filename": (
                    f"{title} ({year}) [Castellano].mp4"
                    if year
                    else f"{title} [Castellano].mp4"
                ),
                "quality": quality,
                "quality_rank": 3 if quality == "1080p" else 0,
                "size": 0,
                "seeders": None,
                "provider": "Doodstream",
                "spanish": True,
                "english": False,
                "language": "es",
                "language_label": "ESP",
                "url": stream,
                "headers": headers,
                "stream_type": stream_type,
                "direct": True,
                "downloadable": False,
                "kind": "direct",
                "source_page": page_url,
            }
        )

    with _cache_lock:
        _cache[key] = (
            now + (CACHE_TTL if sources else EMPTY_TTL),
            copy.deepcopy(sources),
        )
        if len(_cache) > 300:
            for cache_key, (expiry, _value) in list(_cache.items()):
                if expiry <= now:
                    _cache.pop(cache_key, None)
    return sources
