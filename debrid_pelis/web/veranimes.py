"""VerAnimes: anime en VOSE (japonés subtitulado al español).

El sitio separa las versiones ``-latino`` de las versiones SUB. Este proveedor
descarta cualquier ficha cuyo título o URL contenga ``latino`` y usa solo la
versión SUB. Los episodios cargan las opciones por ``POST /process`` y cada
servidor viene con la URL del iframe codificada en hexadecimal.

Se resuelven **Voe** (HLS) y **Byse** (HLS con el helper Node de Seriesgod);
los demás hosts (Filemoon, Streamwish, Mixdrop, Uqload, etc.) se omiten para
no crear botones muertos.
"""

from __future__ import annotations

import copy
import html
import re
import threading
import time
from typing import Any
from urllib.parse import urljoin, urlparse

from curl_cffi import requests
from curl_cffi.requests.exceptions import RequestException as CurlRequestException

from .animeav1 import _match_score, _season_ok, _short_title, normalize
from .playlatinsrc import _doodstream_source
from .poseidon import PoseidonHD, PoseidonError
from .seriesgod import SeriesGod, SeriesGodError


BASE_URL = "https://wwv.veranimes.net"
USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/137.0.0.0 Safari/537.36"
)
TIMEOUT = (6, 20)
CACHE_TTL = 300
EMPTY_TTL = 60
ARTICLE_RE = re.compile(
    r'<article class="li">(.*?)</article>', re.S | re.I
)
TITLE_LINK_RE = re.compile(
    r'<h3 class="h">\s*<a[^>]+href="([^"]+)"[^>]*>(.*?)</a>',
    re.S | re.I,
)
OPTION_RE = re.compile(r"<li([^>]*)>(.*?)</li>", re.S | re.I)
HEX_ATTR_RE = re.compile(r'encrypt\s*=\s*["\']([0-9a-fA-F]+)["\']', re.I)
TITLE_ATTR_RE = re.compile(r'title\s*=\s*["\']([^"\']+)["\']', re.I)

_cache: dict[tuple[Any, ...], tuple[float, list[dict[str, Any]]]] = {}
_cache_lock = threading.RLock()
_search_cache: dict[str, tuple[float, list[dict[str, str]]]] = {}
_voe_client = PoseidonHD()
_seriesgod = SeriesGod()


class VerAnimesError(Exception):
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
    except CurlRequestException as exc:
        raise VerAnimesError(f"No se pudo abrir VerAnimes: {exc}") from exc
    if response.status_code != 200:
        raise VerAnimesError(
            f"VerAnimes respondió HTTP {response.status_code}"
        )
    return response


