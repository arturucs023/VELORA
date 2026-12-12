"""DescargasDD: foro XenForo con películas y series en Castellano.

``descargasdd.info`` expone los enlaces a invitados, sin cookie ni cuenta. Solo
se aceptan hilos con audio castellano y enlaces **1fichier**, **Mega** o
**MediaFire**; los enlaces se validan con AllDebrid antes de mostrarse. Se
descartan los hilos exclusivamente latinos, los archivos comprimidos y, en
series, los enlaces que no corresponden al episodio pedido.
"""

from __future__ import annotations

import copy
import html
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from typing import Any
from urllib.parse import urlsplit

from curl_cffi import requests
from curl_cffi.requests.exceptions import RequestException as CurlRequestException

from ..api import AllDebrid, AllDebridError
from ..config import api_key
from .animeav1 import _match_score, _short_title, normalize

BASE_URL = "https://descargasdd.info"
TIMEOUT = (6, 15)
CACHE_TTL = 300
EMPTY_TTL = 60
MAX_THREADS = 7
MAX_LINKS = 32

THREAD_LINK_RE = re.compile(
    r'href="[^"]*?/threads/([^"/]+)\.(\d+)/?[^"]*"[^>]*>(.*?)</a>',
    re.S | re.I,
)
TITLE_RE = re.compile(r"<title[^>]*>(.*?)</title>", re.S | re.I)
FICHIER_RE = re.compile(
    r"https?://(?:www\.)?1fichier\.com/\?[A-Za-z0-9]{5,32}", re.I
)
MEGA_RE = re.compile(
    r"https?://(?:www\.)?mega\.(?:nz|co\.nz)/(?:file/|#!)[^\s\"'<>\\]+", re.I
)
MEDIAFIRE_RE = re.compile(
    r"https?://(?:www\.)?mediafire\.com/file/[^\s\"'<>\\]+", re.I
)
HOST_LINK_RE = re.compile(
    rf"(?:{FICHIER_RE.pattern})|(?:{MEGA_RE.pattern})|(?:{MEDIAFIRE_RE.pattern})",
    re.I,
)
QUALITY_RE = re.compile(
    r"(?i)(?<!\d)(2160p|1080p|720p|480p|360p|4k|uhd)(?!\d)"
)
SEASON_PATTERNS = (
    re.compile(r"(?i)\bt\s*\.?\s*(\d{1,2})(?!\d)"),
    re.compile(r"(?i)\btemporada\s*(\d{1,2})\b"),
    re.compile(r"(?i)\b(\d{1,2})\s*[ªa]?\s*temporada\b"),
    re.compile(r"(?i)\bs\s*(\d{1,2})(?!\d)"),
)
EPISODE_PATTERNS = (
    re.compile(r"(?i)\bs\s*(\d{1,2})\s*e\s*(\d{1,3})\b"),
    re.compile(r"(?i)\b(\d{1,2})\s*x\s*(\d{1,3})\b"),
    re.compile(r"(?i)\bt\s*(\d{1,2})\s*e\s*(\d{1,3})\b"),
    re.compile(r"(?i)\bcap(?:[ií]tulo)?\s*(\d{1,3})\b"),
)
FILE_EPISODE_PATTERNS = (
    (re.compile(r"(?i)\bs\s*(\d{1,2})\s*e\s*(\d{1,3})\b"), True),
    (re.compile(r"(?i)\b(\d{1,2})\s*x\s*(\d{1,3})\b"), True),
    (re.compile(r"(?i)\bt\s*(\d{1,2})\s*e\s*(\d{1,3})\b"), True),
    (re.compile(r"(?i)\bcap(?:[ií]tulo)?\s*(\d{1,3})\b"), False),
)

_cache: dict[tuple[Any, ...], tuple[float, list[dict[str, Any]]]] = {}
_cache_lock = threading.RLock()
_search_cache: dict[str, tuple[float, list[dict[str, str]]]] = {}


class DescargasDDError(Exception):
    pass


def _clean(value: str) -> str:
    text = re.sub(r"<[^>]+>", " ", str(value or ""))
    text = html.unescape(text)
    return re.sub(r"\s+", " ", text).strip()


