"""Fuentes ONLINE en castellano vía PlayLatinSRC.

PlayLatinSRC expone un catálogo por IMDb ID con versiones separadas de audio.
Solo se aceptan las fuentes cuya versión declarada sea ``castellano``. Cada
entrada apunta a un host (Supervideo, Doodstream o Mixdrop); este módulo
resuelve esos embeds a HLS/MP4 directo y devuelve las cabeceras que necesita
el proxy local. Dropload se omite porque su HLS queda ligado a la sesión del
embed y responde 403 al proxy.
"""

from __future__ import annotations

import copy
import random
import re
import string
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import Any
from urllib.parse import urlparse

import requests


BASE_URL = "https://playlatinsrc.co"
REFERER = "https://cinehdplus.stream/"
USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/137.0.0.0 Safari/537.36"
)
TIMEOUT = (5, 14)
CACHE_TTL = 240
EMPTY_TTL = 60

TOKEN_RE = re.compile(
    r"body:\s*JSON\.stringify\(\{\s*type:\s*['\"]([^'\"]+)['\"],\s*"
    r"id:\s*['\"]([^'\"]+)['\"],\s*token:\s*['\"]([^'\"]+)['\"]",
    re.S,
)
BODY_RE = re.compile(r"body:\s*JSON\.stringify\((\{.*?\})\)", re.S)
TYPE_RE = re.compile(r"type:\s*['\"]([^'\"]+)['\"]")
ID_RE = re.compile(r"id:\s*['\"]([^'\"]+)['\"]")
TOKEN_VALUE_RE = re.compile(r"token:\s*['\"]([^'\"]+)['\"]")
PACKED_RE = re.compile(
    r"eval\(function\(p,a,c,k,e,d\)\{.*?\}\('(.*?)',(\d+),(\d+),"
    r"'(.*?)'\.split\('\|'\)",
    re.S,
)
BASE62 = "0123456789abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ"

PROVIDERS = {
    "supervideo": "Supervideo",
    "doodstream": "Doodstream",
    "mixdrop": "Mixdrop",
}

_cache: dict[tuple[Any, ...], tuple[float, list[dict[str, Any]]]] = {}
_cache_lock = threading.RLock()


class PlayLatinError(Exception):
    pass


def _session() -> requests.Session:
    session = requests.Session()
    session.headers.update(
        {
            "User-Agent": USER_AGENT,
            "Accept": "*/*",
            "Accept-Language": "es-ES,es;q=0.9,en;q=0.8",
        }
    )
    return session


def _base_n(number: int, base: int) -> str:
    if number == 0:
        return "0"
    result = ""
    while number:
        result = BASE62[number % base] + result
        number //= base
    return result


def _unpack(payload: str, base: int, count: int, words: list[str]) -> str:
    for index in range(count - 1, -1, -1):
        if index < len(words) and words[index]:
            pattern = r"\b" + re.escape(_base_n(index, base)) + r"\b"
            payload = re.sub(pattern, lambda _m, value=words[index]: value, payload)
    return payload


def unpack_scripts(text: str) -> list[str]:
    """Desempaqueta los bloques ``eval(function(p,a,c,k,e,d)...)``."""

    unpacked: list[str] = []
    for match in PACKED_RE.finditer(text or ""):
        payload, base, count, words = match.groups()
        try:
            payload = payload.encode("utf-8").decode("unicode_escape")
            unpacked.append(
                _unpack(payload, int(base), int(count), words.split("|"))
            )
        except (UnicodeDecodeError, ValueError):
            continue
    return unpacked


def _clean_url(value: str) -> str:
    url = str(value or "").strip().replace("\\/", "/")
    if url.startswith("//"):
        return "https:" + url
    return url


def _resolution_label(height: int) -> str:
    if height >= 2000:
        return "2160p"
    if height >= 1000:
        return "1080p"
    if height >= 700:
        return "720p"
    if height >= 400:
        return "480p"
    if height >= 300:
        return "360p"
    return ""


def _probe_hls(session: requests.Session, url: str, headers: dict[str, str]) -> str | None:
    try:
        response = session.get(url, headers=headers, timeout=(5, 12))
    except requests.RequestException:
        return None
    if response.status_code != 200 or "#EXTM3U" not in response.text[:4096]:
        return None
    heights = [
        int(value)
        for value in re.findall(r"RESOLUTION=\d+x(\d+)", response.text, re.I)
    ]
    return _resolution_label(max(heights)) if heights else ""


def _probe_mp4(session: requests.Session, url: str, headers: dict[str, str]) -> bool:
    try:
        response = session.get(
            url,
            headers={**headers, "Range": "bytes=0-1023"},
            timeout=(5, 12),
            stream=True,
        )
    except requests.RequestException:
        return False
    ok = response.status_code in (200, 206)
    response.close()
    return ok


