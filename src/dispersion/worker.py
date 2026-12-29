"""Engine worker process: runs heavy ML engines away from the UI process.

Protocol: one JSON object per line on stdin/stdout. stdout is reserved for protocol
messages, stderr for logs. Only one job runs at a time; a background job thread lets
the main thread keep receiving ``cancel`` and ``shutdown`` while inference runs.
"""

from __future__ import annotations

import logging
import sys
import threading
import time
import traceback
from typing import Any

from dispersion.catalog import get_model
from dispersion.core.errors import CancelledError, DispersionError
from dispersion.core.protocol import PROTOCOL_VERSION, decode_message, encode_message

log = logging.getLogger("dispersion.worker")

_write_lock = threading.Lock()


def _emit(message: dict[str, Any]) -> None:
    line = encode_message(message)
    with _write_lock:
        try:
            sys.stdout.write(line)
            sys.stdout.flush()
        except (BrokenPipeError, OSError):
            log.warning("stdout fermé, le worker s'arrête")
            raise SystemExit(0) from None


class Worker:
    def __init__(self) -> None:
        # Imported lazily so `hello` still works if torch has an import problem.
        self._runtime = None
        self._state_lock = threading.Lock()
        self._active_job_id: str | None = None
        self._active_thread: threading.Thread | None = None
        self._cancel_event: threading.Event | None = None
        self._shutdown = False

    def _get_runtime(self):
        if self._runtime is None:
            from dispersion.engines.stem_fission_runner import EngineRuntime

            self._runtime = EngineRuntime()
        return self._runtime

    # -- protocol handlers -------------------------------------------------
    def _on_hello(self, message: dict[str, Any]) -> None:
        try:
            runtime = self._get_runtime()
            info = runtime.runtime_info()
            version = PROTOCOL_VERSION
            engines = ["stem-fission"]
        except Exception as exc:  # pragma: no cover - only on broken installs
            log.exception("hello failed")
            _emit(
                {
                    "type": "hello",
                    "id": message.get("id"),
                    "protocol_version": PROTOCOL_VERSION,
                    "runtime": {},
                    "engines": [],
                    "error": str(exc),
                }
            )
            return
        _emit(
            {
                "type": "hello",
                "id": message.get("id"),
                "protocol_version": version,
                "runtime": info,
                "engines": engines,
            }
        )

    def _on_run(self, message: dict[str, Any]) -> None:
        job_id = message.get("id")
        if not isinstance(job_id, str) or not job_id:
            self._emit_error(None, "bad_message", "Identifiant de job manquant.")
            return
        with self._state_lock:
            busy = self._active_job_id is not None
            if not busy:
                cancel_event = threading.Event()
                thread = threading.Thread(
                    target=self._run_job,
                    args=(message, cancel_event),
                    name=f"job-{job_id[:8]}",
                    daemon=True,
                )
                self._active_job_id = job_id
                self._active_thread = thread
                self._cancel_event = cancel_event
        if busy:
            self._emit_error(job_id, "busy", "Un job est déjà en cours dans le moteur.")
            return
        thread.start()

    def _on_cancel(self, message: dict[str, Any]) -> None:
        job_id = message.get("id")
        with self._state_lock:
            if job_id == self._active_job_id and self._cancel_event is not None:
                self._cancel_event.set()
                log.info("annulation demandée pour %s", job_id)

    def _on_shutdown(self) -> None:
        with self._state_lock:
            self._shutdown = True
            thread = self._active_thread
            cancel_event = self._cancel_event
        if thread is not None and thread.is_alive():
            if cancel_event is not None:
                cancel_event.set()
            thread.join(timeout=10.0)

    # -- job execution -----------------------------------------------------
    def _emit_error(self, job_id: str | None, code: str, message: str) -> None:
        _emit({"type": "error", "id": job_id, "code": code, "message": message})

    def _run_job(self, message: dict[str, Any], cancel_event: threading.Event) -> None:
        job_id = message["id"]
        terminal: dict[str, Any]

        def on_progress(phase: str, current: int | None, total: int | None) -> None:
            if cancel_event.is_set() and phase != "writing":
                # The runner checks cancellation itself; this is only for UI feedback.
                pass
            _emit(
                {
                    "type": "progress",
                    "id": job_id,
                    "phase": phase,
                    "current": current,
                    "total": total,
                }
            )

        try:
            params = message.get("params") or {}
            if not isinstance(params, dict):
                raise DispersionError("bad_message", "Paramètres invalides.")
            model_id = message.get("model")
            input_path = message.get("input")
            output_dir = message.get("output_dir")
            if (
                not isinstance(model_id, str)
                or not isinstance(input_path, str)
                or not isinstance(output_dir, str)
            ):
                raise DispersionError(
                    "bad_message", "Champs run manquants (model, input, output_dir)."
                )
            model = get_model(model_id)
            operation = message.get("operation")
            if operation is not None and operation != model.kind:
                raise DispersionError(
                    "invalid_params",
                    f"L'opération {operation!r} ne correspond pas au modèle {model.id} ({model.kind}).",
                )
            stems = params.get("stems")
            if stems is None:
                stems = list(model.stems)
            if not isinstance(stems, list) or not all(isinstance(s, str) for s in stems):
                raise DispersionError("invalid_params", "La liste des stems est invalide.")
            quality = params.get("quality")
            if quality is not None and not isinstance(quality, str):
                raise DispersionError("invalid_params", "La qualité est invalide.")

            result = self._get_runtime().run(
                model_id=model_id,
                stems=stems,
                quality=quality,
                input_path=input_path,
                output_dir=output_dir,
                on_progress=on_progress,
                cancel_event=cancel_event,
            )
            terminal = {"type": "result", "id": job_id, **result}
        except CancelledError:
            log.info("job %s annulé", job_id)
            terminal = {"type": "cancelled", "id": job_id}
        except DispersionError as exc:
            log.warning("job %s : %s (%s)", job_id, exc.message, exc.code)
            terminal = {"type": "error", "id": job_id, "code": exc.code, "message": exc.message}
        except Exception as exc:  # noqa: BLE001 - boundary of the worker process
            code = "internal"
            user_message = "Erreur interne du moteur. Consultez les journaux pour plus de détails."
            try:
                import torch

                if isinstance(exc, torch.cuda.OutOfMemoryError):
                    code = "cuda_oom"
                    user_message = (
                        "Mémoire GPU insuffisante. Fermez les applications qui utilisent la carte "
                        "graphique ou essayez un modèle plus léger (v1-Small)."
                    )
                elif isinstance(exc, MemoryError):
                    code = "memory_error"
                    user_message = "Mémoire système insuffisante pour traiter ce fichier."
            except Exception:  # pragma: no cover - torch import should not hide the real error
                pass
            log.error("job %s a échoué : %s\n%s", job_id, exc, traceback.format_exc())
            terminal = {"type": "error", "id": job_id, "code": code, "message": user_message}
        finally:
            with self._state_lock:
                if self._active_job_id == job_id:
                    self._active_job_id = None
                    self._active_thread = None
                    self._cancel_event = None
        _emit(terminal)

    # -- main loop ---------------------------------------------------------
    def serve(self) -> int:
        log.info("worker prêt (protocole v%s)", PROTOCOL_VERSION)
        try:
            for raw_line in sys.stdin:
                line = raw_line.strip()
                if not line:
                    continue
                try:
                    message = decode_message(line)
                except (ValueError, UnicodeDecodeError) as exc:
                    log.warning("message invalide ignoré : %s", exc)
                    self._emit_error(None, "bad_message", "Message JSON invalide.")
                    continue
                kind = message.get("type")
                if kind == "hello":
                    self._on_hello(message)
                elif kind == "run":
                    self._on_run(message)
                elif kind == "cancel":
                    self._on_cancel(message)
                elif kind == "shutdown":
                    self._on_shutdown()
                    break
                elif kind == "ping":
                    _emit({"type": "pong", "id": message.get("id"), "time": time.time()})
                else:
                    self._emit_error(
                        message.get("id"), "bad_message", f"Type de message inconnu : {kind!r}"
                    )
        finally:
            self._on_shutdown()
            self._get_runtime().unload()
        return 0


def main() -> int:
    for stream in (sys.stdin, sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass
    logging.basicConfig(
        level=logging.INFO,
        stream=sys.stderr,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    return Worker().serve()


if __name__ == "__main__":
    raise SystemExit(main())
