"""Proxy HLS local para fuentes online que VLC no puede abrir directamente.

Vidara sirve HLS desde CDNs que rechazan el handshake TLS de VLC. Este módulo
descarga el manifiesto y reescribe todas sus URI para que VLC hable solo con
``127.0.0.1``. Los segmentos se reenvían con Range.
"""

from __future__ import annotations

import base64
import html
import re
from urllib.parse import urljoin, urlparse

import requests
from flask import Response, request, stream_with_context, url_for


USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)
ALLOWED_SUFFIXES = (
    ".s1q2105.com",
    ".97bf1.com",
    ".vidara.to",
    ".oafsuwb.com",
    ".cfglobalcdn.com",
)
PLAYLIST_TYPE = "application/vnd.apple.mpegurl"
MAX_PLAYLIST_BYTES = 8 * 1024 * 1024


class HlsProxyError(Exception):
    pass


def encode_url(url: str) -> str:
    return base64.urlsafe_b64encode(url.encode("utf-8")).decode("ascii").rstrip("=")


def decode_url(token: str) -> str:
    padding = "=" * (-len(token) % 4)
    try:
        url = base64.urlsafe_b64decode(token + padding).decode("utf-8")
    except (ValueError, UnicodeDecodeError) as exc:
        raise HlsProxyError("Token HLS no válido") from exc
    parsed = urlparse(url)
    if parsed.scheme != "https" or not parsed.hostname:
        raise HlsProxyError("URL HLS no válida")
    host = parsed.hostname.lower()
    if not any(
        host == suffix[1:] or host.endswith(suffix) for suffix in ALLOWED_SUFFIXES
    ):
        raise HlsProxyError("Host HLS no permitido")
    return url


def local_proxy_url(url: str) -> str:
    return url_for("api_online_hls", token=encode_url(url))


def rewrite_playlist(text: str, base_url: str) -> str:
    lines: list[str] = []
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line:
            lines.append("")
            continue
        if line.startswith("#"):
            def replace_uri(match: re.Match[str]) -> str:
                target = html.unescape(match.group(1))
                return f'URI="{local_proxy_url(urljoin(base_url, target))}"'

            lines.append(re.sub(r'URI="([^"]+)"', replace_uri, raw_line))
        else:
            lines.append(local_proxy_url(urljoin(base_url, line)))
    return "\n".join(lines) + "\n"


def _upstream_headers() -> dict[str, str]:
    headers = {
        "User-Agent": USER_AGENT,
        "Referer": "https://vidara.to/",
        "Accept": "*/*",
    }
    range_header = request.headers.get("Range")
    if range_header:
        headers["Range"] = range_header
    return headers


def proxy_response(token: str) -> Response:
    url = decode_url(token)
    try:
        upstream = requests.get(
            url,
            headers=_upstream_headers(),
            stream=True,
            timeout=(15, 120),
        )
    except requests.RequestException as exc:
        raise HlsProxyError(f"No se pudo abrir el HLS: {exc}") from exc

    if upstream.status_code not in (200, 206):
        upstream.close()
        raise HlsProxyError(f"El HLS respondió HTTP {upstream.status_code}")

    iterator = upstream.iter_content(256 * 1024)
    try:
        first = next(iterator, b"")
    except requests.RequestException as exc:
        upstream.close()
        raise HlsProxyError(f"El HLS se cortó al empezar: {exc}") from exc

    if not first:
        upstream.close()
        raise HlsProxyError("El HLS devolvió una respuesta vacía")

    content_type = upstream.headers.get("Content-Type", "")
    looks_playlist = first.lstrip().startswith(b"#EXTM3U") or "mpegurl" in content_type.lower()
    if looks_playlist:
        try:
            body = first + b"".join(iterator)
        except requests.RequestException as exc:
            upstream.close()
            raise HlsProxyError(f"El manifiesto HLS se cortó: {exc}") from exc
        finally:
            upstream.close()
        if len(body) > MAX_PLAYLIST_BYTES:
            raise HlsProxyError("El manifiesto HLS es demasiado grande")
        text = body.decode("utf-8", errors="replace")
        if "#EXTM3U" not in text:
            raise HlsProxyError("El servidor no devolvió un manifiesto HLS")
        response = Response(rewrite_playlist(text, url), status=200, content_type=PLAYLIST_TYPE)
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