def _jw_source(url: str) -> tuple[str, str, dict[str, str]] | None:
    """Dropload y Supervideo: desempacan JWPlayer y sacan el master HLS."""

    session = _session()
    try:
        page = session.get(
            url, timeout=TIMEOUT, headers={"Referer": REFERER}, allow_redirects=True
        )
    except requests.RequestException:
        return None
    if page.status_code != 200:
        return None

    stream: str | None = None
    for code in unpack_scripts(page.text):
        match = re.search(
            r'sources\s*:\s*\[\s*\{\s*file\s*:\s*"([^"]+)"', code, re.I
        )
        if not match:
            match = re.search(r'file\s*:\s*"(https?://[^"]+\.m3u8[^"]*)"', code, re.I)
        if match:
            stream = _clean_url(match.group(1))
            break
    if not stream:
        return None

    host = urlparse(page.url).netloc.lower()
    headers = {"Referer": f"https://{host}/"} if host else {}
    quality = _probe_hls(session, stream, headers)
    if quality is None:
        return None
    return stream, "HLS", headers


def _mixdrop_source(url: str) -> tuple[str, str, dict[str, str]] | None:
    """Mixdrop: desempaqueta ``MDCore.wurl`` y devuelve el MP4 directo."""

    session = _session()
    try:
        page = session.get(
            url, timeout=TIMEOUT, headers={"Referer": REFERER}, allow_redirects=True
        )
    except requests.RequestException:
        return None
    if page.status_code != 200:
        return None

    stream = ""
    for code in unpack_scripts(page.text):
        match = re.search(r'MDCore\.wurl\s*=\s*"([^"]+)"', code, re.I)
        if match:
            stream = _clean_url(match.group(1))
            break
    if not stream:
        return None

    headers = {
        "Referer": page.url,
        "User-Agent": USER_AGENT,
        "Accept-Language": "es-ES,es;q=0.9",
    }
    if not _probe_mp4(session, stream, headers):
        return None
    return stream, "MP4", headers


def _doodstream_source(url: str) -> tuple[str, str, dict[str, str]] | None:
    session = _session()
    try:
        page = session.get(
            url, timeout=TIMEOUT, headers={"Referer": REFERER}, allow_redirects=True
        )
    except requests.RequestException:
        return None
    if page.status_code != 200:
        return None

    token_match = re.search(r"token=([A-Za-z0-9]+)", page.text)
    if not token_match:
        return None
    token = token_match.group(1)

    for _attempt in range(2):
        pass_match = re.search(r"\$\.get\('(/pass_md5/[^']+)'", page.text)
        if not pass_match:
            return None
        host = urlparse(page.url).scheme + "://" + urlparse(page.url).netloc
        try:
            pass_response = session.get(
                host + pass_match.group(1),
                timeout=TIMEOUT,
                headers={
                    "Referer": page.url,
                    "X-Requested-With": "XMLHttpRequest",
                },
            )
        except requests.RequestException:
            return None
        if pass_response.status_code == 200 and pass_response.text not in ("", "RELOAD"):
            random_part = "".join(
                random.choice(string.ascii_letters + string.digits) for _ in range(10)
            )
            stream = (
                pass_response.text.strip()
                + random_part
                + f"?token={token}&expiry={int(time.time() * 1000)}"
            )
            headers = {"Referer": page.url}
            if _probe_mp4(session, stream, headers):
                return stream, "MP4", headers
            return None
        try:
            page = session.get(
                url, timeout=TIMEOUT, headers={"Referer": REFERER}, allow_redirects=True
            )
        except requests.RequestException:
            return None
    return None


def _resolve_source(source: dict[str, Any]) -> dict[str, Any] | None:
    name = str(source.get("name") or "").lower()
    url = str(source.get("url") or "")
    lowered = f"{name} {url}".lower()

    # Dropload sigue excluido: su HLS queda ligado a la sesión del embed y el
    # CDN responde 403 al proxy. Supervideo, Doodstream y Mixdrop sí se pueden
    # servir desde 127.0.0.1.
    if "mixdrop" in lowered or "mxdrop" in lowered:
        resolved = _mixdrop_source(url)
        provider = PROVIDERS["mixdrop"]
    elif "dood" in lowered:
        resolved = _doodstream_source(url)
        provider = PROVIDERS["doodstream"]
    elif "supervideo" in lowered or "superplayer" in lowered:
        resolved = _jw_source(url)
        provider = PROVIDERS["supervideo"]
    else:
        return None

    if resolved is None:
        return None
    stream, stream_type, headers = resolved
    return {
        "provider": provider,
        "url": stream,
        "stream_type": stream_type,
        "headers": headers,
        "quality": "",
    }


