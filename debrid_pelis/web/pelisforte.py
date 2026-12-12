"""Fuentes online en castellano de PelisForte (tema Torofilm).

PelisForte separa las opciones del reproductor por idioma. Solo se aceptan las
opciones cuya etiqueta sea ``Castellano``; las de ``Español Latino`` y
``Subtitulado`` se descartan.

Los hosts que se resuelven de forma nativa son:

* **Vidara**: API ``/api/stream`` que devuelve un HLS firmado.
* **Okhd**: JWPlayer empaquetado; al desempaquetarlo se obtiene el master HLS.

Byse (frontend con atestación de dispositivo) y DoodStream/PlayMogo se omiten
hasta tener un extractor fiable. El proveedor no devuelve nada si la ficha no
tiene una opción castellana resoluble, para no crear botones muertos.
"""

from __future__ import annotations

import copy
import html
import re
import threading
import time
import unicodedata
from typing import Any
from urllib.parse import urlparse

from curl_cffi import requests
from curl_cffi.requests.exceptions import RequestException as CurlRequestException

from .playlatinsrc import unpack_scripts
from .seriesgod import SeriesGod, SeriesGodError


BASE_URL = "https://www2.pelisforte.se"
USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/137.0.0.0 Safari/537.36"
)
TIMEOUT = (6, 18)
CACHE_TTL = 300
EMPTY_TTL = 60
DOH_URL = "https://dns.google/dns-query"

MOVIE_LINK_RE = re.compile(
    r'href="(https://www2\.pelisforte\.se/pelicula/[^"]+)"', re.I
)
OPTION_RE = re.compile(
    r'<a[^>]+href="#options-(\d+)"[^>]*>(.*?)</a>', re.S | re.I
)
IFRAME_RE = re.compile(
    r'(?:data-src|src)="([^"]*mp4\.nu[^"]*)"', re.I
)
FILE_RE = re.compile(r'file\s*:\s*["\']([^"\']+)["\']', re.I)
JS_REDIRECT_RE = re.compile(
    r'(?:window\.)?location(?:\.replace|\.href)?\s*[=(]\s*["\']([^"\']+)',
    re.I,
)

_cache: dict[str, tuple[float, list[dict[str, Any]]]] = {}
_cache_lock = threading.RLock()
_seriesgod = SeriesGod()


class PelisForteError(Exception):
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


def _session() -> requests.Session:
    session = requests.Session(impersonate="chrome")
    session.headers.update(
        {
            "User-Agent": USER_AGENT,
            "Accept": "text/html,application/xhtml+xml",
            "Accept-Language": "es-ES,es;q=0.9,en;q=0.7",
        }
    )
    return session


def _get(
    session: requests.Session,
    url: str,
    *,
    params: dict[str, str] | None = None,
    headers: dict[str, str] | None = None,
    allow_redirects: bool = True,
):
    return session.get(
        url,
        params=params,
        headers=headers,
        timeout=TIMEOUT,
        allow_redirects=allow_redirects,
        doh_url=DOH_URL,
    )


def slug_parts(url: str) -> tuple[str, str]:
    """Devuelve ``(título-del-slug, año)`` de una URL de PelisForte."""

    slug = urlparse(str(url or "")).path.rstrip("/").rsplit("/", 1)[-1]
    match = re.match(r"(.+?)-(\d{4})(?:-\d+)?$", slug)
    if match:
        return match.group(1), match.group(2)
    return slug, ""


def match_score(title: str, slug_title: str) -> float:
    wanted = set(normalize(title).split())
    candidate = set(normalize(slug_title).split())
    if not wanted or not candidate:
        return 0.0
    if wanted == candidate:
        return 1.0
    if wanted <= candidate:
        return len(wanted) / len(candidate)
    if candidate <= wanted:
        return len(candidate) / len(wanted)
    return 0.0


def _matches(title: str, year: str, url: str) -> float:
    slug_title, slug_year = slug_parts(url)
    if year and slug_year and slug_year != year:
        return 0.0
    score = match_score(title, slug_title)
    if year and not slug_year and score < 1.0:
        return 0.0
    return score


def _option_src(page_html: str, index: int) -> str:
    block = re.search(
        rf'<div id="options-{index}"[^>]*>(.*?)</div>', page_html, re.S | re.I
    )
    if not block:
        return ""
    match = IFRAME_RE.search(block.group(1))
    return html.unescape(match.group(1)) if match else ""


def parse_castellano_options(page_html: str) -> list[dict[str, Any]]:
    """Extrae las opciones cuya etiqueta es exactamente ``Castellano``."""

    options: list[dict[str, Any]] = []
    for match in OPTION_RE.finditer(page_html or ""):
        index = int(match.group(1))
        label = _clean(match.group(2))
        parts = re.split(r"\s*-\s*", label, maxsplit=1)
        server = re.sub(
            r"^OPCI[ÓO]N\s*\d+\s*", "", parts[0], flags=re.I
        ).strip()
        language = parts[1].strip() if len(parts) > 1 else ""
        if normalize(language) != "castellano":
            continue
        src = _option_src(page_html, index)
        if not src:
            continue
        options.append(
            {"option": index, "server": server, "language": language, "url": src}
        )
    return options


