"""Metadatos en castellano vía Wikidata y Wikipedia (sin API key)."""

from __future__ import annotations

import hashlib
import json
import re
import threading
import time
from pathlib import Path
from typing import Any, Iterable
from urllib.parse import quote, unquote

import requests

from ..config import CONFIG_DIR, atomic_write_json
from .catalog import background_url, poster_url


CACHE_PATH = CONFIG_DIR / "spanish_metadata.json"
SPARQL_URL = "https://query.wikidata.org/sparql"
WIKIDATA_API = "https://www.wikidata.org/w/api.php"
WIKI_SUMMARY = "https://es.wikipedia.org/api/rest_v1/page/summary/"
USER_AGENT = "debrid-pelis/1.2 (local media app)"

HIT_TTL = 30 * 24 * 3600
MISS_TTL = 7 * 24 * 3600
SEARCH_TTL = 24 * 3600

FILM_TYPES = {
    "Q11424",  # film
    "Q202866",  # animated film
    "Q506240",  # television film
    "Q93204",  # documentary film
    "Q18011172",  # film project
}
SERIES_TYPES = {
    "Q5398426",  # television series
    "Q1259759",  # miniseries
    "Q526877",  # web series
    "Q117467246",  # animated series
    "Q63952888",  # television series season? (kept harmless)
}
IMDB_RE = re.compile(r"^tt\d{5,}$")
_MISSING = object()


def _norm_ids(ids: Iterable[str]) -> list[str]:
    seen = set()
    result = []
    for value in ids:
        value = str(value or "").strip()
        if IMDB_RE.match(value) and value not in seen:
            seen.add(value)
            result.append(value)
    return result


