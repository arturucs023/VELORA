"""Configuración y rutas locales de la aplicación."""

from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path
from typing import Any


APP_NAME = "debrid-pelis"


def _base_dir() -> Path:
    if os.name == "nt":
        root = os.environ.get("APPDATA")
        base = Path(root) if root else Path.home() / "AppData" / "Roaming"
    else:
        root = os.environ.get("XDG_CONFIG_HOME")
        base = Path(root) if root else Path.home() / ".config"
    return base / APP_NAME


CONFIG_DIR = _base_dir()
CONFIG_PATH = CONFIG_DIR / "config.json"
JOBS_PATH = CONFIG_DIR / "jobs.json"
DEFAULT_DOWNLOAD_DIR = Path.home() / "Downloads" / "Pelis"
DEFAULT_STREMIO_ADDONS = ["https://torrentio.strem.fun/"]


def load_config() -> dict[str, Any]:
    if not CONFIG_PATH.exists():
        return {}
    try:
        data = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def atomic_write_json(path: Path, payload: Any, private: bool = False) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=".tmp-", suffix=".json", dir=path.parent)
    tmp = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(payload, handle, indent=2, ensure_ascii=False)
            handle.write("\n")
        os.replace(tmp, path)
    finally:
        try:
            tmp.unlink()
        except FileNotFoundError:
            pass
    if private and os.name != "nt":
        try:
            os.chmod(path, 0o600)
        except OSError:
            pass


def save_config(config: dict[str, Any]) -> None:
    atomic_write_json(CONFIG_PATH, config, private=True)


def api_key() -> str | None:
    """La variable de entorno tiene prioridad sobre el archivo de configuración."""
    from_env = os.environ.get("ALLDEBRID_API_KEY", "").strip()
    if from_env:
        return from_env
    from_file = str(load_config().get("api_key") or "").strip()
    return from_file or None


def api_key_source() -> str | None:
    if os.environ.get("ALLDEBRID_API_KEY", "").strip():
        return "env"
    if str(load_config().get("api_key") or "").strip():
        return "config"
    return None


def tmdb_api_key() -> str | None:
    from_env = os.environ.get("TMDB_API_KEY", "").strip()
    if from_env:
        return from_env
    from_file = str(load_config().get("tmdb_api_key") or "").strip()
    return from_file or None


def tmdb_api_key_source() -> str | None:
    if os.environ.get("TMDB_API_KEY", "").strip():
        return "env"
    if str(load_config().get("tmdb_api_key") or "").strip():
        return "config"
    return None


def download_dir() -> Path:
    raw = str(load_config().get("download_dir") or "").strip()
    return Path(raw).expanduser() if raw else DEFAULT_DOWNLOAD_DIR


def library_dirs() -> list[Path]:
    raw = load_config().get("library_dirs")
    if isinstance(raw, list) and raw:
        return [Path(str(item)).expanduser() for item in raw if str(item).strip()]
    return [download_dir()]


def stremio_addons() -> list[str]:
    raw = load_config().get("stremio_addons")
    if isinstance(raw, list) and raw:
        return [str(item).strip() for item in raw if str(item).strip()]
    return list(DEFAULT_STREMIO_ADDONS)


def player_settings() -> dict[str, str]:
    config = load_config()
    return {
        "player": str(config.get("player") or "auto").strip(),
        "vlc_path": str(config.get("vlc_path") or "").strip(),
    }

