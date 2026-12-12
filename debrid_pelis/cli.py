"""Interfaz de línea de comandos de debrid-pelis."""

from __future__ import annotations

import argparse
import getpass
import re
import sys
import threading
import time
import webbrowser
from pathlib import Path
from typing import Any, Sequence

from . import __version__, ui
from .api import AllDebrid, AllDebridError
from .config import (
    CONFIG_PATH,
    JOBS_PATH,
    api_key,
    api_key_source,
    download_dir,
    load_config,
    save_config,
)
from .download import DirectLinkError, DownloadError, Downloader
from .errors import describe_error
from .proxy import activate_proxy, detect_mullvad_proxy, detect_tor_proxy
from .files import (
    FileEntry,
    flatten_files,
    plan_targets,
    prepare_dest,
    select_entries,
)
from .jobs import Job, JobStore


MAGNET_STATUS = {
    0: "En cola",
    1: "Descargando",
    2: "Procesando",
    3: "Preparando archivos",
    4: "Listo",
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


# --------------------------------------------------------------- utilidades


def _int(value: Any) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return 0


def _int_or_none(value: Any) -> int | None:
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def make_api(required: bool = True) -> AllDebrid:
    key = api_key()
    if required and not key:
        print(
            "No hay API key configurada.\n"
            "Ejecuta: debrid-pelis login",
            file=sys.stderr,
        )
        raise SystemExit(2)
    return AllDebrid(key)


def _store_key(key: str) -> None:
    config = load_config()
    config["api_key"] = key
    save_config(config)


def _status_text(job: Job) -> str:
    if job.kind == "link":
        return "Listo para descargar"
    if job.status_code == 4 or (job.status or "").lower() == "ready":
        return "Listo para descargar"
    if job.status_code is not None and job.status_code >= 5:
        return "Error: " + MAGNET_STATUS.get(job.status_code, "fallo")
    if job.status_code is not None:
        parts = [MAGNET_STATUS.get(job.status_code, job.status or "Procesando")]
        if job.size and job.downloaded:
            percent = min(job.downloaded / job.size * 100, 100)
            parts.append(f"{percent:.1f}%")
        if job.speed:
            parts.append(ui.human_speed(job.speed))
        return " · ".join(parts)
    return "Sin comprobar"


def _apply_magnet(job: Job, magnet: dict[str, Any]) -> None:
    job.name = str(magnet.get("filename") or job.name)
    size = _int(magnet.get("size"))
    if size:
        job.size = size
    job.status = str(magnet.get("status") or "") or job.status
    code = magnet.get("statusCode")
    job.status_code = _int(code) if code is not None else job.status_code
    job.downloaded = _int(magnet.get("downloaded"))
    job.speed = _int(magnet.get("downloadSpeed"))
    job.seeders = _int(magnet.get("seeders"))
    job.checked_at = time.time()


def _refresh_magnet(api: AllDebrid, store: JobStore, job: Job) -> dict[str, Any] | None:
    result = api.magnet_status(job.magnet_id)
    magnet = result[0] if result else None
    if magnet:
        _apply_magnet(job, magnet)
        store.save()
    return magnet


# ----------------------------------------------------------------- comandos


def cmd_login(args: argparse.Namespace) -> int:
    if args.key:
        key = getpass.getpass("API key de AllDebrid (no se mostrará): ").strip()
        if not key:
            print("No has pegado ninguna API key.", file=sys.stderr)
            return 1
        client = AllDebrid(key)
        try:
            user = client.user()
        except AllDebridError as exc:
            if exc.code == "AUTH_BLOCKED":
                _store_key(key)
                print("API key guardada, pero AllDebrid pide verificar este dispositivo.")
                print(describe_error(exc))
                return 0
            print(f"Error: {describe_error(exc)}", file=sys.stderr)
            return 1
        _store_key(key)
        print(f"API key guardada en {CONFIG_PATH}")
        _print_user(user)
        return 0

    client = AllDebrid(None)
    try:
        pin = client.pin_get()
    except AllDebridError as exc:
        print(f"Error: {describe_error(exc)}", file=sys.stderr)
        return 1

    code = str(pin.get("pin") or "")
    url = str(pin.get("user_url") or "https://alldebrid.com/pin/")
    expires = _int(pin.get("expires_in")) or 600
    print("Inicio de sesión con PIN de AllDebrid")
    print(f"  Código: {code}")
    print(f"  Abre:   {url}")
    try:
        webbrowser.open(url)
    except Exception:
        pass
    print("Esperando a que introduzcas el código en la web...")

    deadline = time.monotonic() + expires
    while time.monotonic() < deadline:
        time.sleep(5)
        try:
            result = client.pin_check(code, str(pin.get("check") or ""))
        except AllDebridError as exc:
            print(f"\nError: {describe_error(exc)}", file=sys.stderr)
            return 1
        if result.get("activated"):
            key = str(result.get("apikey") or "").strip()
            if not key:
                print("AllDebrid no devolvió la API key.", file=sys.stderr)
                return 1
            _store_key(key)
            print(f"API key guardada en {CONFIG_PATH}")
            try:
                _print_user(AllDebrid(key).user())
            except AllDebridError:
                pass
            return 0
    print("El código PIN ha caducado. Vuelve a ejecutar: debrid-pelis login", file=sys.stderr)
    return 1


def _print_user(user: dict[str, Any]) -> None:
    premium = bool(user.get("isPremium"))
    until = ui.timestamp(user.get("premiumUntil"))
    print(f"  Usuario: {user.get('username') or '-'}")
    print(f"  Premium: {'sí' if premium else 'no'}" + (f" (hasta {until})" if premium else ""))
    quotas = user.get("limitedHostersQuotas") or {}
    if isinstance(quotas, dict) and quotas:
        for host, megabytes in sorted(quotas.items()):
            try:
                remaining = float(megabytes) * 1024 * 1024
            except (TypeError, ValueError):
                continue
            print(f"  Cuota {host}: {ui.human_size(remaining)} restantes")


def cmd_logout(args: argparse.Namespace) -> int:
    config = load_config()
    if config.pop("api_key", None) is not None:
        save_config(config)
        print(f"API key borrada de {CONFIG_PATH}")
    else:
        print("No había una API key guardada.")
    if api_key_source() == "env":
        print("Aviso: la variable de entorno ALLDEBRID_API_KEY sigue teniendo prioridad.")
    return 0


def cmd_user(args: argparse.Namespace) -> int:
    api = make_api()
    _print_user(api.user())
    return 0


def cmd_hosts(args: argparse.Namespace) -> int:
    api = AllDebrid(api_key())
    try:
        hosts = api.hosts()
    except AllDebridError as exc:
        print(f"Error: {describe_error(exc)}", file=sys.stderr)
        return 1
    rows = []
    for name, info in hosts.items():
        if not isinstance(info, dict):
            continue
        domains = ", ".join(str(domain) for domain in info.get("domains") or [])
        rows.append((str(name), str(info.get("type") or ""), domains))
    if args.query:
        needle = args.query.lower()
        rows = [
            row
            for row in rows
            if needle in row[0].lower() or needle in row[2].lower()
        ]
    rows.sort(key=lambda row: row[0].lower())
    if not rows:
        print("No hay hosts que coincidan.")
        return 0
    width = min(max(len(row[0]) for row in rows), 18)
    print(f"Hosts compatibles ({len(rows)}):")
    for name, host_type, domains in rows:
        print(f"  {name:<{width}}  {host_type:<7}  {domains}")
    return 0


def cmd_config(args: argparse.Namespace) -> int:
    if args.set_dir is not None:
        new_dir = Path(args.set_dir).expanduser()
        if new_dir.exists() and not new_dir.is_dir():
            print(f"Error: {new_dir} no es una carpeta.", file=sys.stderr)
            return 1
        try:
            new_dir.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            print(f"Error creando la carpeta: {exc}", file=sys.stderr)
            return 1
        config = load_config()
        config["download_dir"] = str(new_dir)
        save_config(config)
        print(f"Carpeta de descargas: {new_dir}")

    source = api_key_source()
    key_text = {
        "env": "configurada por ALLDEBRID_API_KEY",
        "config": "guardada",
    }.get(source or "", "no configurada")
    print(f"Config:      {CONFIG_PATH}")
    print(f"Trabajos:    {JOBS_PATH}")
    print(f"API key:     {key_text}")
    print(f"Descargas:   {download_dir()}")
    return 0


def cmd_add(args: argparse.Namespace) -> int:
    api = make_api()
    store = JobStore()
    failures = 0
    for source in args.sources:
        try:
            job, created = _add_one(api, store, source, args.password)
        except AllDebridError as exc:
            print(f"Error con {source}: {describe_error(exc)}", file=sys.stderr)
            failures += 1
            continue
        if job is None:
            failures += 1
            continue
        if created:
            _print_added(job)
    return 1 if failures else 0


def _add_one(
    api: AllDebrid, store: JobStore, source: str, password: str | None
) -> tuple[Job | None, bool]:
    source = source.strip()
    lower = source.lower()

    is_magnet = lower.startswith("magnet:") or bool(
        re.fullmatch(r"[0-9a-fA-F]{40}|[0-9a-fA-F]{64}", source)
    )
    if is_magnet:
        result = api.upload_magnets([source])
        if not result:
            raise AllDebridError("MAGNET_INVALID_URI", "AllDebrid no devolvió el magnet")
        magnet = result[0]
        if not isinstance(magnet, dict):
            raise AllDebridError("BAD_RESPONSE", "Respuesta inesperada al subir el magnet")
        if magnet.get("error"):
            error = magnet["error"] if isinstance(magnet["error"], dict) else {}
            raise AllDebridError(
                str(error.get("code") or "MAGNET_ERROR"),
                str(error.get("message") or "No se pudo subir el magnet"),
            )
        magnet_id = _int(magnet.get("id")) or None
        if magnet_id is not None:
            existing = store.find(magnet_id=magnet_id)
            if existing is not None:
                print(f"[#{existing.id}] Ya estaba añadido: {existing.name}")
                return existing, False
        job = store.add(
            "magnet",
            source,
            str(magnet.get("name") or "magnet"),
            _int(magnet.get("size")) or None,
            magnet_id=magnet_id,
        )
        ready = bool(magnet.get("ready"))
        job.status = "Listo" if ready else "En cola"
        job.status_code = 4 if ready else 0
        job.checked_at = time.time()
        store.save()
        return job, True

    path = Path(source).expanduser()
    if path.is_file():
        if path.suffix.lower() != ".torrent":
            raise AllDebridError(
                "UNSUPPORTED_FILE",
                "Solo acepto archivos .torrent, magnets o enlaces de hosts compatibles",
            )
        result = api.upload_torrents([path])
        if not result:
            raise AllDebridError("MAGNET_INVALID_FILE", "AllDebrid no aceptó el torrent")
        torrent = result[0]
        if not isinstance(torrent, dict):
            raise AllDebridError("BAD_RESPONSE", "Respuesta inesperada al subir el torrent")
        if torrent.get("error"):
            error = torrent["error"] if isinstance(torrent["error"], dict) else {}
            raise AllDebridError(
                str(error.get("code") or "MAGNET_INVALID_FILE"),
                str(error.get("message") or "No se pudo subir el torrent"),
            )
        magnet_id = _int(torrent.get("id")) or None
        if magnet_id is not None:
            existing = store.find(magnet_id=magnet_id)
            if existing is not None:
                print(f"[#{existing.id}] Ya estaba añadido: {existing.name}")
                return existing, False
        job = store.add(
            "magnet",
            f"torrent:{path.name}",
            str(torrent.get("name") or path.stem),
            _int(torrent.get("size")) or None,
            magnet_id=magnet_id,
        )
        ready = bool(torrent.get("ready"))
        job.status = "Listo" if ready else "En cola"
        job.status_code = 4 if ready else 0
        job.checked_at = time.time()
        store.save()
        return job, True

    if lower.startswith(("http://", "https://")):
        infos = api.link_infos([source], password=password)
        if not infos:
            raise AllDebridError("LINK_ERROR", "AllDebrid no devolvió información del enlace")
        info = infos[0]
        if not isinstance(info, dict):
            raise AllDebridError("BAD_RESPONSE", "Respuesta inesperada del enlace")
        if info.get("error"):
            error = info["error"] if isinstance(info["error"], dict) else {}
            raise AllDebridError(
                str(error.get("code") or "LINK_ERROR"),
                str(error.get("message") or "No se pudo leer el enlace"),
            )
        existing = store.find(source=source)
        if existing is not None:
            print(f"[#{existing.id}] Ya estaba añadido: {existing.name}")
            return existing, False
        job = store.add(
            "link",
            source,
            str(info.get("filename") or "enlace"),
            _int(info.get("size")) or None,
            password=password,
        )
        return job, True

    raise AllDebridError(
        "UNSUPPORTED_SOURCE",
        "No reconozco la fuente. Pasa un magnet, un .torrent o un enlace http(s).",
    )


def _print_added(job: Job) -> None:
    kind = "magnet" if job.kind == "magnet" else "enlace"
    print(f"[#{job.id}] Añadido ({kind}): {job.name}")
    line = f"      Tamaño: {ui.human_size(job.size)}"
    if job.kind == "magnet":
        line += f" · AllDebrid: {_status_text(job)}"
    print(line)
    command = f"debrid-pelis get {job.id}"
    if job.kind == "magnet" and job.status_code != 4:
        command += " --wait"
    print(f"      Descargar: {command}")


def cmd_list(args: argparse.Namespace) -> int:
    store = JobStore()
    jobs = store.all()
    if not jobs:
        print("No hay trabajos todavía. Añade uno con: debrid-pelis add <magnet|url>")
        return 0

    magnet_jobs = [job for job in jobs if job.kind == "magnet" and job.magnet_id]
    if magnet_jobs and api_key():
        try:
            statuses = {
                _int(magnet.get("id")): magnet
                for magnet in AllDebrid(api_key()).magnet_status()
                if isinstance(magnet, dict)
            }
        except AllDebridError as exc:
            print(f"Aviso: no se pudo actualizar el estado ({describe_error(exc)})")
            statuses = {}
        changed = False
        for job in magnet_jobs:
            magnet = statuses.get(job.magnet_id or 0)
            if magnet:
                _apply_magnet(job, magnet)
                changed = True
        if changed:
            store.save()

    print(
        f"{'ID':>3}  {'TIPO':<7}  {'NOMBRE':<44}  {'TAMAÑO':>9}  ESTADO"
    )
    print("-" * 92)
    for job in jobs:
        print(
            f"{job.id:>3}  {job.kind:<7}  {ui.truncate(job.name, 44):<44}  "
            f"{ui.human_size(job.size):>9}  {_status_text(job)}"
        )
    return 0


def cmd_get(args: argparse.Namespace) -> int:
    api = make_api()
    store = JobStore()
    jobs = _resolve_jobs(store, args.ids)
    out_dir = Path(args.out).expanduser() if args.out else download_dir()
    try:
        out_dir.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        print(f"Error creando la carpeta de descargas: {exc}", file=sys.stderr)
        return 1

    downloader = Downloader()
    failures = 0
    for job in jobs:
        print()
        print(f"#{job.id} · {job.name}")
        try:
            if not _process_job(api, store, job, out_dir, downloader, args):
                failures += 1
        except AllDebridError as exc:
            print(f"  Error: {describe_error(exc)}", file=sys.stderr)
            failures += 1
        except DownloadError as exc:
            print(f"  Error: {exc}", file=sys.stderr)
            failures += 1
        finally:
            store.save()

    if len(jobs) > 1:
        print(f"\nResultado: {len(jobs) - failures} de {len(jobs)} trabajos completados.")
    return 1 if failures else 0


def _resolve_jobs(store: JobStore, raw_ids: Sequence[str]) -> list[Job]:
    if len(raw_ids) == 1 and raw_ids[0].lower() == "all":
        jobs = store.all()
        if not jobs:
            print("No hay trabajos que descargar.", file=sys.stderr)
            raise SystemExit(2)
        return jobs

    jobs: list[Job] = []
    seen: set[int] = set()
    for raw in raw_ids:
        try:
            job_id = int(raw)
        except ValueError:
            print(f"ID no válido: {raw}", file=sys.stderr)
            raise SystemExit(2)
        job = store.get(job_id)
        if job is None:
            print(f"No existe el trabajo #{job_id}. Usa 'debrid-pelis list'.", file=sys.stderr)
            raise SystemExit(2)
        if job.id not in seen:
            jobs.append(job)
            seen.add(job.id)
    return jobs


def _process_job(
    api: AllDebrid,
    store: JobStore,
    job: Job,
    out_dir: Path,
    downloader: Downloader,
    args: argparse.Namespace,
) -> bool:
    if job.kind == "magnet":
        if not job.magnet_id:
            raise AllDebridError("MAGNET_INVALID_ID", "El trabajo no tiene un magnet asociado")
        if not _ensure_ready(api, store, job, args.wait, args.timeout):
            return False
        payload = api.magnet_files([job.magnet_id])
        magnet = next(
            (
                item
                for item in payload
                if isinstance(item, dict) and _int(item.get("id")) == job.magnet_id
            ),
            None,
        )
        if magnet is None:
            raise AllDebridError("MAGNET_INVALID_ID", "AllDebrid no devolvió los archivos")
        if magnet.get("error"):
            error = magnet["error"] if isinstance(magnet["error"], dict) else {}
            raise AllDebridError(
                str(error.get("code") or "MAGNET_ERROR"),
                str(error.get("message") or "No se pudieron leer los archivos"),
            )
        entries = flatten_files(magnet.get("files") or [])
        password = None
    else:
        entries = [FileEntry((job.name,), job.size or 0, job.source)]
        password = job.password

    if not entries:
        raise DownloadError("AllDebrid no devolvió archivos para este trabajo")

    selected = select_entries(entries, all_files=args.all_files, subs=args.subs)
    if not selected:
        raise DownloadError("No hay archivos que descargar en este trabajo")

    targets = plan_targets(out_dir, job.name, selected, flat=args.flat)
    print(f"  Archivos a descargar: {len(targets)}")
    for entry, _ in targets:
        print(f"    · {entry.display_path}  ({ui.human_size(entry.size)})")
    print(f"  Destino: {out_dir}")

    for entry, dest in targets:
        dest, already = prepare_dest(dest, entry.size or None)
        if already:
            print(f"  = Ya existe: {dest.name}")
            continue

        print(f"  Descargando {entry.name}...", flush=True)
        direct = _unlock_with_retry(
            api, entry.link, password, announce=(job.kind == "link")
        )
        expected = _int(direct.get("filesize")) or entry.size or None
        try:
            downloader.download(direct["link"], dest, expected)
        except DirectLinkError as exc:
            if exc.status not in (401, 403, 404, 410):
                raise
            print("  El enlace directo caducó; regenerando...", flush=True)
            direct = _unlock_with_retry(api, entry.link, password)
            expected = _int(direct.get("filesize")) or entry.size or None
            downloader.download(direct["link"], dest, expected)
        print(f"  OK: {dest}")

    return True


def _ensure_ready(
    api: AllDebrid, store: JobStore, job: Job, wait: bool, timeout_min: int
) -> bool:
    magnet = _refresh_magnet(api, store, job)
    if magnet is None:
        raise AllDebridError("MAGNET_INVALID_ID", "Ese magnet ya no existe en AllDebrid")
    if job.status_code == 4:
        return True
    if job.status_code is not None and job.status_code >= 5:
        raise AllDebridError(
            "MAGNET_FAILED",
            "AllDebrid no pudo completar el torrent: "
            + MAGNET_STATUS.get(job.status_code, "error desconocido"),
        )

    print(f"  AllDebrid todavía lo está preparando: {_status_text(job)}")
    if not wait:
        print(f"  Vuelve a lanzar: debrid-pelis get {job.id} --wait")
        return False

    print("  Esperando a AllDebrid... (Ctrl+C para salir)")
    deadline = time.monotonic() + timeout_min * 60 if timeout_min else None
    last_print = 0.0
    while True:
        magnet = _refresh_magnet(api, store, job)
        if magnet is None:
            raise AllDebridError("MAGNET_INVALID_ID", "Ese magnet ya no existe en AllDebrid")
        if job.status_code == 4:
            if sys.stdout.isatty():
                print("\r" + " " * 110 + "\r", end="")
            print("  Listo. AllDebrid ya tiene los archivos.")
            return True
        if job.status_code is not None and job.status_code >= 5:
            raise AllDebridError(
                "MAGNET_FAILED",
                "AllDebrid no pudo completar el torrent: "
                + MAGNET_STATUS.get(job.status_code, "error desconocido"),
            )

        now = time.monotonic()
        line = "  " + _status_text(job)
        if sys.stdout.isatty():
            print("\r" + ui.truncate(line, 108) + " " * 8, end="", flush=True)
        elif now - last_print >= 10:
            print(line, flush=True)
            last_print = now

        if deadline is not None and now >= deadline:
            if sys.stdout.isatty():
                print()
            raise AllDebridError(
                "TIMEOUT",
                "El magnet sigue en AllDebrid; vuelve a ejecutar get --wait más tarde",
            )
        time.sleep(5)


def _unlock_with_retry(
    api: AllDebrid,
    link: str,
    password: str | None,
    *,
    announce: bool = False,
) -> dict[str, Any]:
    if announce:
        print("  Desbloqueando enlace en AllDebrid...", flush=True)
    for attempt in range(3):
        try:
            return api.unlock(link, password)
        except AllDebridError as exc:
            if exc.code in RETRYABLE_UNLOCK and attempt < 2:
                wait = 10 * (attempt + 1)
                print(
                    f"  AllDebrid está ocupado ({exc.code}); reintento en {wait}s...",
                    flush=True,
                )
                time.sleep(wait)
                continue
            raise
    raise AllDebridError("LINK_ERROR", "No se pudo desbloquear el enlace")


def cmd_sync(args: argparse.Namespace) -> int:
    api = make_api()
    store = JobStore()
    magnets = api.magnet_status()
    known = {job.magnet_id for job in store.all() if job.magnet_id}
    added = 0
    for magnet in magnets:
        if not isinstance(magnet, dict):
            continue
        magnet_id = _int(magnet.get("id")) or None
        if magnet_id is None or magnet_id in known:
            continue
        torrent_hash = str(magnet.get("hash") or "")
        source = (
            f"magnet:?xt=urn:btih:{torrent_hash}"
            if torrent_hash
            else f"alldebrid:{magnet_id}"
        )
        job = store.add(
            "magnet",
            source,
            str(magnet.get("filename") or f"Magnet {magnet_id}"),
            _int(magnet.get("size")) or None,
            magnet_id=magnet_id,
        )
        _apply_magnet(job, magnet)
        added += 1
    store.save()
    print(
        f"AllDebrid tiene {len(magnets)} magnets; "
        f"se añadieron {added} que no estaban en el historial local."
    )
    return 0


def cmd_rm(args: argparse.Namespace) -> int:
    key = api_key()
    api = AllDebrid(key)
    store = JobStore()
    failures = 0
    for raw in args.ids:
        try:
            job_id = int(raw)
        except ValueError:
            print(f"ID no válido: {raw}", file=sys.stderr)
            failures += 1
            continue
        job = store.get(job_id)
        if job is None:
            print(f"No existe el trabajo #{job_id}.", file=sys.stderr)
            failures += 1
            continue

        if job.magnet_id and not args.keep_remote:
            if not key:
                print(
                    f"[#{job.id}] Aviso: sin API key, solo se borra del historial local."
                )
            else:
                try:
                    api.delete_magnet(job.magnet_id)
                    print(f"[#{job.id}] Magnet borrado también de AllDebrid.")
                except AllDebridError as exc:
                    print(
                        f"[#{job.id}] Aviso: no se pudo borrar de AllDebrid: "
                        f"{describe_error(exc)}"
                    )
                    failures += 1
        store.remove(job.id)
        print(f"[#{job.id}] Eliminado del historial local.")
    return 1 if failures else 0


def cmd_open(args: argparse.Namespace) -> int:
    folder = download_dir()
    try:
        folder.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    try:
        if sys.platform == "win32":
            import os

            os.startfile(folder)  # type: ignore[attr-defined]
        elif sys.platform == "darwin":
            import subprocess

            subprocess.Popen(["open", str(folder)])
        else:
            import subprocess

            subprocess.Popen(["xdg-open", str(folder)])
    except Exception as exc:
        print(f"No se pudo abrir la carpeta: {exc}", file=sys.stderr)
        return 1
    print(f"Abrindo {folder}")
    return 0


def cmd_web(args: argparse.Namespace) -> int:
    proxy = str(getattr(args, "proxy", "") or "").strip()
    if not proxy and getattr(args, "mullvad", False):
        proxy = detect_mullvad_proxy() or ""
        if not proxy:
            print(
                "No encuentro el SOCKS5 de Mullvad en 10.64.0.1:1080. "
                "Conecta la app de Mullvad y vuelve a ejecutar el comando.",
                file=sys.stderr,
            )
            return 2
    if not proxy and getattr(args, "tor", False):
        proxy = detect_tor_proxy() or ""
        if not proxy:
            print(
                "No encuentro el SOCKS de Tor. Abre Tor Browser (9050/9150) "
                "o Brave con --tor y vuelve a ejecutar el comando.",
                file=sys.stderr,
            )
            return 2
    if proxy:
        activate_proxy(proxy)

    try:
        from .web.app import create_app
    except ImportError as exc:
        print(
            "Falta Flask para la interfaz web. Instala las dependencias:\n"
            "  pip install -r requirements.txt\n"
            f"Detalle: {exc}",
            file=sys.stderr,
        )
        return 1

    app = create_app()
    host = args.host
    port = args.port
    display_host = "127.0.0.1" if host in ("0.0.0.0", "::") else host
    url = f"http://{display_host}:{port}"
    print("VELORA")
    print(f"  Interfaz: {url}")
    if proxy:
        print(f"  Proxy: {proxy}")
    print("  Ctrl+C para detener.")
    if host not in ("127.0.0.1", "localhost", "::1"):
        print(
            "  Aviso: la app no tiene autenticación; cualquiera en la red podría "
            "usar tu cuenta de AllDebrid.",
            file=sys.stderr,
        )
    if not args.no_browser:
        threading.Timer(1.2, lambda: webbrowser.open(url)).start()
    app.run(host=host, port=port, debug=args.debug, use_reloader=False)
    return 0


# ------------------------------------------------------------------- parser


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="debrid-pelis",
        description=(
            "Descarga películas mediante AllDebrid a partir de magnets, "
            "archivos .torrent o enlaces de hosts compatibles (1fichier, etc.)."
        ),
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    subparsers = parser.add_subparsers(dest="command", required=True)

    login = subparsers.add_parser(
        "login", help="Guarda tu API key (flujo PIN o pegando una key)"
    )
    login.add_argument(
        "--key",
        action="store_true",
        help="Pegar una API key existente en lugar de usar el flujo PIN",
    )
    login.set_defaults(func=cmd_login)

    logout = subparsers.add_parser("logout", help="Borra la API key guardada")
    logout.set_defaults(func=cmd_logout)

    user = subparsers.add_parser("user", help="Muestra la cuenta y las cuotas")
    user.set_defaults(func=cmd_user)

    add = subparsers.add_parser(
        "add", help="Añade un magnet, un .torrent o un enlace de host"
    )
    add.add_argument("sources", nargs="+", metavar="FUENTE")
    add.add_argument("--password", help="Contraseña del enlace, si está protegido")
    add.set_defaults(func=cmd_add)

    list_cmd = subparsers.add_parser(
        "list", aliases=["ls"], help="Lista los trabajos y su estado"
    )
    list_cmd.set_defaults(func=cmd_list)

    get = subparsers.add_parser(
        "get", help="Descarga uno o varios trabajos (all para todos)"
    )
    get.add_argument("ids", nargs="+", metavar="ID")
    get.add_argument("-o", "--out", type=Path, help="Carpeta de destino")
    get.add_argument(
        "-w",
        "--wait",
        action="store_true",
        help="Espera a que AllDebrid termine el torrent antes de descargar",
    )
    get.add_argument(
        "-a",
        "--all-files",
        action="store_true",
        help="Descarga todos los archivos del torrent, no solo los vídeos",
    )
    get.add_argument(
        "--subs",
        action="store_true",
        help="Incluye subtítulos (.srt, .ass, .vtt...) junto a los vídeos",
    )
    get.add_argument(
        "--flat",
        action="store_true",
        help="Guarda todos los archivos sueltos, sin subcarpetas",
    )
    get.add_argument(
        "--timeout",
        type=int,
        default=0,
        metavar="MIN",
        help="Máximo de minutos a esperar a AllDebrid (0 = sin límite)",
    )
    get.set_defaults(func=cmd_get)

    sync = subparsers.add_parser(
        "sync", help="Importa los magnets que ya existen en tu cuenta de AllDebrid"
    )
    sync.set_defaults(func=cmd_sync)

    rm = subparsers.add_parser("rm", help="Elimina trabajos del historial local")
    rm.add_argument("ids", nargs="+", metavar="ID")
    rm.add_argument(
        "--keep-remote",
        action="store_true",
        help="No borrar el magnet de AllDebrid",
    )
    rm.set_defaults(func=cmd_rm)

    hosts = subparsers.add_parser("hosts", help="Lista los hosts compatibles")
    hosts.add_argument("query", nargs="?", help="Filtro por nombre o dominio")
    hosts.set_defaults(func=cmd_hosts)

    config = subparsers.add_parser("config", help="Muestra o cambia la configuración")
    config.add_argument(
        "--set-dir",
        type=str,
        metavar="RUTA",
        help="Cambia la carpeta de descargas",
    )
    config.set_defaults(func=cmd_config)

    open_cmd = subparsers.add_parser(
        "open", help="Abre la carpeta de descargas en el explorador"
    )
    open_cmd.set_defaults(func=cmd_open)

    web = subparsers.add_parser(
        "web", help="Abre la app de catálogo, fuentes y biblioteca en el navegador"
    )
    web.add_argument("--host", default="127.0.0.1", help="Interfaz de escucha")
    web.add_argument("--port", type=int, default=8765, help="Puerto local")
    web.add_argument(
        "--no-browser", action="store_true", help="No abrir el navegador automáticamente"
    )
    web.add_argument(
        "--proxy",
        help="Proxy SOCKS/HTTP para los proveedores, p. ej. socks5h://127.0.0.1:9150",
    )
    web.add_argument(
        "--tor",
        action="store_true",
        help="Detecta el SOCKS de Tor (Tor Browser o Brave) y sale por él",
    )
    web.add_argument(
        "--mullvad",
        action="store_true",
        help="Usa el SOCKS5 de la app de Mullvad en 10.64.0.1:1080",
    )
    web.add_argument("--debug", action="store_true", help="Modo depuración de Flask")
    web.set_defaults(func=cmd_web)

    return parser


def main(argv: Sequence[str] | None = None) -> int:
    if sys.platform == "win32":
        try:
            import ctypes

            ctypes.windll.kernel32.SetConsoleOutputCP(65001)
            ctypes.windll.kernel32.SetConsoleCP(65001)
        except Exception:  # noqa: BLE001 - consola sin API de Windows
            pass
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            try:
                stream.reconfigure(errors="replace")
            except (AttributeError, ValueError):
                pass
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return int(args.func(args) or 0)
    except KeyboardInterrupt:
        print("\nInterrumpido. Las descargas parciales se conservan para reanudar.")
        return 130
    except AllDebridError as exc:
        print(f"Error: {describe_error(exc)}", file=sys.stderr)
        return 1
    except DownloadError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    except BrokenPipeError:
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
