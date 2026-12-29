"""Background QThread that runs a batch of jobs through one warm engine worker."""

from __future__ import annotations

import threading

from PySide6.QtCore import QThread, Signal

from dispersion.catalog import ModelSpec
from dispersion.core.engine_client import EngineClient
from dispersion.core.errors import CancelledError, DispersionError
from dispersion.core.job import JobSpec, ProgressUpdate, run_job
from dispersion.paths import FFmpegTools

FATAL_PREFIXES = ("engine_", "protocol_")
FATAL_CODES = {"ffmpeg_missing", "cuda_unavailable", "cuda_oom"}


class BatchThread(QThread):
    runtime_ready = Signal(dict)
    job_started = Signal(str)
    progress = Signal(str, str, object, str)
    job_finished = Signal(str, object)
    job_failed = Signal(str, str, str)
    job_cancelled = Signal(str)
    batch_error = Signal(str, str)
    batch_finished = Signal()

    def __init__(
        self,
        jobs: list[tuple[str, JobSpec]],
        models: dict[str, ModelSpec],
        *,
        tools: FFmpegTools,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self._jobs = jobs
        self._models = models
        self._tools = tools
        self._cancel_event = threading.Event()
        self._client_lock = threading.Lock()
        self._client: EngineClient | None = None
        self._current_job_id: str | None = None

    def cancel(self) -> None:
        self._cancel_event.set()
        with self._client_lock:
            client = self._client
            job_id = self._current_job_id
        if client is not None and job_id:
            client.cancel(job_id)

    def run(self) -> None:  # noqa: C901 - orchestration loop kept in one place
        client = EngineClient()
        with self._client_lock:
            self._client = client
        fatal: tuple[str, str] | None = None
        try:
            client.start()
            hello = client.hello()
            self.runtime_ready.emit(dict(hello.get("runtime") or {}))
            for job_id, spec in self._jobs:
                if self._cancel_event.is_set():
                    break
                model = self._models[spec.model_id]
                self._current_job_id = job_id
                self.job_started.emit(job_id)

                def on_progress(update: ProgressUpdate, current_job: str = job_id) -> None:
                    self.progress.emit(current_job, update.phase, update.fraction, update.message)

                try:
                    result = run_job(
                        spec,
                        engine=client,
                        model=model,
                        tools=self._tools,
                        on_progress=on_progress,
                        cancel_event=self._cancel_event,
                    )
                except CancelledError:
                    self.job_cancelled.emit(job_id)
                    self._current_job_id = None
                    break
                except DispersionError as exc:
                    self.job_failed.emit(job_id, exc.code, exc.message)
                    self._current_job_id = None
                    if exc.code in FATAL_CODES or exc.code.startswith(FATAL_PREFIXES):
                        fatal = (exc.code, exc.message)
                        break
                    continue
                except Exception as exc:  # noqa: BLE001 - last-resort guard for the UI thread
                    self.job_failed.emit(job_id, "internal", f"Erreur interne : {exc}")
                    self._current_job_id = None
                    fatal = ("internal", f"Erreur interne : {exc}")
                    break
                else:
                    self._current_job_id = None
                    self.job_finished.emit(job_id, result)
        except DispersionError as exc:
            fatal = (exc.code, exc.message)
        except Exception as exc:  # noqa: BLE001
            fatal = ("internal", f"Erreur interne du moteur : {exc}")
        finally:
            self._current_job_id = None
            with self._client_lock:
                self._client = None
            try:
                client.shutdown()
            except Exception:  # noqa: BLE001 - never let cleanup hide the real error
                pass
            if fatal is not None:
                self.batch_error.emit(*fatal)
            self.batch_finished.emit()
