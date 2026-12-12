"""VerPeliculasOnline: películas en castellano (ESP).

El sitio está detrás de un *managed challenge* de Cloudflare. La sesión se
reutiliza con la cookie ``cf_clearance`` y el User-Agent exactos que guarda el
helper ``scripts/refresh_verpeliculasonline_cf.js`` en
``%APPDATA%/debrid-pelis/verpeliculasonline.json``.

Cada ficha de DooPlay separa los reproductores por idioma. Este proveedor usa
**solo** la opción ``Español``/``Castellano``; descarta ``Latino`` y
``Subtitulada``. En las fichas comprobadas el host de esa opción es Voe, cuyo
HLS se resuelve con el mismo solver ALTCHA de PoseidonHD2.
"""

from __future__ import annotations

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


BASE_URL = "https://verpeliculasonline.net"
CONFIG_PATH = CONFIG_DIR / "verpeliculasonline.json"
DEFAULT_USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/158.0.0.0 Safari/537.36 Edg/158.0.0.0"
)
TIMEOUT = (6, 20)
CACHE_TTL = 600
EMPTY_TTL = 120
RESULT_SPLIT_RE = re.compile(
    r'<div[^>]+class=["\'][^"\']*result-item[^"\']*["\'][^>]*>', re.I
)
QUALITY_WORDS = {
    "2160p": 4,
    "1440p": 3,
    "1080p": 3,
    "720p": 2,
    "480p": 1,
    "360p": 0,
}

_cache: dict[tuple[Any, ...], tuple[float, list[dict[str, Any]]]] = {}
_cache_lock = threading.RLock()
_search_cache: dict[str, tuple[float, list[dict[str, Any]]]] = {}
_voe_client = PoseidonHD()


class VerPeliculasError(Exception):
    """Error normal del proveedor."""


class CloudflareError(VerPeliculasError):
    """Cloudflare ha rechazado o caducado la sesión."""


def _clean(value: str) -> str:
    text = re.sub(r"<[^>]+>", " ", str(value or ""))
    text = html.unescape(text)
    return re.sub(r"\s+", " ", text).strip()


def _cookie_config() -> tuple[str, str]:
    """Devuelve ``(cf_clearance, user_agent)`` desde entorno o config local."""

    clearance = os.environ.get("VERPELICULAS_CF_CLEARANCE", "").strip()
    user_agent = os.environ.get("VERPELICULAS_UA", "").strip()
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
            "Falta la cookie cf_clearance de VerPeliculasOnline. "
            "Ejecuta: node scripts/refresh_verpeliculasonline_cf.js"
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
        domain=".verpeliculasonline.net",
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
        raise VerPeliculasError(
            f"No se pudo abrir VerPeliculasOnline: {exc}"
        ) from exc
    if response.status_code in (403, 429, 503) or _challenge(response.text):
        raise CloudflareError(
            "Cloudflare ha rechazado la cookie de VerPeliculasOnline. "
            "Renueva la sesión con: node "
            "scripts/refresh_verpeliculasonline_cf.js"
        )
    if response.status_code != 200:
        raise VerPeliculasError(
            f"VerPeliculasOnline respondió HTTP {response.status_code}"
        )
    return response


def parse_search_results(page_html: str) -> list[dict[str, str]]:
    """Extrae solo las fichas reales de la página de resultados."""

    results: list[dict[str, str]] = []
    seen: set[str] = set()
    for block in RESULT_SPLIT_RE.split(str(page_html or ""))[1:]:
        match = re.search(
            r'<div[^>]+class=["\'][^"\']*title[^"\']*["\'][^>]*>\s*'
            r'<a[^>]+href="([^"]+)"[^>]*>(.*?)</a>',
            block,
            re.S | re.I,
        )
        if not match:
            continue
        url = html.unescape(match.group(1)).strip()
        if "/pelicula/" not in url or url in seen:
            continue
        seen.add(url)
        year_match = re.search(
            r'<span[^>]+class=["\'][^"\']*year[^"\']*["\'][^>]*>'
            r"(\d{4})</span>",
            block,
            re.I,
        )
        results.append(
            {
                "url": url,
                "title": _clean(match.group(2)),
                "year": year_match.group(1) if year_match else "",
            }
        )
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
            return cached[1]
    response = _get(session, BASE_URL + "/", params={"s": query})
    results = parse_search_results(response.text)
    with _cache_lock:
        _search_cache[key] = (now + CACHE_TTL, results)
    return results


