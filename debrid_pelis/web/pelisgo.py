"""PelisGO: películas y series en castellano (ESP) con Voe.

El sitio está detrás de un managed challenge de Cloudflare. La sesión de
Cloudflare se guarda en ``%APPDATA%/debrid-pelis/pelisgo.json`` mediante
``scripts/refresh_pelisgo_cf.js``. Además, la API de reproducción exige una
sesión de invitado: ``POST /api/session/sync`` devuelve un ``sid`` que se envía
en la cabecera ``x-session-id``.

Las fichas exponen enlaces por idioma. Solo se aceptan los de ``Castellano`` y,
dentro de ellos, **Voe** (HLS); Lulustream/Filemoon/Okru/Netu/Doo se omiten
para no crear botones muertos. En series la API es
``/api/series/episode/<id>/stream`` y se usa el mismo filtro.
"""

from __future__ import annotations

import copy
import html
import json
import os
import re
import threading
import time
from typing import Any
from urllib.parse import urlparse

from curl_cffi import requests
from curl_cffi.requests.exceptions import RequestException as CurlRequestException

from ..config import CONFIG_DIR
from .animeav1 import _match_score, _short_title, normalize
from .poseidon import PoseidonHD, PoseidonError


BASE_URL = "https://pelisgo.online"
CONFIG_PATH = CONFIG_DIR / "pelisgo.json"
DEFAULT_USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/158.0.0.0 Safari/537.36 Edg/158.0.0.0"
)
TIMEOUT = (6, 20)
CACHE_TTL = 300
EMPTY_TTL = 60
SID_TTL = 300
MOVIE_CARD_RE = re.compile(
    r'<a[^>]+href="(/(?:movies|series)/[^"]+)"[^>]*>(.*?)</a>', re.S | re.I
)
IMG_ALT_RE = re.compile(r'<img[^>]+alt="([^"]+)"', re.I)
YEAR_RE = re.compile(r">(\d{4})<")
CONTENT_ID_RE = re.compile(
    r'contentId\\?"\s*:\s*\\?"(cm[a-z0-9]+)', re.I
)
RSC_PUSH_RE = re.compile(
    r'self\.__next_f\.push\(\[1,(".*?")\]\)</script>', re.S
)

_cache: dict[tuple[Any, ...], tuple[float, list[dict[str, Any]]]] = {}
_cache_lock = threading.RLock()
_search_cache: dict[str, tuple[float, list[dict[str, str]]]] = {}
_sid_lock = threading.RLock()
_sid_value = ""
_sid_expiry = 0.0
_voe_client = PoseidonHD()


class PelisGoError(Exception):
    pass


class CloudflareError(PelisGoError):
    pass


def _clean(value: str) -> str:
    text = re.sub(r"<[^>]+>", " ", str(value or ""))
    text = html.unescape(text)
    return re.sub(r"\s+", " ", text).strip()


def _cookie_config() -> tuple[str, str]:
    clearance = os.environ.get("PELISGO_CF_CLEARANCE", "").strip()
    user_agent = os.environ.get("PELISGO_UA", "").strip()
    data: dict[str, Any] = {}
    if CONFIG_PATH.exists():
        try:
            raw = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                data = raw
        except (OSError, ValueError):
            data = {}
    if not clearance:
        clearance = str(
            data.get("clearance") or data.get("cf_clearance") or ""
        ).strip()
    if not user_agent:
        user_agent = str(data.get("user_agent") or data.get("ua") or "").strip()
    if clearance.casefold().startswith("cf_clearance="):
        clearance = clearance.split("=", 1)[1].strip()
    user_agent = user_agent or DEFAULT_USER_AGENT
    if not clearance:
        raise CloudflareError(
            "Falta la cookie cf_clearance de PelisGO. "
            "Ejecuta: node scripts/refresh_pelisgo_cf.js"
        )
    return clearance, user_agent


def _session() -> requests.Session:
    clearance, user_agent = _cookie_config()
    session = requests.Session(impersonate="chrome")
    session.headers.update(
        {
            "User-Agent": user_agent,
            "Accept": (
                "text/html,application/xhtml+xml,application/xml;q=0.9,"
                "image/avif,image/webp,*/*;q=0.8"
            ),
            "Accept-Language": "es-ES,es;q=0.9,en;q=0.5",
        }
    )
    session.cookies.set(
        "cf_clearance",
        clearance,
        domain=".pelisgo.online",
        path="/",
    )
    return session