def _quality_for(source: dict[str, Any]) -> str:
    quality = str(source.get("quality") or "")
    if quality:
        return quality
    stream = str(source.get("url") or "")
    if "/v3/" in stream:
        return "1080p"
    if "/v2/" in stream:
        return "720p"
    return ""


def _source_payload(
    resolved: dict[str, Any],
    title: str,
    year: str,
    imdb_id: str,
    *,
    season: int | None = None,
    episode: int | None = None,
    source_page: str = "",
) -> dict[str, Any]:
    provider = str(resolved["provider"])
    stream_type = str(resolved["stream_type"])
    quality = _quality_for(resolved)
    if season and episode:
        display = f"{title} · T{int(season):02d}E{int(episode):02d}"
        filename = (
            f"{title} S{int(season):02d}E{int(episode):02d} "
            f"[Castellano] · {provider}"
        )
    else:
        display = f"{title} ({year})" if title and year else (title or imdb_id)
        filename = f"{display} [Castellano] · {provider}"
    return {
        "addon": "PlayLatinSRC",
        "name": f"PlayLatinSRC · {provider}",
        "title": display,
        "description": f"Castellano · {provider} · {stream_type}",
        "quality": quality,
        "quality_rank": {
            "2160p": 4,
            "1080p": 3,
            "720p": 2,
            "480p": 1,
            "360p": 0,
        }.get(quality, 0),
        "size": 0,
        "seeders": None,
        "provider": provider,
        "language": "es",
        "language_label": "ESP",
        "spanish": True,
        "english": False,
        "info_hash": None,
        "file_idx": None,
        "filename": filename,
        "magnet": None,
        "url": resolved["url"],
        "headers": resolved["headers"],
        "stream_type": stream_type,
        "direct": True,
        "downloadable": False,
        "kind": "direct",
        "source_page": source_page,
    }


def _token_parts(page_html: str) -> tuple[str, str, str] | None:
    match = TOKEN_RE.search(page_html)
    if match:
        return match.group(1), match.group(2), match.group(3)
    body = BODY_RE.search(page_html)
    if not body:
        return None
    block = body.group(1)
    kind = TYPE_RE.search(block)
    item_id = ID_RE.search(block)
    token = TOKEN_VALUE_RE.search(block)
    if not kind or not item_id or not token:
        return None
    return kind.group(1), item_id.group(1), token.group(1)


def _embed_payload(
    session: requests.Session, page_url: str, page_html: str
) -> dict[str, Any]:
    parts = _token_parts(page_html)
    if parts is None:
        return {}
    kind, item_id, token = parts

    try:
        response = session.post(
            f"{BASE_URL}/api/embed-links",
            json={"type": kind, "id": item_id, "token": token},
            timeout=TIMEOUT,
            headers={
                "Referer": page_url,
                "Origin": BASE_URL,
                "Content-Type": "application/json",
            },
        )
    except requests.RequestException as exc:
        raise PlayLatinError(f"No se pudo consultar PlayLatinSRC: {exc}") from exc
    if response.status_code != 200:
        raise PlayLatinError(f"PlayLatinSRC respondió HTTP {response.status_code}")
    try:
        payload = response.json()
    except ValueError as exc:
        raise PlayLatinError("PlayLatinSRC devolvió una respuesta no válida") from exc
    return payload if isinstance(payload, dict) else {}


def _resolve_candidates(
    candidates: list[dict[str, Any]],
    *,
    title: str,
    year: str,
    imdb_id: str,
    season: int | None = None,
    episode: int | None = None,
    page_url: str = "",
) -> list[dict[str, Any]]:
    sources: list[dict[str, Any]] = []
    if not candidates:
        return sources
    with ThreadPoolExecutor(max_workers=min(4, len(candidates))) as pool:
        futures = {pool.submit(_resolve_source, item): item for item in candidates}
        for future in as_completed(futures):
            try:
                resolved = future.result()
            except Exception:  # noqa: BLE001 - un host caído no invalida los demás
                resolved = None
            if resolved is None:
                continue
            sources.append(
                _source_payload(
                    resolved,
                    title,
                    year,
                    imdb_id,
                    season=season,
                    episode=episode,
                    source_page=page_url,
                )
            )
    return sources


def _movie_candidates(payload: dict[str, Any]) -> list[dict[str, Any]]:
    if not payload.get("ok") or payload.get("type") != "movie":
        return []
    return [
        item
        for item in (payload.get("sources") or [])
        if isinstance(item, dict)
        and str(item.get("version") or "").lower() == "castellano"
        and item.get("url")
    ]


