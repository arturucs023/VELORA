"""AnimeAV1: anime en VOSE (japonés subtitulado al español).

AnimeAV1 separa cada episodio en variantes ``SUB`` (japonés subtitulado) y
``DUB`` (doblaje latino). Este proveedor usa **solo SUB**: no devuelve nunca
la variante DUB ni la etiqueta como castellano. Las fuentes se marcan como
``VOSE`` para que la interfaz las muestre con su idioma real.

El reproductor principal es Zilla, que expone un HLS en
``player.zilla-networks.com/m3u8/<hash>``. Como respaldo se resuelve Voe con el
mismo solver ALTCHA que usa PoseidonHD2.
"""

from __future__ import annotations

import html
import re
import threading
import time
import unicodedata
from typing import Any
from urllib.parse import urljoin, urlparse

from curl_cffi import requests
from curl_cffi.requests.exceptions import RequestException as CurlRequestException

from .poseidon import PoseidonHD, PoseidonError


BASE_URL = "https://animeav1.com"
USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/137.0.0.0 Safari/537.36"
)
TIMEOUT = (5, 16)
CACHE_TTL = 300
EMPTY_TTL = 60
MEDIA_LINK_RE = re.compile(
    r'<a[^>]+href="(/media/[^"#?]+)"[^>]*>(.*?)</a>', re.S | re.I
)
SUB_BLOCK_RE = re.compile(
    r"embeds:\{SUB:\[(.*?)\](?:,DUB:|,downloads:|\})", re.S
)
EMBED_RE = re.compile(
    r'\{server:"([^"]+)",url:"([^"]+)"\}', re.S
)
ZILLA_RE = re.compile(
    r"https?://player\.zilla-networks\.com/play/([A-Za-z0-9_-]+)", re.I
)
VOE_RE = re.compile(r"https?://voe\.sx/e/([A-Za-z0-9_-]+)", re.I)

_cache: dict[tuple[Any, ...], tuple[float, list[dict[str, Any]]]] = {}
_cache_lock = threading.RLock()
_search_cache: dict[str, tuple[float, list[tuple[str, str]]]] = {}
_voe_client = PoseidonHD()


class AnimeAV1Error(Exception):
    pass


def normalize(value: str) -> str:
    text = unicodedata.normalize("NFKD", str(value or ""))
    text = "".join(char for char in text if not unicodedata.combining(char))
    text = text.casefold()
    return re.sub(r"[^a-z0-9]+", " ", text).strip()


def _clean(value: str) -> str:
    text = re.sub(r"<[^>]+>", " ", str(value or ""))
    text = html.unescape(text)
    return re.sub(r"\s+", " ", text).strip()


def _short_title(title: str) -> str:
    return re.split(r"[:：\-–—]", str(title or ""), maxsplit=1)[0].strip()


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
            BASE_URL + "/catalogo",
            params={"search": query},
            timeout=TIMEOUT,
            allow_redirects=True,
        )
    except CurlRequestException as exc:
        raise AnimeAV1Error(f"No se pudo buscar en AnimeAV1: {exc}") from exc
    if response.status_code != 200:
        raise AnimeAV1Error(
            f"AnimeAV1 respondió HTTP {response.status_code}"
        )
    results: list[tuple[str, str]] = []
    seen: set[str] = set()
    for match in MEDIA_LINK_RE.finditer(response.text or ""):
        href = match.group(1)
        if href in seen:
            continue
        seen.add(href)
        title = _clean(match.group(2))
        if title.casefold().startswith("ver "):
            title = title[4:].strip()
        if title:
            results.append((href, title))
    with _cache_lock:
        _search_cache[key] = (now + CACHE_TTL, results)
    return results


def _match_score(
    title: str, original_title: str, candidate_title: str, href: str
) -> float:
    candidate = set(
        normalize(candidate_title + " " + urlparse(href).path.replace("-", " ")).split()
    )
    if not candidate:
        return 0.0
    best = 0.0
    variants = {
        title,
        original_title,
        _short_title(title),
        _short_title(original_title),
    }
    for variant in variants:
        wanted = set(normalize(variant).split())
        if not wanted:
            continue
        if wanted == candidate:
            score = 1.0
        elif wanted <= candidate:
            score = 0.75 + 0.25 * len(wanted) / len(candidate)
        elif candidate <= wanted:
            score = 0.6 + 0.25 * len(candidate) / len(wanted)
        else:
            overlap = wanted & candidate
            score = len(overlap) / max(len(wanted), len(candidate))
        best = max(best, score)
    return best


def _season_marker(season: int) -> re.Pattern[str] | None:
    if season <= 1:
        return None
    if season == 2:
        ordinal = "2nd"
    elif season == 3:
        ordinal = "3rd"
    else:
        ordinal = f"{season}th"
    return re.compile(
        rf"(?:season|temporada)[\s-]*0?{season}\b|"
        rf"\b{ordinal}[\s-]*season\b|"
        rf"\bpart(?:e)?[\s-]*{season}\b",
        re.I,
    )


def _has_other_season(title: str, href: str, season: int) -> bool:
    text = f"{title} {urlparse(href).path}"
    for number in range(2, 13):
        if number == season:
            continue
        marker = _season_marker(number)
        if marker and marker.search(text):
            return True
    return False


