"""Fuentes de Cine Libre Online servidas desde YouTube.

Cine Libre Online es un blog de Blogger de cine clásico en dominio público.
Cada ficha enlaza a uno o varios vídeos de YouTube; yt-dlp obtiene las pistas
HLS de vídeo y audio y la app sirve un master HLS sintético con el audio como
pista separada, que es la única forma de reproducir YouTube en VLC sin ffmpeg.

Solo se aceptan audios en español o inglés. Los enlaces marcados como latino,
VOSE o versión original en otro idioma se descartan. Las fichas con varias
partes devuelven una fuente por parte.
"""

from __future__ import annotations

import copy
import html
import re
import threading
import time
import unicodedata
from typing import Any
from urllib.parse import parse_qs, urlparse

import requests
import yt_dlp
from curl_cffi import requests as curl_requests
from yt_dlp.utils import DownloadError

BASE_URL = "https://www.cinelibreonline.com"
USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/137.0.0.0 Safari/537.36"
)
TIMEOUT = (6, 25)
CACHE_TTL = 300
EMPTY_TTL = 60
STREAM_TTL = 90 * 60
MAX_VIDEOS = 4

POST_URL_RE = re.compile(
    r"^https://www\.cinelibreonline\.com/\d{4}/\d{2}/[^?#]+\.html$", re.I
)
YEAR_RE = re.compile(r"\(\s*(\d{4})\s*\)")
VIDEO_ID_RE = re.compile(r"^[A-Za-z0-9_-]{11}$")
TITLE_TAG_RE = re.compile(r"<title[^>]*>(.*?)</title>", re.S | re.I)
ANCHOR_RE = re.compile(r"<a\b[^>]*\bhref=[\"']([^\"']+)[\"'][^>]*>(.*?)</a>", re.S | re.I)
IFRAME_RE = re.compile(r"<iframe\b[^>]*\bsrc=[\"']([^\"']+)[\"'][^>]*>", re.S | re.I)
POST_BODY_RE = re.compile(
    r"<div[^>]+class=[\"'][^\"']*post-body[^\"']*[\"'][^>]*>", re.I
)
POST_FOOTER_RE = re.compile(
    r"<div[^>]+class=[\"'][^\"']*post-footer[^\"']*[\"']", re.I
)
PART_RE = re.compile(r"(?:parte|part)\s*(\d+)", re.I)
PART_SUFFIX_RE = re.compile(r"(\d+)\s*(?:a|ª)?\s*parte", re.I)

_cache: dict[tuple[Any, ...], tuple[float, list[dict[str, Any]]]] = {}
_search_cache: dict[str, tuple[float, list[dict[str, str]]]] = {}
_stream_cache: dict[tuple[str, str], tuple[float, dict[str, Any]]] = {}
_cache_lock = threading.RLock()


class CineLibreError(Exception):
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


def _session() -> curl_requests.Session:
    session = curl_requests.Session(impersonate="chrome")
    session.headers.update(
        {
            "User-Agent": USER_AGENT,
            "Accept": "text/html,application/xhtml+xml,application/json",
            "Accept-Language": "es-ES,es;q=0.9,en;q=0.6",
        }
    )
    return session


def _get(
    session: curl_requests.Session | requests.Session,
    url: str,
    *,
    params: dict[str, Any] | None = None,
    json_response: bool = False,
) -> Any:
    try:
        response = session.get(url, params=params, timeout=TIMEOUT)
    except Exception as exc:  # noqa: BLE001 - curl_cffi y requests usan bases distintas
        raise CineLibreError(f"Cine Libre Online no respondió: {exc}") from exc
    if response.status_code != 200:
        raise CineLibreError(
            f"Cine Libre Online respondió HTTP {response.status_code}"
        )
    if json_response:
        try:
            return response.json()
        except ValueError as exc:
            raise CineLibreError("La búsqueda de Cine Libre Online no es válida") from exc
    return response.text


