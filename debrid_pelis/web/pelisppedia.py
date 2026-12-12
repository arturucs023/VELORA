"""PelisPedia (pelispedia.is): películas y series en castellano.

El sitio usa el tema **Torofilm** y separa cada ficha en opciones
``Castellano``, ``Latino`` y ``VOSE``. Solo se usa ``Castellano``; en fichas de
anime se admite además ``VOSE``. Las opciones apuntan a Fastream, cuyo HLS se
resuelve con el módulo ``fastream`` (token ligado al fingerprint TLS).
"""

from __future__ import annotations

import copy
import html
import re
import threading
import time
from typing import Any
from urllib.parse import urlparse

from curl_cffi import requests
from curl_cffi.requests.exceptions import RequestException

from .animeav1 import _match_score, _short_title, normalize
from .fastream import (
    FASTREAM_UA,
    REFERER,
    FastreamError,
    is_fastream,
    resolve as resolve_fastream,
)


BASE_URL = "https://pelispedia.is"
USER_AGENT = FASTREAM_UA
TIMEOUT = (6, 20)
CACHE_TTL = 600
EMPTY_TTL = 120

SEARCH_ITEM_RE = re.compile(
    r'<li id="post-\d+"[^>]*class="[^"]*type-(movies|series)[^"]*"[^>]*>'
    r"(.*?)</li>",
    re.S | re.I,
)
TITLE_RE = re.compile(
    r'<h2[^>]*class=["\'][^"\']*entry-title[^"\']*["\'][^>]*>(.*?)</h2>',
    re.S | re.I,
)
YEAR_RE = re.compile(
    r'<span[^>]*class=["\'][^"\']*year[^"\']*["\'][^>]*>(\d{4})</span>',
    re.I,
)
LINK_RE = re.compile(
    r'<a[^>]+href="([^"]+)"[^>]*class=["\'][^"\']*lnk-blk[^"\']*["\']',
    re.I,
)
OPTION_LINK_RE = re.compile(
    r'<a[^>]+href="#options-(\d+)"[^>]*>(.*?)</a>', re.S | re.I
)
OPTION_BLOCK_RE = re.compile(
    r'<div id="options-(\d+)"[^>]*>(.*?)</div>', re.S | re.I
)
DATA_SRC_RE = re.compile(
    r'data-src\s*=\s*["\']([^"\']+)["\']', re.I
)
SRC_RE = re.compile(r'\ssrc\s*=\s*["\']([^"\']+)["\']', re.I)
SERVER_RE = re.compile(
    r'<span[^>]*class=["\'][^"\']*server[^"\']*["\'][^>]*>(.*?)</span>',
    re.S | re.I,
)
EPISODE_RE = re.compile(
    r"-temporada-(\d+)-capitulo-(\d+)/?$", re.I
)

_cache: dict[tuple[Any, ...], tuple[float, list[dict[str, Any]]]] = {}
_cache_lock = threading.RLock()
_search_cache: dict[str, tuple[float, list[dict[str, Any]]]] = {}


class PelisPediaError(Exception):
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
            "Accept": (
                "text/html,application/xhtml+xml,application/xml;q=0.9,"
                "image/avif,image/webp,*/*;q=0.8"
            ),
            "Accept-Language": "es-ES,es;q=0.9,en;q=0.5",
        }
    )
    return session


def _get(
    session: requests.Session, url: str, **kwargs: Any
) -> requests.Response:
    try:
        response = session.get(
            url,
            timeout=TIMEOUT,
            allow_redirects=True,
            **kwargs,
        )
    except RequestException as exc:
        raise PelisPediaError(f"No se pudo abrir PelisPedia: {exc}") from exc
    if response.status_code != 200:
        raise PelisPediaError(
            f"PelisPedia respondió HTTP {response.status_code}"
        )
    return response


def parse_search_results(page_html: str) -> list[dict[str, str]]:
    results: list[dict[str, str]] = []
    seen: set[str] = set()
    for match in SEARCH_ITEM_RE.finditer(str(page_html or "")):
        kind = "movie" if match.group(1).casefold() == "movies" else "series"
        body = match.group(2)
        title_match = TITLE_RE.search(body)
        link_match = LINK_RE.search(body)
        if not (title_match and link_match):
            continue
        url = html.unescape(link_match.group(1)).strip()
        if not url or url in seen:
            continue
        seen.add(url)
        year_match = YEAR_RE.search(body)
        results.append(
            {
                "kind": kind,
                "url": url,
                "title": _clean(title_match.group(1)),
                "year": year_match.group(1) if year_match else "",
            }
        )
    return results