def _challenge(text: str) -> bool:
    sample = str(text or "")[:20000].casefold()
    return "just a moment" in sample or "cf-challenge" in sample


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
        raise PelisGoError(f"No se pudo abrir PelisGO: {exc}") from exc
    if response.status_code in (403, 429, 503) or _challenge(response.text):
        raise CloudflareError(
            "Cloudflare ha rechazado la cookie de PelisGO. "
            "Renueva la sesión con: node scripts/refresh_pelisgo_cf.js"
        )
    if response.status_code != 200:
        raise PelisGoError(f"PelisGO respondió HTTP {response.status_code}")
    return response


def parse_search_results(page_html: str) -> list[dict[str, str]]:
    results: list[dict[str, str]] = []
    seen: set[str] = set()
    for match in MOVIE_CARD_RE.finditer(str(page_html or "")):
        href = html.unescape(match.group(1)).strip()
        if not href or href in seen:
            continue
        block = match.group(2)
        alt = IMG_ALT_RE.search(block)
        if not alt:
            continue
        seen.add(href)
        year = YEAR_RE.search(block)
        results.append(
            {
                "url": BASE_URL + href,
                "title": _clean(alt.group(1)),
                "year": year.group(1) if year else "",
                "kind": "series" if href.startswith("/series/") else "movie",
            }
        )
    return results


def parse_series_seasons(page_html: str) -> list[dict[str, Any]]:
    """Extrae las temporadas y episodios del payload RSC de la ficha."""

    for raw in RSC_PUSH_RE.findall(str(page_html or "")):
        try:
            text = json.loads(raw)
        except ValueError:
            continue
        index = text.find('"seasons":')
        if index < 0:
            continue
        try:
            seasons, _end = json.JSONDecoder().raw_decode(
                text[index + len('"seasons":') :].lstrip()
            )
        except ValueError:
            continue
        if isinstance(seasons, list):
            useful = [
                item
                for item in seasons
                if isinstance(item, dict) and "episodes" in item
            ]
            if useful:
                return useful
    return []


def find_episode(
    seasons: list[dict[str, Any]], season: int, episode: int
) -> dict[str, Any] | None:
    for item in seasons:
        try:
            number = int(item.get("number") or 0)
        except (TypeError, ValueError):
            continue
        if number != int(season):
            continue
        for candidate in item.get("episodes") or []:
            if not isinstance(candidate, dict):
                continue
            try:
                candidate_number = int(candidate.get("number") or 0)
            except (TypeError, ValueError):
                continue
            if candidate_number == int(episode):
                return candidate
    return None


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
        session, BASE_URL + "/search", params={"q": query}
    )
    results = parse_search_results(response.text)
    with _cache_lock:
        _search_cache[key] = (now + CACHE_TTL, results)
    return results


def _select_title(
    session: requests.Session,
    title: str,
    original_title: str,
    alt_titles: list[str],
    year: str,
    kind: str = "movie",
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
            if item.get("kind", "movie") != kind:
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


def _content_id(session: requests.Session, movie_url: str) -> str:
    page = _get(session, movie_url)
    match = CONTENT_ID_RE.search(page.text)
    return match.group(1) if match else ""


def _guest_sid(session: requests.Session, force: bool = False) -> str:
    global _sid_value, _sid_expiry
    now = time.time()
    with _sid_lock:
        if not force and _sid_value and _sid_expiry > now:
            return _sid_value
    try:
        response = session.post(
            BASE_URL + "/api/session/sync",
            json={},
            timeout=TIMEOUT,
            allow_redirects=True,
            headers={
                "Accept": "application/json",
                "Referer": BASE_URL + "/",
            },
        )
    except CurlRequestException as exc:
        raise PelisGoError(
            f"No se pudo crear la sesión de PelisGO: {exc}"
        ) from exc
    if response.status_code != 200:
        raise CloudflareError(
            "PelisGO no creó la sesión; renueva la cookie de Cloudflare."
        )
    try:
        payload = response.json()
    except ValueError as exc:
        raise PelisGoError("Sesión de PelisGO no válida") from exc
    sid = str(payload.get("sid") or "").strip()
    if not sid:
        raise PelisGoError("PelisGO no devolvió un sid")
    with _sid_lock:
        _sid_value = sid
        _sid_expiry = now + SID_TTL
    return sid


def _api_payload(
    session: requests.Session,
    path: str,
    referer: str,
    retry: bool = True,
) -> dict[str, Any]:
    sid = _guest_sid(session)
    try:
        response = session.get(
            BASE_URL + path,
            headers={
                "Accept": "application/json",
                "Referer": referer,
                "x-session-id": sid,
            },
            timeout=TIMEOUT,
            allow_redirects=True,
        )
    except CurlRequestException as exc:
        raise PelisGoError(
            f"No se pudieron cargar los enlaces de PelisGO: {exc}"
        ) from exc
    if response.status_code == 403:
        if retry:
            _guest_sid(session, force=True)
            return _api_payload(session, path, referer, retry=False)
        raise PelisGoError("PelisGO rechazó la sesión de invitado")
    if response.status_code != 200:
        raise CloudflareError(
            "PelisGO no devolvió los enlaces; renueva la cookie."
        )
    try:
        payload = response.json()
    except ValueError as exc:
        raise PelisGoError("Enlaces de PelisGO no válidos") from exc
    return payload if isinstance(payload, dict) else {}


def _stream_links(
    session: requests.Session,
    movie_id: str,
    movie_url: str,
) -> list[dict[str, Any]]:
    payload = _api_payload(
        session, f"/api/movies/{movie_id}/stream", movie_url
    )
    links = payload.get("links")
    return links if isinstance(links, list) else []


def _episode_links(
    session: requests.Session,
    episode_id: str,
    episode_url: str,
) -> list[dict[str, Any]]:
    payload = _api_payload(
        session, f"/api/series/episode/{episode_id}/stream", episode_url
    )
    links = payload.get("links")
    return links if isinstance(links, list) else []


def _voe_source(url: str, display: str, page_url: str) -> dict[str, Any] | None:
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
        "addon": "PelisGO",
        "name": "PelisGO · Voe",
        "title": display,
        "description": "Online · Castellano [ESP] · Voe · HLS",
        "filename": f"{display} [ESP].m3u8",
        "quality": quality,
        "quality_rank": rank,
        "size": 0,
        "seeders": None,
        "provider": "Voe",
        "spanish": True,
        "english": False,
        "language": "es",
        "language_label": "ESP",
        "url": stream,
        "headers": headers,
        "stream_type": "HLS",
        "direct": True,
        "downloadable": False,
        "kind": "direct",
        "source_page": page_url,
    }