def parse_feed(payload: Any) -> list[dict[str, str]]:
    """Extrae las entradas del feed JSON de Blogger."""

    feed = payload.get("feed") if isinstance(payload, dict) else None
    entries = feed.get("entry") if isinstance(feed, dict) else None
    if isinstance(entries, dict):
        entries = [entries]
    if not isinstance(entries, list):
        return []

    results: list[dict[str, str]] = []
    seen: set[str] = set()
    for entry in entries:
        if not isinstance(entry, dict):
            continue
        title = ""
        title_node = entry.get("title")
        if isinstance(title_node, dict):
            title = str(title_node.get("$t") or "")
        title = _clean(title)
        links = entry.get("link")
        if isinstance(links, dict):
            links = [links]
        if not isinstance(links, list):
            continue
        url = ""
        for link in links:
            if not isinstance(link, dict):
                continue
            if str(link.get("rel") or "") != "alternate":
                continue
            href = html.unescape(str(link.get("href") or "")).strip()
            if not href:
                continue
            parsed = urlparse(href)
            host = parsed.netloc.lower()
            if host == "cinelibreonline.com" or host.endswith(".cinelibreonline.com"):
                url = f"https://www.cinelibreonline.com{parsed.path}"
                break
        if not title or not url or url in seen or not POST_URL_RE.match(url):
            continue
        seen.add(url)
        results.append({"url": url, "title": title})
    return results


def _score(title: str, year: str, candidate: str) -> float:
    candidate_norm = normalize(YEAR_RE.sub(" ", str(candidate or "")))
    if not candidate_norm:
        return -1.0
    wanted = normalize(title)
    if not wanted:
        return -1.0

    if wanted == candidate_norm:
        score = 1.0
    elif wanted in candidate_norm or candidate_norm in wanted:
        score = 0.82
    else:
        wanted_words = set(wanted.split())
        candidate_words = set(candidate_norm.split())
        if not wanted_words or not candidate_words:
            return -1.0
        score = len(wanted_words & candidate_words) / max(
            len(wanted_words), len(candidate_words)
        )

    match = YEAR_RE.search(str(candidate or ""))
    if year:
        if match:
            try:
                difference = abs(int(match.group(1)) - int(year))
            except ValueError:
                difference = 99
            if difference == 0:
                score += 0.12
            elif difference <= 5 and score >= 0.99:
                # El sitio suele usar el año de estreno internacional; se
                # toleran pequeñas diferencias solo cuando el título es exacto.
                score -= 0.03 * difference
            else:
                return -1.0
        else:
            score -= 0.08
    return score


def _search(session: curl_requests.Session, query: str) -> list[dict[str, str]]:
    query = str(query or "").strip()
    if len(query) < 2:
        return []
    key = normalize(query)
    now = time.time()
    with _cache_lock:
        cached = _search_cache.get(key)
        if cached and cached[0] > now:
            return copy.deepcopy(cached[1])

    payload = _get(
        session,
        f"{BASE_URL}/feeds/posts/default",
        params={"q": query, "alt": "json", "max-results": 12},
        json_response=True,
    )
    results = parse_feed(payload)
    with _cache_lock:
        _search_cache[key] = (
            now + (600 if results else 120),
            copy.deepcopy(results),
        )
        if len(_search_cache) > 300:
            for cache_key, (expiry, _value) in list(_search_cache.items()):
                if expiry <= now:
                    _search_cache.pop(cache_key, None)
    return results


def _select_post(
    session: curl_requests.Session,
    title: str,
    original_title: str,
    alt_titles: list[str],
    year: str,
) -> dict[str, str] | None:
    variants: list[str] = []
    for value in (title, original_title, *alt_titles):
        value = str(value or "").strip()
        if value and normalize(value) not in {normalize(item) for item in variants}:
            variants.append(value)

    best: dict[str, str] | None = None
    best_score = 0.0
    for variant in variants[:3]:
        for entry in _search(session, variant):
            score = _score(variant, year, entry["title"])
            if score > best_score:
                best = entry
                best_score = score
        if best_score >= 0.92:
            break
    if best is None or best_score < 0.74:
        return None
    return best


def _page_title(page_html: str) -> str:
    match = TITLE_TAG_RE.search(page_html)
    if not match:
        return ""
    title = _clean(match.group(1))
    return re.sub(r"^Cine Libre Online\s*:\s*", "", title, flags=re.I)


