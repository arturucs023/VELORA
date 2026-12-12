"""Fuentes de vídeo a través de addons de Stremio (Torrentio por defecto)."""

from __future__ import annotations

import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor, wait
from typing import Any, Sequence
from urllib.parse import quote, urlparse

import requests

from .language import detect_language


USER_AGENT = "debrid-pelis/1.0"

_ADDON_CACHE: dict[tuple[str, str, str], tuple[float, list[dict[str, Any]] | None, str | None]] = {}
_ADDON_CACHE_LOCK = threading.RLock()

# Addons de streaming directo (HLS/MP4). Se consultan además de los addons
# configurados por el usuario (Torrentio, etc.).
STREAMING_ADDONS = (
    "https://vm-oracle.duckdns.org/manifest.json",
    "https://peerflix.mov/manifest.json",
    "https://965d83ef8484-stremio-latino.baby-beamup.club/manifest.json",
)

# Fanpelis devuelve casi siempre Latino y tarda hasta 25 s: no compensa.
# La búsqueda extensa solo amplía los tiempos de espera de los addons rápidos.
EXHAUSTIVE_ADDONS: tuple[str, ...] = ()

QUALITY_RE = re.compile(r"(?i)\b(2160p|4k|uhd|1080p|720p|480p|360p)\b")
SIZE_RE = re.compile(r"(?i)(\d+(?:[.,]\d+)?)\s*(TB|TIB|GB|GIB|MB|MIB)\b")
SEED_RE = re.compile(r"(?:\U0001F464|\U0001F465|seeders?|seeds?)\s*[:=]?\s*(\d+)", re.I)
PROVIDER_RE = re.compile(
    r"(?:\u2699\ufe0f?|\u2699|\U0001F310)\s*([^\n\r]+)"
)
QUALITY_ORDER = {"2160p": 4, "1080p": 3, "720p": 2, "480p": 1, "360p": 0}


class SourcesError(Exception):
    pass


def _normalize_addon_url(url: str) -> str:
    url = (url or "").strip()
    if not url:
        return ""
    if url.endswith("/manifest.json"):
        url = url[: -len("/manifest.json")]
    elif url.endswith("manifest.json"):
        url = url[: -len("manifest.json")]
    return url.rstrip("/") + "/"


def _addon_label(url: str) -> str:
    host = urlparse(url).netloc.lower()
    if "torrentio" in host:
        return "Torrentio"
    if "mediafusion" in host:
        return "MediaFusion"
    if "comet" in host:
        return "Comet"
    if "vm-oracle" in host:
        return "Auto-Scraper"
    if "master-hls" in host:
        return "Fanpelis"
    if "peerflix" in host:
        return "Peerflix"
    if "baby-beamup" in host:
        return "Spanish Streams"
    return host or "Addon"


def _clean_line(value: str) -> str:
    line = re.sub(r"<[^>]+>", "", str(value or ""))
    return re.sub(r"\s+", " ", line).strip()


def _parse_size(text: str) -> int:
    match = SIZE_RE.search(text or "")
    if not match:
        return 0
    try:
        value = float(match.group(1).replace(",", "."))
    except ValueError:
        return 0
    unit = match.group(2).upper()
    factors = {
        "TB": 1024**4,
        "TIB": 1024**4,
        "GB": 1024**3,
        "GIB": 1024**3,
        "MB": 1024**2,
        "MIB": 1024**2,
    }
    return int(value * factors.get(unit, 1))


def _parse_quality(text: str) -> str:
    match = QUALITY_RE.search(text or "")
    if not match:
        return ""
    value = match.group(1).lower()
    if value in ("4k", "uhd"):
        return "2160p"
    return value


def _parse_seeders(text: str) -> int | None:
    match = SEED_RE.search(text or "")
    if not match:
        return None
    try:
        return int(match.group(1))
    except ValueError:
        return None


def _parse_provider(text: str) -> str:
    match = re.search(r"\U0001F3AC\s*([^\n\r·]+)", text or "")
    if not match:
        match = PROVIDER_RE.search(text or "")
    if not match:
        match = re.search(r"\U0001F4E1\s*([^\n\r·]+)", text or "")
    if not match:
        return ""
    provider = _clean_line(match.group(1))
    provider = re.sub(r"(?i)^directo\s*:\s*", "", provider)
    provider = re.sub(r"^[\W_]+", "", provider)
    return provider[:40]


