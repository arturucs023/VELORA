"""Escaneo de la biblioteca local y emparejado con el catálogo."""

from __future__ import annotations

import hashlib
import json
import os
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from difflib import SequenceMatcher
from pathlib import Path
from typing import Any, Iterable

from ..config import CONFIG_DIR, atomic_write_json
from ..files import VIDEO_EXTS
from .catalog import CatalogError, Cinemeta


CACHE_PATH = CONFIG_DIR / "metadata_cache.json"
SCAN_TTL = 20.0
META_TTL = 30 * 24 * 3600
MISS_TTL = 7 * 24 * 3600
MAX_LOOKUPS = 80

YEAR_RE = re.compile(r"(?<!\d)(19\d{2}|20\d{2})(?!\d)")
SERIES_RE = re.compile(
    r"(?i)^(.*?)[ ._\-]+s(\d{1,2})[ ._\-]*e(\d{1,3})(?:[ ._\-]|$)"
)
SERIES_ALT_RE = re.compile(r"(?i)^(.*?)[ ._\-]+(\d{1,2})x(\d{1,3})(?:[ ._\-]|$)")
SERIES_BARE_RE = re.compile(r"(?i)^s(\d{1,2})[ ._\-]*e(\d{1,3})(?:[ ._\-]|$)")
SEASON_DIR_RE = re.compile(r"(?i)^(?:season|temporada|temp)\s*\d+$|^s\d{1,2}$")
GENERIC_DIRS = {
    "movies",
    "movie",
    "peliculas",
    "películas",
    "films",
    "series",
    "tv",
    "tv shows",
    "shows",
    "downloads",
    "descargas",
    "pelis",
    "media",
    "video",
    "videos",
}
GENERIC_STEMS = {"movie", "video", "film", "title", "main", "index", "part", "cd1", "cd2"}
RELEASE_TAGS = {
    "1080p",
    "720p",
    "2160p",
    "480p",
    "4k",
    "uhd",
    "bluray",
    "blu-ray",
    "brrip",
    "bdrip",
    "webrip",
    "webdl",
    "web",
    "hdtv",
    "dvdrip",
    "dvd",
    "x264",
    "x265",
    "h264",
    "h265",
    "hevc",
    "avc",
    "aac",
    "ac3",
    "eac3",
    "dts",
    "ddp",
    "dd",
    "atmos",
    "truehd",
    "proper",
    "repack",
    "extended",
    "remastered",
    "castellano",
    "spanish",
    "dual",
    "multi",
    "vose",
    "subs",
    "hdr",
    "dv",
    "remux",
    "imax",
    "unrated",
    "directors",
    "cut",
    "limited",
    "internal",
    "amzn",
    "nf",
    "hmax",
    "dsnp",
}
SKIP_DIR_NAMES = {
    "sample",
    "samples",
    "extras",
    "featurettes",
    "behind the scenes",
    "trailers",
    "trailer",
    "@eadir",
    "#recycle",
    ".git",
    "node_modules",
}


@dataclass
class MediaFile:
    path: str
    name: str
    size: int
    mtime: float
    kind: str
    title: str
    year: str
    season: int | None = None
    episode: int | None = None

    @property
    def label(self) -> str:
        if self.season is not None and self.episode is not None:
            return f"T{self.season:02d}E{self.episode:02d}"
        return self.name


@dataclass
class LibraryItem:
    key: str
    kind: str
    title: str
    year: str
    files: list[MediaFile] = field(default_factory=list)
    seasons: dict[int, list[MediaFile]] = field(default_factory=dict)
    imdb_id: str | None = None
    poster: str | None = None
    background: str | None = None
    rating: str | None = None
    description: str | None = None

    @property
    def episode_count(self) -> int:
        return sum(len(episodes) for episodes in self.seasons.values())

    @property
    def main_file(self) -> MediaFile | None:
        if not self.files:
            return None
        return max(self.files, key=lambda item: item.size)


class MetadataCache:
    def __init__(self, path: Path = CACHE_PATH):
        self.path = path
        self.lock = threading.RLock()
        self.entries: dict[str, dict[str, Any]] = {}
        self.dirty = False
        self._load()

    def _load(self) -> None:
        if not self.path.exists():
            return
        try:
            payload = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return
        if isinstance(payload, dict):
            self.entries = {
                str(key): value
                for key, value in payload.items()
                if isinstance(value, dict)
            }

    def get(self, key: str) -> dict[str, Any] | None:
        with self.lock:
            entry = self.entries.get(key)
            if not isinstance(entry, dict):
                return None
            timestamp = float(entry.get("ts") or 0)
            cache_key = entry.get("imdb_id")
            ttl = META_TTL if cache_key else MISS_TTL
            if time.time() - timestamp > ttl:
                return None
            return entry

    def set(self, key: str, entry: dict[str, Any]) -> None:
        with self.lock:
            entry = dict(entry)
            entry["ts"] = time.time()
            self.entries[key] = entry
            self.dirty = True

    def save(self) -> None:
        with self.lock:
            if not self.dirty:
                return
            try:
                atomic_write_json(self.path, self.entries)
                self.dirty = False
            except OSError:
                pass


