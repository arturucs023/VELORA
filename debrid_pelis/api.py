"""Cliente mínimo de la API v4 de AllDebrid."""

from __future__ import annotations

import time
from pathlib import Path
from typing import Any, Iterable, Sequence

import requests


API_BASE = "https://api.alldebrid.com"
USER_AGENT = "debrid-pelis/1.0"

RETRYABLE_HTTP = {429, 500, 502, 503, 504}
DELAYED_POLL_SECONDS = 5
DELAYED_MAX_ATTEMPTS = 120  # 10 minutos


class AllDebridError(Exception):
    def __init__(self, code: str, message: str = "", http_status: int | None = None):
        super().__init__(message or code)
        self.code = code or "UNKNOWN"
        self.message = message or ""
        self.http_status = http_status

    def __str__(self) -> str:
        return f"{self.code}: {self.message}" if self.message else self.code


class AllDebrid:
    def __init__(self, api_key: str | None = None, timeout: tuple[float, float] = (20, 90)):
        self.api_key = (api_key or "").strip() or None
        self.timeout = timeout
        self.session = requests.Session()
        self.session.headers.update(
            {
                "User-Agent": USER_AGENT,
                "Accept": "application/json",
            }
        )

    # ------------------------------------------------------------------ core

    def _request(
        self,
        method: str,
        path: str,
        *,
        params: dict[str, Any] | None = None,
        data: Any = None,
        files: Any = None,
    ) -> dict[str, Any]:
        url = f"{API_BASE}{path}"
        headers: dict[str, str] = {}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"

        response: requests.Response | None = None
        for attempt in range(4):
            try:
                response = self.session.request(
                    method,
                    url,
                    params=params,
                    data=data,
                    files=files,
                    headers=headers,
                    timeout=self.timeout,
                )
            except requests.RequestException as exc:
                if attempt == 3:
                    raise AllDebridError(
                        "NETWORK", f"No se pudo conectar con AllDebrid: {exc}"
                    ) from exc
                time.sleep(min(2**attempt, 8))
                continue

            if response.status_code in RETRYABLE_HTTP and attempt < 3:
                retry_after = response.headers.get("Retry-After")
                try:
                    wait = float(retry_after) if retry_after else float(2**attempt)
                except ValueError:
                    wait = float(2**attempt)
                time.sleep(min(max(wait, 1.0), 30.0))
                continue
            break

        if response is None:
            raise AllDebridError("NETWORK", "No se obtuvo respuesta de AllDebrid")

        try:
            payload = response.json()
        except ValueError as exc:
            raise AllDebridError(
                "BAD_RESPONSE",
                f"Respuesta no válida de AllDebrid (HTTP {response.status_code})",
                response.status_code,
            ) from exc

        if not isinstance(payload, dict) or payload.get("status") != "success":
            error = payload.get("error") if isinstance(payload, dict) else None
            if not isinstance(error, dict):
                error = {}
            code = str(error.get("code") or f"HTTP_{response.status_code}")
            message = str(error.get("message") or f"Error HTTP {response.status_code}")
            raise AllDebridError(code, message, response.status_code)

        data_out = payload.get("data")
        return data_out if isinstance(data_out, dict) else {}

    # --------------------------------------------------------------- account

    def user(self) -> dict[str, Any]:
        return self._request("GET", "/v4/user").get("user", {})

    def user_hosts(self) -> dict[str, Any]:
        return self._request("GET", "/v4.1/user/hosts").get("hosts", {})

    def hosts(self) -> dict[str, Any]:
        return self._request("GET", "/v4/hosts").get("hosts", {})

    def user_links(self) -> list[dict[str, Any]]:
        links = self._request("GET", "/v4/user/links").get("links")
        if isinstance(links, dict):
            return [links]
        return links if isinstance(links, list) else []

    def user_history(self) -> list[dict[str, Any]]:
        links = self._request("GET", "/v4/user/history").get("links")
        if isinstance(links, dict):
            return [links]
        return links if isinstance(links, list) else []

    def save_links(self, links: Sequence[str]) -> dict[str, Any]:
        data = [("links[]", link) for link in links]
        return self._request("POST", "/v4/user/links/save", data=data)

    def delete_saved_links(self, links: Sequence[str]) -> dict[str, Any]:
        data = [("links[]", link) for link in links]
        return self._request("POST", "/v4/user/links/delete", data=data)

    def delete_history_links(self, links: Sequence[str]) -> dict[str, Any]:
        data = [("links[]", link) for link in links]
        return self._request("POST", "/v4/user/history/delete", data=data)

    # ---------------------------------------------------------------- magnets

    def upload_magnets(self, magnets: Sequence[str]) -> list[dict[str, Any]]:
        if not magnets:
            return []
        data = [("magnets[]", magnet) for magnet in magnets]
        return self._request("POST", "/v4/magnet/upload", data=data).get("magnets", [])

    def upload_torrents(self, paths: Iterable[str | Path]) -> list[dict[str, Any]]:
        files = []
        for path in paths:
            torrent = Path(path)
            content = torrent.read_bytes()
            files.append(
                ("files[]", (torrent.name, content, "application/x-bittorrent"))
            )
        if not files:
            return []
        return self._request("POST", "/v4/magnet/upload/file", files=files).get(
            "files", []
        )

    def magnet_status(
        self, magnet_id: int | str | None = None, status: str | None = None
    ) -> list[dict[str, Any]]:
        data: dict[str, str] = {}
        if magnet_id is not None:
            data["id"] = str(magnet_id)
        if status:
            data["status"] = status
        result = self._request("POST", "/v4.1/magnet/status", data=data or None)
        magnets = result.get("magnets")
        # Con un id concreto AllDebrid puede devolver un objeto en vez de un array.
        if isinstance(magnets, dict):
            return [magnets]
        if isinstance(magnets, list):
            return magnets
        return []

    def magnet_files(self, magnet_ids: Sequence[int | str]) -> list[dict[str, Any]]:
        data = [("id[]", str(magnet_id)) for magnet_id in magnet_ids]
        result = self._request("POST", "/v4/magnet/files", data=data)
        magnets = result.get("magnets")
        if isinstance(magnets, dict):
            return [magnets]
        if isinstance(magnets, list):
            return magnets
        return []

    def delete_magnet(self, magnet_id: int | str) -> dict[str, Any]:
        return self._request(
            "POST", "/v4/magnet/delete", data={"id": str(magnet_id)}
        )

    # ------------------------------------------------------------------ links

    def link_infos(
        self, links: Sequence[str], password: str | None = None
    ) -> list[dict[str, Any]]:
        data: list[tuple[str, str]] = [("link[]", link) for link in links]
        if password:
            data.append(("password", password))
        return self._request("POST", "/v4/link/infos", data=data).get("infos", [])

    def unlock(self, link: str, password: str | None = None) -> dict[str, Any]:
        data: list[tuple[str, str]] = [("link", link)]
        if password:
            data.append(("password", password))
        result = self._request("POST", "/v4/link/unlock", data=data)
        if result.get("delayed"):
            result = self._wait_delayed(int(result["delayed"]))
        if not result.get("link"):
            raise AllDebridError(
                "LINK_ERROR", "AllDebrid no devolvió un enlace de descarga"
            )
        return result

    def _wait_delayed(self, delayed_id: int) -> dict[str, Any]:
        for _ in range(DELAYED_MAX_ATTEMPTS):
            result = self._request(
                "POST", "/v4/link/delayed", data={"id": str(delayed_id)}
            )
            try:
                status = int(result.get("status") or 0)
            except (TypeError, ValueError):
                status = 0
            if status == 2:
                return result
            if status == 3:
                raise AllDebridError(
                    "LINK_DELAYED_FAILED",
                    "AllDebrid no pudo generar el enlace de descarga",
                )
            time.sleep(DELAYED_POLL_SECONDS)
        raise AllDebridError(
            "LINK_DELAYED_TIMEOUT",
            "AllDebrid tardó demasiado en generar el enlace de descarga",
        )

    # -------------------------------------------------------------- pin login

    def pin_get(self) -> dict[str, Any]:
        return self._request("GET", "/v4.1/pin/get")

    def pin_check(self, pin: str, check: str) -> dict[str, Any]:
        return self._request(
            "POST", "/v4/pin/check", data={"pin": pin, "check": check}
        )