def _search(
    session: requests.Session, query: str
) -> list[dict[str, str]]:
    query = str(query or "").strip()
    if len(query) < 2:
        return []
    key = normalize(query)
    now = time.time()
    with _cache_lock:
        cached = _search_cache.get(key)
        if cached and cached[0] > now:
            return cached[1]
    response = _get(session, BASE_URL + "/", params={"s": query})
    results = parse_search_results(response.text)
    with _cache_lock:
        _search_cache[key] = (now + CACHE_TTL, results)
    return results


def _select_media(
    session: requests.Session,
    title: str,
    original_title: str,
    alt_titles: list[str],
    year: str,
    kind: str,
) -> dict[str, Any] | None:
    queries = [
        title,
        _short_title(title),
        original_title,
        _short_title(original_title),
        *alt_titles[:3],
    ]
    seen: set[str] = set()
    ranked: dict[str, dict[str, Any]] = {}
    for query in queries:
        query = str(query or "").strip()
        key = normalize(query)
        if len(query) < 2 or key in seen:
            continue
        seen.add(key)
        results = _search(session, query)
        for item in results:
            if item["kind"] != kind:
                continue
            url = item["url"]
            candidate_year = item.get("year") or ""
            year_ok = True
            if year and candidate_year:
                try:
                    year_ok = abs(int(year) - int(candidate_year)) <= 1
                except ValueError:
                    year_ok = True
                if not year_ok:
                    continue
            score = _match_score(
                title, original_title, item.get("title") or "", url
            )
            if score < 0.55:
                continue
            previous = ranked.get(url)
            if previous is None or score > previous["score"]:
                ranked[url] = {
                    "score": score,
                    "url": url,
                    "title": item.get("title") or "",
                    "year": candidate_year,
                    "year_ok": year_ok,
                }
        if any(
            item["year_ok"] and item["score"] >= 0.85
            for item in ranked.values()
        ):
            break
    if not ranked:
        return None
    best = max(ranked.values(), key=lambda item: item["score"])
    if best["score"] < 0.65:
        return None
    return best


def episode_url(series_url: str, season: int, episode: int) -> str:
    slug = urlparse(str(series_url or "")).path.rstrip("/").rsplit("/", 1)[-1]
    if not slug:
        return ""
    return (
        f"{BASE_URL}/capitulo/{slug}-temporada-{int(season)}"
        f"-capitulo-{int(episode)}/"
    )


def parse_player_options(page_html: str) -> list[dict[str, Any]]:
    languages: dict[int, str] = {}
    for match in OPTION_LINK_RE.finditer(str(page_html or "")):
        index = int(match.group(1))
        server = SERVER_RE.search(match.group(2))
        language = _clean(server.group(1)).lstrip("- ").strip() if server else ""
        if language:
            languages[index] = language

    embeds: dict[int, str] = {}
    for match in OPTION_BLOCK_RE.finditer(str(page_html or "")):
        index = int(match.group(1))
        block = match.group(2)
        src = DATA_SRC_RE.search(block) or SRC_RE.search(block)
        if not src:
            continue
        value = html.unescape(src.group(1)).strip()
        if value.startswith("//"):
            value = "https:" + value
        if value.startswith("http"):
            embeds[index] = value

    options: list[dict[str, Any]] = []
    for index in sorted(set(languages) | set(embeds)):
        if index not in embeds:
            continue
        options.append(
            {
                "option": index,
                "language": languages.get(index, ""),
                "embed": embeds[index],
            }
        )
    return options


def _is_castellano(language: str) -> bool:
    value = normalize(language)
    if "latino" in value or "subtitul" in value:
        return False
    return value in ("castellano", "espanol", "spanish") or (
        "castellano" in value
    )


def _is_vose(language: str) -> bool:
    return "vose" in normalize(language)


def _fastream_embed(
    session: requests.Session, embed_url: str, page_url: str
) -> str:
    try:
        response = session.get(
            embed_url,
            headers={"Referer": page_url},
            timeout=TIMEOUT,
            allow_redirects=True,
        )
    except RequestException as exc:
        raise PelisPediaError(
            f"No se pudo abrir el reproductor de PelisPedia: {exc}"
        ) from exc
    if response.status_code != 200:
        return ""
    match = re.search(
        r"<iframe[^>]+(?:data-src|src)\s*=\s*[\"']([^\"']+)[\"']",
        response.text or "",
        re.I,
    )
    if not match:
        return ""
    value = html.unescape(match.group(1)).strip()
    if value.startswith("//"):
        value = "https:" + value
    return value if is_fastream(value) else ""