def _session() -> requests.Session:
    session = requests.Session(impersonate="chrome")
    session.headers.update(
        {
            "Accept": (
                "text/html,application/xhtml+xml,application/xml;q=0.9,"
                "image/avif,image/webp,*/*;q=0.8"
            ),
            "Accept-Language": "es-ES,es;q=0.9,en;q=0.6",
        }
    )
    return session


def _get(session: requests.Session, url: str, **kwargs: Any) -> requests.Response:
    try:
        response = session.get(
            url,
            timeout=TIMEOUT,
            allow_redirects=True,
            **kwargs,
        )
    except CurlRequestException as exc:
        raise DescargasDDError(f"DescargasDD no respondió: {exc}") from exc
    if response.status_code in (403, 429, 503):
        raise DescargasDDError(
            "DescargasDD está protegido por Cloudflare; inténtalo de nuevo."
        )
    if response.status_code != 200:
        raise DescargasDDError(
            f"DescargasDD respondió HTTP {response.status_code}"
        )
    return response


def parse_threads(page_html: str) -> list[dict[str, str]]:
    """Extrae hilos de una página de resultados de XenForo, sin duplicados."""

    found: dict[str, dict[str, str]] = {}
    for match in THREAD_LINK_RE.finditer(str(page_html or "")):
        slug, thread_id, raw_title = match.groups()
        if not thread_id:
            continue
        title = _clean(raw_title)
        if not title or len(title) < 4:
            continue
        if title.casefold() in (
            "ir al último mensaje",
            "last post",
            "ver el último mensaje",
        ):
            continue
        url = f"{BASE_URL}/threads/{slug}.{thread_id}/"
        previous = found.get(thread_id)
        if previous is None or len(title) > len(previous["title"]):
            found[thread_id] = {"id": thread_id, "url": url, "title": title}
    return list(found.values())


def parse_host_links(page_html: str) -> list[str]:
    text = html.unescape(str(page_html or "")).replace("\\/", "/")
    links: list[str] = []
    seen: set[str] = set()
    for match in HOST_LINK_RE.finditer(text):
        link = match.group(0).rstrip(".,;)]}")
        if not link or link in seen:
            continue
        seen.add(link)
        links.append(link)
    return links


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

    response = _get(
        session,
        BASE_URL + "/search/search",
        params={"keywords": query, "o": "date"},
    )
    results = parse_threads(response.text)

    with _cache_lock:
        _search_cache[key] = (
            now + (CACHE_TTL if results else EMPTY_TTL),
            copy.deepcopy(results),
        )
    return results


def _spanish_title(title: str) -> bool:
    text = f" {normalize(title)} "
    has_castilian = bool(
        re.search(r"\b(castellano|cast|cas|dual|multi|espanol|esp)\b", text)
    )
    if "latino" in text:
        return bool(re.search(r"\b(castellano|cast|cas|dual|multi)\b", text))
    return has_castilian


def _spanish_filename(filename: str) -> bool:
    """Descarta archivos marcados explícitamente como solo latino."""

    text = f" {normalize(filename)} "
    if not re.search(r"\b(lat|latino|latina|lc|latam|latinoamerica)\b", text):
        return True
    return bool(re.search(r"\b(castellano|cast|cas)\b", text))


def _post_text(page_html: str) -> str:
    """Devuelve el texto del primer post, conservando saltos de línea."""

    text = str(page_html or "")
    starts = list(re.finditer(r'<div class="bbWrapper">', text, re.I))
    if not starts:
        return ""
    start = starts[0].start()
    end = starts[1].start() if len(starts) > 1 else text.find("</article>", start)
    if end < 0:
        end = len(text)
    raw = text[start:end]
    raw = re.sub(
        r"<(script|style)[^>]*>.*?</\1>", " ", raw, flags=re.S | re.I
    )
    raw = re.sub(
        r"<br\s*/?>|</p>|</div>|</li>|</tr>", "\n", raw, flags=re.I
    )
    raw = re.sub(r"<[^>]+>", " ", raw)
    raw = html.unescape(raw)
    raw = re.sub(
        r"\\u([0-9a-fA-F]{4})",
        lambda match: chr(int(match.group(1), 16)),
        raw,
    )
    raw = raw.replace("\\n", "\n").replace("\\/", "/")
    return re.sub(r"[ \t]+", " ", raw)


