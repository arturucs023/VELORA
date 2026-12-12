"""Reproducción local con VLC, mpv o el reproductor del sistema."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import webbrowser
from pathlib import Path
from typing import Any
from urllib.parse import urlparse


class PlayerError(Exception):
    pass


def _vlc_candidates() -> list[Path]:
    candidates = []
    if sys.platform == "win32":
        for base in (os.environ.get("ProgramFiles"), os.environ.get("ProgramFiles(x86)")):
            if base:
                candidates.append(Path(base) / "VideoLAN" / "VLC" / "vlc.exe")
    elif sys.platform == "darwin":
        candidates.append(Path("/Applications/VLC.app/Contents/MacOS/VLC"))
    found = shutil.which("vlc")
    if found:
        candidates.append(Path(found))
    return candidates


def _mpv_candidates() -> list[Path]:
    candidates = []
    if sys.platform == "win32":
        for base in (os.environ.get("ProgramFiles"), os.environ.get("ProgramFiles(x86)")):
            if base:
                candidates.append(Path(base) / "mpv" / "mpv.exe")
    found = shutil.which("mpv")
    if found:
        candidates.append(Path(found))
    return candidates


def _first_existing(candidates: list[Path]) -> Path | None:
    for candidate in candidates:
        try:
            if candidate.is_file():
                return candidate
        except OSError:
            continue
    return None


def find_player(settings: dict[str, Any]) -> tuple[str, Path | None]:
    preference = str(settings.get("player") or "auto").lower()
    configured = str(settings.get("vlc_path") or "").strip()
    configured_path = Path(configured).expanduser() if configured else None

    if preference == "system":
        return "system", None

    if preference in ("vlc", "auto"):
        if configured_path and configured_path.is_file():
            return "vlc", configured_path
        vlc = _first_existing(_vlc_candidates())
        if vlc:
            return "vlc", vlc
        if preference == "vlc":
            raise PlayerError(
                "No se encontró VLC. Instálalo o indica la ruta de vlc.exe en Ajustes."
            )

    if preference in ("mpv", "auto"):
        mpv = _first_existing(_mpv_candidates())
        if mpv:
            return "mpv", mpv
        if preference == "mpv":
            raise PlayerError(
                "No se encontró mpv. Instálalo o pon el reproductor en 'Sistema'."
            )

    return "system", None


def _is_url(target: str) -> bool:
    return urlparse(target).scheme in ("http", "https")


def play(target: str, settings: dict[str, Any]) -> str:
    target = str(target or "").strip()
    if not target:
        raise PlayerError("No hay nada que reproducir")
    is_url = _is_url(target)
    if not is_url:
        path = Path(target).expanduser()
        if not path.is_file():
            raise PlayerError(f"No existe el archivo: {path}")
        target = str(path)

    player, executable = find_player(settings)
    if player in ("vlc", "mpv") and executable is not None:
        command = [str(executable)]
        if is_url:
            command.append("--network-caching=3000")
        command.append(target)
        try:
            subprocess.Popen(
                command,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                stdin=subprocess.DEVNULL,
                close_fds=True,
                creationflags=subprocess.DETACHED_PROCESS if sys.platform == "win32" else 0,
            )
        except OSError as exc:
            raise PlayerError(f"No se pudo abrir {player}: {exc}") from exc
        return "VLC" if player == "vlc" else "mpv"

    preference = str(settings.get("player") or "auto").lower()
    if is_url and preference != "system":
        raise PlayerError(
            "No se encontró VLC ni mpv. Instala VLC o indica su ruta en Ajustes "
            "para ver en directo."
        )

    # Reproductor del sistema
    try:
        if is_url:
            webbrowser.open(target)
            return "el navegador"
        if sys.platform == "win32":
            os.startfile(target)  # type: ignore[attr-defined]
            return "el reproductor del sistema"
        if sys.platform == "darwin":
            subprocess.Popen(["open", target])
            return "el reproductor del sistema"
        subprocess.Popen(["xdg-open", target])
        return "el reproductor del sistema"
    except OSError as exc:
        raise PlayerError(f"No se pudo abrir el reproductor: {exc}") from exc


def describe_player(settings: dict[str, Any]) -> str:
    preference = str(settings.get("player") or "auto").lower()
    try:
        player, executable = find_player(settings)
    except PlayerError as exc:
        return str(exc)
    if player == "system":
        if preference == "system":
            return "Reproductor del sistema"
        return (
            "Sin VLC ni mpv detectados: los archivos locales usarán el sistema; "
            "para ver en directo instala VLC o indica su ruta."
        )
    return f"{player.upper()} ({executable})"
