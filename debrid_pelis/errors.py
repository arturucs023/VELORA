"""Mensajes de error legibles para los códigos de AllDebrid."""

from __future__ import annotations

import html
import re

from .api import AllDebridError


ERROR_HINTS = {
    "AUTH_MISSING_APIKEY": "No hay API key configurada. Ejecuta: debrid-pelis login",
    "AUTH_BAD_APIKEY": "La API key no es válida. Vuelve a ejecutar: debrid-pelis login",
    "AUTH_BLOCKED": "AllDebrid pide verificar este dispositivo. Revisa tu correo y confirma el inicio de sesión.",
    "AUTH_USER_BANNED": "La cuenta de AllDebrid está baneada.",
    "PIN_EXPIRED": "El código PIN ha caducado. Vuelve a ejecutar: debrid-pelis login",
    "PIN_INVALID": "El código PIN no es válido.",
    "MAGNET_MUST_BE_PREMIUM": "Los torrents requieren una cuenta premium de AllDebrid.",
    "MAGNET_TOO_MANY_ACTIVE": "Ya tienes 30 magnets activos en AllDebrid. Elimina alguno con: debrid-pelis rm ID",
    "MAGNET_INVALID_URI": "El magnet no es válido.",
    "MAGNET_INVALID_ID": "Ese magnet ya no existe en AllDebrid.",
    "MAGNET_NO_SERVER": "AllDebrid no permite magnets desde esta red/VPN.",
    "MAGNET_FAILED": "AllDebrid no pudo completar el torrent.",
    "LINK_HOST_NOT_SUPPORTED": "Ese host no está soportado por AllDebrid.",
    "LINK_DOWN": "El enlace ya no existe en el host de origen.",
    "LINK_PASS_PROTECTED": "El enlace está protegido con contraseña. Añádelo con: debrid-pelis add URL --password CLAVE",
    "LINK_TOO_MANY_DOWNLOADS": "Demasiadas descargas simultáneas en ese host. Inténtalo en unos minutos.",
    "LINK_HOST_LIMIT_REACHED": "Has alcanzado el límite diario de ese host.",
    "LINK_HOST_FULL": "Los servidores de ese host están llenos. Inténtalo más tarde.",
    "LINK_HOST_UNAVAILABLE": "El host está en mantenimiento o no disponible.",
    "LINK_TEMPORARY_UNAVAILABLE": "El enlace está temporalmente no disponible en el host.",
    "LINK_DELAYED_FAILED": "AllDebrid no pudo generar el enlace de descarga.",
    "LINK_DELAYED_TIMEOUT": "AllDebrid tardó demasiado en generar el enlace. Inténtalo de nuevo.",
    "LINK_ERROR": "AllDebrid no pudo resolver el enlace.",
    "MUST_BE_PREMIUM": "Necesitas una cuenta premium de AllDebrid para ese enlace.",
    "NO_SERVER": "AllDebrid no permite esta operación desde esta red/VPN.",
    "NETWORK": "No se pudo conectar con AllDebrid. Comprueba tu conexión.",
    "BAD_RESPONSE": "AllDebrid devolvió una respuesta inesperada.",
    "TIMEOUT": "Se agotó el tiempo de espera.",
    "UNSUPPORTED_SOURCE": "No reconozco la fuente. Pasa un magnet, un .torrent o un enlace http(s).",
    "UNSUPPORTED_FILE": "Solo acepto archivos .torrent, magnets o enlaces de hosts compatibles.",
}


def strip_html(value: str) -> str:
    return html.unescape(re.sub(r"<[^>]+>", "", value or "")).strip()


def describe_error(exc: AllDebridError) -> str:
    message = strip_html(exc.message)
    hint = ERROR_HINTS.get(exc.code)
    if hint:
        if exc.code == "AUTH_BLOCKED" and message:
            return f"{hint}\n  Detalle: {message}"
        return hint
    if message:
        return f"{message} ({exc.code})"
    return exc.code