def _post_body(page_html: str) -> str:
    match = POST_BODY_RE.search(page_html)
    if not match:
        return page_html
    rest = page_html[match.end() :]
    end = POST_FOOTER_RE.search(rest)
    return rest[: end.start()] if end else rest


def _video_id(url: str) -> str:
    try:
        parsed = urlparse(html.unescape(url))
    except ValueError:
        return ""
    host = parsed.netloc.lower().removeprefix("www.").removeprefix("m.")
    video_id = ""
    if host == "youtu.be":
        video_id = parsed.path.strip("/").split("/", 1)[0]
    elif host in ("youtube.com", "youtube-nocookie.com"):
        if parsed.path == "/watch":
            video_id = (parse_qs(parsed.query).get("v") or [""])[0]
        elif parsed.path.startswith(("/embed/", "/shorts/", "/v/")):
            parts = parsed.path.strip("/").split("/")
            video_id = parts[1] if len(parts) > 1 else ""
    return video_id if VIDEO_ID_RE.fullmatch(video_id) else ""


def _context_language(context: str) -> str | None:
    text = normalize(context)
    if "latino" in text:
        return None
    if (
        "version original en espanol" in text
        or "version en espanol" in text
        or "audio en espanol" in text
        or "pelicula en espanol" in text
        or "castellano" in text
    ):
        return "es"
    if (
        "version original en ingles" in text
        or "audio en ingles" in text
        or ("subtitulos" in text and "ingles" in text)
        or "pelicula en ingles" in text
    ):
        return "en"
    return None


def _part(context: str) -> int | None:
    text = normalize(context)
    for pattern in (PART_RE, PART_SUFFIX_RE):
        match = pattern.search(text)
        if match:
            value = int(match.group(1))
            if 1 <= value <= 20:
                return value
    return None


def _tail(body: str, start: int) -> str:
    rest = body[start:]
    stop = re.search(r"</div>|<a\b", rest, re.I)
    return rest[: stop.start()] if stop else rest[:320]


def youtube_candidates(page_html: str) -> list[dict[str, Any]]:
    """Devuelve los vídeos del cuerpo de la ficha con su contexto de idioma."""

    body = _post_body(page_html)
    found: dict[str, dict[str, Any]] = {}

    def add(url: str, text: str, start: int) -> None:
        video_id = _video_id(url)
        if not video_id:
            return
        context = _clean(text + " " + _tail(body, start))
        item = found.setdefault(
            video_id, {"video_id": video_id, "contexts": [], "part": None}
        )
        if context:
            item["contexts"].append(context)
        part = _part(context)
        if part and not item["part"]:
            item["part"] = part

    for match in ANCHOR_RE.finditer(body):
        add(match.group(1), _clean(match.group(2)), match.end())
    for match in IFRAME_RE.finditer(body):
        add(match.group(1), "", match.end())

    candidates: list[dict[str, Any]] = []
    for item in found.values():
        context = " ".join(item["contexts"])
        candidates.append(
            {
                "video_id": item["video_id"],
                "context": context,
                "language": _context_language(context),
                "part": item["part"],
            }
        )
    return candidates


def _audio_language(format_info: dict[str, Any]) -> str | None:
    language = str(format_info.get("language") or "").casefold()
    note = normalize(str(format_info.get("format_note") or ""))
    if language.startswith("es") or "espanol" in note or "spanish" in note:
        return "es"
    if language.startswith("en") or "ingles" in note or "english" in note:
        return "en"
    return None


