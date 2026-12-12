"""Gestor de descargas y reproducciones en segundo plano para la app web."""

from __future__ import annotations

import logging
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import requests

from ..api import AllDebrid, AllDebridError
from ..config import api_key, download_dir, player_settings
from ..download import (
    DirectLinkError,
    DownloadCancelled,
    DownloadError,
    Downloader,
)
from ..errors import describe_error
from ..files import (
    VIDEO_EXTS,
    FileEntry,
    flatten_files,
    prepare_dest,
    safe_name,
)
from ..jobs import Job, JobStore
from .player import PlayerError, play


MAGNET_STATUS = {
    0: "En cola",
    1: "Descargando en AllDebrid",
    2: "Procesando",
    3: "Preparando archivos",
    4: "Listo en AllDebrid",
    5: "Error al subir",
    6: "Error al descomprimir",
    7: "Sin peers (20 min)",
    8: "Archivo demasiado grande",
    9: "Error interno",
    10: "Tiempo excedido (72 h)",
    11: "Borrado en el host",
    12: "Procesamiento fallido",
    13: "Procesamiento fallido",
    14: "Error con el tracker",
    15: "Sin peers disponibles",
}

RETRYABLE_UNLOCK = {
    "LINK_TOO_MANY_DOWNLOADS",
    "LINK_HOST_FULL",
    "LINK_HOST_UNAVAILABLE",
    "LINK_TEMPORARY_UNAVAILABLE",
    "LINK_ERROR",
    "NETWORK",
}

TERMINAL_PHASES = {"completado", "error", "cancelado"}

logger = logging.getLogger(__name__)


def _int(value: Any) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return 0


