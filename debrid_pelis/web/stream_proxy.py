"""Proxy local para streams directos (HLS/MP4) de addons.

Los addons de streaming devuelven URLs que VLC no siempre puede abrir por TLS,
Referer o User-Agent. El proxy registra la URL y sus cabeceras, sirve el vídeo
desde 127.0.0.1 y reescribe los manifiestos HLS para que todos sus segmentos
pasen también por la app.
"""

from __future__ import annotations

import base64
import hashlib
import json
import re
import threading
import time
from dataclasses import dataclass
from typing import Any
from urllib.parse import urljoin, urlparse

import requests
from curl_cffi.requests.exceptions import RequestException as CurlRequestException
from flask import Response, request, stream_with_context, url_for

from .fastream import is_fastream, session as fastream_session


MAX_PLAYLIST_BYTES = 8 * 1024 * 1024
ENTRY_TTL = 2 * 3600
PLAYLIST_TYPE = "application/vnd.apple.mpegurl"
USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)


class StreamProxyError(Exception):
    pass


@dataclass
class StreamEntry:
    url: str
    headers: dict[str, str]
    created: float


_entries: dict[str, StreamEntry] = {}
_lock = threading.RLock()


def _clean_headers(headers: Any) -> dict[str, str]:
    if not isinstance(headers, dict):
        return {}
    result: dict[str, str] = {}
    for key, value in headers.items():
        name = str(key or "").strip()
        if not name or name.lower() in ("host", "content-length", "range"):
            continue
        if isinstance(value, (str, int, float)):
            result[name] = str(value)
    return result


def _token_for(url: str, headers: dict[str, str]) -> str:
    payload = json.dumps([url, sorted(headers.items())], ensure_ascii=False)
    digest = hashlib.sha256(payload.encode("utf-8")).digest()
    return base64.urlsafe_b64encode(digest).decode("ascii").rstrip("=")[:40]


def register(url: str, headers: Any = None) -> str:
    url = str(url or "").strip()
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        raise StreamProxyError("URL de streaming no válida")
    clean = _clean_headers(headers)
    token = _token_for(url, clean)
    now = time.time()
    with _lock:
        _entries[token] = StreamEntry(url, clean, now)
        if len(_entries) > 2000:
            for key, entry in list(_entries.items()):
                if now - entry.created > ENTRY_TTL:
                    _entries.pop(key, None)
    return token


def _entry(token: str) -> StreamEntry:
    now = time.time()
    with _lock:
        entry = _entries.get(token)
        if entry is None:
            raise StreamProxyError("Stream no encontrado o caducado")
        if now - entry.created > ENTRY_TTL:
            _entries.pop(token, None)
            raise StreamProxyError("Stream caducado")
        return entry


def local_url(url: str, headers: Any = None) -> str:
    return url_for("api_stream_proxy", token=register(url, headers))


def _upstream_headers(entry: StreamEntry) -> dict[str, str]:
    headers = dict(entry.headers)
    range_header = request.headers.get("Range")
    if range_header:
        headers["Range"] = range_header
    headers.setdefault("Accept", "*/*")
    headers.setdefault("User-Agent", USER_AGENT)
    return headers


def _rewrite_playlist(text: str, base_url: str, headers: dict[str, str]) -> str:
    lines: list[str] = []
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line:
            lines.append("")
            continue
        if line.startswith("#"):
            def replace_uri(match: re.Match[str]) -> str:
                target = urljoin(base_url, match.group(1))
                return f'URI="{local_url(target, headers)}"'

            lines.append(re.sub(r'URI="([^"]+)"', replace_uri, raw_line))
        else:
            lines.append(local_url(urljoin(base_url, line), headers))
    return "\n".join(lines) + "\n"


def proxy_response(token: str) -> Response:
    entry = _entry(token)
    if is_fastream(entry.url):
        try:
            upstream = fastream_session().get(
                entry.url,
                headers=_upstream_headers(entry),
                stream=True,
                allow_redirects=True,
                timeout=(15, 120),
            )
        except CurlRequestException as exc:
            raise StreamProxyError(
                f"No se pudo abrir el stream: {exc}"
            ) from exc
    else:
        try:
            upstream = requests.get(
                entry.url,
                headers=_upstream_headers(entry),
                stream=True,
                allow_redirects=True,
                timeout=(15, 120),
            )
        except requests.RequestException as exc:
            raise StreamProxyError(f"No se pudo abrir el stream: {exc}") from exc

    if upstream.status_code not in (200, 206):
        upstream.close()
        raise StreamProxyError(f"El stream respondió HTTP {upstream.status_code}")

    iterator = upstream.iter_content(256 * 1024)
    try:
        first = next(iterator, b"")
    except (requests.RequestException, CurlRequestException) as exc:
        upstream.close()
        raise StreamProxyError(f"El stream se cortó al empezar: {exc}") from exc
    if not first:
        upstream.close()
        raise StreamProxyError("El stream devolvió una respuesta vacía")

    content_type = upstream.headers.get("Content-Type", "")
    is_playlist = first.lstrip().startswith(b"#EXTM3U") or "mpegurl" in content_type.lower()
    if is_playlist:
        try:
            body = first + b"".join(iterator)
        except (requests.RequestException, CurlRequestException) as exc:
            upstream.close()
            raise StreamProxyError(f"El manifiesto HLS se cortó: {exc}") from exc
        finally:
            upstream.close()
        if len(body) > MAX_PLAYLIST_BYTES:
            raise StreamProxyError("El manifiesto HLS es demasiado grande")
        text = body.decode("utf-8", errors="replace")
        if "#EXTM3U" not in text:
            raise StreamProxyError("El servidor no devolvió un manifiesto HLS")
        response = Response(
            _rewrite_playlist(text, upstream.url, entry.headers),
            status=200,
            content_type=PLAYLIST_TYPE,
        )
        response.headers["Cache-Control"] = "no-store"
        return response

    if first[:1] == b"\x47":
        content_type = "video/mp2t"
    elif first[4:8] == b"ftyp":
        content_type = "video/mp4"
    elif not content_type or content_type.startswith("font/"):
        content_type = "application/octet-stream"

    def generate():
        try:
            yield first
            for chunk in iterator:
                if chunk:
                    yield chunk
        finally:
            upstream.close()

    response = Response(
        stream_with_context(generate()),
        status=upstream.status_code,
        content_type=content_type,
    )
    for header in ("Content-Length", "Content-Range", "Accept-Ranges"):
        if header in upstream.headers:
            response.headers[header] = upstream.headers[header]
    response.headers["Cache-Control"] = "no-store"
    return response