def select_formats(
    info: dict[str, Any], preferred: str | None = None
) -> dict[str, Any]:
    """Elige la mejor pista HLS de vídeo y una de audio en es/en."""

    formats = info.get("formats") if isinstance(info, dict) else None
    if not isinstance(formats, list):
        raise CineLibreError("YouTube no devolvió formatos")

    hls = [
        item
        for item in formats
        if isinstance(item, dict)
        and str(item.get("protocol") or "") in ("m3u8_native", "m3u8")
        and str(item.get("url") or "").startswith("https://")
    ]
    videos = [
        item
        for item in hls
        if item.get("height")
        and str(item.get("vcodec") or "") not in ("", "none")
    ]
    audios = [
        item
        for item in hls
        if not item.get("height")
        and str(item.get("vcodec") or "") in ("", "none")
    ]
    if not videos:
        raise CineLibreError("YouTube no ofrece vídeo HLS")
    if not audios:
        raise CineLibreError("YouTube no ofrece audio HLS")

    videos.sort(
        key=lambda item: (
            int(item.get("height") or 0),
            1 if str(item.get("vcodec") or "").startswith("avc") else 0,
            float(item.get("tbr") or 0),
        ),
        reverse=True,
    )
    video = videos[0]

    explicit = [(item, _audio_language(item)) for item in audios]
    unknown = [item for item, language in explicit if language is None]
    if preferred in ("es", "en"):
        matching = [item for item, language in explicit if language == preferred]
        if matching:
            language = preferred
        elif unknown and not any(language for _item, language in explicit):
            matching = unknown
            language = preferred
        else:
            raise CineLibreError(
                f"YouTube no ofrece audio en {'español' if preferred == 'es' else 'inglés'}"
            )
    else:
        matching = [
            item
            for item, language in explicit
            if language in ("es", "en")
        ]
        if not matching:
            if not unknown:
                raise CineLibreError("YouTube no ofrece audio en español o inglés")
            matching = unknown
            language = "es"
        else:
            language = ""

    matching.sort(
        key=lambda item: (
            int(item.get("language_preference") or 0),
            1 if "high" in normalize(str(item.get("format_note") or "")) else 0,
            str(item.get("format_id") or ""),
        ),
        reverse=True,
    )
    audio = matching[0]
    if not language:
        language = _audio_language(audio) or "es"

    return {
        "video": video,
        "audio": audio,
        "language": language,
        "height": int(video.get("height") or 0),
        "width": int(video.get("width") or 0),
        "bandwidth": int(float(video.get("tbr") or 0) * 1000) + 192000,
    }


def _probe(url: str, headers: dict[str, str]) -> bool:
    try:
        response = requests.get(
            url,
            headers={**headers, "Range": "bytes=0-4095"},
            stream=True,
            timeout=(6, 15),
        )
    except requests.RequestException:
        return False
    try:
        if response.status_code not in (200, 206):
            return False
        first = next(response.iter_content(4096), b"")
        return first.lstrip().startswith(b"#EXTM3U")
    except requests.RequestException:
        return False
    finally:
        response.close()


def _clean_headers(value: Any) -> dict[str, str]:
    if not isinstance(value, dict):
        return {}
    return {
        str(key): str(item)
        for key, item in value.items()
        if key and isinstance(item, (str, int, float))
    }


def stream_info(video_id: str, preferred: str | None = None) -> dict[str, Any]:
    """Extrae y valida las pistas HLS de un vídeo de YouTube."""

    video_id = str(video_id or "").strip()
    if not VIDEO_ID_RE.fullmatch(video_id):
        raise CineLibreError("Identificador de YouTube no válido")
    preferred = preferred if preferred in ("es", "en") else None
    key = (video_id, preferred or "auto")
    now = time.time()
    with _cache_lock:
        cached = _stream_cache.get(key)
        if cached and cached[0] > now:
            return copy.deepcopy(cached[1])

    options = {
        "quiet": True,
        "no_warnings": True,
        "skip_download": True,
        "noplaylist": True,
        "socket_timeout": 20,
    }
    try:
        with yt_dlp.YoutubeDL(options) as ydl:
            info = ydl.extract_info(f"https://youtu.be/{video_id}", download=False)
    except DownloadError as exc:
        raise CineLibreError(f"YouTube no pudo resolver el vídeo: {exc}") from exc
    except Exception as exc:  # noqa: BLE001 - yt-dlp lanza errores variados
        raise CineLibreError(f"YouTube no pudo resolver el vídeo: {exc}") from exc

    if not isinstance(info, dict):
        raise CineLibreError("YouTube no devolvió información del vídeo")
    selected = select_formats(info, preferred)
    video = selected["video"]
    audio = selected["audio"]
    video_headers = _clean_headers(video.get("http_headers"))
    audio_headers = _clean_headers(audio.get("http_headers"))
    if not _probe(str(video["url"]), video_headers):
        raise CineLibreError("El vídeo HLS de YouTube no responde")
    if not _probe(str(audio["url"]), audio_headers):
        raise CineLibreError("El audio HLS de YouTube no responde")

    result = {
        "video_url": str(video["url"]),
        "video_headers": video_headers,
        "audio_url": str(audio["url"]),
        "audio_headers": audio_headers,
        "language": selected["language"],
        "width": selected["width"],
        "height": selected["height"],
        "bandwidth": selected["bandwidth"],
        "title": str(info.get("title") or ""),
        "duration": info.get("duration"),
    }
    with _cache_lock:
        _stream_cache[key] = (now + STREAM_TTL, copy.deepcopy(result))
        if len(_stream_cache) > 200:
            for cache_key, (expiry, _value) in list(_stream_cache.items()):
                if expiry <= now:
                    _stream_cache.pop(cache_key, None)
    return result


