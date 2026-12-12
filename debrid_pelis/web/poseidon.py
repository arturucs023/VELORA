"""PoseidonHD2: enlaces de host en castellano (1fichier) para películas."""

from __future__ import annotations

import base64
import hashlib
import html
import json
import re
import threading
import time
import unicodedata
from typing import Any
from urllib.parse import quote, urljoin, urlparse

import requests

from .playlatinsrc import _doodstream_source
from .seriesgod import SeriesGod, SeriesGodError


BASE_URL = "https://www.poseidonhd2.co"
USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)
CACHE_TTL = 600
VOE_CACHE_TTL = 240
ALTCHA_MAX_COUNTER = 200000
_seriesgod = SeriesGod()


class PoseidonError(Exception):
    pass


def normalize(value: str) -> str:
    text = unicodedata.normalize("NFKD", str(value or ""))
    text = "".join(char for char in text if not unicodedata.combining(char))
    text = text.casefold()
    return re.sub(r"[^a-z0-9]+", " ", text).strip()


def _rot13(value: str) -> str:
    result: list[str] = []
    for char in value:
        code = ord(char)
        if 65 <= code <= 90:
            result.append(chr((code - 65 + 13) % 26 + 65))
        elif 97 <= code <= 122:
            result.append(chr((code - 97 + 13) % 26 + 97))
        else:
            result.append(char)
    return "".join(result)


def decode_voe_config(encoded: str) -> dict[str, Any]:
    """Decodifica el bloque ``application/json`` del player de Voe."""

    text = _rot13(str(encoded or ""))
    for token in ("@$", "^^", "~@", "%?", "*~", "!!", "#&"):
        text = text.replace(token, "_")
    text = text.replace("_", "")
    try:
        text = base64.b64decode(text).decode("latin-1")
        text = "".join(chr(ord(char) - 3) for char in text)
        text = text[::-1]
        payload = json.loads(base64.b64decode(text).decode("utf-8"))
    except (ValueError, UnicodeError) as exc:
        raise PoseidonError("Configuración de Voe no válida") from exc
    if not isinstance(payload, dict):
        raise PoseidonError("Configuración de Voe vacía")
    return payload


def solve_altcha(challenge: dict[str, Any]) -> tuple[int, str]:
    """Resuelve un reto ALTCHA PBKDF2/SHA-256 (counter + clave derivada)."""

    parameters = challenge.get("parameters") or {}
    algorithm = str(parameters.get("algorithm") or "").upper()
    if "PBKDF2" not in algorithm:
        raise PoseidonError("Reto ALTCHA no soportado")
    try:
        nonce = bytes.fromhex(str(parameters.get("nonce") or ""))
        salt = bytes.fromhex(str(parameters.get("salt") or ""))
        cost = int(parameters.get("cost") or 0)
        key_length = int(parameters.get("keyLength") or 32)
    except (TypeError, ValueError) as exc:
        raise PoseidonError("Reto ALTCHA no válido") from exc
    prefix = str(parameters.get("keyPrefix") or "")
    if not nonce or not salt or cost <= 0 or not prefix:
        raise PoseidonError("Reto ALTCHA incompleto")
    for counter in range(ALTCHA_MAX_COUNTER):
        password = nonce + counter.to_bytes(4, "big")
        key = hashlib.pbkdf2_hmac("sha256", password, salt, cost, dklen=key_length)
        hex_key = key.hex()
        if hex_key.startswith(prefix):
            return counter, hex_key
    raise PoseidonError("No se pudo resolver el reto ALTCHA")


