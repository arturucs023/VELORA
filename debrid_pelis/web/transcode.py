"""Transcodificación HLS para MKV/AVI en el reproductor web.

El navegador no reproduce MKV/AVI de forma nativa. Este módulo lanza un ffmpeg
portátil (``imageio-ffmpeg``), copia el vídeo cuando ya es H.264 y convierte el
audio a AAC; para AVI/HEVC/MPEG-4 transcodifica a H.264/AAC y sirve un HLS
fMP4 temporal desde ``/api/transcode/<id>/index.m3u8``.
"""

from __future__ import annotations

import atexit
import re
import shutil
import subprocess
import tempfile
import threading
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

SESSION_TTL = 3 * 3600
START_TIMEOUT = 60.0
PLAYLIST_TYPE = "application/vnd.apple.mpegurl"

_lock = threading.RLock()
_sessions: dict[str, "TranscodeSession"] = {}
_root = Path(tempfile.gettempdir()) / "velora-transcode"


class TranscodeError(Exception):
    pass


@dataclass
class TranscodeSession:
    id: str
    directory: Path
    process: subprocess.Popen[bytes]
    log_path: Path
    log_handle: Any
    title: str
    mode: str
    created: float = field(default_factory=time.time)


def _ffmpeg() -> str:
    try:
        import imageio_ffmpeg

        executable = imageio_ffmpeg.get_ffmpeg_exe()
    except Exception:  # noqa: BLE001
        executable = shutil.which("ffmpeg") or ""
    if not executable or not Path(executable).is_file():
        raise TranscodeError(
            "No hay ffmpeg disponible. Instala las dependencias: "
            "pip install imageio-ffmpeg"
        )
    return executable


def _probe(input_value: str) -> tuple[str, str]:
    executable = _ffmpeg()
    try:
        result = subprocess.run(
            [executable, "-hide_banner", "-i", input_value],
            capture_output=True,
            timeout=15,
            text=True,
            errors="replace",
        )
    except (OSError, subprocess.SubprocessError):
        return "", ""
    text = (result.stderr or "") + "\n" + (result.stdout or "")
    video = re.search(r"Video:\s*([A-Za-z0-9_]+)", text)
    audio = re.search(r"Audio:\s*([A-Za-z0-9_]+)", text)
    return (
        video.group(1).casefold() if video else "",
        audio.group(1).casefold() if audio else "",
    )


def _command(
    executable: str,
    input_value: str,
    directory: Path,
    *,
    copy_video: bool,
    copy_audio: bool,
) -> list[str]:
    command = [
        executable,
        "-hide_banner",
        "-loglevel",
        "warning",
        "-y",
        "-i",
        input_value,
        "-map",
        "0:v:0?",
        "-map",
        "0:a:0?",
        "-sn",
        "-dn",
        "-max_muxing_queue_size",
        "1024",
    ]
    if copy_video:
        command.extend(["-c:v", "copy", "-tag:v", "avc1"])
    else:
        command.extend(
            [
                "-c:v",
                "libx264",
                "-preset",
                "veryfast",
                "-crf",
                "23",
                "-pix_fmt",
                "yuv420p",
                "-vf",
                "scale=1920:-2:force_original_aspect_ratio=decrease",
            ]
        )
    if copy_audio:
        command.extend(["-c:a", "copy"])
    else:
        command.extend(["-c:a", "aac", "-b:a", "192k", "-ac", "2"])
    command.extend(
        [
            "-f",
            "hls",
            "-hls_time",
            "4",
            "-hls_playlist_type",
            "event",
            "-hls_segment_type",
            "fmp4",
            "-hls_fmp4_init_filename",
            "init.mp4",
            "-hls_flags",
            "independent_segments+temp_file",
            "-hls_segment_filename",
            "seg%05d.m4s",
            "index.m3u8",
        ]
    )
    return command


def _playlist_ready(directory: Path) -> bool:
    playlist = directory / "index.m3u8"
    try:
        text = playlist.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return False
    return "#EXTM3U" in text and "#EXTINF" in text and any(
        directory.glob("seg*.m4s")
    )