def master_playlist(
    video_uri: str,
    audio_uri: str,
    *,
    width: int,
    height: int,
    bandwidth: int,
    language: str,
) -> str:
    """Construye un master HLS con vídeo y audio de YouTube separados."""

    label = "Español" if language == "es" else "English"
    code = "es" if language == "es" else "en"
    stream_inf = f"BANDWIDTH={max(int(bandwidth or 0), 1)},AUDIO=\"aud\""
    if width and height:
        stream_inf += f",RESOLUTION={int(width)}x{int(height)}"
    return (
        "#EXTM3U\n"
        "#EXT-X-VERSION:3\n"
        f'#EXT-X-MEDIA:TYPE=AUDIO,GROUP-ID="aud",NAME="{label}",'
        f'LANGUAGE="{code}",DEFAULT=YES,AUTOSELECT=YES,URI="{audio_uri}"\n'
        f"#EXT-X-STREAM-INF:{stream_inf}\n"
        f"{video_uri}\n"
    )


def _quality(height: int) -> tuple[str, int]:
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


def _source(
    *,
    title: str,
    year: str,
    part: int | None,
    video_id: str,
    language: str,
    height: int,
    page_url: str,
) -> dict[str, Any]:
    label = "ESP" if language == "es" else "ENG"
    language_name = "Español" if language == "es" else "English"
    quality, rank = _quality(height)
    display = f"{title} ({year})" if year else title
    if part:
        display += f" · Parte {part}"
    filename = f"{display} [{label}].m3u8"
    return {
        "addon": "CineLibre",
        "name": "CineLibre · YouTube" + (f" · Parte {part}" if part else ""),
        "title": display,
        "description": f"Online · {language_name} [{label}] · YouTube · HLS",
        "filename": filename,
        "quality": quality,
        "quality_rank": rank,
        "size": 0,
        "seeders": None,
        "provider": "YouTube",
        "spanish": language == "es",
        "english": language == "en",
        "language": language,
        "language_label": label,
        "url": f"/api/cinelibre/hls/{video_id}?lang={language}",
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
    kind: str = "movie",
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
            return copy.deepcopy(cached[1])

    session = _session()
    selected = _select_post(session, title, original_title, alt_titles, year)
    sources: list[dict[str, Any]] = []
    if selected is not None:
        page_url = selected["url"]
        page_html = _get(session, page_url)
        candidates = youtube_candidates(page_html)
        produced: set[tuple[str, int]] = set()
        for candidate in candidates[:MAX_VIDEOS]:
            preferred = candidate.get("language")
            if preferred not in ("es", "en"):
                preferred = None
            try:
                info = stream_info(candidate["video_id"], preferred)
            except CineLibreError:
                continue
            language = str(info.get("language") or "")
            if language not in ("es", "en"):
                continue
            part = candidate.get("part")
            part_key = int(part or 0)
            key_source = (language, part_key)
            if key_source in produced:
                continue
            produced.add(key_source)
            sources.append(
                _source(
                    title=title,
                    year=year,
                    part=part,
                    video_id=candidate["video_id"],
                    language=language,
                    height=int(info.get("height") or 0),
                    page_url=page_url,
                )
            )

    sources.sort(key=lambda item: 0 if item.get("language") == "es" else 1)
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