def _source(
    display: str,
    page_url: str,
    stream: str,
    quality: str,
    rank: int,
    vose: bool,
) -> dict[str, Any]:
    if vose:
        description = "Online · VOSE (japonés subtitulado) · Fastream · HLS"
        filename = f"{display} [VOSE].m3u8"
        language = "vose"
        language_label = "VOSE"
        spanish = False
    else:
        description = "Online · Castellano [ESP] · Fastream · HLS"
        filename = f"{display} [ESP].m3u8"
        language = "es"
        language_label = "ESP"
        spanish = True
    return {
        "addon": "PelisPedia",
        "name": "PelisPedia · Fastream",
        "title": display,
        "description": description,
        "filename": filename,
        "quality": quality,
        "quality_rank": rank,
        "size": 0,
        "seeders": None,
        "provider": "Fastream",
        "spanish": spanish,
        "english": False,
        "language": language,
        "language_label": language_label,
        "url": stream,
        "headers": {"Referer": REFERER, "User-Agent": FASTREAM_UA},
        "stream_type": "HLS",
        "direct": True,
        "downloadable": False,
        "kind": "direct",
        "source_page": page_url,
    }


def _episode_page(
    session: requests.Session,
    series_url: str,
    season: int,
    episode: int,
) -> tuple[str, str]:
    guessed = episode_url(series_url, season, episode)
    if guessed:
        try:
            page = _get(session, guessed)
            if parse_player_options(page.text):
                return guessed, page.text
        except PelisPediaError:
            pass

    try:
        series = _get(session, series_url)
    except PelisPediaError:
        return "", ""
    for href in re.findall(
        r'href="(https://pelispedia\.is/capitulo/[^"]+)"',
        series.text or "",
        re.I,
    ):
        match = EPISODE_RE.search(href)
        if not match:
            continue
        if int(match.group(1)) != season or int(match.group(2)) != episode:
            continue
        try:
            page = _get(session, href)
        except PelisPediaError:
            continue
        return href, page.text
    return "", ""


def _resolve_option(
    session: requests.Session,
    option: dict[str, Any],
    page_url: str,
    display: str,
    vose: bool,
) -> dict[str, Any] | None:
    fastream_embed = _fastream_embed(
        session, str(option.get("embed") or ""), page_url
    )
    if not fastream_embed:
        return None
    try:
        resolved = resolve_fastream(fastream_embed, referer=page_url)
    except FastreamError:
        return None
    return _source(
        display,
        page_url,
        str(resolved.get("url") or ""),
        str(resolved.get("quality") or ""),
        int(resolved.get("rank") or 0),
        vose,
    )


def sources_for(
    title: str,
    original_title: str = "",
    alt_titles: list[str] | None = None,
    year: str = "",
    kind: str = "movie",
    season: int | None = None,
    episode: int | None = None,
    anime: bool = False,
) -> list[dict[str, Any]]:
    title = str(title or "").strip()
    original_title = str(original_title or "").strip()
    alt_titles = [str(item or "").strip() for item in (alt_titles or [])]
    year = str(year or "").strip()
    if not title or kind not in ("movie", "series"):
        return []
    if kind == "series" and (not season or not episode):
        return []
    season_number = max(1, int(season or 1))
    episode_number = max(1, int(episode or 1))
    key = (
        normalize(title),
        normalize(original_title),
        tuple(normalize(item) for item in alt_titles),
        year,
        kind,
        season_number,
        episode_number,
        bool(anime),
    )
    now = time.time()
    with _cache_lock:
        cached = _cache.get(key)
        if cached and cached[0] > now:
            return copy.deepcopy(cached[1])

    session = _session()
    selected = _select_media(
        session, title, original_title, alt_titles, year, kind
    )
    sources: list[dict[str, Any]] = []
    if selected is not None:
        if kind == "movie":
            page_url = selected["url"]
            try:
                page = _get(session, page_url)
                page_html = page.text
            except PelisPediaError:
                page_html = ""
            display = f"{title} ({year})" if year else title
        else:
            page_url, page_html = _episode_page(
                session,
                selected["url"],
                season_number,
                episode_number,
            )
            display = (
                f"{title} S{season_number:02d}E{episode_number:02d}"
            )
        if page_url and page_html:
            options = parse_player_options(page_html)
            candidates: list[tuple[dict[str, Any], bool]] = []
            castellano = next(
                (
                    option
                    for option in options
                    if _is_castellano(str(option.get("language") or ""))
                ),
                None,
            )
            if castellano is not None:
                candidates.append((castellano, False))
            if anime:
                vose = next(
                    (
                        option
                        for option in options
                        if _is_vose(str(option.get("language") or ""))
                    ),
                    None,
                )
                if vose is not None:
                    candidates.append((vose, True))
            seen: set[str] = set()
            for option, vose in candidates:
                source = _resolve_option(
                    session, option, page_url, display, vose
                )
                if source is None:
                    continue
                stream = str(source.get("url") or "")
                if not stream or stream in seen:
                    continue
                seen.add(stream)
                sources.append(source)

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
