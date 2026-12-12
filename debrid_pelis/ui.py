"""Formato y barras de progreso para la consola."""

from __future__ import annotations

import shutil
import sys
import time
from typing import TextIO


def human_size(value: int | float | None) -> str:
    if value is None or value < 0:
        return "?"
    size = float(value)
    units = ["B", "KB", "MB", "GB", "TB"]
    index = 0
    while size >= 1024 and index < len(units) - 1:
        size /= 1024
        index += 1
    if index == 0:
        return f"{size:.0f} B"
    return f"{size:.1f} {units[index]}"


def human_speed(bytes_per_second: int | float | None) -> str:
    if not bytes_per_second:
        return "0 B/s"
    return f"{human_size(bytes_per_second)}/s"


def human_duration(seconds: int | float | None) -> str:
    if seconds is None or seconds < 0:
        return "?"
    seconds = int(seconds)
    days, remainder = divmod(seconds, 86400)
    hours, remainder = divmod(remainder, 3600)
    minutes, secs = divmod(remainder, 60)
    if days:
        return f"{days}d {hours}h"
    if hours:
        return f"{hours}h {minutes:02d}m"
    if minutes:
        return f"{minutes}m {secs:02d}s"
    return f"{secs}s"


def timestamp(value: int | float | None) -> str:
    if not value:
        return "-"
    try:
        return time.strftime("%Y-%m-%d", time.localtime(int(value)))
    except (OSError, ValueError, OverflowError):
        return "-"


def truncate(text: str, width: int) -> str:
    text = str(text)
    if len(text) <= width:
        return text
    if width <= 3:
        return text[:width]
    return text[: width - 3] + "..."


def _supports_unicode(stream: TextIO) -> bool:
    encoding = (getattr(stream, "encoding", None) or "").lower()
    return "utf" in encoding


class Progress:
    """Barra de progreso simple, con salida distinta si no hay TTY."""

    def __init__(
        self,
        label: str,
        total: int | None = None,
        stream: TextIO | None = None,
    ):
        self.label = truncate(label, 38)
        self.total = total if total and total > 0 else None
        self.stream = stream or sys.stderr
        self.tty = bool(getattr(self.stream, "isatty", lambda: False)())
        self.start = time.monotonic()
        self.last_render = 0.0
        self.done = 0
        self.line_len = 0
        self.finished = False
        self.unicode = _supports_unicode(self.stream)

    def update(self, done: int) -> None:
        self.done = max(0, int(done))
        now = time.monotonic()
        interval = 0.1 if self.tty else 10.0
        if now - self.last_render < interval:
            return
        self.last_render = now
        self._render(now)

    def _render(self, now: float) -> None:
        elapsed = max(now - self.start, 0.001)
        speed = self.done / elapsed
        if self.total:
            fraction = min(self.done / self.total, 1.0)
            percent = fraction * 100
            columns = shutil.get_terminal_size((100, 20)).columns
            bar_width = max(8, min(28, columns - 58))
            filled = int(fraction * bar_width)
            if self.unicode:
                bar = "█" * filled + "░" * (bar_width - filled)
            else:
                bar = "#" * filled + "-" * (bar_width - filled)
            line = (
                f"{self.label} [{bar}] {percent:5.1f}%  "
                f"{human_size(self.done)}/{human_size(self.total)}  "
                f"{human_speed(speed)}"
            )
            if speed > 1 and self.done < self.total:
                remaining = (self.total - self.done) / speed
                line += f"  ETA {human_duration(remaining)}"
        else:
            line = (
                f"{self.label}  {human_size(self.done)}  "
                f"{human_speed(speed)}"
            )

        if self.tty:
            padding = max(0, self.line_len - len(line))
            self.stream.write("\r" + line + " " * padding)
            self.stream.flush()
            self.line_len = len(line)
        else:
            self.stream.write(line + "\n")
            self.stream.flush()

    def finish(self) -> None:
        if self.finished:
            return
        self.finished = True
        if self.tty and self.last_render:
            self.stream.write("\n")
            self.stream.flush()
