"""Trabajos largos con STEP (leerlo y generar los componentes), uno detrás de otro.

Cada trabajo lanza `python -m rovlab.cad.step_worker` en un proceso aparte (OpenCascade no
suelta el GIL y bloquearía el servidor) y lee su progreso línea a línea. Solo corre uno a
la vez: leer un STEP grande usa varios GB de memoria. Los trabajos viven en memoria: si se
reinicia el servidor, el que estuviera en marcha se pierde y hay que lanzarlo otra vez.
"""

from __future__ import annotations

import contextlib
import json
import logging
import os
import queue
import shutil
import subprocess
import sys
import tempfile
import threading
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal

from rovlab.cad.step_worker import MARKER

log = logging.getLogger("rovlab")

JobKind = Literal["analyze", "generate"]
JobState = Literal["queued", "running", "done", "error", "cancelled"]
# Lo que hace el servidor con el resultado: (trabajo, resultado, carpeta de trabajo).
ResultHandler = Callable[["Job", dict[str, Any], Path], None]
MAX_LOG = 200
MAX_KEPT = 50


@dataclass(slots=True)
class Job:
    id: str
    step_model_id: int
    kind: JobKind
    request: dict[str, Any]
    on_result: ResultHandler
    state: JobState = "queued"
    message: str = ""
    stage_label: str = ""
    done: int = 0
    total: int = 0
    error: str | None = None
    log: list[str] = field(default_factory=lambda: list[str]())
    created_at: datetime = field(default_factory=lambda: datetime.now(UTC))
    started_at: datetime | None = None
    finished_at: datetime | None = None
    process: subprocess.Popen[str] | None = None
    cancelled: bool = False

    @property
    def active(self) -> bool:
        return self.state in ("queued", "running")


class StepJobs:
    def __init__(self, work_dir: Path, *, python: str | None = None) -> None:
        self.work_dir = work_dir
        self.python = python or sys.executable
        self._jobs: dict[str, Job] = {}
        self._queue: queue.Queue[Job | None] = queue.Queue()
        self._lock = threading.Lock()
        self._thread: threading.Thread | None = None

    # --- consulta ---------------------------------------------------------------------------

    def get(self, job_id: str) -> Job | None:
        return self._jobs.get(job_id)

    def latest(self, step_model_id: int) -> Job | None:
        with self._lock:
            jobs = [j for j in self._jobs.values() if j.step_model_id == step_model_id]
        return max(jobs, key=lambda j: j.created_at) if jobs else None

    def any_active(self) -> bool:
        """Si hay algún trabajo en cola o en marcha (de cualquier STEP)."""
        with self._lock:
            return any(j.active for j in self._jobs.values())

    def active(self, step_model_id: int) -> Job | None:
        job = self.latest(step_model_id)
        return job if job is not None and job.active else None

    # --- control ----------------------------------------------------------------------------

    def submit(
        self, step_model_id: int, kind: JobKind, request: dict[str, Any], on_result: ResultHandler
    ) -> Job:
        """Pone en cola un trabajo; si ya hay uno en marcha para ese STEP, devuelve ese."""
        with self._lock:
            current = next(
                (j for j in self._jobs.values() if j.step_model_id == step_model_id and j.active),
                None,
            )
            if current is not None:
                return current
            job = Job(uuid.uuid4().hex, step_model_id, kind, request, on_result)
            job.message = "En cola"
            self._jobs[job.id] = job
            self._prune()
            if self._thread is None or not self._thread.is_alive():
                self._thread = threading.Thread(target=self._loop, name="step-jobs", daemon=True)
                self._thread.start()
        self._queue.put(job)
        return job

    def cancel(self, job: Job) -> None:
        job.cancelled = True
        if job.state == "queued":
            self._finish(job, "cancelled", "Cancelado")
        elif job.process is not None:
            with contextlib.suppress(OSError):
                job.process.kill()

    def cancel_for(self, step_model_id: int) -> None:
        job = self.active(step_model_id)
        if job is not None:
            self.cancel(job)

    def shutdown(self) -> None:
        with self._lock:
            jobs = [j for j in self._jobs.values() if j.active]
        for job in jobs:
            self.cancel(job)
        self._queue.put(None)

    def wait(self, job: Job, timeout: float) -> bool:
        """Espera a que termine (para las pruebas). Devuelve si ha terminado."""
        deadline = datetime.now(UTC).timestamp() + timeout
        while job.active and datetime.now(UTC).timestamp() < deadline:
            threading.Event().wait(0.05)
        return not job.active

    # --- ejecución --------------------------------------------------------------------------

    def _prune(self) -> None:
        finished = sorted(
            (j for j in self._jobs.values() if not j.active), key=lambda j: j.created_at
        )
        for job in finished[: max(0, len(self._jobs) - MAX_KEPT)]:
            del self._jobs[job.id]

    def _finish(self, job: Job, state: JobState, message: str, error: str | None = None) -> None:
        job.state = state
        job.message = message
        job.error = error
        job.finished_at = datetime.now(UTC)

    def _loop(self) -> None:
        while True:
            job = self._queue.get()
            if job is None:
                return
            if job.state != "queued":
                continue
            try:
                self._run(job)
            except Exception as exc:  # que un fallo no pare la cola
                log.exception("Ha fallado un trabajo con STEP")
                self._finish(job, "error", "Ha fallado", str(exc))

    def _run(self, job: Job) -> None:
        job.state = "running"
        job.started_at = datetime.now(UTC)
        job.message = "Arrancando…"
        self.work_dir.mkdir(parents=True, exist_ok=True)
        folder = Path(tempfile.mkdtemp(prefix=f"{job.kind}-", dir=self.work_dir))
        try:
            request = dict(job.request) | {"out_dir": str(folder / "salida")}
            request_file = folder / "peticion.json"
            request_file.write_text(json.dumps(request, ensure_ascii=False), encoding="utf-8")
            env = os.environ | {"PYTHONIOENCODING": "utf-8", "PYTHONUTF8": "1"}
            flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
            job.process = subprocess.Popen(
                [self.python, "-m", "rovlab.cad.step_worker", str(request_file)],
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                stdin=subprocess.DEVNULL,
                text=True,
                encoding="utf-8",
                errors="replace",
                env=env,
                creationflags=flags,
            )
            result: dict[str, Any] | None = None
            failure: str | None = None
            assert job.process.stdout is not None
            for line in job.process.stdout:
                if not line.startswith(MARKER):
                    continue
                try:
                    message: dict[str, Any] = json.loads(line[len(MARKER) :])
                except ValueError:
                    continue
                match message.get("type"):
                    case "progress":
                        text = str(message.get("message", "")).strip()
                        job.message = text
                        job.log = [*job.log[-MAX_LOG + 1 :], text]
                    case "stage":
                        job.done = int(message.get("done", 0))
                        job.total = int(message.get("total", 0))
                        job.stage_label = str(message.get("label", ""))
                        job.message = job.stage_label
                    case "result":
                        result = message
                    case "error":
                        failure = str(message.get("message", "Error desconocido"))
                    case _:
                        pass
            code = job.process.wait()
            if job.cancelled:
                self._finish(job, "cancelled", "Cancelado")
            elif failure is not None or result is None:
                self._finish(
                    job, "error", "Ha fallado", failure or f"El proceso ha terminado ({code})"
                )
            else:
                job.message = "Guardando el resultado…"
                job.on_result(job, result, folder / "salida")
                self._finish(job, "done", "Terminado")
        finally:
            job.process = None
            shutil.rmtree(folder, ignore_errors=True)