class PoseidonHD:
    def __init__(self) -> None:
        self.session = requests.Session()
        self.session.headers.update(
            {
                "User-Agent": USER_AGENT,
                "Accept-Language": "es-ES,es;q=0.9",
                "Referer": BASE_URL + "/",
            }
        )
        self.lock = threading.RLock()
        self._search_cache: dict[str, tuple[float, list[str]]] = {}
        self._detail_cache: dict[str, tuple[float, dict[str, Any]]] = {}
        self._voe_cache: dict[str, tuple[float, dict[str, Any]]] = {}

    def _get(self, url: str) -> requests.Response:
        try:
            response = self.session.get(url, timeout=(4, 10), allow_redirects=True)
        except requests.RequestException as exc:
            raise PoseidonError(f"No se pudo abrir PoseidonHD2: {exc}") from exc
        if response.status_code != 200:
            raise PoseidonError(f"PoseidonHD2 respondió HTTP {response.status_code}")
        return response

    def search(self, title: str) -> list[str]:
        title = str(title or "").strip()
        if len(title) < 2:
            return []
        key = normalize(title)
        now = time.time()
        with self.lock:
            cached = self._search_cache.get(key)
            if cached and cached[0] > now:
                return cached[1]
        response = self._get(BASE_URL + "/search?q=" + quote(title))
        links = list(
            dict.fromkeys(
                urljoin(BASE_URL, link)
                for link in re.findall(
                    r'href="(/pelicula/\d+/[^"]+)"', response.text
                )
            )
        )
        with self.lock:
            self._search_cache[key] = (now + CACHE_TTL, links)
        return links

    def detail(self, url: str) -> dict[str, Any]:
        now = time.time()
        with self.lock:
            cached = self._detail_cache.get(url)
            if cached and cached[0] > now:
                return cached[1]
        response = self._get(url)
        match = re.search(
            r'<script id="__NEXT_DATA__" type="application/json">(.*?)</script>',
            response.text,
            re.S,
        )
        if not match:
            raise PoseidonError("PoseidonHD2 no devolvió la ficha")
        try:
            payload = json.loads(match.group(1))
            movie = payload["props"]["pageProps"]["thisMovie"]
        except (ValueError, KeyError, TypeError) as exc:
            raise PoseidonError("Ficha de PoseidonHD2 no válida") from exc
        if not isinstance(movie, dict):
            raise PoseidonError("Ficha de PoseidonHD2 vacía")
        with self.lock:
            self._detail_cache[url] = (now + CACHE_TTL, movie)
        return movie

    def _find_movie(
        self, title: str, year: str, tmdb_id: int | None
    ) -> tuple[str, dict[str, Any]] | None:
        links = self.search(title)
        if not links:
            return None
        if tmdb_id:
            for link in links:
                if f"/pelicula/{int(tmdb_id)}/" in link:
                    return link, self.detail(link)
        for link in links[:3]:
            try:
                movie = self.detail(link)
            except PoseidonError:
                continue
            name = str((movie.get("titles") or {}).get("name") or "")
            release = str(movie.get("releaseDate") or "")[:4]
            if normalize(name) == normalize(title) and (
                not year or not release or release == str(year)
            ):
                return link, movie
        return None

    @staticmethod
    def _download_target(url: str, session: requests.Session) -> str | None:
        try:
            response = session.get(
                url,
                timeout=(4, 10),
                allow_redirects=True,
                headers={"Referer": BASE_URL + "/"},
            )
        except requests.RequestException:
            return None
        if response.status_code != 200:
            return None
        match = re.search(
            r'(?:let|var)\s+url\s*=\s*"([^"]+)"', response.text
        )
        if match:
            target = html.unescape(match.group(1)).strip()
            if target.startswith("http"):
                return target
        match = re.search(r'https://1fichier\.com/\?[^"\'<> ]+', response.text)
        return html.unescape(match.group(0)) if match else None

    def _player_target(self, wrapper: str, referer: str) -> str:
        try:
            response = self.session.get(
                wrapper,
                timeout=(4, 12),
                allow_redirects=True,
                headers={"Referer": referer},
            )
        except requests.RequestException:
            return ""
        if response.status_code != 200:
            return ""
        match = re.search(
            r'(?:var|let)\s+url\s*=\s*["\']([^"\']+)', response.text
        )
        if not match:
            return ""
        target = html.unescape(match.group(1)).strip()
        return target if target.startswith("http") else ""

    def _voe_playback(self, embed_url: str) -> dict[str, Any]:
        now = time.time()
        with self.lock:
            cached = self._voe_cache.get(embed_url)
            if cached and cached[0] > now:
                return cached[1]

        session = requests.Session()
        session.headers.update(
            {
                "User-Agent": USER_AGENT,
                "Accept-Language": "es-ES,es;q=0.9",
            }
        )
        try:
            response = session.get(
                embed_url,
                timeout=(5, 14),
                allow_redirects=True,
                headers={"Referer": BASE_URL + "/"},
            )
            text = response.text
            redirect = re.search(
                r"window\.location\.href\s*=\s*'([^']+)'", text
            )
            if redirect:
                response = session.get(
                    redirect.group(1),
                    timeout=(5, 14),
                    allow_redirects=True,
                    headers={"Referer": embed_url},
                )
                text = response.text

            if "altcha-widget" in text:
                token = re.search(r'name="_token" value="([^"]+)"', text)
                action = re.search(r'<form[^>]+action="([^"]+)"', text)
                challenge_url = re.search(r'challenge="([^"]+)"', text)
                if not (token and action and challenge_url):
                    raise PoseidonError("Formulario ALTCHA no válido")
                challenge_response = session.get(
                    challenge_url.group(1),
                    timeout=(5, 12),
                    headers={"Accept": "application/json"},
                )
                if challenge_response.status_code != 200:
                    raise PoseidonError("Reto ALTCHA no disponible")
                challenge = challenge_response.json()
                if not isinstance(challenge, dict):
                    raise PoseidonError("Reto ALTCHA no válido")
                started = time.time()
                counter, derived = solve_altcha(challenge)
                payload = {
                    "challenge": challenge,
                    "solution": {
                        "counter": counter,
                        "derivedKey": derived,
                        "time": round((time.time() - started) * 1000),
                    },
                }
                encoded = base64.b64encode(
                    json.dumps(payload, separators=(",", ":")).encode()
                ).decode()
                parsed = urlparse(response.url)
                origin = f"{parsed.scheme}://{parsed.netloc}"
                player_response = session.post(
                    action.group(1),
                    data={
                        "_token": token.group(1),
                        "access": "0",
                        "altcha": encoded,
                    },
                    timeout=(6, 14),
                    allow_redirects=True,
                    headers={"Referer": response.url, "Origin": origin},
                )
                if player_response.status_code != 200:
                    raise PoseidonError(
                        f"Voe respondió HTTP {player_response.status_code}"
                    )
                player = player_response.text
            else:
                player = text

            config_match = re.search(
                r'<script type="application/json">(.*?)</script>',
                player,
                re.S,
            )
            if not config_match:
                raise PoseidonError("Voe no devolvió la configuración")
            config_list = json.loads(config_match.group(1))
            if not isinstance(config_list, list) or not config_list:
                raise PoseidonError("Configuración de Voe vacía")
            config = decode_voe_config(str(config_list[0]))
            source = str(config.get("source") or "").strip()
            if not source.startswith("https://"):
                raise PoseidonError("Voe no devolvió un HLS")
            result = {
                "url": source,
                "direct": str(config.get("direct_access_url") or "").strip(),
                "title": str(config.get("title") or "").strip(),
            }
            with self.lock:
                self._voe_cache[embed_url] = (now + VOE_CACHE_TTL, result)
            return result
        except requests.RequestException as exc:
            raise PoseidonError(f"Voe no respondió: {exc}") from exc
        except ValueError as exc:
            raise PoseidonError("Respuesta de Voe no válida") from exc

    @staticmethod
    def _probe_online(
        url: str, headers: dict[str, str], stream_type: str
    ) -> tuple[str, int] | None:
        try:
            if stream_type == "HLS":
                response = requests.get(
                    url,
                    timeout=(5, 12),
                    headers=headers,
                    allow_redirects=True,
                )
                if response.status_code != 200 or "#EXTM3U" not in response.text[:4096]:
                    return None
                heights = [
                    int(value)
                    for value in re.findall(
                        r"RESOLUTION=\d+x(\d+)", response.text, re.I
                    )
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
                rank = {
                    "2160p": 4,
                    "1080p": 3,
                    "720p": 2,
                    "480p": 1,
                }.get(quality, 0)
                return quality, rank
            response = requests.get(
                url,
                timeout=(5, 12),
                headers={**headers, "Range": "bytes=0-1023"},
                stream=True,
            )
            ok = response.status_code in (200, 206)
            response.close()
            return ("", 0) if ok else None
        except requests.RequestException:
            return None

    def online_sources(
        self, title: str, year: str = "", tmdb_id: int | None = None
    ) -> list[dict[str, Any]]:
        found = self._find_movie(title, year, tmdb_id)
        if found is None:
            return []
        page_url, movie = found
        videos = (movie.get("videos") or {}).get("spanish") or []
        if not isinstance(videos, list):
            return []
        name = str((movie.get("titles") or {}).get("name") or title).strip()
        release = str(movie.get("releaseDate") or "")[:4] or str(year or "")
        display = f"{name} ({release})" if release else name
        sources: list[dict[str, Any]] = []
        seen: set[str] = set()
        for item in videos:
            if not isinstance(item, dict):
                continue
            wrapper = str(item.get("result") or "").strip()
            if not wrapper:
                continue
            target = self._player_target(wrapper, page_url)
            if not target:
                continue
            parsed = urlparse(target)
            host = parsed.netloc.casefold()
            provider = str(item.get("cyberlocker") or "").strip()
            stream = ""
            stream_type = ""
            headers: dict[str, str] = {}
            if "voe.sx" in host or "loritrainingstate" in host:
                try:
                    playback = self._voe_playback(target)
                except PoseidonError:
                    continue
                stream = playback["url"]
                stream_type = "HLS"
                headers = {"Referer": "https://voe.sx/"}
                provider = "Voe"
            elif "vidara.to" in host:
                code = parsed.path.rstrip("/").rsplit("/", 1)[-1]
                if not re.fullmatch(r"[A-Za-z0-9_-]{4,80}", code):
                    continue
                try:
                    resolved = _seriesgod.resolve_vidara_filecode(code)
                except SeriesGodError:
                    continue
                stream = str(resolved.get("streaming_url") or "")
                if not stream.startswith("https://"):
                    continue
                stream_type = "HLS"
                headers = {"Referer": "https://vidara.to/"}
                provider = "Vidara"
            elif "dood" in host or "playmogo" in host:
                resolved = _doodstream_source(target)
                if not resolved:
                    continue
                stream, stream_type, headers = resolved
                provider = "Doodstream"
            else:
                continue
            stream = str(stream or "").strip()
            if not stream or stream in seen:
                continue
            seen.add(stream)
            probe = self._probe_online(stream, headers, stream_type)
            if probe is None:
                continue
            quality, rank = probe
            extension = "m3u8" if stream_type == "HLS" else "mp4"
            sources.append(
                {
                    "addon": "PoseidonHD2",
                    "name": f"PoseidonHD2 · {provider}",
                    "title": display,
                    "description": (
                        f"Online · Castellano [ESP] · {provider} · {stream_type}"
                    ),
                    "filename": f"{display} [ESP].{extension}",
                    "quality": quality,
                    "quality_rank": rank,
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
                }
            )
        return sources

    def movie_sources(
        self, title: str, year: str = "", tmdb_id: int | None = None
    ) -> list[dict[str, Any]]:
        found = self._find_movie(title, year, tmdb_id)
        if found is None:
            return []
        page_url, movie = found
        downloads = movie.get("downloads") or []
        candidates = [
            item
            for item in downloads
            if isinstance(item, dict)
            and str(item.get("language") or "").casefold()
            in ("español", "espanol", "castellano", "spanish")
            and str(item.get("cyberlocker") or "").casefold() == "1fichier"
        ]
        name = str((movie.get("titles") or {}).get("name") or title).strip()
        release = str(movie.get("releaseDate") or "")[:4] or str(year or "")
        sources: list[dict[str, Any]] = []
        seen: set[str] = set()
        for item in candidates[:2]:
            target = self._download_target(str(item.get("result") or ""), self.session)
            if not target or target in seen or "1fichier.com" not in target:
                continue
            seen.add(target)
            sources.append(
                {
                    "addon": "PoseidonHD2",
                    "name": "PoseidonHD2 · 1fichier",
                    "title": f"{name} ({release}) · Español",
                    "description": "Host 1fichier · Español [ESP]",
                    "filename": f"{name} ({release}) [ESP].mp4",
                    "quality": "1080p",
                    "quality_rank": 3,
                    "size": 0,
                    "seeders": None,
                    "provider": "1fichier",
                    "language": "es",
                    "language_label": "ESP",
                    "spanish": True,
                    "english": False,
                    "url": target,
                    "kind": "link",
                    "direct": False,
                    "downloadable": True,
                }
            )
        return sources
