"""Utilidades para interpretar el árbol de archivos de un torrent."""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable, Sequence


VIDEO_EXTS = {
    ".mkv",
    ".mp4",
    ".avi",
    ".m4v",
    ".mov",
    ".wmv",
    ".ts",
    ".m2ts",
    ".mpg",
    ".mpeg",
    ".webm",
    ".ogm",
    ".divx",
    ".vob",
    ".iso",
    ".img",
    ".flv",
    ".rmvb",
    ".3gp",
}

SUB_EXTS = {".srt", ".sub", ".ass", ".ssa", ".vtt", ".idx"}

RESERVED_NAMES = {
    "CON",
    "PRN",
    "AUX",
    "NUL",
    *(f"COM{i}" for i in range(1, 10)),
    *(f"LPT{i}" for i in range(1, 10)),
}

_INVALID_CHARS = re.compile(r'[<>:"/\\|?*\x00-\x1f]')


@dataclass
class FileEntry:
    path: tuple[str, ...]
    size: int
    link: str

    @property
    def name(self) -> str:
        return self.path[-1]

    @property
    def ext(self) -> str:
        return Path(self.name).suffix.lower()

    @property
    def display_path(self) -> str:
        return "/".join(self.path)


def _to_int(value: Any) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return 0


def flatten_files(nodes: Iterable[Any], prefix: tuple[str, ...] = ()) -> list[FileEntry]:
    """Convierte el árbol `files` de AllDebrid en una lista plana."""
    entries: list[FileEntry] = []
    for node in nodes or []:
        if not isinstance(node, dict):
            continue
        name = str(node.get("n") or node.get("name") or "").strip() or "archivo"
        link = node.get("l") or node.get("link")
        if link:
            entries.append(
                FileEntry(
                    path=prefix + (name,),
                    size=_to_int(node.get("s") or node.get("size")),
                    link=str(link),
                )
            )
        children = node.get("e")
        if isinstance(children, list) and children:
            entries.extend(flatten_files(children, prefix + (name,)))
    return entries


def select_entries(
    entries: Sequence[FileEntry], *, all_files: bool = False, subs: bool = False
) -> list[FileEntry]:
    """Por defecto elige los vídeos; si no hay, el archivo más grande."""
    if all_files:
        return list(entries)
    videos = [entry for entry in entries if entry.ext in VIDEO_EXTS]
    if subs:
        subtitles = [entry for entry in entries if entry.ext in SUB_EXTS]
        return videos + subtitles
    if videos:
        return videos
    if entries:
        return [max(entries, key=lambda entry: entry.size)]
    return []


def safe_name(name: str) -> str:
    """Nombre válido en Windows sin perder la extensión."""
    cleaned = _INVALID_CHARS.sub("_", str(name)).strip().rstrip(" .")
    if not cleaned:
        cleaned = "archivo"
    if cleaned.split(".")[0].upper() in RESERVED_NAMES:
        cleaned = "_" + cleaned
    if len(cleaned) > 180:
        path = Path(cleaned)
        suffix = path.suffix[:20]
        cleaned = path.stem[: 180 - len(suffix)] + suffix
    return cleaned


def plan_targets(
    out_dir: Path,
    job_name: str,
    selected: Sequence[FileEntry],
    *,
    flat: bool = False,
) -> list[tuple[FileEntry, Path]]:
    """Calcula la ruta final de cada archivo seleccionado.

    Un solo archivo se guarda directamente en la carpeta de descargas.
    Varios archivos se agrupan en una carpeta con el nombre del trabajo.
    """
    out_dir = Path(out_dir)
    if not selected:
        return []
    if len(selected) == 1 or flat:
        return [(entry, out_dir / safe_name(entry.name)) for entry in selected]

    common_root: str | None = None
    if all(len(entry.path) >= 2 for entry in selected):
        first_parts = {entry.path[0] for entry in selected}
        if len(first_parts) == 1:
            common_root = next(iter(first_parts))

    folder = safe_name(job_name)
    targets: list[tuple[FileEntry, Path]] = []
    for entry in selected:
        relative = (
            entry.path[1:]
            if common_root is not None and entry.path[0] == common_root
            else entry.path
        )
        if not relative:
            relative = (entry.name,)
        parts = [safe_name(part) for part in relative]
        targets.append((entry, out_dir / folder / Path(*parts)))
    return targets


def prepare_dest(dest: Path, expected_size: int | None) -> tuple[Path, bool]:
    """Evita sobrescribir: devuelve (ruta, ya_existe_completo)."""
    dest = Path(dest)
    if not dest.exists() or not dest.is_file():
        return dest, False
    if expected_size and dest.stat().st_size == expected_size:
        return dest, True
    stem, suffix = dest.stem, dest.suffix
    for index in range(2, 1000):
        candidate = dest.with_name(f"{stem} ({index}){suffix}")
        if not candidate.exists():
            return candidate, False
    return dest.with_name(f"{stem} (copia){suffix}"), False