def _resolve_wrapper(session: requests.Session, src: str) -> str:
    """Sigue ``mp4.nu/r.php`` hasta la URL real del host."""

    if "h=" not in src:
        return ""
    token = src.split("h=", 1)[1]
    try:
        response = _get(
            session,
            "https://mp4.nu/r.php",
            params={"h": token},
            headers={"Referer": src},
            allow_redirects=False,
        )
    except CurlRequestException:
        return ""
    location = response.headers.get("Location") or response.headers.get("location")
    if location:
        return html.unescape(location)
    if response.status_code == 200:
        match = JS_REDIRECT_RE.search(response.text or "")
        if match:
            return html.unescape(match.group(1))
    return ""


def _probe_hls(
    session: requests.Session, url: str, headers: dict[str, str]
) -> tuple[str, int] | None:
    try:
        response = _get(session, url, headers=headers)
    except CurlRequestException:
        return None
    if response.status_code != 200 or "#EXTM3U" not in (response.text or "")[:4096]:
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


def extract_okhd_hls(page_html: str) -> str:
    """Desempaqueta el JWPlayer de Okhd y devuelve el master HLS."""

    for script in unpack_scripts(page_html or ""):
        match = FILE_RE.search(script)
        if match:
            value = html.unescape(match.group(1)).strip()
            if value.startswith("http"):
                return value
    return ""


def _source(
    title: str,
    year: str,
    page_url: str,
    stream: str,
    stream_type: str,
    quality: str,
    quality_rank: int,
    provider: str,
    headers: dict[str, str],
) -> dict[str, Any]:
    extension = "m3u8" if stream_type == "HLS" else "mp4"
    display = f"{title} ({year})" if year else title
    return {
        "addon": "PelisForte",
        "name": f"PelisForte · {provider}",
        "title": display,
        "description": f"Castellano [ESP] · {provider} · {stream_type}",
        "filename": f"{display} [Castellano].{extension}",
        "quality": quality,
        "quality_rank": quality_rank,
        "size": 0,
        "seeders": None,
        "provider": provider,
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
        "resolved_title": display,
    }


def _source_from_option(
    session: requests.Session,
    title: str,
    year: str,
    page_url: str,
    option: dict[str, Any],
) -> dict[str, Any] | None:
    final = _resolve_wrapper(session, str(option.get("url") or ""))
    if not final.startswith("http"):
        return None

    host = urlparse(final).netloc.casefold()
    if "vidara.to" in host:
        code = urlparse(final).path.rstrip("/").rsplit("/", 1)[-1]
        if not re.fullmatch(r"[A-Za-z0-9_-]{4,80}", code):
            return None
        try:
            resolved = _seriesgod.resolve_vidara_filecode(code)
        except SeriesGodError:
            return None
        stream = str(resolved.get("streaming_url") or "")
        if not stream.startswith("https://"):
            return None
        headers = {"Referer": "https://vidara.to/"}
        probe = _probe_hls(session, stream, headers)
        if probe is None:
            return None
        quality, rank = probe
        return _source(
            title,
            year,
            page_url,
            stream,
            "HLS",
            quality,
            rank,
            "Vidara",
            headers,
        )

    if "okhd.nu" in host:
        try:
            page = _get(session, final, headers={"Referer": "https://mp4.nu/"})
        except CurlRequestException:
            return None
        if page.status_code != 200:
            return None
        stream = extract_okhd_hls(page.text or "")
        if not stream:
            return None
        headers = {"Referer": "https://okhd.nu/"}
        probe = _probe_hls(session, stream, headers)
        if probe is None:
            return None
        quality, rank = probe
        return _source(
            title,
            year,
            page_url,
            stream,
            "HLS",
            quality,
            rank,
            "Okhd",
            headers,
        )

    return None


def _search_links(session: requests.Session, title: str) -> list[str]:
    query = normalize(title) or title
    try:
        response = _get(
            session, f"{BASE_URL}/", params={"s": query}
        )
    except CurlRequestException as exc:
        raise PelisForteError(f"No se pudo buscar en PelisForte: {exc}") from exc
    if response.status_code != 200:
        raise PelisForteError(
            f"PelisForte respondió HTTP {response.status_code}"
        )
    links: list[str] = []
    for link in MOVIE_LINK_RE.findall(response.text or ""):
        if link not in links:
            links.append(link)
    return links


def movie_sources(title: str, year: str = "") -> list[dict[str, Any]]:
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
    candidates: list[tuple[float, str]] = []
    for link in _search_links(session, title):
        score = _matches(title, year, link)
        if score >= 0.6:
            candidates.append((score, link))
    candidates.sort(reverse=True)

    sources: list[dict[str, Any]] = []
    seen: set[str] = set()
    for _score, page_url in candidates[:4]:
        try:
            page = _get(session, page_url)
        except CurlRequestException:
            continue
        if page.status_code != 200:
            continue
        for option in parse_castellano_options(page.text or ""):
            source = _source_from_option(
                session, title, year, page_url, option
            )
            if source is None:
                continue
            if source["url"] in seen:
                continue
            seen.add(source["url"])
            sources.append(source)
        if sources:
            break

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