def _select_movie(
    session: requests.Session,
    title: str,
    original_title: str,
    alt_titles: list[str],
    year: str,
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
    last_error: VerPeliculasError | None = None
    for query in queries:
        query = str(query or "").strip()
        key = normalize(query)
        if len(query) < 2 or key in seen:
            continue
        seen.add(key)
        try:
            results = _search(session, query)
        except CloudflareError:
            raise
        except VerPeliculasError as exc:
            last_error = exc
            continue
        for item in results:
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
        best_so_far = max(
            (item["score"] for item in ranked.values()), default=0.0
        )
        if best_so_far >= 0.85 and any(
            item["year_ok"] and item["score"] >= 0.85
            for item in ranked.values()
        ):
            break
    if not ranked:
        if last_error is not None:
            raise last_error
        return None
    best = max(ranked.values(), key=lambda item: item["score"])
    if best["score"] < 0.65:
        return None
    return best


def parse_player_options(page_html: str) -> list[dict[str, str]]:
    """Extrae las opciones ``dooplay_player_option`` con su idioma/host."""

    options: list[dict[str, str]] = []
    for match in re.finditer(
        r"<li([^>]*)>(.*?)</li>", str(page_html or ""), re.S | re.I
    ):
        attrs = match.group(1)
        if "dooplay_player_option" not in attrs:
            continue
        body = match.group(2)
        data_type = re.search(r"data-type=['\"]([^'\"]+)", attrs, re.I)
        data_post = re.search(r"data-post=['\"]([^'\"]+)", attrs, re.I)
        data_nume = re.search(r"data-nume=['\"]([^'\"]+)", attrs, re.I)
        language = re.search(
            r"<span[^>]*class=['\"]title['\"][^>]*>(.*?)</span>",
            body,
            re.S | re.I,
        )
        server = re.search(
            r"<span[^>]*class=['\"]server['\"][^>]*>(.*?)</span>",
            body,
            re.S | re.I,
        )
        if not (data_type and data_post and data_nume and language):
            continue
        options.append(
            {
                "type": data_type.group(1),
                "post": data_post.group(1),
                "nume": data_nume.group(1),
                "language": _clean(language.group(1)),
                "server": _clean(server.group(1)) if server else "",
            }
        )
    return options


def spanish_option(options: list[dict[str, str]]) -> dict[str, str] | None:
    """Devuelve la opción castellana y descarta latino/subtitulada."""

    for option in options:
        language = normalize(option.get("language") or "")
        if "latino" in language or "subtitul" in language:
            continue
        if language in ("espanol", "castellano", "spanish"):
            return option
        if "castellano" in language and "latino" not in language:
            return option
    return None


def _embed_url(
    session: requests.Session, page_url: str, option: dict[str, str]
) -> str:
    try:
        response = session.post(
            BASE_URL + "/wp-admin/admin-ajax.php",
            data={
                "action": "doo_player_ajax",
                "post": option["post"],
                "nume": option["nume"],
                "type": option["type"],
            },
            timeout=TIMEOUT,
            allow_redirects=True,
            headers={
                "Referer": page_url,
                "X-Requested-With": "XMLHttpRequest",
            },
        )
    except CurlRequestException as exc:
        raise VerPeliculasError(
            f"No se pudo abrir el reproductor de VerPeliculasOnline: {exc}"
        ) from exc
    if response.status_code in (403, 429, 503) or _challenge(response.text):
        raise CloudflareError(
            "Cloudflare ha rechazado la cookie de VerPeliculasOnline."
        )
    if response.status_code != 200:
        raise VerPeliculasError(
            f"El reproductor respondió HTTP {response.status_code}"
        )
    try:
        payload = response.json()
    except ValueError as exc:
        raise VerPeliculasError(
            "El reproductor de VerPeliculasOnline no devolvió JSON"
        ) from exc
    if not isinstance(payload, dict):
        return ""
    return html.unescape(str(payload.get("embed_url") or "")).strip()


def _voe_language_ok(title: str) -> bool:
    """Descarta explícitamente archivos latinos o solo subtitulados."""

    lowered = str(title or "").casefold()
    return "latino" not in lowered and "subtitul" not in lowered


def _quality_from_title(
    title: str,
) -> tuple[str, int]:
    match = re.search(
        r"\[(2160p|1440p|1080p|720p|480p|360p)\]", title, re.I
    )
    if not match:
        return "", 0
    quality = match.group(1).casefold()
    return quality, QUALITY_WORDS.get(quality, 0)


def _voe_source(embed_url: str, display: str) -> dict[str, Any] | None:
    try:
        playback = _voe_client._voe_playback(embed_url)
    except PoseidonError:
        return None
    stream = str(playback.get("url") or "").strip()
    if not stream.startswith("https://"):
        return None
    voe_title = str(playback.get("title") or "")
    if not _voe_language_ok(voe_title):
        return None
    quality, rank = _quality_from_title(voe_title)
    headers = {"Referer": "https://voe.sx/"}
    probe = PoseidonHD._probe_online(stream, headers, "HLS")
    if probe is None:
        return None
    probed_quality, probed_rank = probe
    if probed_quality:
        quality, rank = probed_quality, probed_rank
    return {
        "addon": "VerPeliculasOnline",
        "name": "VerPeliculasOnline · Voe",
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
        "source_page": "",
    }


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
    if not title or kind != "movie":
        return []
    key = (
        normalize(title),
        normalize(original_title),
        tuple(normalize(item) for item in alt_titles),
        year,
    )
    now = time.time()
    with _cache_lock:
        cached = _cache.get(key)
        if cached and cached[0] > now:
            return cached[1]

    session = _session()
    selected = _select_movie(session, title, original_title, alt_titles, year)
    sources: list[dict[str, Any]] = []
    if selected is not None:
        page_url = selected["url"]
        try:
            page = _get(session, page_url)
            options = parse_player_options(page.text)
            option = spanish_option(options)
            if option is not None:
                embed = _embed_url(session, page_url, option)
                host = urlparse(embed).netloc.casefold()
                if "voe.sx" in host or "loritrainingstate" in host:
                    display = f"{title} ({year})" if year else title
                    source = _voe_source(embed, display)
                    if source is not None:
                        source["source_page"] = page_url
                        sources.append(source)
        except CloudflareError:
            raise
        except VerPeliculasError:
            sources = []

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
