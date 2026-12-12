"""JKAnime: anime en VOSE (japonés subtitulado al español).

Solo se usa la versión **Sub Español** (`lang=1`). La página del episodio
expone un array ``servers`` con URLs en base64; se resuelven **Voe** y
**Bysekoze** y se omiten Streamwish, Filemoon no-Byse, Mixdrop, Mp4upload,
Streamtape, Doodstream, Mega y Mediafire para no crear botones muertos.
"""

from __future__ import annotations

import base64
import copy
import html
import json
import re
import threading
import time
from typing import Any
from urllib.parse import quote

from curl_cffi import requests

from .animeav1 import _match_score, _short_title, normalize
from .veranimes import _byse_source, _voe_source

BASE_URL = "https://jkanime.net"
USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/137.0.0.0 Safari/537.36"
)
TIMEOUT = (6, 25)
CACHE_TTL = 300
EMPTY_TTL = 60

SEARCH_LINK_RE = re.compile(
    r'<a[^>]+href="(https://jkanime\.net/([^"/]+)/)"[^>]*>(.*?)</a>',
    re.S | re.I,
)
SERVERS_RE = re.compile(r"var\s+servers\s*=\s*(\[.*?\]);", re.S)
TITLE_RE = re.compile(r"<title[^>]*>(.*?)</title>", re.S | re.I)
YEAR_RE = re.compile(r"\b(19\d{2}|20\d{2})\b")
SEASON_RE = re.compile(r"(?:season|temporada|parte)\s*(\d+)", re.I)
ORDINAL_SEASON_RE = re.compile(r"\b(\d+)(?:st|nd|rd|th)\s+season\b", re.I)
S_SEASON_RE = re.compile(r"\bs(\d+)\b", re.I)

NON_ANIME_SLUGS = {
    "buscar",
    "directorio",
    "horario",
    "comunidad",
    "aplicacion",
    "pedidos",
    "historial",
    "estrenos",
    "top",
    "genero",
    "dash",
    "usuario",
    "notificaciones",
    "solicitudes",
    "guardado",
    "salir",
    "jkplayer",
    "ajax",
    "assets",
    "cdn",
    "login",
    "registro",
    "perfil",
}
NON_JAPANESE_RE = re.compile(r"donghua|coreano|korean|latino", re.I)

_cache: dict[tuple[Any, ...], tuple[float, list[dict[str, Any]]]] = {}
_search_cache: dict[str, tuple[float, list[dict[str, str]]]] = {}
_cache_lock = threading.RLock()


class JKAnimeError(Exception):
    pass


def _clean(value: str) -> str:
    text = re.sub(r"<[^>]+>", " ", str(value or ""))
    text = html.unescape(text)
    return re.sub(r"\s+", " ", text).strip()


def _base_title(value: str) -> str:
    text = re.sub(
        r"\s*(?:[·|?]\s*)?T\d{1,2}E\d{1,3}.*$", "", str(value or ""), flags=re.I
    )
    return re.sub(r"\s*[·|?]\s*$", "", text).strip()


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


def _get(session: requests.Session, url: str, **kwargs: Any) -> str:
    try:
        response = session.get(url, timeout=TIMEOUT, **kwargs)
    except Exception as exc:  # noqa: BLE001 - curl_cffi lanza errores variados
        raise JKAnimeError(f"JKAnime no respondió: {exc}") from exc
    if response.status_code != 200:
        raise JKAnimeError(f"JKAnime respondió HTTP {response.status_code}")
    return response.text


def _season_ok(value: str, season: int) -> bool:
    text = normalize(value)
    season = int(season)
    if season <= 1:
        for pattern in (SEASON_RE, ORDINAL_SEASON_RE, S_SEASON_RE):
            for match in pattern.finditer(text):
                try:
                    number = int(match.group(1))
                except (TypeError, ValueError):
                    continue
                if number > 1:
                    return False
        return True
    for pattern in (SEASON_RE, ORDINAL_SEASON_RE, S_SEASON_RE):
        for match in pattern.finditer(text):
            try:
                if int(match.group(1)) == season:
                    return True
            except (TypeError, ValueError):
                continue
    return False