def _series_candidates(
    payload: dict[str, Any], season: int, episode: int
) -> list[dict[str, Any]]:
    if not payload.get("ok") or payload.get("type") != "tv":
        return []
    tv = payload.get("tv") if isinstance(payload.get("tv"), dict) else {}
    if str(tv.get("version") or "").lower() != "castellano":
        return []
    season_data = next(
        (
            item
            for item in tv.get("seasons") or []
            if isinstance(item, dict)
            and int(item.get("season_number") or 0) == int(season)
        ),
        None,
    )
    if season_data is None:
        return []
    episode_data = next(
        (
            item
            for item in season_data.get("episodes") or []
            if isinstance(item, dict)
            and int(item.get("episode_number") or 0) == int(episode)
        ),
        None,
    )
    if episode_data is None:
        return []
    return [
        item
        for item in (episode_data.get("sources") or [])
        if isinstance(item, dict) and item.get("url")
    ]


def _fetch_movie_sources(
    imdb_id: str, title: str, year: str
) -> list[dict[str, Any]]:
    session = _session()
    page_url = f"{BASE_URL}/movie/{imdb_id}?lang=castellano"
    try:
        page = session.get(
            page_url, timeout=TIMEOUT, headers={"Referer": REFERER}, allow_redirects=True
        )
    except requests.RequestException as exc:
        raise PlayLatinError(f"No se pudo abrir PlayLatinSRC: {exc}") from exc
    if page.status_code != 200:
        raise PlayLatinError(f"PlayLatinSRC respondió HTTP {page.status_code}")

    payload = _embed_payload(session, page_url, page.text)
    candidates = _movie_candidates(payload)
    return _resolve_candidates(
        candidates, title=title, year=year, imdb_id=imdb_id, page_url=page_url
    )


def _fetch_series_sources(
    imdb_id: str,
    title: str,
    year: str,
    season: int,
    episode: int,
) -> list[dict[str, Any]]:
    session = _session()
    page_url = f"{BASE_URL}/serial/{imdb_id}?lang=castellano"
    try:
        page = session.get(
            page_url, timeout=TIMEOUT, headers={"Referer": REFERER}, allow_redirects=True
        )
    except requests.RequestException as exc:
        raise PlayLatinError(f"No se pudo abrir PlayLatinSRC: {exc}") from exc
    if page.status_code != 200:
        raise PlayLatinError(f"PlayLatinSRC respondió HTTP {page.status_code}")

    payload = _embed_payload(session, page_url, page.text)
    candidates = _series_candidates(payload, int(season), int(episode))
    return _resolve_candidates(
        candidates,
        title=title,
        year=year,
        imdb_id=imdb_id,
        season=int(season),
        episode=int(episode),
        page_url=page_url,
    )


def movie_sources(
    imdb_id: str, title: str = "", year: str = ""
) -> list[dict[str, Any]]:
    """Devuelve fuentes ONLINE castellanas para una película de IMDb."""

    imdb_id = str(imdb_id or "").strip()
    if not imdb_id.startswith("tt"):
        return []

    key = (imdb_id, "movie", 0, 0)
    now = time.time()
    with _cache_lock:
        cached = _cache.get(key)
        if cached and cached[0] > now:
            return copy.deepcopy(cached[1])

    sources = _fetch_movie_sources(imdb_id, title, year)
    with _cache_lock:
        _cache[key] = (
            now + (CACHE_TTL if sources else EMPTY_TTL),
            copy.deepcopy(sources),
        )
        if len(_cache) > 400:
            for cache_key, (expiry, _value) in list(_cache.items()):
                if expiry <= now:
                    _cache.pop(cache_key, None)
    return sources


def series_sources(
    imdb_id: str,
    title: str = "",
    year: str = "",
    season: int = 0,
    episode: int = 0,
) -> list[dict[str, Any]]:
    """Devuelve fuentes ONLINE castellanas de un episodio de serie."""

    imdb_id = str(imdb_id or "").strip()
    season = int(season or 0)
    episode = int(episode or 0)
    if not imdb_id.startswith("tt") or season < 1 or episode < 1:
        return []

    key = (imdb_id, "series", season, episode)
    now = time.time()
    with _cache_lock:
        cached = _cache.get(key)
        if cached and cached[0] > now:
            return copy.deepcopy(cached[1])

    sources = _fetch_series_sources(imdb_id, title, year, season, episode)
    with _cache_lock:
        _cache[key] = (
            now + (CACHE_TTL if sources else EMPTY_TTL),
            copy.deepcopy(sources),
        )
        if len(_cache) > 400:
            for cache_key, (expiry, _value) in list(_cache.items()):
                if expiry <= now:
                    _cache.pop(cache_key, None)
    return sources