def _audio_flags(page_html: str) -> tuple[bool, bool]:
    """Detecta pistas de audio castellano y latino en el post."""

    lines = _post_text(page_html).splitlines()
    audio = " ".join(
        line
        for line in lines
        if re.search(r"(?i)\b(audio|idioma|pista|language)\b", line)
    )
    audio = normalize(audio)
    castellano = bool(
        re.search(
            r"castellano|\bcast\b|cast\.|espanol de espana|"
            r"spanish \(spain\)|\bspa\b",
            audio,
        )
    )
    latino = bool(
        re.search(r"latino|latina|latin american|espanol latino|\blat\b", audio)
    )
    return castellano, latino


def _thread_is_castilian(page_html: str, title: str) -> bool:
    """Descarta hilos del Videoclub Latino y pistas latinas declaradas."""

    breadcrumb = ""
    match = re.search(
        r'<ul class="p-breadcrumbs[^"]*".*?</ul>', page_html, re.S | re.I
    )
    if match:
        breadcrumb = normalize(_clean(match.group(0)))
    forum_castilian = (
        "videoclub castellano" in breadcrumb
        or "espanol castellano" in breadcrumb
    )
    forum_latino = "videoclub latino" in breadcrumb or "espanol latino" in breadcrumb
    if forum_latino:
        return False

    normalized = normalize(title)
    if re.search(
        r"\b(lat|latino|latina|latin|lc|latam|latinoamerica)\b", normalized
    ):
        # Un título Lat-Cas-Ing o Latino no garantiza pista castellana, aunque
        # el hilo esté en el Videoclub Castellano. Mejor no mostrarlo como ESP.
        return False

    castellano, latino = _audio_flags(page_html)
    if latino:
        return False
    if castellano or forum_castilian:
        return True

    if re.search(r"\b(castellano|cast|cas)\b", normalized):
        return True
    return False


def _season_ok(title: str, season: int) -> bool:
    text = normalize(title)
    season = int(season)
    found = False
    for pattern in SEASON_PATTERNS:
        for match in pattern.finditer(text):
            found = True
            try:
                number = int(match.group(1))
            except (TypeError, ValueError):
                continue
            if number != season:
                return False
    if season > 1 and not found:
        return False
    return True


def _episode_hint(title: str, season: int, episode: int) -> bool:
    text = normalize(title)
    for pattern in EPISODE_PATTERNS:
        for match in pattern.finditer(text):
            groups = match.groups()
            if len(groups) == 2:
                try:
                    if int(groups[0]) == int(season) and int(groups[1]) == int(episode):
                        return True
                except (TypeError, ValueError):
                    continue
            elif len(groups) == 1:
                try:
                    if int(groups[0]) == int(episode):
                        return True
                except (TypeError, ValueError):
                    continue
    return False


def _file_episode(filename: str) -> tuple[int | None, int] | None:
    text = normalize(filename)
    for pattern, has_season in FILE_EPISODE_PATTERNS:
        match = pattern.search(text)
        if not match:
            continue
        groups = match.groups()
        try:
            if has_season:
                return int(groups[0]), int(groups[1])
            return None, int(groups[0])
        except (TypeError, ValueError):
            continue
    return None


def _episode_ok(
    filename: str, thread_title: str, season: int, episode: int
) -> bool:
    hint = _file_episode(filename)
    if hint is not None:
        found_season, found_episode = hint
        if found_episode != int(episode):
            return False
        if found_season is not None and found_season != int(season):
            return False
        return True
    return _episode_hint(thread_title, season, episode)