_metadata = MetadataCache()
_scan_lock = threading.RLock()
_scan_cache: dict[tuple[str, ...], tuple[float, list[LibraryItem]]] = {}


def _normalize(value: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", (value or "").lower()).strip()


def _clean_title(value: str) -> str:
    text = str(value or "")
    text = re.sub(r"[\[{][^\]}]*[\]}]", " ", text)
    text = re.sub(r"[._]+", " ", text)
    text = re.sub(r"\s+-\s+", " ", text)
    text = re.sub(r"\s+", " ", text).strip(" -_.")
    tokens = text.split()
    while tokens:
        token = re.sub(r"[^a-z0-9]+", "", tokens[-1].lower())
        if token in RELEASE_TAGS:
            tokens.pop()
            continue
        break
    return " ".join(tokens).strip(" -_.(")


def _extract_year(value: str) -> tuple[str, str]:
    matches = list(YEAR_RE.finditer(str(value or "")))
    if not matches:
        return _clean_title(value), ""
    match = matches[-1]
    return _clean_title(str(value)[: match.start()]), match.group(1)


def _is_generic_stem(stem: str) -> bool:
    normalized = re.sub(r"[^a-z0-9]+", " ", stem.lower()).strip()
    return len(normalized) < 3 or normalized in GENERIC_STEMS


def _series_parts(stem: str) -> tuple[str, int, int] | None:
    for pattern in (SERIES_RE, SERIES_ALT_RE):
        match = pattern.match(stem)
        if match:
            return match.group(1), int(match.group(2)), int(match.group(3))
    match = SERIES_BARE_RE.match(stem)
    if match:
        return "", int(match.group(1)), int(match.group(2))
    return None


def _folder_title(parts: list[str]) -> str:
    for part in parts:
        cleaned = _clean_title(part)
        if not cleaned:
            continue
        if SEASON_DIR_RE.match(part):
            continue
        if cleaned.lower() in GENERIC_DIRS:
            continue
        return cleaned
    return ""


def _parse_file(path: Path, relative: Path, root: Path) -> MediaFile | None:
    try:
        size = path.stat().st_size
    except OSError:
        return None
    if path.suffix.lower() not in VIDEO_EXTS or size < 5 * 1024 * 1024:
        return None
    lower_name = path.name.lower()
    if "sample" in lower_name and size < 300 * 1024 * 1024:
        return None
    if "trailer" in lower_name and size < 300 * 1024 * 1024:
        return None

    relative_parts = list(relative.parts[:-1])
    stem = path.stem
    series = _series_parts(stem)
    folder = _folder_title(relative_parts)

    if series:
        raw_title, season, episode = series
        title = _clean_title(raw_title) or folder
        if not title:
            title = root.name
        title, year = _extract_year(title)
        if not year and folder:
            _, folder_year = _extract_year(folder)
            year = folder_year
        # A veces el año va en la carpeta y el nombre del archivo no lo tiene.
        if not year:
            for part in reversed(relative_parts):
                _, candidate = _extract_year(part)
                if candidate:
                    year = candidate
                    break
        return MediaFile(
            path=str(path),
            name=path.name,
            size=size,
            mtime=path.stat().st_mtime,
            kind="series",
            title=title or folder or path.stem,
            year=year,
            season=season,
            episode=episode,
        )

    title, year = _extract_year(stem)
    if _is_generic_stem(stem) or not title:
        if folder:
            title, folder_year = _extract_year(folder)
            if not year:
                year = folder_year
    if not year:
        for part in reversed(relative_parts):
            _, candidate = _extract_year(part)
            if candidate:
                year = candidate
                break
    if not title:
        title = _clean_title(stem) or path.stem
    return MediaFile(
        path=str(path),
        name=path.name,
        size=size,
        mtime=path.stat().st_mtime,
        kind="movie",
        title=title,
        year=year,
    )


def _walk_files(root: Path) -> Iterable[tuple[Path, Path]]:
    if not root.exists() or not root.is_dir():
        return
    for current, dirs, files in os.walk(root):
        dirs[:] = [
            directory
            for directory in dirs
            if directory.lower() not in SKIP_DIR_NAMES and not directory.startswith(".")
        ]
        current_path = Path(current)
        for filename in files:
            path = current_path / filename
            try:
                relative = path.relative_to(root)
            except ValueError:
                continue
            yield path, relative


def _group(items: Iterable[MediaFile]) -> list[LibraryItem]:
    groups: dict[str, LibraryItem] = {}
    for media in items:
        normalized = _normalize(media.title)
        if not normalized:
            continue
        key_source = f"{media.kind}|{normalized}|{media.year}"
        key = hashlib.sha1(key_source.encode("utf-8")).hexdigest()[:16]
        item = groups.get(key)
        if item is None:
            item = LibraryItem(
                key=key,
                kind=media.kind,
                title=media.title,
                year=media.year,
            )
            groups[key] = item
        item.files.append(media)

    for item in groups.values():
        item.files.sort(key=lambda media: (-media.size, media.name))
        if item.kind == "series":
            seasons: dict[int, list[MediaFile]] = {}
            for media in item.files:
                if media.season is None or media.episode is None:
                    continue
                seasons.setdefault(media.season, []).append(media)
            for episodes in seasons.values():
                episodes.sort(key=lambda media: (media.episode, -media.size))
            item.seasons = dict(sorted(seasons.items()))
            if item.seasons:
                first = next(iter(item.seasons.values()))[0]
                item.title = item.title or first.title
                item.year = item.year or first.year
    return sorted(groups.values(), key=lambda item: (item.title.lower(), item.year))


def _cache_key(item: LibraryItem) -> str:
    return f"{item.kind}|{_normalize(item.title)}|{item.year}"


def _lookup(item: LibraryItem, catalog: Cinemeta) -> dict[str, Any]:
    query = item.title
    if item.year:
        query += f" {item.year}"
    cards = catalog.search(query, item.kind)
    best: dict[str, Any] | None = None
    best_score = 0.0
    target = _normalize(item.title)
    for card in cards:
        name = _normalize(str(card.get("name") or ""))
        if not name:
            continue
        score = SequenceMatcher(None, target, name).ratio()
        card_year = str(card.get("year") or "")
        if item.year and card_year:
            if card_year == item.year:
                score += 0.18
            elif abs(int(card_year) - int(item.year)) <= 1:
                score += 0.08
            else:
                score -= 0.12
        if score > best_score:
            best_score = score
            best = card
    if best is None or best_score < 0.55:
        return {"imdb_id": None}
    return {
        "imdb_id": best.get("id"),
        "name": best.get("name"),
        "year": best.get("year"),
        "poster": best.get("poster"),
        "background": best.get("background"),
        "rating": best.get("rating"),
        "description": best.get("description"),
    }


def _apply_metadata(item: LibraryItem, entry: dict[str, Any] | None) -> None:
    if not entry:
        return
    imdb_id = entry.get("imdb_id")
    if not imdb_id:
        return
    item.imdb_id = str(imdb_id)
    item.poster = entry.get("poster")
    item.background = entry.get("background")
    item.rating = entry.get("rating")
    item.description = entry.get("description")


def _enrich(items: list[LibraryItem], catalog: Cinemeta | None) -> None:
    if catalog is None:
        for item in items:
            _apply_metadata(item, _metadata.get(_cache_key(item)))
        return

    pending: list[LibraryItem] = []
    for item in items:
        entry = _metadata.get(_cache_key(item))
        if entry is not None:
            _apply_metadata(item, entry)
        else:
            pending.append(item)

    pending = pending[:MAX_LOOKUPS]
    if not pending:
        return

    def worker(item: LibraryItem) -> tuple[LibraryItem, dict[str, Any]]:
        try:
            return item, _lookup(item, catalog)
        except CatalogError:
            return item, {}

    with ThreadPoolExecutor(max_workers=6) as pool:
        results = list(pool.map(worker, pending))
    for item, entry in results:
        if not entry:
            continue
        _metadata.set(_cache_key(item), entry)
        _apply_metadata(item, entry)
    _metadata.save()


def scan(
    roots: Iterable[Path],
    catalog: Cinemeta | None = None,
    *,
    refresh: bool = False,
) -> list[LibraryItem]:
    root_list = []
    for root in roots:
        try:
            resolved = Path(root).expanduser().resolve()
        except OSError:
            continue
        if resolved not in root_list:
            root_list.append(resolved)
    key = tuple(str(root) for root in root_list)
    now = time.monotonic()

    with _scan_lock:
        cached = _scan_cache.get(key)
        if cached and not refresh and cached[0] > now:
            return cached[1]

        media: list[MediaFile] = []
        for root in root_list:
            for path, relative in _walk_files(root):
                parsed = _parse_file(path, relative, root)
                if parsed is not None:
                    media.append(parsed)
        items = _group(media)
        _enrich(items, catalog)
        _scan_cache[key] = (time.monotonic() + SCAN_TTL, items)
        return items


def find_by_imdb(items: Iterable[LibraryItem], imdb_id: str) -> LibraryItem | None:
    for item in items:
        if item.imdb_id == imdb_id:
            return item
    return None


def find_by_key(items: Iterable[LibraryItem], key: str) -> LibraryItem | None:
    for item in items:
        if item.key == key:
            return item
    return None