def _filename_from_stream(stream: dict[str, Any], title: str) -> str:
    hints = stream.get("behaviorHints")
    if isinstance(hints, dict):
        filename = str(hints.get("filename") or "").strip()
        if filename:
            return filename
    first_line = str(title or "").splitlines()[0] if title else ""
    return _clean_line(first_line)


def _magnet(info_hash: str, filename: str) -> str:
    magnet = f"magnet:?xt=urn:btih:{info_hash}"
    if filename:
        magnet += "&dn=" + quote(filename, safe="")
    return magnet


def _parse_stream(stream: Any, addon_name: str) -> dict[str, Any] | None:
    if not isinstance(stream, dict):
        return None
    name = str(stream.get("name") or "")
    title = str(stream.get("title") or "")
    description = str(stream.get("description") or "")
    text = f"{name}\n{title}\n{description}"
    info_hash = str(stream.get("infoHash") or "").strip().lower()
    direct_url = str(stream.get("url") or "").strip()
    if not info_hash and not direct_url:
        return None

    filename = _filename_from_stream(stream, title or description)
    quality = _parse_quality(text)
    size = _parse_size(text)
    seeders = _parse_seeders(text)
    provider = _parse_provider(text)
    language = detect_language(name, title, description, filename)
    file_idx = stream.get("fileIdx")
    try:
        file_idx_int = int(file_idx) if file_idx is not None else None
    except (TypeError, ValueError):
        file_idx_int = None

    behavior = stream.get("behaviorHints")
    behavior = behavior if isinstance(behavior, dict) else {}
    proxy_headers = behavior.get("proxyHeaders")
    proxy_headers = (
        proxy_headers.get("request") if isinstance(proxy_headers, dict) else None
    )
    headers = {
        str(key): str(value)
        for key, value in (proxy_headers or {}).items()
        if isinstance(value, (str, int, float))
    } if isinstance(proxy_headers, dict) else {}

    lowered_text = text.casefold()
    lowered_url = direct_url.casefold()
    is_media_url = bool(
        re.search(r"\.(?:m3u8|mp4|mkv|avi|webm|mov)(?:[?#]|$)", lowered_url)
        or "master.m3u8" in lowered_url
        or "/hls/" in lowered_url
    )
    is_direct = bool(
        direct_url
        and not info_hash
        and (
            "directo" in lowered_text
            or is_media_url
            or bool(headers)
            or bool(behavior.get("videoSize"))
            or bool(re.search(r"(?:\U0001F4E1|\u2699)\s*(?:HLS|MP4|MKV|DASH)", text, re.I))
        )
    )
    stream_type = ""
    for label in ("HLS", "DASH", "MP4", "MKV"):
        if re.search(rf"\b{label}\b", text, re.I) or (
            label.lower() in lowered_url
        ):
            stream_type = label
            break

    if not filename or filename.startswith(("\U0001F50A", "\U0001F1F2\U0001F1FD", "\U0001F1EA\U0001F1F8")):
        filename = " ".join(
            part for part in (addon_name, quality, stream_type) if part
        ) or addon_name

    return {
        "addon": addon_name,
        "name": _clean_line(name.splitlines()[0]) if name else addon_name,
        "title": title or description,
        "description": _clean_line((title or description).splitlines()[0])
        if (title or description)
        else filename,
        "quality": quality,
        "quality_rank": QUALITY_ORDER.get(quality, 0),
        "size": size,
        "seeders": seeders,
        "provider": provider,
        "language": language.code,
        "language_label": language.label,
        "spanish": language.code == "es",
        "english": language.code == "en",
        "info_hash": info_hash or None,
        "file_idx": file_idx_int,
        "filename": filename,
        "magnet": _magnet(info_hash, filename) if info_hash else None,
        "url": direct_url or None,
        "headers": headers,
        "stream_type": stream_type,
        "direct": is_direct,
        "downloadable": not is_direct,
        "kind": "direct" if is_direct else "magnet" if info_hash else "link",
    }