def _normalize(value: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", (value or "").lower()).strip()


@dataclass
class JobState:
    phase: str = "preparando"
    message: str = "Preparando..."
    downloaded: int = 0
    total: int = 0
    speed: float = 0.0
    progress: float = 0.0
    path: str | None = None
    stream_url: str | None = None
    error: str | None = None
    updated: float = field(default_factory=time.time)
    cancel: threading.Event = field(default_factory=threading.Event)


class DownloadManager:
    def __init__(self, store: JobStore | None = None, max_workers: int = 2):
        self.store = store if store is not None else JobStore()
        self.lock = threading.RLock()
        self.active: dict[int, JobState] = {}
        self.streams: dict[str, JobState] = {}
        self._stream_context: dict[str, dict[str, Any]] = {}
        self._stream_counter = 0
        self.executor = ThreadPoolExecutor(
            max_workers=max_workers, thread_name_prefix="debrid"
        )

    # --------------------------------------------------------------- público

    def add_download(self, payload: dict[str, Any]) -> int:
        source = str(
            payload.get("magnet") or payload.get("url") or payload.get("source") or ""
        ).strip()
        if not source:
            raise ValueError("Falta el enlace o magnet")
        if payload.get("direct"):
            raise ValueError("Esta fuente online es solo para ver en directo")

        password = str(payload.get("password") or "").strip() or None
        api = AllDebrid(api_key())
        is_magnet = source.lower().startswith("magnet:") or bool(
            re.fullmatch(r"[0-9a-fA-F]{40}|[0-9a-fA-F]{64}", source)
        )

        if is_magnet:
            result = api.upload_magnets([source])
            if not result or not isinstance(result[0], dict):
                raise AllDebridError("MAGNET_ERROR", "No se pudo subir el magnet")
            magnet = result[0]
            if magnet.get("error"):
                error = magnet["error"] if isinstance(magnet["error"], dict) else {}
                raise AllDebridError(
                    str(error.get("code") or "MAGNET_ERROR"),
                    str(error.get("message") or "No se pudo subir el magnet"),
                )
            magnet_id = _int(magnet.get("id")) or None
            with self.lock:
                existing = self.store.find(magnet_id=magnet_id) if magnet_id else None
                if existing is not None:
                    self._apply_payload(existing, payload)
                    self.store.save()
                    self._spawn(existing.id)
                    return existing.id
                job = self.store.add(
                    "magnet",
                    source,
                    str(magnet.get("name") or payload.get("name") or "magnet"),
                    _int(magnet.get("size")) or None,
                    magnet_id=magnet_id,
                )
                self._apply_payload(job, payload)
                ready = bool(magnet.get("ready"))
                job.status = "Listo" if ready else "En cola"
                job.status_code = 4 if ready else 0
                job.origin = "web"
                self.store.save()
        else:
            if urlparse(source).scheme not in ("http", "https"):
                raise ValueError("La fuente no es un magnet ni un enlace http(s)")
            infos = api.link_infos([source], password=password)
            if not infos or not isinstance(infos[0], dict):
                raise AllDebridError("LINK_ERROR", "No se pudo leer el enlace")
            info = infos[0]
            if info.get("error"):
                error = info["error"] if isinstance(info["error"], dict) else {}
                raise AllDebridError(
                    str(error.get("code") or "LINK_ERROR"),
                    str(error.get("message") or "No se pudo leer el enlace"),
                )
            with self.lock:
                existing = self.store.find(source=source)
                if existing is not None:
                    self._apply_payload(existing, payload)
                    self.store.save()
                    self._spawn(existing.id)
                    return existing.id
                job = self.store.add(
                    "link",
                    source,
                    str(info.get("filename") or payload.get("name") or "enlace"),
                    _int(info.get("size")) or None,
                    password=password,
                )
                self._apply_payload(job, payload)
                job.origin = "web"
                self.store.save()

        self._spawn(job.id)
        return job.id

    def add_stream(self, payload: dict[str, Any]) -> str:
        source = str(payload.get("magnet") or payload.get("url") or "").strip()
        if not source:
            raise ValueError("Falta el enlace o magnet")
        password = str(payload.get("password") or "").strip() or None
        is_magnet = source.lower().startswith("magnet:") or bool(
            re.fullmatch(r"[0-9a-fA-F]{40}|[0-9a-fA-F]{64}", source)
        )
        is_direct = bool(payload.get("direct")) and not is_magnet
        context: dict[str, Any] = {
            "kind": "direct" if is_direct else "magnet" if is_magnet else "link",
            "source": source,
            "password": password,
            "name": str(payload.get("name") or ""),
            "file_hint": str(payload.get("filename") or payload.get("name") or ""),
            "season": _int(payload.get("season")) or None,
            "episode": _int(payload.get("episode")) or None,
            "browser": bool(payload.get("browser")),
        }

        if is_magnet:
            api = AllDebrid(api_key())
            result = api.upload_magnets([source])
            if not result or not isinstance(result[0], dict):
                raise AllDebridError("MAGNET_ERROR", "No se pudo subir el magnet")
            magnet = result[0]
            if magnet.get("error"):
                error = magnet["error"] if isinstance(magnet["error"], dict) else {}
                raise AllDebridError(
                    str(error.get("code") or "MAGNET_ERROR"),
                    str(error.get("message") or "No se pudo subir el magnet"),
                )
            context["magnet_id"] = _int(magnet.get("id")) or None
            context["name"] = context["name"] or str(magnet.get("name") or "")
            context["size"] = _int(magnet.get("size")) or None
        else:
            if urlparse(source).scheme not in ("http", "https"):
                raise ValueError("La fuente no es un magnet ni un enlace http(s)")
            if not is_direct:
                api = AllDebrid(api_key())

        with self.lock:
            self._stream_counter += 1
            stream_id = f"s{self._stream_counter}"
            state = JobState(phase="preparando", message="Preparando reproducción...")
            self.streams[stream_id] = state
            self._stream_context[stream_id] = context
        self.executor.submit(self._run_stream, stream_id, state, context)
        return stream_id

    def snapshot(self) -> dict[str, Any]:
        now = time.time()
        with self.lock:
            active = dict(self.active)
            jobs = self.store.all()
            self._cleanup_streams(now)

        items = []
        for job in jobs:
            state = active.get(job.id)
            item = self._job_snapshot(job, state, now)
            items.append(item)
        items.sort(key=lambda item: (not item["active"], -item["created"]))
        return {"jobs": items, "download_dir": str(download_dir())}

    def get_stream(self, stream_id: str) -> dict[str, Any] | None:
        with self.lock:
            self._cleanup_streams(time.time())
            state = self.streams.get(stream_id)
            if state is None:
                return None
            return {
                "id": stream_id,
                "phase": state.phase,
                "message": state.message,
                "error": state.error,
                "progress": state.progress,
                "downloaded": state.downloaded,
                "total": state.total,
                "speed": state.speed,
                "stream_url": state.stream_url,
            }

    def cancel(self, job_id: int) -> bool:
        with self.lock:
            state = self.active.get(job_id)
            if state is None or state.phase in TERMINAL_PHASES:
                return False
            state.message = "Cancelando..."
            state.cancel.set()
            return True

    def cancel_stream(self, stream_id: str) -> bool:
        with self.lock:
            state = self.streams.get(stream_id)
            if state is None:
                return False
            state.message = "Cancelando..."
            state.cancel.set()
            return True

    def retry(self, job_id: int) -> bool:
        with self.lock:
            job = self.store.get(job_id)
            if job is None:
                return False
            state = self.active.get(job_id)
            if state is not None and state.phase not in TERMINAL_PHASES:
                return False
        return self._spawn(job_id)

    def remove(self, job_id: int) -> bool:
        with self.lock:
            state = self.active.get(job_id)
            if state is not None:
                state.cancel.set()
                self.active.pop(job_id, None)
            job = self.store.remove(job_id)
            return job is not None

    # ------------------------------------------------------------- internos

    def _apply_payload(self, job: Job, payload: dict[str, Any]) -> None:
        for field_name in ("imdb_id", "year", "poster", "file_hint", "quality"):
            value = payload.get(field_name)
            if value:
                setattr(job, field_name, str(value))
        filename = payload.get("filename")
        if filename:
            job.file_hint = str(filename)
        for field_name in ("season", "episode"):
            value = payload.get(field_name)
            if value not in (None, ""):
                parsed = _int(value)
                if parsed:
                    setattr(job, field_name, parsed)

    def _spawn(self, job_id: int) -> bool:
        with self.lock:
            current = self.active.get(job_id)
            if current is not None and current.phase not in TERMINAL_PHASES:
                return False
            state = JobState(phase="preparando", message="Preparando...")
            self.active[job_id] = state
        self.executor.submit(self._run_download, job_id, state)
        return True

    def _run_download(self, job_id: int, state: JobState) -> None:
        api = AllDebrid(api_key())
        downloader = Downloader()
        try:
            with self.lock:
                job = self.store.get(job_id)
            if job is None:
                raise DownloadError("El trabajo ya no existe")
            with self.lock:
                job.origin = job.origin or "web"
                self.store.save()
            if job.kind == "magnet":
                self._process_magnet(api, job, state, downloader, stream=False)
            else:
                self._process_link(api, job, state, downloader, stream=False)
            if state.phase not in ("completado", "reproduciendo"):
                state.phase = "completado"
                state.message = "Completado"
                state.progress = 1
        except DownloadCancelled:
            state.phase = "cancelado"
            state.message = "Cancelado"
            state.error = None
        except AllDebridError as exc:
            state.phase = "error"
            state.message = "Error"
            state.error = describe_error(exc)
        except (DownloadError, PlayerError) as exc:
            state.phase = "error"
            state.message = "Error"
            state.error = str(exc)
        except Exception as exc:  # noqa: BLE001 - la app no debe caerse por un job
            logger.exception("Error inesperado en el trabajo %s", job_id)
            state.phase = "error"
            state.message = "Error"
            state.error = f"Error inesperado: {exc}"
        finally:
            state.updated = time.time()
            with self.lock:
                self.store.save()

    def _run_stream(
        self, stream_id: str, state: JobState, context: dict[str, Any]
    ) -> None:
        try:
            if context["kind"] == "direct":
                if context.get("browser"):
                    state.phase = "listo"
                    state.message = "Listo para reproducir"
                    state.stream_url = str(context["source"])
                    state.progress = 1
                    return
                state.message = "Comprobando fuente..."
                state.updated = time.time()
                self._validate_direct(str(context["source"]))
                state.message = "Abriendo reproductor..."
                state.updated = time.time()
                player_name = play(str(context["source"]), player_settings())
                state.phase = "reproduciendo"
                state.message = f"Reproduciendo en {player_name}"
                state.stream_url = str(context["source"])
                state.progress = 1
                return

            api = AllDebrid(api_key())
            if context["kind"] == "magnet":
                magnet_id = context.get("magnet_id")
                if not magnet_id:
                    result = api.upload_magnets([context["source"]])
                    if not result or not isinstance(result[0], dict):
                        raise AllDebridError("MAGNET_ERROR", "No se pudo subir el magnet")
                    magnet = result[0]
                    if magnet.get("error"):
                        error = magnet["error"] if isinstance(magnet["error"], dict) else {}
                        raise AllDebridError(
                            str(error.get("code") or "MAGNET_ERROR"),
                            str(error.get("message") or "No se pudo subir el magnet"),
                        )
                    magnet_id = _int(magnet.get("id")) or None
                    context["magnet_id"] = magnet_id
                self._wait_magnet(api, magnet_id, state)
                entries = self._magnet_entries(api, magnet_id, state)
                entry = self._select_entry(
                    entries,
                    file_hint=context.get("file_hint"),
                    season=context.get("season"),
                    episode=context.get("episode"),
                )
                direct = self._unlock(api, entry.link, None, state)
            else:
                direct = self._unlock(
                    api, context["source"], context.get("password"), state
                )

            direct_link = str(direct.get("link") or "")
            if context.get("browser"):
                state.phase = "listo"
                state.message = "Listo para reproducir"
                state.stream_url = direct_link
                state.progress = 1
                return
            state.message = "Abriendo reproductor..."
            state.updated = time.time()
            player_name = play(direct_link, player_settings())
            state.phase = "reproduciendo"
            state.message = f"Reproduciendo en {player_name}"
            state.stream_url = direct_link
            state.progress = 1
        except DownloadCancelled:
            state.phase = "cancelado"
            state.message = "Cancelado"
        except AllDebridError as exc:
            state.phase = "error"
            state.message = "Error"
            state.error = describe_error(exc)
        except (DownloadError, PlayerError) as exc:
            state.phase = "error"
            state.message = "Error"
            state.error = str(exc)
        except Exception as exc:  # noqa: BLE001
            logger.exception("Error inesperado en el stream %s", stream_id)
            state.phase = "error"
            state.message = "Error"
            state.error = f"Error inesperado: {exc}"
        finally:
            state.updated = time.time()
            with self.lock:
                self.store.save()

    def _validate_direct(self, source: str) -> None:
        """Evita lanzar VLC con un proxy que ya devuelve 403/404/502."""

        try:
            response = requests.get(
                source,
                timeout=(5, 10),
                stream=True,
                allow_redirects=True,
            )
        except requests.RequestException as exc:
            raise DownloadError(
                "La fuente no responde ahora mismo. Vuelve a abrir Fuentes "
                "para obtener una nueva."
            ) from exc
        try:
            if response.status_code not in (200, 206):
                raise DownloadError(
                    "La fuente ha caducado o ya no está disponible "
                    f"(HTTP {response.status_code}). Vuelve a abrir Fuentes."
                )
        finally:
            response.close()

    def _process_magnet(
        self,
        api: AllDebrid,
        job: Job,
        state: JobState,
        downloader: Downloader,
        *,
        stream: bool,
    ) -> None:
        if not job.magnet_id:
            result = api.upload_magnets([job.source])
            if not result or not isinstance(result[0], dict):
                raise AllDebridError("MAGNET_ERROR", "No se pudo subir el magnet")
            job.magnet_id = _int(result[0].get("id")) or None
            if not job.magnet_id:
                error = result[0].get("error") if isinstance(result[0], dict) else {}
                error = error if isinstance(error, dict) else {}
                raise AllDebridError(
                    str(error.get("code") or "MAGNET_ERROR"),
                    str(error.get("message") or "No se pudo subir el magnet"),
                )
            with self.lock:
                self.store.save()

        self._wait_magnet(api, job.magnet_id, state, job=job)
        entries = self._magnet_entries(api, job.magnet_id, state)
        if stream:
            entry = self._select_entry(
                entries,
                file_hint=job.file_hint,
                season=job.season,
                episode=job.episode,
            )
            direct = self._unlock(api, entry.link, None, state)
            player_name = play(str(direct.get("link") or ""), player_settings())
            state.phase = "reproduciendo"
            state.message = f"Reproduciendo en {player_name}"
            state.stream_url = str(direct.get("link") or "")
            return
        selected = self._select_entries_for_job(job, entries)
        if len(selected) > 1:
            state.message = f"Descargando {len(selected)} archivos..."
        best_path: Path | None = None
        best_size = -1
        for entry in selected:
            downloaded_path = self._download_entry(
                api, job, state, entry, None, downloader
            )
            if downloaded_path is not None and (entry.size or 0) >= best_size:
                best_size = entry.size or 0
                best_path = downloaded_path
        if best_path is not None:
            job.local_path = str(best_path)
            with self.lock:
                self.store.save()

    def _select_entries_for_job(
        self, job: Job, entries: list[FileEntry]
    ) -> list[FileEntry]:
        """Una fuente concreta descarga su archivo; un magnet manual, todo el vídeo."""
        if job.file_hint or (job.season is not None and job.episode is not None):
            return [
                self._select_entry(
                    entries,
                    file_hint=job.file_hint,
                    season=job.season,
                    episode=job.episode,
                )
            ]
        videos = [
            entry
            for entry in entries
            if entry.ext in VIDEO_EXTS
            and "sample" not in entry.name.lower()
            and "trailer" not in entry.name.lower()
        ]
        if videos:
            return videos
        return [max(entries, key=lambda entry: entry.size)] if entries else []

    def _process_link(
        self,
        api: AllDebrid,
        job: Job,
        state: JobState,
        downloader: Downloader,
        *,
        stream: bool,
    ) -> None:
        entry = FileEntry((job.name,), job.size or 0, job.source)
        if stream:
            direct = self._unlock(api, job.source, job.password, state)
            player_name = play(str(direct.get("link") or ""), player_settings())
            state.phase = "reproduciendo"
            state.message = f"Reproduciendo en {player_name}"
            state.stream_url = str(direct.get("link") or "")
            return
        self._download_entry(api, job, state, entry, job.password, downloader)

    def _wait_magnet(
        self,
        api: AllDebrid,
        magnet_id: int,
        state: JobState,
        *,
        job: Job | None = None,
    ) -> None:
        deadline = time.monotonic() + 6 * 3600
        while True:
            self._check_cancel(state)
            result = api.magnet_status(magnet_id)
            magnet = result[0] if result else None
            if not isinstance(magnet, dict):
                raise AllDebridError(
                    "MAGNET_INVALID_ID", "El magnet ya no existe en AllDebrid"
                )
            code = _int(magnet.get("statusCode"))
            size = _int(magnet.get("size"))
            downloaded = _int(magnet.get("downloaded"))
            speed = _int(magnet.get("downloadSpeed"))

            if job is not None:
                job.name = str(magnet.get("filename") or job.name)
                if size:
                    job.size = size
                job.status = str(magnet.get("status") or job.status)
                job.status_code = code
                job.downloaded = downloaded
                job.speed = speed
                job.seeders = _int(magnet.get("seeders"))
                job.checked_at = time.time()
                with self.lock:
                    self.store.save()

            state.phase = "alldebrid"
            state.message = self._magnet_message(
                code, str(magnet.get("status") or ""), downloaded, size, speed
            )
            if size:
                state.total = size
                state.downloaded = downloaded
                state.speed = float(speed)
                state.progress = min(downloaded / size, 1.0)
            state.updated = time.time()

            if code == 4:
                state.message = "Listo en AllDebrid"
                return
            if code >= 5:
                raise AllDebridError(
                    "MAGNET_FAILED",
                    "AllDebrid no pudo completar el torrent: "
                    + MAGNET_STATUS.get(code, "error desconocido"),
                )
            if time.monotonic() > deadline:
                raise AllDebridError(
                    "TIMEOUT", "El magnet sigue descargándose en AllDebrid"
                )
            self._sleep(state, 5)

    def _magnet_entries(
        self, api: AllDebrid, magnet_id: int, state: JobState
    ) -> list[FileEntry]:
        state.message = "Leyendo archivos de AllDebrid..."
        state.updated = time.time()
        payload = api.magnet_files([magnet_id])
        item = next(
            (
                entry
                for entry in payload
                if isinstance(entry, dict) and _int(entry.get("id")) == magnet_id
            ),
            None,
        )
        if item is None:
            raise AllDebridError(
                "MAGNET_INVALID_ID", "AllDebrid no devolvió los archivos"
            )
        if item.get("error"):
            error = item["error"] if isinstance(item["error"], dict) else {}
            raise AllDebridError(
                str(error.get("code") or "MAGNET_ERROR"),
                str(error.get("message") or "No se pudieron leer los archivos"),
            )
        entries = flatten_files(item.get("files") or [])
        if not entries:
            raise DownloadError("El torrent no contiene archivos")
        return entries

    @staticmethod
    def _select_entry(
        entries: list[FileEntry],
        *,
        file_hint: str | None = None,
        season: int | None = None,
        episode: int | None = None,
    ) -> FileEntry:
        if not entries:
            raise DownloadError("No hay archivos que descargar")
        if file_hint:
            hint = _normalize(file_hint)
            exact = [entry for entry in entries if _normalize(entry.name) == hint]
            if exact:
                return max(exact, key=lambda entry: entry.size)
            contains = [
                entry
                for entry in entries
                if hint
                and (
                    hint in _normalize(entry.name)
                    or _normalize(entry.name) in hint
                )
            ]
            if contains:
                return max(contains, key=lambda entry: entry.size)
        if season is not None and episode is not None:
            pattern = re.compile(
                rf"(?i)(?:s{int(season):02d}[ ._-]*e{int(episode):02d}|"
                rf"{int(season)}x{int(episode):02d})"
            )
            matches = [entry for entry in entries if pattern.search(entry.name)]
            if matches:
                return max(matches, key=lambda entry: entry.size)
        videos = [entry for entry in entries if entry.ext in VIDEO_EXTS]
        return max(videos or entries, key=lambda entry: entry.size)

    def _download_entry(
        self,
        api: AllDebrid,
        job: Job,
        state: JobState,
        entry: FileEntry,
        password: str | None,
        downloader: Downloader,
    ) -> Path:
        folder = download_dir()
        folder.mkdir(parents=True, exist_ok=True)
        dest = folder / safe_name(entry.name)
        dest, already = prepare_dest(dest, entry.size or None)
        if already:
            job.local_path = str(dest)
            state.phase = "completado"
            state.message = "Ya existía en la biblioteca"
            state.path = str(dest)
            state.total = dest.stat().st_size
            state.downloaded = state.total
            state.progress = 1
            with self.lock:
                self.store.save()
            return dest

        direct = self._unlock(api, entry.link, password, state)
        expected = _int(direct.get("filesize")) or entry.size or None
        state.phase = "descargando"
        state.message = entry.name
        state.total = expected or 0
        state.downloaded = 0
        state.progress = 0
        state.updated = time.time()

        last_time = [time.monotonic()]
        last_bytes = [0]

        def on_progress(done: int, total: int | None) -> None:
            now = time.monotonic()
            state.downloaded = done
            if total:
                state.total = total
                state.progress = min(done / total, 1.0)
            elapsed = now - last_time[0]
            if elapsed >= 0.4:
                state.speed = max(0.0, (done - last_bytes[0]) / elapsed)
                last_time[0] = now
                last_bytes[0] = done
            state.updated = now

        for attempt in range(2):
            self._check_cancel(state)
            try:
                dest = downloader.download(
                    str(direct.get("link") or ""),
                    dest,
                    expected,
                    on_progress=on_progress,
                    should_cancel=state.cancel.is_set,
                )
                break
            except DirectLinkError as exc:
                if exc.status in (401, 403, 404, 410) and attempt == 0:
                    state.message = "Enlace caducado; regenerando..."
                    state.updated = time.time()
                    direct = self._unlock(api, entry.link, password, state)
                    expected = _int(direct.get("filesize")) or entry.size or None
                    continue
                raise

        job.local_path = str(dest)
        state.path = str(dest)
        state.phase = "completado"
        state.message = "Completado"
        state.downloaded = state.total or dest.stat().st_size
        if state.total:
            state.progress = 1
        else:
            state.total = dest.stat().st_size
            state.downloaded = state.total
            state.progress = 1
        state.speed = 0
        with self.lock:
            self.store.save()
        return dest

    def _unlock(
        self,
        api: AllDebrid,
        link: str,
        password: str | None,
        state: JobState,
    ) -> dict[str, Any]:
        state.message = "Generando enlace de descarga..."
        state.updated = time.time()
        for attempt in range(3):
            self._check_cancel(state)
            try:
                return api.unlock(link, password)
            except AllDebridError as exc:
                if exc.code in RETRYABLE_UNLOCK and attempt < 2:
                    wait = 10 * (attempt + 1)
                    state.message = (
                        f"AllDebrid ocupado ({exc.code}); reintento en {wait}s..."
                    )
                    state.updated = time.time()
                    self._sleep(state, wait)
                    continue
                raise
        raise AllDebridError("LINK_ERROR", "No se pudo desbloquear el enlace")

    @staticmethod
    def _sleep(state: JobState, seconds: float) -> None:
        end = time.monotonic() + max(0.0, seconds)
        while time.monotonic() < end:
            if state.cancel.is_set():
                raise DownloadCancelled("Cancelado")
            time.sleep(min(0.5, max(0.0, end - time.monotonic())))

    @staticmethod
    def _check_cancel(state: JobState) -> None:
        if state.cancel.is_set():
            raise DownloadCancelled("Cancelado")

    @staticmethod
    def _magnet_message(
        code: int, status: str, downloaded: int, size: int, speed: int
    ) -> str:
        base = MAGNET_STATUS.get(code) or status or "Procesando"
        if code == 4:
            return base
        if code >= 5:
            return "Error: " + base
        parts = [base]
        if size and downloaded:
            parts.append(f"{min(downloaded / size * 100, 100):.1f}%")
        if speed:
            parts.append(f"{speed / (1024 * 1024):.1f} MB/s")
        return " · ".join(parts)

    def _job_snapshot(
        self, job: Job, state: JobState | None, now: float
    ) -> dict[str, Any]:
        path = job.local_path
        path_exists = bool(path and Path(path).is_file())
        if state is not None:
            phase = state.phase
            message = state.message
            downloaded = state.downloaded
            total = state.total or job.size or 0
            speed = state.speed
            progress = state.progress
            error = state.error
            if state.path:
                path = state.path
                path_exists = Path(state.path).is_file()
        else:
            error = None
            speed = float(job.speed or 0)
            downloaded = job.downloaded or 0
            total = job.size or 0
            if path_exists:
                phase = "completado"
                message = "En la biblioteca"
                progress = 1
                downloaded = Path(path).stat().st_size if path else downloaded
                total = downloaded or total
            elif job.kind == "link":
                phase = "listo"
                message = "Listo para descargar"
                progress = 0
            elif job.status_code == 4:
                phase = "listo"
                message = "Listo en AllDebrid"
                progress = 0
            elif job.status_code is not None and job.status_code >= 5:
                phase = "error"
                message = "Error"
                error = MAGNET_STATUS.get(job.status_code, "Error desconocido")
                progress = 0
            elif job.status_code is not None:
                phase = "alldebrid"
                message = self._magnet_message(
                    job.status_code,
                    job.status or "",
                    job.downloaded or 0,
                    job.size or 0,
                    job.speed or 0,
                )
                progress = (
                    min((job.downloaded or 0) / job.size, 1.0) if job.size else 0
                )
            else:
                phase = "sin_estado"
                message = "Sin comprobar"
                progress = 0

        active = state is not None and state.phase not in TERMINAL_PHASES
        can_download = (
            not active
            and not path_exists
            and (job.kind == "link" or job.status_code == 4)
        )
        can_retry = not active and not path_exists and (
            job.kind == "link" or job.magnet_id is not None
        )
        subtitle = ""
        if job.season and job.episode:
            subtitle = f"T{job.season:02d}E{job.episode:02d}"
        return {
            "id": job.id,
            "kind": job.kind,
            "name": job.name,
            "title": job.name,
            "size": job.size or total,
            "created": job.created,
            "phase": phase,
            "message": message,
            "error": error,
            "downloaded": downloaded,
            "total": total,
            "speed": speed,
            "progress": max(0.0, min(progress, 1.0)),
            "path": path if path_exists else None,
            "active": active,
            "can_cancel": active,
            "can_download": can_download,
            "can_retry": can_retry,
            "can_play": path_exists,
            "poster": job.poster,
            "imdb_id": job.imdb_id,
            "year": job.year,
            "season": job.season,
            "episode": job.episode,
            "subtitle": subtitle,
            "quality": job.quality,
            "updated": state.updated if state else job.checked_at or job.created,
        }

    def _cleanup_streams(self, now: float) -> None:
        for stream_id, state in list(self.streams.items()):
            if state.phase in TERMINAL_PHASES and now - state.updated > 7200:
                self.streams.pop(stream_id, None)
                self._stream_context.pop(stream_id, None)