def parse_search_results(page_html: str) -> list[dict[str, str]]:
    results: list[dict[str, str]] = []
    seen: set[str] = set()
    for match in SEARCH_LINK_RE.finditer(str(page_html or "")):
        url = html.unescape(match.group(1)).strip().rstrip("/") + "/"
        slug = match.group(2).strip()
        title = _clean(match.group(3))
        if not slug or not title or slug.casefold() in NON_ANIME_SLUGS:
            continue
        if NON_JAPANESE_RE.search(f"{slug} {title}"):
            continue
        if url in seen:
            continue
        seen.add(url)
        results.append({"url": url, "slug": slug, "title": title})
    return results


def _search(session: requests.Session, query: str) -> list[dict[str, str]]:
    query = str(query or "").strip()
    if len(query) < 2:
        return []
    key = normalize(query)
    now = time.time()
    with _cache_lock:
        cached = _search_cache.get(key)
        if cached and cached[0] > now:
            return copy.deepcopy(cached[1])
    page = _get(
        session,
        f"{BASE_URL}/buscar/{quote(query, safe='')}",
        allow_redirects=True,
    )
    results = parse_search_results(page)
    with _cache_lock:
        _search_cache[key] = (
            now + (CACHE_TTL if results else EMPTY_TTL),
            copy.deepcopy(results),
        )
    return results


def _select_anime(
    session: requests.Session,
    title: str,
    original_title: str,
    alt_titles: list[str],
    year: str,
    season: int,
) -> dict[str, str] | None:
    queries: list[str] = [title, _short_title(title), original_title, _short_title(original_title)]
    queries.extend(alt_titles[:3])
    if season > 1:
        for base in (title, original_title):
            if base:
                queries.extend(
                    [
                        f"{base} Season {season}",
                        f"{base} Temporada {season}",
                        f"{base} {season}",
                    ]
                )
    seen: set[str] = set()
    primary_results = _search(session, title)
    primary_valid = [
        item
        for item in primary_results
        if _season_ok(
            f"{item.get('title', '')} {item.get('slug', '')}", season
        )
    ]
    if len(primary_valid) == 1:
        return primary_valid[0]

    best: dict[str, str] | None = None
    best_score = 0.0
    for query in queries:
        query = str(query or "").strip()
        key = normalize(query)
        if len(query) < 2 or key in seen:
            continue
        seen.add(key)
        for item in _search(session, query):
            candidate_text = f"{item.get('title', '')} {item.get('slug', '')}"
            if not _season_ok(candidate_text, season):
                continue
            score = _match_score(
                title, original_title, item.get("title", ""), item.get("url", "")
            )
            candidate_year = YEAR_RE.search(item.get("title", ""))
            if year and candidate_year:
                try:
                    if abs(int(candidate_year.group(1)) - int(year)) > 2:
                        continue
                    score += 0.05
                except ValueError:
                    pass
            if score > best_score:
                best = item
                best_score = score
        if best_score >= 0.8:
            break
    if best is None or best_score < 0.55:
        return None
    return best


def parse_episode_servers(page_html: str) -> list[dict[str, Any]]:
    """Extrae los servidores Sub Español del array ``servers`` de JKAnime."""

    title = TITLE_RE.search(str(page_html or ""))
    page_title = normalize(_clean(title.group(1)) if title else "")
    if "latino" in page_title or "sub espanol" not in page_title:
        return []

    servers: list[dict[str, Any]] = []
    seen: set[str] = set()
    for raw in SERVERS_RE.findall(str(page_html or "")):
        try:
            items = json.loads(raw)
        except ValueError:
            continue
        if not isinstance(items, list):
            continue
        for item in items:
            if not isinstance(item, dict):
                continue
            try:
                language = int(item.get("lang") or 0)
            except (TypeError, ValueError):
                language = 0
            if language != 1:
                continue
            server = str(item.get("server") or "").strip()
            encoded = str(item.get("remote") or "").strip()
            if not encoded:
                continue
            try:
                url = base64.b64decode(encoded).decode("utf-8", "replace").strip()
            except Exception:  # noqa: BLE001 - una entrada rota se ignora
                continue
            if not url.startswith("https://"):
                continue
            lowered = f"{server} {url}".casefold()
            if not (
                "voe" in lowered
                or "byse" in lowered
                or "filemoon" in lowered and "bysekoze" in lowered
            ):
                continue
            if url in seen:
                continue
            seen.add(url)
            servers.append({"server": server, "url": url, "size": item.get("size")})
    return servers