def _select_threads(
    threads: list[dict[str, str]],
    *,
    title: str,
    original_title: str,
    alt_titles: list[str],
    year: str,
    kind: str,
    season: int,
    episode: int,
) -> list[dict[str, str]]:
    ranked: list[tuple[float, dict[str, str]]] = []
    for item in threads:
        text = item.get("title") or ""
        if not _spanish_title(text):
            continue
        if kind == "series":
            if not _season_ok(text, season):
                continue
            episode_match = _episode_hint(text, season, episode)
        else:
            episode_match = False
        score = _match_score(title, original_title, text, item.get("url", ""))
        normalized = normalize(text)
        if year and year in text:
            score += 0.05
        if "1fichier" in normalized:
            score += 0.04
        if re.search(r"\bvs\b", normalized) and not any(
            host in normalized for host in ("1fichier", "mega", "mediafire", "transfer")
        ):
            score -= 0.05
        if kind == "series" and episode_match:
            score += 0.08
        if score < 0.45:
            continue
        ranked.append((score, item))
    ranked.sort(key=lambda pair: pair[0], reverse=True)
    return [item for _score, item in ranked[:MAX_THREADS]]


def _quality(value: str) -> tuple[str, int]:
    lowered = str(value or "").casefold()
    match = QUALITY_RE.search(lowered)
    if not match:
        return "", 0
    label = match.group(1).lower()
    if label in ("4k", "uhd"):
        label = "2160p"
    return label, {
        "2160p": 4,
        "1080p": 3,
        "720p": 2,
        "480p": 1,
        "360p": 0,
    }.get(label, 0)


def _source(
    info: dict[str, Any],
    *,
    thread_title: str,
    thread_url: str,
    fallback_title: str,
    index: int,
) -> dict[str, Any] | None:
    link = str(info.get("link") or "").strip()
    if not link.startswith("http"):
        return None
    lowered = link.casefold()
    if "1fichier.com" in lowered:
        provider = "1fichier"
    elif "mega.nz" in lowered or "mega.co.nz" in lowered:
        provider = "MEGA"
    elif "mediafire.com" in lowered:
        provider = "MediaFire"
    else:
        return None
    filename = str(info.get("filename") or "").strip()
    if filename.casefold().endswith((".rar", ".zip", ".7z", ".r00", ".r01")):
        return None
    quality, rank = _quality(f"{filename} {thread_title}")
    title = thread_title or fallback_title
    if not filename:
        filename = f"{fallback_title} [{index}].mkv"
    try:
        size = int(info.get("size") or 0)
    except (TypeError, ValueError):
        size = 0
    return {
        "addon": "DescargasDD",
        "name": f"DescargasDD · {provider}",
        "title": title,
        "description": f"Castellano de España [ESP] · {provider} · DDL sin cuenta",
        "filename": filename,
        "quality": quality,
        "quality_rank": rank,
        "size": size,
        "seeders": None,
        "provider": provider,
        "spanish": True,
        "english": False,
        "language": "es",
        "language_label": "ESP",
        "url": link,
        "direct": False,
        "downloadable": True,
        "kind": "link",
        "source_page": thread_url,
    }


def _validate_links(links: list[str]) -> list[dict[str, Any]]:
    links = [str(link or "").strip() for link in links if str(link or "").strip()]
    if not links:
        return []
    key = api_key()
    if not key:
        raise DescargasDDError("DescargasDD requiere la API key de AllDebrid")
    try:
        infos = AllDebrid(key).link_infos(links)
    except AllDebridError as exc:
        raise DescargasDDError(
            f"AllDebrid no pudo validar los enlaces: {exc}"
        ) from exc
    return [
        item
        for item in infos
        if isinstance(item, dict) and not item.get("error")
    ]


def _link_key(url: str) -> tuple[str, str, str, str]:
    try:
        parts = urlsplit(str(url or "").strip())
    except ValueError:
        return ("", "", "", "")
    host = parts.netloc.casefold().removeprefix("www.")
    return (host, parts.path.rstrip("/"), parts.query, parts.fragment)


def _fetch_thread(thread: dict[str, str]) -> tuple[dict[str, str], str]:
    session = _session()
    try:
        return thread, _get(session, thread["url"]).text
    except DescargasDDError:
        return thread, ""