def _season_ok(kind: str, season: int, label: str, href: str) -> bool:
    if kind != "series":
        return True
    if season > 1:
        marker = _season_marker(season)
        return bool(marker and marker.search(f"{label} {href}"))
    return not _has_other_season(label, href, season)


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
    seen_queries: set[str] = set()
    candidates: dict[str, float] = {}
    labels: dict[str, str] = {}
    session = _session()
    for query in queries:
        query = str(query or "").strip()
        key = normalize(query)
        if not key or key in seen_queries:
            continue
        seen_queries.add(key)
        try:
            results = _search(session, query)
        except AnimeAV1Error:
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
        return urljoin(BASE_URL, href), label

    # TMDB suele tener el título inglés; AnimeAV1 usa a menudo el romaji.
    # Si el título español/original no puntuó, se prueban los alias ingleses.
    # Se priorizan los alias que devuelven menos resultados (más específicos)
    # y se exige una puntuación mínima salvo que el buscador devuelva 1-2.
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
        except AnimeAV1Error:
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
            return urljoin(BASE_URL, href), label
    for _count, _score, href, label in alias_results:
        if _season_ok(kind, season, label, href):
            return urljoin(BASE_URL, href), label
    return None


def _episode_url(media_url: str, season: int, episode: int, kind: str) -> str:
    if kind == "series":
        return f"{media_url.rstrip('/')}/{max(1, int(episode))}"
    return f"{media_url.rstrip('/')}/1"


def parse_sub_embeds(page_html: str) -> list[dict[str, str]]:
    """Extrae únicamente los embeds ``SUB`` de la ficha de AnimeAV1."""

    block = SUB_BLOCK_RE.search(page_html or "")
    if not block:
        return []
    embeds: list[dict[str, str]] = []
    for match in EMBED_RE.finditer(block.group(1)):
        server = _clean(match.group(1))
        url = html.unescape(match.group(2)).strip()
        if server and url.startswith("http"):
            embeds.append({"server": server, "url": url})
    return embeds


def zilla_hls_url(embed_url: str) -> str:
    match = ZILLA_RE.search(str(embed_url or ""))
    if not match:
        return ""
    return f"https://player.zilla-networks.com/m3u8/{match.group(1)}"


def _zilla_headers(embed_url: str) -> dict[str, str]:
    return {
        "Referer": embed_url,
        "Accept": "*/*",
        "Sec-Fetch-Dest": "video",
        "Sec-Fetch-Mode": "cors",
        "Sec-Fetch-Site": "same-origin",
    }


def _probe_hls(url: str, headers: dict[str, str]) -> tuple[str, int] | None:
    try:
        response = requests.get(
            url, timeout=(5, 14), headers=headers, allow_redirects=True
        )
    except CurlRequestException:
        return None
    if response.status_code != 200 or "#EXTM3U" not in response.text[:4096]:
        return None
    heights = [
        int(value)
        for value in re.findall(r"RESOLUTION=\d+x(\d+)", response.text, re.I)
    ]
    height = max(heights) if heights else 0
    if height >= 2000:
        quality = "2160p"
    elif height >= 1000:
        quality = "1080p"
    elif height >= 700:
        quality = "720p"
    elif height >= 400:
        quality = "480p"
    elif height >= 300:
        quality = "360p"
    else:
        quality = ""
    rank = {"2160p": 4, "1080p": 3, "720p": 2, "480p": 1}.get(quality, 0)
    return quality, rank


def _source(
    display: str,
    episode_label: str,
    page_url: str,
    stream: str,
    provider: str,
    headers: dict[str, str],
    quality: str,
    rank: int,
) -> dict[str, Any]:
    return {
        "addon": "AnimeAV1",
        "name": f"AnimeAV1 · {provider}",
        "title": display,
        "description": (
            f"{episode_label} · Japonés subtitulado al español [VOSE] · HLS"
        ),
        "filename": f"{display} [VOSE].m3u8",
        "quality": quality,
        "quality_rank": rank,
        "size": 0,
        "seeders": None,
        "provider": provider,
        "spanish": False,
        "english": False,
        "language": "vose",
        "language_label": "VOSE",
        "url": stream,
        "headers": headers,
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
        media_url, media_label = selected
        episode_url = _episode_url(media_url, season_number, episode_number, kind)
        session = _session()
        page_html = ""
        for candidate_url in (episode_url, media_url):
            try:
                response = session.get(
                    candidate_url, timeout=TIMEOUT, allow_redirects=True
                )
            except CurlRequestException:
                continue
            if response.status_code == 200:
                page_html = response.text
                episode_url = candidate_url
                break
        if page_html:
            embeds = parse_sub_embeds(page_html)
            display = (
                f"{title} S{season_number:02d}E{episode_number:02d}"
                if kind == "series"
                else title
            )
            episode_label = (
                f"T{season_number:02d}E{episode_number:02d}"
                if kind == "series"
                else "Película"
            )
            for embed in embeds:
                server = embed["server"].casefold()
                embed_url = embed["url"]
                if "zilla" in server or "hls" in server:
                    stream = zilla_hls_url(embed_url)
                    if not stream:
                        continue
                    headers = _zilla_headers(embed_url)
                    probe = _probe_hls(stream, headers)
                    if probe is None:
                        continue
                    quality, rank = probe
                    sources.append(
                        _source(
                            display,
                            episode_label,
                            episode_url,
                            stream,
                            "Zilla",
                            headers,
                            quality,
                            rank,
                        )
                    )
                elif "voe" in server:
                    try:
                        playback = _voe_client._voe_playback(embed_url)
                    except PoseidonError:
                        continue
                    stream = str(playback.get("url") or "")
                    if not stream:
                        continue
                    headers = {"Referer": "https://voe.sx/"}
                    probe = _voe_client._probe_online(stream, headers, "HLS")
                    if probe is None:
                        continue
                    quality, rank = probe
                    sources.append(
                        _source(
                            display,
                            episode_label,
                            episode_url,
                            stream,
                            "Voe",
                            headers,
                            quality,
                            rank,
                        )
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
