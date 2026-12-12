"""Catálogo Palantir 3 limpio (solo metadatos, sin los enlaces muertos)."""

from __future__ import annotations

import os
import re
import sqlite3
import threading
import unicodedata
from collections import Counter
from pathlib import Path
from typing import Any, Iterable

from ..config import load_config


PACKAGE_ARCHIVE = (
    Path(__file__).resolve().parent.parent / "palantirBD" / "catalog" / "catalog.db"
)
PER_PAGE = 60


class ArchiveError(Exception):
    pass


def archive_path() -> Path:
    env = os.environ.get("PALANTIR_CATALOG_DB", "").strip()
    if env:
        return Path(env).expanduser()
    configured = str(load_config().get("archive_db_path") or "").strip()
    if configured:
        return Path(configured).expanduser()
    return PACKAGE_ARCHIVE


def normalize(text: str) -> str:
    value = unicodedata.normalize("NFKD", str(text or ""))
    value = "".join(char for char in value if not unicodedata.combining(char))
    value = value.lower()
    return re.sub(r"[^a-z0-9]+", " ", value).strip()


class Archive:
    def __init__(self, path: Path | None = None):
        self.path = Path(path) if path else archive_path()
        self.lock = threading.RLock()
        self.items: list[dict[str, Any]] | None = None
        self.source_mtime = 0.0
        self.error: str | None = None

    def _load(self) -> list[dict[str, Any]]:
        with self.lock:
            if not self.path.is_file():
                raise ArchiveError(
                    "No se encuentra catalog.db del archivo Palantir. "
                    f"Ruta esperada: {self.path}"
                )
            try:
                mtime = self.path.stat().st_mtime
            except OSError as exc:
                raise ArchiveError(f"No se pudo leer el catálogo: {exc}") from exc
            if self.items is not None and mtime == self.source_mtime:
                return self.items

            try:
                uri = f"file:{self.path.as_posix()}?mode=ro"
                connection = sqlite3.connect(uri, uri=True)
                connection.row_factory = sqlite3.Row
                movies = connection.execute(
                    "SELECT tmdb, title, overview, release_date, category, "
                    "poster_url, fanart_url, rating_tmdb, rating_imdb, updated "
                    "FROM movies"
                ).fetchall()
                series = connection.execute(
                    "SELECT tmdb, title, overview, release_date, category, "
                    "poster_url, fanart_url, rating_tmdb, rating_imdb, updated "
                    "FROM series"
                ).fetchall()
                connection.close()
            except sqlite3.Error as exc:
                raise ArchiveError(f"No se pudo leer el catálogo: {exc}") from exc

            items: list[dict[str, Any]] = []
            for kind, rows in (("movie", movies), ("series", series)):
                for row in rows:
                    title = str(row["title"] or "").strip()
                    if not title:
                        continue
                    tmdb = int(row["tmdb"])
                    year = str(row["release_date"] or "")[:4]
                    rating = None
                    rating_source = None
                    for value, source in (
                        (row["rating_imdb"], "IMDb"),
                        (row["rating_tmdb"], "TMDB"),
                    ):
                        if value:
                            try:
                                numeric = float(value)
                            except (TypeError, ValueError):
                                continue
                            # La base usa 10.0 como valor por defecto en t?tulos sin nota.
                            if 0 < numeric < 10:
                                rating = f"{numeric:.1f}"
                                rating_source = source
                                break
                    poster = str(row["poster_url"] or "").strip() or None
                    background = str(row["fanart_url"] or "").strip() or None
                    items.append(
                        {
                            "id": f"tmdb:{tmdb}",
                            "type": kind,
                            "tmdb": tmdb,
                            "name": title,
                            "poster": poster,
                            "background": background,
                            "releaseInfo": year,
                            "year": year,
                            "rating": rating or "",
                            "rating_source": rating_source or "",
                            "description": str(row["overview"] or "").strip(),
                            "category": str(row["category"] or "").strip(),
                            "updated": str(row["updated"] or ""),
                            "metadata_source": "Palantir",
                            "_search": normalize(title),
                        }
                    )
            items.sort(key=lambda item: item["updated"], reverse=True)
            self.items = items
            self.source_mtime = mtime
            self.error = None
            return items

    def count(self) -> int:
        try:
            return len(self._load())
        except ArchiveError as exc:
            self.error = str(exc)
            return 0

    def categories(self, kind: str = "all") -> list[dict[str, Any]]:
        try:
            items = self._load()
        except ArchiveError:
            return []
        counter = Counter(
            item["category"]
            for item in items
            if item["category"] and (kind == "all" or item["type"] == kind)
        )
        return [
            {"name": name, "count": count}
            for name, count in counter.most_common()
        ]

    def search(
        self,
        query: str = "",
        kind: str = "all",
        category: str = "",
        page: int = 1,
        per_page: int = PER_PAGE,
        sort: str = "classic",
    ) -> tuple[list[dict[str, Any]], int, int]:
        items = self._load()
        kind = kind if kind in ("movie", "series", "all") else "all"
        category = (category or "").strip()
        query_norm = normalize(query)
        tokens = [token for token in query_norm.split() if token]

        filtered = [
            item
            for item in items
            if (kind == "all" or item["type"] == kind)
            and (not category or item["category"] == category)
        ]
        if tokens:
            filtered = [
                item
                for item in filtered
                if all(token in item["_search"] for token in tokens)
            ]

        def rating_value(item: dict[str, Any]) -> float:
            try:
                return float(item.get("rating") or 0)
            except (TypeError, ValueError):
                return 0.0

        def year_value(item: dict[str, Any]) -> int:
            try:
                return int(str(item.get("year") or "")[:4])
            except ValueError:
                return 0

        if sort == "classic":
            filtered = [
                item
                for item in filtered
                if 1930 <= year_value(item) <= 2005
                and rating_value(item) >= 6.5
            ]

        if sort == "title":
            filtered.sort(key=lambda item: item["_search"])
        elif sort == "year":
            filtered.sort(key=lambda item: (-year_value(item), item["_search"]))
        elif sort == "updated":
            filtered.sort(key=lambda item: item["updated"], reverse=True)
        else:
            filtered.sort(key=lambda item: (-rating_value(item), item["_search"]))

        if tokens:
            filtered.sort(
                key=lambda item: 0
                if item["_search"].startswith(query_norm)
                else 1
            )

        total = len(filtered)
        page = max(int(page), 1)
        start = (page - 1) * per_page
        visible = filtered[start : start + per_page]
        public = [
            {key: value for key, value in item.items() if not key.startswith("_")}
            for item in visible
        ]
        return public, total, per_page