def _collect_entries(
    _session: requests.Session, threads: list[dict[str, str]]
) -> list[dict[str, Any]]:
    if not threads:
        return []
    pages: list[tuple[dict[str, str], str]] = []
    with ThreadPoolExecutor(max_workers=min(4, len(threads))) as pool:
        futures = [pool.submit(_fetch_thread, thread) for thread in threads]
        for future in futures:
            pages.append(future.result())

    parsed: list[tuple[dict[str, str], list[str], list[str]]] = []
    for thread, page_html in pages:
        if not page_html:
            continue
        title_match = TITLE_RE.search(page_html)
        page_title = _clean(title_match.group(1)) if title_match else ""
        page_title = re.sub(
            r"\s*-\s*DescargasDD\s*$", "", page_title, flags=re.I
        ).strip()
        thread = dict(thread)
        if page_title:
            thread["title"] = page_title
        if not _thread_is_castilian(page_html, thread["title"]):
            continue
        links = parse_host_links(page_html)
        fichier = [link for link in links if "1fichier.com" in link.casefold()]
        other = [link for link in links if "1fichier.com" not in link.casefold()]
        parsed.append((thread, fichier, other))

    entries: list[dict[str, Any]] = []
    seen: set[str] = set()

    def add(thread: dict[str, str], link: str) -> bool:
        if link in seen:
            return False
        seen.add(link)
        entries.append({"link": link, "thread": thread})
        return len(entries) >= MAX_LINKS

    # Los 1fichier van primero: el usuario los prefiere y así no los tapan
    # las partes RAR de MediaFire/Mega de otros hilos.
    for thread, fichier, _other in parsed:
        for link in fichier:
            if add(thread, link):
                return entries
    for thread, _fichier, other in parsed:
        for link in other:
            lowered = link.casefold()
            if "mediafire.com" in lowered and re.search(
                r"\.(?:rar|zip|7z)(?:/|$)", lowered
            ):
                continue
            if add(thread, link):
                return entries
    return entries


def sources_for(
    title: str,
    original_title: str = "",
    alt_titles: list[str] | None = None,
    year: str = "",
    kind: str = "movie",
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
    queries = [title, _short_title(title), original_title, normalize(title)]
    queries.extend(alt_titles[:2])
    if kind == "series" and season_number > 1:
        queries.extend(
            [
                f"{title} T{season_number}",
                f"{title} Temporada {season_number}",
            ]
        )
    seen_queries: set[str] = set()
    threads_by_id: dict[str, dict[str, str]] = {}
    search_ok = False
    last_error: DescargasDDError | None = None
    for query in queries:
        query = str(query or "").strip()
        query_key = query.casefold()
        if len(query) < 2 or query_key in seen_queries:
            continue
        seen_queries.add(query_key)
        try:
            found = _search(session, query)
            search_ok = True
        except DescargasDDError as exc:
            last_error = exc
            continue
        for item in found:
            threads_by_id.setdefault(item["id"], item)
        if len(threads_by_id) >= 16:
            break

    if not threads_by_id and last_error is not None and not search_ok:
        raise last_error

    selected = _select_threads(
        list(threads_by_id.values()),
        title=title,
        original_title=original_title,
        alt_titles=alt_titles,
        year=year,
        kind=kind,
        season=season_number,
        episode=episode_number,
    )

    sources: list[dict[str, Any]] = []
    if selected:
        entries = _collect_entries(session, selected)
        if entries:
            infos = _validate_links([item["link"] for item in entries])
            by_link = {_link_key(item["link"]): item for item in entries}
            seen_urls: set[str] = set()
            for index, info in enumerate(infos, 1):
                entry = by_link.get(_link_key(str(info.get("link") or "")))
                if entry is None and len(infos) == len(entries):
                    entry = entries[index - 1]
                if entry is None:
                    continue
                filename = str(info.get("filename") or "")
                if not _spanish_filename(filename):
                    continue
                if kind == "series" and not _episode_ok(
                    filename,
                    entry["thread"]["title"],
                    season_number,
                    episode_number,
                ):
                    continue
                source = _source(
                    info,
                    thread_title=entry["thread"]["title"],
                    thread_url=entry["thread"]["url"],
                    fallback_title=title,
                    index=index,
                )
                if source is None or source["url"] in seen_urls:
                    continue
                seen_urls.add(source["url"])
                sources.append(source)

    sources.sort(key=lambda item: item.get("quality_rank", 0), reverse=True)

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
