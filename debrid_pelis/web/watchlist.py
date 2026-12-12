"""Lista personal: guardadas, pendientes y vistas."""

from __future__ import annotations

import json
import threading
import time
from pathlib import Path
from typing import Any

from ..config import CONFIG_DIR, atomic_write_json


WATCHLIST_PATH = CONFIG_DIR / "watchlist.json"
STATUSES = {"guardada", "pendiente", "vista"}
STATUS_LABELS = {
    "guardada": "Guardadas",
    "pendiente": "Pendientes",
    "vista": "Vistas",
}


class WatchlistError(ValueError):
    pass


def item_key(item_type: str, item_id: str) -> str:
    return f"{item_type}:{item_id}".strip(":")


class Watchlist:
    def __init__(self, path: Path = WATCHLIST_PATH):
        self.path = path
        self.lock = threading.RLock()
        self.items: dict[str, dict[str, Any]] = {}
        self._load()

    def _load(self) -> None:
        if not self.path.exists():
            return
        try:
            payload = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return
        items = payload.get("items") if isinstance(payload, dict) else payload
        if not isinstance(items, dict):
            return
        self.items = {
            str(key): value
            for key, value in items.items()
            if isinstance(value, dict)
        }

    def _save(self) -> None:
        atomic_write_json(self.path, {"items": self.items})

    def all(self) -> list[dict[str, Any]]:
        with self.lock:
            items = [dict(item) for item in self.items.values()]
        items.sort(key=lambda item: float(item.get("updated") or 0), reverse=True)
        return items

    def by_status(self, status: str) -> list[dict[str, Any]]:
        return [item for item in self.all() if item.get("status") == status]

    def counts(self) -> dict[str, int]:
        items = self.all()
        return {
            status: sum(1 for item in items if item.get("status") == status)
            for status in STATUSES
        }

    def get(self, item_type: str, item_id: str) -> dict[str, Any] | None:
        with self.lock:
            item = self.items.get(item_key(item_type, item_id))
            return dict(item) if item else None

    def set(self, payload: dict[str, Any], status: str) -> dict[str, Any]:
        item_type = str(payload.get("type") or "").strip()
        item_id = str(payload.get("id") or "").strip()
        name = str(payload.get("name") or "").strip()
        if item_type not in ("movie", "series") or not item_id or not name:
            raise WatchlistError("Ficha incompleta")
        if status not in STATUSES:
            raise WatchlistError("Estado no válido")
        key = item_key(item_type, item_id)
        item = {
            "key": key,
            "id": item_id,
            "type": item_type,
            "name": name,
            "poster": str(payload.get("poster") or "").strip() or None,
            "background": str(payload.get("background") or "").strip() or None,
            "year": str(payload.get("year") or "").strip(),
            "rating": str(payload.get("rating") or "").strip(),
            "rating_source": str(payload.get("rating_source") or "TMDB").strip(),
            "status": status,
            "updated": time.time(),
        }
        with self.lock:
            self.items[key] = item
            self._save()
        return dict(item)

    def remove(self, item_type: str, item_id: str) -> bool:
        key = item_key(item_type, item_id)
        with self.lock:
            if key not in self.items:
                return False
            self.items.pop(key, None)
            self._save()
            return True
