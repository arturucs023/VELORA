"""Detección y activación de un proxy SOCKS/HTTP para los proveedores.

Tor Browser escucha en 9050/9150; Brave lo hace en un puerto aleatorio. La app
puede detectar cualquiera de los dos y exportar ``ALL_PROXY`` para que
``curl_cffi`` y ``requests`` salgan por Tor. Las APIs que no deben pasar por el
circuito (AllDebrid, TMDB, Cinemeta y el propio servidor local) se excluyen con
``NO_PROXY``.
"""

from __future__ import annotations

import os
import socket
import subprocess
import sys

STANDARD_TOR_PORTS = (9050, 9150, 9350)
MULLVAD_PROXY = "socks5h://10.64.0.1:1080"
BYPASS_HOSTS = (
    "127.0.0.1",
    "localhost",
    "::1",
    "api.alldebrid.com",
    ".alldebrid.com",
    "api.themoviedb.org",
    ".themoviedb.org",
    "image.tmdb.org",
    "v3-cinemeta.strem.io",
)


def _socks5_ready(port: int, host: str = "127.0.0.1", timeout: float = 0.4) -> bool:
    """Comprueba si el puerto acepta el saludo SOCKS5 sin autenticación."""

    try:
        with socket.create_connection((host, int(port)), timeout=timeout) as sock:
            sock.sendall(b"\x05\x01\x00")
            reply = sock.recv(2)
    except (OSError, ValueError):
        return False
    return len(reply) == 2 and reply[0] == 0x05 and reply[1] == 0x00


def _windows_tor_ports() -> list[int]:
    if sys.platform != "win32":
        return []
    command = (
        "Get-CimInstance Win32_Process | "
        "Where-Object { $_.Name -like 'tor*' } | "
        "ForEach-Object { $procId = $_.ProcessId; "
        "Get-NetTCPConnection -OwningProcess $procId -State Listen "
        "-ErrorAction SilentlyContinue | "
        "Select-Object -ExpandProperty LocalPort }"
    )
    try:
        result = subprocess.check_output(
            ["powershell", "-NoProfile", "-Command", command],
            text=True,
            timeout=8,
            stderr=subprocess.DEVNULL,
        )
    except (OSError, subprocess.SubprocessError):
        return []
    ports: list[int] = []
    for line in result.splitlines():
        value = line.strip()
        if value.isdigit():
            ports.append(int(value))
    return ports


def _candidate_ports() -> list[int]:
    ports = list(STANDARD_TOR_PORTS)
    ports.extend(_windows_tor_ports())
    unique: list[int] = []
    for port in ports:
        if port not in unique:
            unique.append(port)
    return unique


def detect_tor_proxy() -> str | None:
    """Devuelve ``socks5h://...`` del primer SOCKS de Tor que responda."""

    for port in _candidate_ports():
        if _socks5_ready(port):
            return f"socks5h://127.0.0.1:{port}"
    return None


def detect_mullvad_proxy() -> str | None:
    """Comprueba el SOCKS5 interno de la app de Mullvad."""

    if _socks5_ready(1080, host="10.64.0.1"):
        return MULLVAD_PROXY
    return None


def activate_proxy(proxy: str) -> None:
    """Exporta el proxy para curl/libcurl y requests, con bypass de APIs."""

    proxy = str(proxy or "").strip()
    if not proxy:
        return
    os.environ["ALL_PROXY"] = proxy
    os.environ["all_proxy"] = proxy
    if proxy.startswith(("http://", "https://")):
        os.environ["HTTP_PROXY"] = proxy
        os.environ["HTTPS_PROXY"] = proxy
        os.environ["http_proxy"] = proxy
        os.environ["https_proxy"] = proxy
    bypass = ",".join(BYPASS_HOSTS)
    os.environ["NO_PROXY"] = bypass
    os.environ["no_proxy"] = bypass