def _append_voe_links(
    sources: list[dict[str, Any]],
    links: list[dict[str, Any]],
    *,
    display: str,
    page_url: str,
    filename: str | None = None,
) -> None:
    seen = {str(source.get("url") or "") for source in sources}
    for link in links:
        if not isinstance(link, dict):
            continue
        if str(link.get("language") or "").casefold() != "castellano":
            continue
        if str(link.get("server") or link.get("name") or "").casefold() != "voe":
            continue
        target = str(link.get("url") or "").strip()
        if not target.startswith("https://"):
            continue
        source = _voe_source(target, display, page_url)
        if source is None:
            continue
        stream = str(source.get("url") or "")
        if not stream or stream in seen:
            continue
        if filename:
            source["filename"] = filename
        seen.add(stream)
        sources.append(source)


def sources_for(
    title: str,
    original_title: str = "",
    alt_titles: list[str] | None = None,
    year: str = "",
    kind: str = "movie",
    season: int | None = None,
    episode: int | None = None,
) -> list[dict[str, Any]]:
    title = str(title or "").strip()
    original_title = str(original_title or "").strip()
    alt_titles = [str(item or "").strip() for item in (alt_titles or [])]
    year = str(year or "").strip()
    if not title or kind not in ("movie", "series"):
        return []
    season_number = int(season or 0)
    episode_number = int(episode or 0)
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
    selected = _select_title(
        session, title, original_title, alt_titles, year, kind=kind
    )
    sources: list[dict[str, Any]] = []
    if selected is not None:
        page_url = selected["url"]
        if kind == "movie":
            movie_id = _content_id(session, page_url)
            if movie_id:
                links = _stream_links(session, movie_id, page_url)
                display = f"{title} ({year})" if year else title
                _append_voe_links(
                    sources,
                    links,
                    display=display,
                    page_url=page_url,
                )
        else:
            page_html = _get(session, page_url).text
            seasons = parse_series_seasons(page_html)
            selected_episode = find_episode(
                seasons, season_number, episode_number
            )
            if selected_episode is not None:
                episode_id = str(selected_episode.get("id") or "")
                episode_url = (
                    f"{page_url.rstrip('/')}/temporada/{season_number}"
                    f"/episodio/{episode_number}"
                )
                if episode_id:
                    links = _episode_links(session, episode_id, episode_url)
                    display = (
                        f"{title} · T{season_number:02d}E{episode_number:02d}"
                    )
                    _append_voe_links(
                        sources,
                        links,
                        display=display,
                        page_url=episode_url,
                        filename=(
                            f"{title} S{season_number:02d}E{episode_number:02d} "
                            "[ESP].m3u8"
                        ),
                    )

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