class SpanishMetadata:
    def __init__(self, path: Path = CACHE_PATH):
        self.path = path
        self.lock = threading.RLock()
        self.cache: dict[str, dict[str, Any]] = {}
        self.dirty = False
        self._load()

    # ------------------------------------------------------------- cache

    def _load(self) -> None:
        if not self.path.exists():
            return
        try:
            payload = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return
        if isinstance(payload, dict):
            self.cache = {
                str(key): value for key, value in payload.items() if isinstance(value, dict)
            }

    def _get(self, key: str, ttl: float) -> Any:
        with self.lock:
            entry = self.cache.get(key)
            if not isinstance(entry, dict):
                return _MISSING
            if time.time() - float(entry.get("ts") or 0) > ttl:
                self.cache.pop(key, None)
                return _MISSING
            return entry.get("value", None)

    def _set(self, key: str, value: Any) -> None:
        with self.lock:
            self.cache[key] = {"ts": time.time(), "value": value}
            self.dirty = True

    def _save(self) -> None:
        with self.lock:
            if not self.dirty:
                return
            try:
                atomic_write_json(self.path, self.cache)
                self.dirty = False
            except OSError:
                pass

    # ------------------------------------------------------------- lookup

    def lookup(self, imdb_id: str) -> dict[str, Any] | None:
        imdb_id = str(imdb_id or "").strip()
        if not IMDB_RE.match(imdb_id):
            return None
        key = f"lookup:{imdb_id}"
        cached = self._get(key, HIT_TTL)
        if cached is not _MISSING:
            return cached

        item = self._wikidata_item(imdb_id)
        if item is None:
            return None

        result: dict[str, Any] = {
            "title": item.get("label") or None,
            "description": None,
            "url": None,
            "thumbnail": None,
            "source": "Wikidata",
        }
        article = item.get("article")
        if article:
            summary = self._wikipedia_summary(article)
            if summary:
                result["title"] = result["title"] or summary.get("title") or None
                if summary.get("type") != "disambiguation":
                    result["description"] = summary.get("extract") or None
                result["url"] = summary.get("url")
                result["thumbnail"] = summary.get("thumbnail")
                if result["description"]:
                    result["source"] = "Wikipedia"

        if not result["title"] and not result["description"]:
            # Si había artículo, el fallo puede ser temporal: no cachear el fallo.
            if not article:
                self._set(key, None)
                self._save()
            return None
        self._set(key, result)
        self._save()
        return result

    def _wikidata_item(self, imdb_id: str) -> dict[str, Any] | None:
        query = f'''
SELECT ?labelEs ?labelEn ?article WHERE {{
  ?item wdt:P345 "{imdb_id}" .
  OPTIONAL {{ ?item rdfs:label ?labelEs FILTER(LANG(?labelEs) = "es") }}
  OPTIONAL {{ ?item rdfs:label ?labelEn FILTER(LANG(?labelEn) = "en") }}
  OPTIONAL {{ ?article schema:about ?item; schema:isPartOf <https://es.wikipedia.org/>. }}
}} LIMIT 5'''
        try:
            response = requests.get(
                SPARQL_URL,
                params={"query": query, "format": "json"},
                headers={"User-Agent": USER_AGENT, "Accept": "application/sparql-results+json"},
                timeout=(6, 18),
            )
            if response.status_code != 200:
                return None
            rows = response.json().get("results", {}).get("bindings", [])
        except (requests.RequestException, ValueError):
            return None

        label_es = None
        label_en = None
        article = None
        for row in rows:
            label_es = label_es or (row.get("labelEs") or {}).get("value")
            label_en = label_en or (row.get("labelEn") or {}).get("value")
            article = article or (row.get("article") or {}).get("value")
        label = label_es or label_en
        if not label and not article:
            return None
        return {"label": label, "article": article}

    def _wikipedia_summary(self, article_url: str) -> dict[str, Any] | None:
        try:
            title = unquote(article_url.split("/wiki/", 1)[1])
        except (IndexError, ValueError):
            return None
        url = WIKI_SUMMARY + quote(title, safe="")
        try:
            response = requests.get(
                url,
                headers={"User-Agent": USER_AGENT, "Accept": "application/json"},
                timeout=(6, 15),
            )
            if response.status_code != 200:
                return None
            payload = response.json()
        except (requests.RequestException, ValueError):
            return None
        content_urls = payload.get("content_urls") or {}
        desktop = content_urls.get("desktop") or {}
        thumbnail = payload.get("thumbnail") or {}
        extract = str(payload.get("extract") or "").strip()
        if len(extract) > 1400:
            extract = extract[:1400].rsplit(" ", 1)[0] + "…"
        return {
            "title": str(payload.get("title") or "").strip() or None,
            "extract": extract,
            "url": desktop.get("page"),
            "thumbnail": thumbnail.get("source"),
            "type": payload.get("type"),
        }

    # ------------------------------------------------------ títulos en lote

    def localize_titles(self, imdb_ids: Iterable[str]) -> dict[str, str]:
        ids = _norm_ids(imdb_ids)
        if not ids:
            return {}
        digest = hashlib.sha1(",".join(ids).encode("utf-8")).hexdigest()
        key = f"titles:{digest}"
        cached = self._get(key, HIT_TTL)
        if cached is not _MISSING:
            return cached or {}

        values = " ".join(f'"{imdb_id}"' for imdb_id in ids)
        query = f'''
SELECT ?imdb ?labelEs ?labelEn WHERE {{
  VALUES ?imdb {{ {values} }}
  ?item wdt:P345 ?imdb .
  OPTIONAL {{ ?item rdfs:label ?labelEs FILTER(LANG(?labelEs) = "es") }}
  OPTIONAL {{ ?item rdfs:label ?labelEn FILTER(LANG(?labelEn) = "en") }}
}}'''
        try:
            response = requests.get(
                SPARQL_URL,
                params={"query": query, "format": "json"},
                headers={"User-Agent": USER_AGENT, "Accept": "application/sparql-results+json"},
                timeout=(6, 25),
            )
            if response.status_code != 200:
                return {}
            rows = response.json().get("results", {}).get("bindings", [])
        except (requests.RequestException, ValueError):
            return {}

        labels: dict[str, str] = {}
        for row in rows:
            imdb_id = str((row.get("imdb") or {}).get("value") or "")
            label = str(
                (row.get("labelEs") or {}).get("value")
                or (row.get("labelEn") or {}).get("value")
                or ""
            ).strip()
            if imdb_id and label:
                labels[imdb_id] = label
        self._set(key, labels)
        self._save()
        return labels

    # ------------------------------------------------------------ búsqueda

    def search(self, query: str, kind: str = "all") -> list[dict[str, Any]]:
        query = (query or "").strip()
        if not query:
            return []
        kind = kind if kind in ("movie", "series", "all") else "all"
        key = f"search:{kind}:{query.lower()}"
        cached = self._get(key, SEARCH_TTL)
        if cached is not _MISSING:
            return cached or []

        try:
            search_response = requests.get(
                WIKIDATA_API,
                params={
                    "action": "wbsearchentities",
                    "search": query,
                    "language": "es",
                    "uselang": "es",
                    "type": "item",
                    "limit": 25,
                    "format": "json",
                },
                headers={"User-Agent": USER_AGENT},
                timeout=(6, 20),
            )
            if search_response.status_code != 200:
                return []
            search_items = search_response.json().get("search", [])
        except (requests.RequestException, ValueError):
            return []
        qids = [item.get("id") for item in search_items if item.get("id")]
        if not qids:
            self._set(key, [])
            self._save()
            return []
        search_labels = {
            item.get("id"): str(item.get("label") or "").strip()
            for item in search_items
            if item.get("id")
        }
        search_descriptions = {
            item.get("id"): str(item.get("description") or "").strip()
            for item in search_items
            if item.get("id")
        }

        try:
            entity_response = requests.get(
                WIKIDATA_API,
                params={
                    "action": "wbgetentities",
                    "ids": "|".join(qids),
                    "props": "claims|labels|descriptions",
                    "languages": "es|en|mul",
                    "format": "json",
                },
                headers={"User-Agent": USER_AGENT},
                timeout=(6, 20),
            )
            if entity_response.status_code != 200:
                return []
            entities = entity_response.json().get("entities", {})
        except (requests.RequestException, ValueError):
            return []

        results: list[dict[str, Any]] = []
        seen: set[str] = set()
        for qid in qids:
            entity = entities.get(qid)
            if not isinstance(entity, dict):
                continue
            labels = entity.get("labels") or {}
            descriptions = entity.get("descriptions") or {}
            name = str(
                (labels.get("es") or labels.get("en") or labels.get("mul") or {}).get("value")
                or search_labels.get(qid)
                or ""
            ).strip()
            description = str(
                (descriptions.get("es") or descriptions.get("en") or {}).get("value")
                or search_descriptions.get(qid)
                or ""
            ).strip()
            claims = entity.get("claims") or {}
            type_ids = set()
            for claim in claims.get("P31", []):
                value = (
                    claim.get("mainsnak", {})
                    .get("datavalue", {})
                    .get("value", {})
                )
                if isinstance(value, dict) and value.get("id"):
                    type_ids.add(value["id"])
            is_movie = bool(type_ids & FILM_TYPES) or "película" in description.lower()
            is_series = bool(type_ids & SERIES_TYPES) or "serie de televisión" in description.lower()
            if not is_movie and not is_series:
                continue
            if kind == "movie" and not is_movie:
                continue
            if kind == "series" and not is_series:
                continue
            imdb_id = None
            for claim in claims.get("P345", []):
                value = (
                    claim.get("mainsnak", {})
                    .get("datavalue", {})
                    .get("value")
                )
                if isinstance(value, str) and value.startswith("tt"):
                    imdb_id = value
                    break
            if not imdb_id or imdb_id in seen or not name:
                continue
            seen.add(imdb_id)
            year = ""
            for claim in claims.get("P577", []):
                value = (
                    claim.get("mainsnak", {})
                    .get("datavalue", {})
                    .get("value", {})
                )
                if isinstance(value, dict) and value.get("time"):
                    raw = str(value["time"])
                    match = re.match(r"\+(\d{4})", raw)
                    if match:
                        year = match.group(1)
                        break
            result_type = "series" if is_series and not is_movie else "movie"
            results.append(
                {
                    "id": imdb_id,
                    "type": result_type,
                    "name": name,
                    "poster": poster_url(imdb_id),
                    "background": background_url(imdb_id),
                    "releaseInfo": year,
                    "year": year,
                    "rating": "",
                    "description": description,
                    "metadata_source": "Wikidata",
                }
            )
        self._set(key, results)
        self._save()
        return results
