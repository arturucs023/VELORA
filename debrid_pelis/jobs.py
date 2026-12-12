"""Persistencia de los trabajos de descarga en un JSON local."""

from __future__ import annotations

import time
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from .config import JOBS_PATH, atomic_write_json


@dataclass
class Job:
    id: int
    kind: str  # "magnet" | "link"
    source: str
    name: str
    size: int | None = None
    created: float = field(default_factory=time.time)
    magnet_id: int | None = None
    password: str | None = None

    # Metadatos de la app web
    imdb_id: str | None = None
    year: str | None = None
    poster: str | None = None
    season: int | None = None
    episode: int | None = None
    file_hint: str | None = None
    quality: str | None = None
    local_path: str | None = None
    origin: str = "cli"

    # Último estado conocido del magnet (caché para listar sin conexión).
    status: str | None = None
    status_code: int | None = None
    downloaded: int = 0
    speed: int = 0
    seeders: int = 0
    checked_at: float | None = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "Job":
        known = {field_name for field_name in cls.__dataclass_fields__}
        return cls(**{key: value for key, value in data.items() if key in known})


class JobStore:
    def __init__(self, path: Path = JOBS_PATH):
        self.path = path
        self.jobs: dict[int, Job] = {}
        self.next_id = 1
        self._load()

    def _load(self) -> None:
        if not self.path.exists():
            return
        try:
            import json

            payload = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return
        if not isinstance(payload, dict):
            return
        raw_jobs = payload.get("jobs")
        if isinstance(raw_jobs, dict):
            for raw_id, raw_job in raw_jobs.items():
                if not isinstance(raw_job, dict):
                    continue
                try:
                    job = Job.from_dict(raw_job)
                except (TypeError, ValueError):
                    continue
                self.jobs[job.id] = job
        try:
            self.next_id = max(int(payload.get("next_id") or 1), 1)
        except (TypeError, ValueError):
            self.next_id = 1
        if self.jobs:
            self.next_id = max(self.next_id, max(self.jobs) + 1)

    def save(self) -> None:
        payload = {
            "next_id": self.next_id,
            "jobs": {str(job.id): job.to_dict() for job in self.jobs.values()},
        }
        atomic_write_json(self.path, payload)

    def all(self) -> list[Job]:
        return [self.jobs[job_id] for job_id in sorted(self.jobs)]

    def get(self, job_id: int) -> Job | None:
        return self.jobs.get(job_id)

    def add(
        self,
        kind: str,
        source: str,
        name: str,
        size: int | None = None,
        magnet_id: int | None = None,
        password: str | None = None,
    ) -> Job:
        job = Job(
            id=self.next_id,
            kind=kind,
            source=source,
            name=name,
            size=size,
            magnet_id=magnet_id,
            password=password,
        )
        self.next_id += 1
        self.jobs[job.id] = job
        self.save()
        return job

    def find(self, *, magnet_id: int | None = None, source: str | None = None) -> Job | None:
        for job in self.jobs.values():
            if magnet_id is not None and job.magnet_id == magnet_id:
                return job
            if source is not None and job.source == source:
                return job
        return None

    def remove(self, job_id: int) -> Job | None:
        job = self.jobs.pop(job_id, None)
        if job is not None:
            self.save()
        return job

    def __len__(self) -> int:
        return len(self.jobs)