def episode_url(selected_url: str, episode: int) -> str:
    return f"{str(selected_url or '').rstrip('/')}/{int(episode)}/"


def _source(
    resolved: dict[str, Any],
    *,
    title: str,
    year: str,
    kind: str,
    season: int,
    episode: int,
    page_url: str,
) -> dict[str, Any] | None:
    stream = str(resolved.get("url") or "").strip()
    if not stream.startswith("https://"):
        return None
    provider = str(resolved.get("provider") or "Voe")
    quality = str(resolved.get("quality") or "")
    rank = int(resolved.get("quality_rank") or 0)
    if kind == "series":
        display = f"{title} · T{season:02d}E{episode:02d}"
        filename = f"{title} S{season:02d}E{episode:02d} [VOSE].m3u8"
    else:
        display = f"{title} ({year})" if year else title
        filename = f"{display} [VOSE].m3u8"
    return {
        "addon": "JKAnime",
        "name": f"JKAnime · {provider}",
        "title": display,
        "description": f"VOSE · Japonés subtitulado · {provider} · HLS",
        "filename": filename,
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
        "headers": resolved.get("headers") or {},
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
    **_kwargs: Any,
) -> list[dict[str, Any]]:
    title = str(title or "").strip()
    original_title = str(original_title or "").strip()
    alt_titles = [str(item or "").strip() for item in (alt_titles or [])]
    year = str(year or "").strip()
    if not title or kind not in ("movie", "series"):
        return []
    title = _base_title(title)
    season_number = int(season or 1)
    episode_number = int(episode or 1)
    if kind == "series" and (season_number < 1 or episode_number < 1):
        return []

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
        session, title, original_title, alt_titles, year, season_number
    )
    sources: list[dict[str, Any]] = []
    if selected is not None:
        selected_url = selected["url"]
        urls: list[str] = []
        if kind == "series":
            urls.append(episode_url(selected_url, episode_number))
        else:
            urls.extend([selected_url, episode_url(selected_url, 1)])
        seen_pages: set[str] = set()
        for page_url in urls:
            if page_url in seen_pages:
                continue
            seen_pages.add(page_url)
            try:
                page_html = _get(session, page_url)
            except JKAnimeError:
                continue
            for option in parse_episode_servers(page_html):
                lowered = option["url"].casefold()
                resolved = None
                try:
                    if "byse" in lowered or "bysekoze" in lowered:
                        resolved = _byse_source(option["url"])
                    elif "voe" in lowered:
                        resolved = _voe_source(option["url"])
                except Exception:  # noqa: BLE001 - un host roto no invalida el resto
                    resolved = None
                if resolved is None:
                    continue
                source = _source(
                    resolved,
                    title=title,
                    year=year,
                    kind=kind,
                    season=season_number,
                    episode=episode_number,
                    page_url=page_url,
                )
                if source is not None:
                    sources.append(source)
            if sources:
                break

    with _cache_lock:
        _cache[key] = (
            now + (CACHE_TTL if sources else EMPTY_TTL),
            copy.deepcopy(sources),
        )
        if len(_cache) > 200:
            for cache_key, (expiry, _value) in list(_cache.items()):
                if expiry <= now:
                    _cache.pop(cache_key, None)
    return sources