def parse_search_results(page_html: str) -> list[dict[str, str]]:
    text = str(page_html or "")
    aside = text.find('<aside id="r"')
    start = text.find('<div class="ul x5">', aside + 1 if aside >= 0 else 0)
    if start >= 0:
        end = text.find('<div class="pagination"', start)
        if end < 0:
            end = text.find("<aside", start + 1)
        if end < 0:
            end = len(text)
        text = text[start:end]
    results: list[dict[str, str]] = []
    seen: set[str] = set()
    for block in ARTICLE_RE.findall(text):
        link = TITLE_LINK_RE.search(block)
        if not link:
            continue
        href = html.unescape(link.group(1)).strip()
        if not href:
            continue
        url = urljoin(BASE_URL + "/animes", href)
        if url in seen:
            continue
        seen.add(url)
        results.append(
            {
                "url": url,
                "title": _clean(link.group(2)),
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
    response = _get(
        session, BASE_URL + "/animes", params={"buscar": query}
    )
    results = parse_search_results(response.text)
    with _cache_lock:
        _search_cache[key] = (now + CACHE_TTL, results)
    return results


def _is_latino(title: str, url: str) -> bool:
    return "latino" in normalize(f"{title} {url}")


def _select_anime(
    session: requests.Session,
    title: str,
    original_title: str,
    alt_titles: list[str],
    kind: str,
    season: int,
) -> dict[str, str] | None:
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
            label = item.get("title") or ""
            url = item.get("url") or ""
            if _is_latino(label, url):
                continue
            if not _season_ok(kind, season, label, url):
                continue
            score = _match_score(title, original_title, label, url)
            if score < 0.55:
                continue
            previous = ranked.get(url)
            if previous is None or score > previous["score"]:
                ranked[url] = {
                    "score": score,
                    "url": url,
                    "title": label,
                }
        if any(item["score"] >= 0.85 for item in ranked.values()):
            break
    if not ranked:
        return None
    best = max(ranked.values(), key=lambda item: item["score"])
    if best["score"] < 0.65:
        return None
    return best


def episode_url(page_url: str, episode: int) -> str:
    slug = urlparse(str(page_url or "")).path.rstrip("/").rsplit("/", 1)[-1]
    if not slug:
        return ""
    return f"{BASE_URL}/ver/{slug}-{int(episode)}"


def parse_options(page_html: str) -> list[dict[str, str]]:
    options: list[dict[str, str]] = []
    seen: set[str] = set()
    for match in OPTION_RE.finditer(str(page_html or "")):
        attrs = match.group(1)
        encoded = HEX_ATTR_RE.search(attrs)
        title = TITLE_ATTR_RE.search(attrs)
        if not encoded:
            continue
        try:
            url = bytes.fromhex(encoded.group(1)).decode(
                "utf-8", "replace"
            ).strip()
        except ValueError:
            continue
        if not url.startswith("http") or url in seen:
            continue
        seen.add(url)
        options.append(
            {
                "name": _clean(title.group(1)) if title else "",
                "url": url,
            }
        )
    return options


def _episode_options(
    session: requests.Session, page_url: str
) -> list[dict[str, str]]:
    page = _get(session, page_url)
    token = re.search(
        r'data-encrypt="([0-9a-fA-F]+)"', page.text, re.I
    )
    if not token:
        return []
    try:
        response = session.post(
            BASE_URL + "/process",
            data={"acc": "opt", "i": token.group(1)},
            headers={
                "Referer": page_url,
                "X-Requested-With": "XMLHttpRequest",
            },
            timeout=TIMEOUT,
            allow_redirects=True,
        )
    except CurlRequestException as exc:
        raise VerAnimesError(
            f"No se pudieron cargar las opciones del episodio: {exc}"
        ) from exc
    if response.status_code != 200 or not response.text.strip():
        return []
    return parse_options(response.text)


def _quality_from_height(height: int) -> tuple[str, int]:
    if height >= 2000:
        return "2160p", 4
    if height >= 1000:
        return "1080p", 3
    if height >= 700:
        return "720p", 2
    if height >= 400:
        return "480p", 1
    if height >= 300:
        return "360p", 0
    return "", 0


def _voe_source(url: str) -> dict[str, Any] | None:
    try:
        playback = _voe_client._voe_playback(url)
    except PoseidonError:
        return None
    stream = str(playback.get("url") or "").strip()
    if not stream.startswith("https://"):
        return None
    headers = {"Referer": "https://voe.sx/"}
    probe = PoseidonHD._probe_online(stream, headers, "HLS")
    if probe is None:
        return None
    quality, rank = probe
    return {
        "provider": "Voe",
        "url": stream,
        "headers": headers,
        "quality": quality,
        "quality_rank": rank,
    }


def _byse_source(url: str) -> dict[str, Any] | None:
    try:
        resolved = _seriesgod.resolve_bysekoze(url)
    except SeriesGodError:
        return None
    if not resolved or not resolved.get("ok"):
        return None
    candidates = [
        item
        for item in resolved.get("sources") or []
        if isinstance(item, dict)
        and (
            ".m3u8" in str(item.get("url") or "").casefold()
            or "mpegurl" in str(item.get("mime_type") or "").casefold()
        )
    ]
    if not candidates:
        return None
    candidates.sort(
        key=lambda item: (
            int(item.get("height") or 0),
            int(item.get("bitrate_kbps") or 0),
        ),
        reverse=True,
    )
    best = candidates[0]
    stream = str(best.get("url") or "").strip()
    if not stream.startswith("https://"):
        return None
    headers = {"Referer": "https://bysekoze.com/"}
    probe = PoseidonHD._probe_online(stream, headers, "HLS")
    if probe is not None:
        quality, rank = probe
    else:
        try:
            height = int(best.get("height") or 0)
        except (TypeError, ValueError):
            height = 0
        quality, rank = _quality_from_height(height)
    return {
        "provider": "Bysekoze",
        "url": stream,
        "headers": headers,
        "quality": quality,
        "quality_rank": rank,
    }


def _source(
    display: str,
    page_url: str,
    resolved: dict[str, Any],
) -> dict[str, Any]:
    provider = str(resolved.get("provider") or "")
    return {
        "addon": "VerAnimes",
        "name": f"VerAnimes · {provider}",
        "title": display,
        "description": (
            f"Japonés subtitulado al español [VOSE] · {provider} · HLS"
        ),
        "filename": f"{display} [VOSE].m3u8",
        "quality": str(resolved.get("quality") or ""),
        "quality_rank": int(resolved.get("quality_rank") or 0),
        "size": 0,
        "seeders": None,
        "provider": provider,
        "spanish": False,
        "english": False,
        "language": "vose",
        "language_label": "VOSE",
        "url": str(resolved.get("url") or ""),
        "headers": dict(resolved.get("headers") or {}),
        "stream_type": "HLS",
        "direct": True,
        "downloadable": False,
        "kind": "direct",
        "source_page": page_url,
    }


def sources_for(
    title: str,
    original_title: str = "",
    alt_titles: list[str] | None = None,
    year: str = "",
    kind: str = "series",
    season: int | None = None,
    episode: int | None = None,
    anime: bool = True,
) -> list[dict[str, Any]]:
    title = str(title or "").strip()
    original_title = str(original_title or "").strip()
    alt_titles = [str(item or "").strip() for item in (alt_titles or [])]
    year = str(year or "").strip()
    if not anime or not title or kind not in ("movie", "series"):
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
    )
    now = time.time()
    with _cache_lock:
        cached = _cache.get(key)
        if cached and cached[0] > now:
            return copy.deepcopy(cached[1])

    session = _session()
    selected = _select_anime(
        session,
        title,
        original_title,
        alt_titles,
        kind,
        season_number,
    )
    sources: list[dict[str, Any]] = []
    if selected is not None:
        page_url = episode_url(selected["url"], episode_number)
        if page_url:
            options = _episode_options(session, page_url)
            if kind == "movie":
                display = f"{title} ({year})" if year else title
            else:
                display = (
                    f"{title} S{season_number:02d}E{episode_number:02d}"
                )
            seen: set[str] = set()
            for option in options:
                host = urlparse(option["url"]).netloc.casefold()
                resolved: dict[str, Any] | None = None
                if "voe.sx" in host or "loritrainingstate" in host:
                    resolved = _voe_source(option["url"])
                elif "byse" in host:
                    resolved = _byse_source(option["url"])
                if resolved is None:
                    continue
                stream = str(resolved.get("url") or "")
                if not stream or stream in seen:
                    continue
                seen.add(stream)
                sources.append(_source(display, page_url, resolved))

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
