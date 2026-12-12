"""Descarga HTTP con reanudación y verificación de tamaño."""

from __future__ import annotations

import re
import sys
import time
from pathlib import Path
from typing import Any

import requests

from . import ui


USER_AGENT = "debrid-pelis/1.0"
CHUNK_SIZE = 256 * 1024


class DownloadError(Exception):
    pass


class DownloadCancelled(DownloadError):
    """La descarga se detuvo a petición del usuario."""


class DirectLinkError(DownloadError):
    """El enlace directo de AllDebrid ya no sirve (caducado, 403, 404...)."""

    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status


class _TransientHttpError(Exception):
    def __init__(self, status: int):
        super().__init__(f"HTTP {status}")
        self.status = status


class Downloader:
    def __init__(self) -> None:
        self.session = requests.Session()
        self.session.headers.update({"User-Agent": USER_AGENT})

    def download(
        self,
        url: str,
        dest: Path,
        expected_size: int | None = None,
        *,
        on_progress: Any = None,
        should_cancel: Any = None,
    ) -> Path:
        dest = Path(dest)
        dest.parent.mkdir(parents=True, exist_ok=True)
        part = dest.with_name(dest.name + ".part")
        expected_size = expected_size or None

        last_error: Exception | None = None
        for attempt in range(1, 6):
            try:
                self._download_once(
                    url,
                    part,
                    expected_size,
                    on_progress=on_progress,
                    should_cancel=should_cancel,
                )
            except (DownloadCancelled, DirectLinkError):
                raise
            except _TransientHttpError as exc:
                last_error = exc
                if attempt == 5:
                    break
                wait = min(2**attempt, 20)
                print(
                    f"  Aviso: AllDebrid respondió {exc.status}; reintento "
                    f"{attempt}/4 en {wait}s...",
                    file=sys.stderr,
                )
                time.sleep(wait)
                continue
            except requests.RequestException as exc:
                last_error = exc
                if attempt == 5:
                    break
                wait = min(2**attempt, 20)
                print(
                    f"  Aviso: corte de red ({exc.__class__.__name__}); reintento "
                    f"{attempt}/4 en {wait}s...",
                    file=sys.stderr,
                )
                time.sleep(wait)
                continue
            except OSError as exc:
                raise DownloadError(f"No se pudo escribir {dest}: {exc}") from exc

            actual = part.stat().st_size if part.exists() else 0
            if expected_size is not None and actual != expected_size:
                last_error = DownloadError(
                    f"Tamaño incompleto: {ui.human_size(actual)} de "
                    f"{ui.human_size(expected_size)}"
                )
                if actual > expected_size:
                    part.unlink(missing_ok=True)
                if attempt == 5:
                    break
                continue

            if actual == 0:
                raise DownloadError("La descarga quedó vacía")

            try:
                part.replace(dest)
            except OSError as exc:
                raise DownloadError(f"No se pudo mover el archivo final: {exc}") from exc
            return dest

        message = str(last_error) if last_error else "error desconocido"
        raise DownloadError(
            f"No se pudo descargar {dest.name} tras varios intentos: {message}"
        )

    # ------------------------------------------------------------------ paso

    def _download_once(
        self,
        url: str,
        part: Path,
        expected_size: int | None,
        restarted: bool = False,
        *,
        on_progress: Any = None,
        should_cancel: Any = None,
    ) -> None:
        if should_cancel is not None and should_cancel():
            raise DownloadCancelled("Descarga cancelada")
        offset = part.stat().st_size if part.exists() else 0

        if expected_size is not None:
            if offset == expected_size:
                return
            if offset > expected_size:
                part.unlink(missing_ok=True)
                offset = 0

        headers = {"Range": f"bytes={offset}-"} if offset else {}
        with self.session.get(
            url,
            headers=headers,
            stream=True,
            timeout=(30, 120),
            allow_redirects=True,
        ) as response:
            status = response.status_code

            if status == 416:
                if expected_size is not None and offset >= expected_size:
                    return
                if restarted:
                    raise DownloadError("El servidor rechazó la reanudación")
                part.unlink(missing_ok=True)
                return self._download_once(
                    url,
                    part,
                    expected_size,
                    restarted=True,
                    on_progress=on_progress,
                    should_cancel=should_cancel,
                )

            if status in (401, 403, 404, 410):
                raise DirectLinkError(
                    status, f"Enlace directo no disponible (HTTP {status})"
                )
            if status in (429, 500, 502, 503, 504):
                raise _TransientHttpError(status)
            if status not in (200, 206):
                raise DownloadError(f"Respuesta inesperada del servidor (HTTP {status})")

            content_range = response.headers.get("Content-Range", "")
            if status == 206 and offset:
                match = re.match(r"bytes\s+(\d+)-", content_range)
                if match and int(match.group(1)) != offset:
                    if restarted:
                        raise DownloadError("Respuesta Range incoherente")
                    part.unlink(missing_ok=True)
                    return self._download_once(
                        url,
                        part,
                        expected_size,
                        restarted=True,
                        on_progress=on_progress,
                        should_cancel=should_cancel,
                    )
                mode = "ab"
            elif status == 200 and offset:
                # El servidor ignoró el Range: hay que empezar de cero.
                offset = 0
                mode = "wb"
            else:
                mode = "ab" if offset else "wb"

            length = response.headers.get("Content-Length")
            try:
                length_int = int(length) if length else 0
            except ValueError:
                length_int = 0

            total = expected_size
            if total is None:
                match = re.match(r"bytes\s+\d+-\d+/(\d+)", content_range)
                if match:
                    total = int(match.group(1))
                elif length_int:
                    total = offset + length_int if status == 206 else length_int

            progress = None if on_progress else ui.Progress(
                part.name.removesuffix(".part"), total
            )
            if progress is not None:
                progress.update(offset)
            elif on_progress is not None:
                on_progress(offset, total)
            downloaded = offset
            try:
                with part.open(mode) as handle:
                    for chunk in response.iter_content(CHUNK_SIZE):
                        if not chunk:
                            continue
                        if should_cancel is not None and should_cancel():
                            raise DownloadCancelled("Descarga cancelada")
                        handle.write(chunk)
                        downloaded += len(chunk)
                        if progress is not None:
                            progress.update(downloaded)
                        elif on_progress is not None:
                            on_progress(downloaded, total)
            finally:
                if progress is not None:
                    progress.finish()