def _fetch_addon(
    kind: str,
    stremio_id: str,
    raw_url: str,
    timeout: tuple[float, float],
) -> tuple[str, list[dict[str, Any]] | None, str | None]:
    base = _normalize_addon_url(raw_url)
    if not base:
        return "", None, "URL vac?a"
    addon_name = _addon_label(base)
    cache_key = (base, kind, stremio_id)
    now = time.time()
    with _ADDON_CACHE_LOCK:
        cached = _ADDON_CACHE.get(cache_key)
        if cached and cached[0] > now:
            return addon_name, cached[1], cached[2]
    endpoint = base + f"stream/{kind}/{quote(stremio_id, safe=':')}.json"
    headers = {"User-Agent": USER_AGENT, "Accept": "application/json"}
    try:
        response = requests.get(endpoint, headers=headers, timeout=timeout)
    except requests.RequestException as exc:
        with _ADDON_CACHE_LOCK:
            _ADDON_CACHE[cache_key] = (now + 5, None, str(exc))
        return addon_name, None, str(exc)
    if response.status_code != 200:
        error = f"HTTP {response.status_code}"
        with _ADDON_CACHE_LOCK:
            _ADDON_CACHE[cache_key] = (now + 5, None, error)
        return addon_name, None, error
    try:
        payload = response.json()
    except ValueError:
        error = "respuesta no v?lida"
        with _ADDON_CACHE_LOCK:
            _ADDON_CACHE[cache_key] = (now + 5, None, error)
        return addon_name, None, error
    streams = payload.get("streams") if isinstance(payload, dict) else None
    if not isinstance(streams, list):
        error = "sin streams"
        with _ADDON_CACHE_LOCK:
            _ADDON_CACHE[cache_key] = (now + 5, None, error)
        return addon_name, None, error
    with _ADDON_CACHE_LOCK:
        _ADDON_CACHE[cache_key] = (now + 120, streams, None)
        if len(_ADDON_CACHE) > 80:
            for key, (expiry, _streams, _error) in list(_ADDON_CACHE.items()):
                if expiry <= now:
                    _ADDON_CACHE.pop(key, None)
    return addon_name, streams, None


def fetch_sources(
    kind: str,
    imdb_id: str,
    *,
    season: int | None = None,
    episode: int | None = None,
    addons: Sequence[str] = (),
    timeout: tuple[float, float] = (4, 9),
    deadline: float = 9.5,
) -> tuple[list[dict[str, Any]], list[dict[str, str]], int]:
    if kind not in ("movie", "series") or not imdb_id.startswith("tt"):
        raise SourcesError("T?tulo no v?lido")
    stremio_id = imdb_id
    if kind == "series":
        if season is None or episode is None:
            raise SourcesError("Falta la temporada o el episodio")
        stremio_id = f"{imdb_id}:{int(season)}:{int(episode)}"

    sources: list[dict[str, Any]] = []
    errors: list[dict[str, str]] = []
    seen: set[tuple[str, int | None] | str] = set()
    discarded = 0
    all_addons = tuple(dict.fromkeys([*addons, *STREAMING_ADDONS]))
    if not all_addons:
        return sources, errors, discarded

    pool = ThreadPoolExecutor(max_workers=min(4, len(all_addons)))
    futures = {
        pool.submit(_fetch_addon, kind, stremio_id, raw_url, timeout): _addon_label(
            _normalize_addon_url(raw_url)
        )
        for raw_url in all_addons
    }
    done, pending = wait(futures, timeout=deadline)
    for future in done:
        addon_name = futures[future]
        try:
            name, streams, error = future.result()
        except Exception as exc:  # noqa: BLE001
            errors.append({"addon": addon_name, "error": str(exc)})
            continue
        if error:
            errors.append({"addon": name or addon_name, "error": error})
            continue
        for stream in streams or []:
            parsed = _parse_stream(stream, name or addon_name)
            if parsed is None:
                continue
            if parsed["language"] not in ("es", "en"):
                discarded += 1
                continue
            if parsed["kind"] == "magnet":
                key: tuple[str, int | None] | str = (
                    parsed["info_hash"] or "",
                    parsed["file_idx"],
                )
            else:
                key = parsed["url"] or ""
            if key in seen:
                continue
            seen.add(key)
            sources.append(parsed)

    for future in pending:
        errors.append(
            {
                "addon": futures[future],
                "error": "tiempo de espera agotado; se muestran las fuentes disponibles",
            }
        )
        future.cancel()
    pool.shutdown(wait=False, cancel_futures=True)

    sources.sort(
        key=lambda item: (
            item["direct"],
            item["kind"] == "link",
            item["language"] == "es",
            (item["seeders"] or 0) > 0,
            item["quality_rank"],
            item["seeders"] or 0,
            item["size"],
        ),
        reverse=True,
    )
    return sources, errors, discarded
