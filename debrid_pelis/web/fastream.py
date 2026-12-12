"""Fastream (fastream.to): HLS con token ligado al fingerprint TLS.

El master HLS de Fastream solo responde si la petición usa el mismo
fingerprint TLS que generó el token del reproductor. Por eso el proveedor y el
proxy local comparten ``session()`` y ``FASTREAM_UA``: ambos usan
``curl_cffi`` con ``impersonate="chrome"``.
"""

from __future__ import annotations

import html
import re
import threading
from typing import Any
from urllib.parse import urlparse

from curl_cffi import requests
from curl_cffi.requests.exceptions import RequestException

from .playlatinsrc import unpack_scripts


FASTREAM_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/131.0.0.0 Safari/537.36"
)
REFERER = "https://fastream.to/"
TIMEOUT = (6, 20)
FILE_RE = re.compile(
    r'file\s*:\s*["\'](https?://[^"\']+\.m3u8[^"\']*)["\']', re.I
)
_thread_local = threading.local()


class FastreamError(Exception):
    pass


def is_fastream(url: str) -> bool:
    host = (urlparse(str(url or "")).hostname or "").casefold()
    return host == "fastream.to" or host.endswith(".fastream.to")


def session() -> requests.Session:
    current = getattr(_thread_local, "session", None)
    if current is None:
        current = requests.Session(impersonate="chrome")
        current.headers.update(
            {
                "User-Agent": FASTREAM_UA,
                "Accept-Language": "es-ES,es;q=0.9",
            }
        )
        _thread_local.session = current
    return current


def extract_hls(page_html: str) -> str:
    for script in unpack_scripts(str(page_html or "")):
        match = FILE_RE.search(script)
        if not match:
            continue
        value = html.unescape(match.group(1)).replace("\\/", "/").strip()
        if value.startswith("http"):
            return value
    return ""


def _probe(session_: requests.Session, url: str) -> tuple[str, int]:
    try:
        response = session_.get(
            url,
            headers={"Referer": REFERER},
            timeout=TIMEOUT,
            allow_redirects=True,
        )
    except RequestException as exc:
        raise FastreamError(f"Fastream no respondió: {exc}") from exc
    if response.status_code != 200:
        raise FastreamError(f"Fastream respondió HTTP {response.status_code}")
    text = response.text or ""
    if "#EXTM3U" not in text[:4096]:
        raise FastreamError("Fastream no devolvió un manifiesto HLS")
    heights = [
        int(value)
        for value in re.findall(r"RESOLUTION=\d+x(\d+)", text, re.I)
    ]
    height = max(heights) if heights else 0
    if height >= 2000:
        quality, rank = "2160p", 4
    elif height >= 1000:
        quality, rank = "1080p", 3
    elif height >= 700:
        quality, rank = "720p", 2
    elif height >= 400:
        quality, rank = "480p", 1
    elif height >= 300:
        quality, rank = "360p", 0
    else:
        quality, rank = "", 0
    return quality, rank


def resolve(embed_url: str, referer: str = "") -> dict[str, Any]:
    embed_url = str(embed_url or "").strip()
    if not embed_url.startswith("http"):
        raise FastreamError("URL de Fastream no válida")
    session_ = session()
    try:
        response = session_.get(
            embed_url,
            headers={"Referer": referer or REFERER},
            timeout=TIMEOUT,
            allow_redirects=True,
        )
    except RequestException as exc:
        raise FastreamError(f"Fastream no respondió: {exc}") from exc
    if response.status_code != 200:
        raise FastreamError(f"Fastream respondió HTTP {response.status_code}")
    stream = extract_hls(response.text or "")
    if not stream:
        raise FastreamError("Fastream no devolvió un HLS")
    quality, rank = _probe(session_, stream)
    return {
        "url": stream,
        "quality": quality,
        "rank": rank,
        "provider": "Fastream",
    }