def _log_tail(path: Path, limit: int = 900) -> str:
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""
    return text[-limit:].strip()


def _cleanup_locked() -> None:
    now = time.time()
    for session_id, session in list(_sessions.items()):
        if now - session.created <= SESSION_TTL:
            continue
        _stop_locked(session)
        _sessions.pop(session_id, None)


def _stop_locked(session: TranscodeSession) -> None:
    try:
        if session.process.poll() is None:
            session.process.terminate()
            try:
                session.process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                session.process.kill()
    except OSError:
        pass
    try:
        session.log_handle.close()
    except OSError:
        pass
    try:
        shutil.rmtree(session.directory, ignore_errors=True)
    except OSError:
        pass


@atexit.register
def _shutdown() -> None:
    with _lock:
        for session in list(_sessions.values()):
            _stop_locked(session)
        _sessions.clear()


def start(
    *,
    url: str = "",
    path: str = "",
    title: str = "",
) -> dict[str, Any]:
    """Arranca una sesión HLS y espera a que haya playlist y primer segmento."""

    url = str(url or "").strip()
    path = str(path or "").strip()
    if url:
        parsed = urlparse(url)
        if parsed.scheme not in ("http", "https") or not parsed.hostname:
            raise TranscodeError("La URL de entrada no es válida")
        input_value = url
    elif path:
        local = Path(path).expanduser()
        if not local.is_file():
            raise TranscodeError("El archivo local no existe")
        input_value = str(local)
    else:
        raise TranscodeError("Falta el vídeo que transcodificar")

    with _lock:
        _cleanup_locked()
        session_id = uuid.uuid4().hex[:16]
        directory = _root / session_id
        directory.mkdir(parents=True, exist_ok=True)
        log_path = directory / "ffmpeg.log"
        log_handle = log_path.open("wb")
        video_codec, audio_codec = _probe(input_value)
        copy_video = video_codec == "h264"
        copy_audio = audio_codec == "aac"
        mode = "copy" if copy_video else "transcode"
        executable = _ffmpeg()
        command = _command(
            executable,
            input_value,
            directory,
            copy_video=copy_video,
            copy_audio=copy_audio,
        )
        process = subprocess.Popen(
            command,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=log_handle,
            cwd=str(directory),
        )
        session = TranscodeSession(
            id=session_id,
            directory=directory,
            process=process,
            log_path=log_path,
            log_handle=log_handle,
            title=str(title or "").strip(),
            mode=mode,
        )
        _sessions[session_id] = session

    deadline = time.time() + START_TIMEOUT
    while time.time() < deadline:
        if _playlist_ready(directory):
            return {
                "id": session_id,
                "mode": mode,
                "video_codec": video_codec or "desconocido",
                "audio_codec": audio_codec or "desconocido",
            }
        if process.poll() is not None:
            break
        time.sleep(0.25)

    detail = _log_tail(log_path)
    with _lock:
        _sessions.pop(session_id, None)
        _stop_locked(session)
    if process.returncode == 0:
        raise TranscodeError(
            "ffmpeg terminó sin generar el HLS. " + (detail or "")
        )
    raise TranscodeError(
        "No se pudo preparar el vídeo para el navegador. "
        + (detail or "ffmpeg no generó la lista HLS.")
    )


def file_path(session_id: str, filename: str) -> tuple[Path, str]:
    name = Path(filename).name
    if not name or name != filename:
        raise TranscodeError("Archivo de transcodificación no válido")
    with _lock:
        session = _sessions.get(session_id)
        if session is None:
            raise TranscodeError("La transcodificación ha caducado")
        path = session.directory / name
    if not path.is_file():
        raise TranscodeError("El archivo de transcodificación no existe")
    if name.endswith(".m3u8"):
        content_type = PLAYLIST_TYPE
    elif name.endswith((".m4s", ".mp4")):
        content_type = "video/mp4"
    elif name.endswith(".ts"):
        content_type = "video/mp2t"
    else:
        content_type = "application/octet-stream"
    return path, content_type


def stop(session_id: str) -> bool:
    with _lock:
        session = _sessions.pop(session_id, None)
        if session is None:
            return False
        _stop_locked(session)
        return True
