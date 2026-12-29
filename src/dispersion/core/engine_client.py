"""Client for the engine worker process (JSON Lines over stdin/stdout)."""

from __future__ import annotations

import logging
import os
import queue
import subprocess
import sys
import threading
import uuid
from collections import deque
from collections.abc import Callable
from pathlib import Path
from typing import Any

from dispersion.core.errors import CancelledError, DispersionError
from dispersion.core.protocol import PROTOCOL_VERSION, decode_message, encode_message

log = logging.getLogger("dispersion.engine_client")

ProgressCallback = Callable[[str, int | None, int | None], None]
LogCallback = Callable[[str], None]


class EngineError(DispersionError):
    """A structured error reported by the worker."""


class EngineCancelled(CancelledError):
    """The worker acknowledged cancellation of the job."""


class EngineCrashed(DispersionError):
    """The worker process ended or closed its protocol stream unexpectedly."""


class EngineProtocolError(DispersionError):
    """The worker returned an invalid or incompatible protocol message."""


def default_worker_command() -> list[str]:
    """Use python.exe even when the GUI runs under pythonw.exe (no stdio surprises)."""
    executable = Path(sys.executable)
    if executable.name.lower() == "pythonw.exe":
        candidate = executable.with_name("python.exe")
        if candidate.is_file():
            executable = candidate
    return [str(executable), "-m", "dispersion.worker"]


class EngineClient:
    def __init__(
        self,
        command: list[str] | None = None,
        *,
        env: dict[str, str] | None = None,
        cwd: str | os.PathLike[str] | None = None,
        on_log: LogCallback | None = None,
    ) -> None:
        self._command = list(command) if command else default_worker_command()
        self._extra_env = dict(env or {})
        self._cwd = str(cwd) if cwd is not None else None
        self._on_log = on_log
        self._process: subprocess.Popen[str] | None = None
        self._stdout_thread: threading.Thread | None = None
        self._stderr_thread: threading.Thread | None = None
        self._pending: dict[str, queue.Queue[dict[str, Any]]] = {}
        self._pending_lock = threading.Lock()
        self._write_lock = threading.Lock()
        self._stderr_tail: deque[str] = deque(maxlen=40)
        self.runtime_info: dict[str, Any] = {}
        self.engines: list[str] = []

    # -- process lifecycle -------------------------------------------------
    def start(self) -> None:
        if self._process is not None and self._process.poll() is None:
            return
        env = os.environ.copy()
        env.update(
            {
                "PYTHONUNBUFFERED": "1",
                "PYTHONIOENCODING": "utf-8",
                "PYTHONUTF8": "1",
            }
        )
        env.update(self._extra_env)
        creationflags = 0
        if sys.platform == "win32":
            creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        try:
            self._process = subprocess.Popen(
                self._command,
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                encoding="utf-8",
                errors="replace",
                bufsize=1,
                env=env,
                cwd=self._cwd,
                creationflags=creationflags,
            )
        except OSError as exc:
            raise EngineCrashed(
                "engine_start_failed", f"Impossible de démarrer le moteur : {exc}"
            ) from exc
        self._stdout_thread = threading.Thread(
            target=self._read_stdout, name="engine-stdout", daemon=True
        )
        self._stderr_thread = threading.Thread(
            target=self._read_stderr, name="engine-stderr", daemon=True
        )
        self._stdout_thread.start()
        self._stderr_thread.start()

    @property
    def pid(self) -> int | None:
        return self._process.pid if self._process is not None else None

    def is_running(self) -> bool:
        return self._process is not None and self._process.poll() is None

    def shutdown(self, timeout: float = 5.0) -> None:
        process = self._process
        if process is None:
            return
        if process.poll() is None:
            try:
                self._send({"type": "shutdown"})
            except (EngineCrashed, OSError):
                pass
            try:
                process.wait(timeout=timeout)
            except subprocess.TimeoutExpired:
                process.terminate()
                try:
                    process.wait(timeout=2.0)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait(timeout=2.0)
        for stream in (process.stdin, process.stdout, process.stderr):
            try:
                if stream is not None:
                    stream.close()
            except OSError:
                pass
        for thread in (self._stdout_thread, self._stderr_thread):
            if thread is not None and thread.is_alive():
                thread.join(timeout=1.0)
        self._process = None
        self._stdout_thread = None
        self._stderr_thread = None

    def __enter__(self) -> EngineClient:
        self.start()
        return self

    def __exit__(self, *_exc: object) -> None:
        self.shutdown()

    # -- IO threads --------------------------------------------------------
    def _read_stdout(self) -> None:
        process = self._process
        if process is None or process.stdout is None:
            return
        try:
            for line in process.stdout:
                line = line.strip()
                if not line:
                    continue
                try:
                    message = decode_message(line)
                except (ValueError, UnicodeDecodeError) as exc:
                    log.warning("message moteur illisible ignoré : %s", exc)
                    continue
                message_id = message.get("id")
                with self._pending_lock:
                    target = self._pending.get(message_id) if isinstance(message_id, str) else None
                if target is not None:
                    target.put(message)
                elif message.get("type") not in ("progress",):
                    log.debug("message moteur non routé : %s", message)
        except (OSError, ValueError):
            pass
        finally:
            with self._pending_lock:
                targets = list(self._pending.values())
            for target in targets:
                target.put({"type": "_eof"})

    def _read_stderr(self) -> None:
        process = self._process
        if process is None or process.stderr is None:
            return
        try:
            for line in process.stderr:
                line = line.rstrip()
                if not line:
                    continue
                self._stderr_tail.append(line)
                if self._on_log is not None:
                    try:
                        self._on_log(line)
                    except Exception:  # noqa: BLE001 - logging must never break the engine
                        log.exception("callback de log en erreur")
                else:
                    log.debug("worker: %s", line)
        except (OSError, ValueError):
            pass

    # -- messaging ---------------------------------------------------------
    def _register(self, message_id: str) -> queue.Queue[dict[str, Any]]:
        channel: queue.Queue[dict[str, Any]] = queue.Queue()
        with self._pending_lock:
            self._pending[message_id] = channel
        return channel

    def _unregister(self, message_id: str) -> None:
        with self._pending_lock:
            self._pending.pop(message_id, None)

    def _send(self, payload: dict[str, Any]) -> None:
        process = self._process
        if process is None or process.stdin is None or process.poll() is not None:
            raise EngineCrashed(
                "engine_not_running",
                "Le moteur n'est pas démarré ou s'est arrêté. " + self._tail_hint(),
            )
        try:
            line = encode_message(payload)
        except (TypeError, ValueError) as exc:
            raise EngineProtocolError("bad_request", f"Message invalide : {exc}") from exc
        with self._write_lock:
            try:
                process.stdin.write(line)
                process.stdin.flush()
            except (BrokenPipeError, OSError) as exc:
                raise EngineCrashed(
                    "engine_not_running",
                    "Le moteur s'est arrêté de façon inattendue. " + self._tail_hint(),
                ) from exc

    def _tail_hint(self) -> str:
        if not self._stderr_tail:
            return ""
        return "Dernier journal : " + self._stderr_tail[-1][:300]

    def hello(self, timeout: float = 120.0) -> dict[str, Any]:
        self.start()
        request_id = f"hello-{uuid.uuid4().hex}"
        channel = self._register(request_id)
        try:
            self._send({"type": "hello", "id": request_id})
            try:
                message = channel.get(timeout=timeout)
            except queue.Empty as exc:
                raise EngineProtocolError(
                    "engine_timeout", "Le moteur n'a pas répondu au démarrage."
                ) from exc
        finally:
            self._unregister(request_id)
        if message.get("type") == "_eof":
            raise EngineCrashed(
                "engine_crashed", "Le moteur s'est arrêté au démarrage. " + self._tail_hint()
            )
        if message.get("type") != "hello":
            raise EngineProtocolError("engine_protocol", "Réponse de démarrage inattendue.")
        if message.get("protocol_version") != PROTOCOL_VERSION:
            raise EngineProtocolError(
                "protocol_mismatch",
                f"Version de protocole incompatible : moteur {message.get('protocol_version')}, "
                f"hôte {PROTOCOL_VERSION}.",
            )
        if message.get("error"):
            raise EngineCrashed(
                "engine_init_failed", f"Le moteur n'a pas pu démarrer : {message['error']}"
            )
        self.runtime_info = dict(message.get("runtime") or {})
        self.engines = list(message.get("engines") or [])
        return message

    def run(
        self,
        job_id: str,
        *,
        operation: str,
        model: str,
        input_path: str | os.PathLike[str],
        output_dir: str | os.PathLike[str],
        params: dict[str, Any],
        on_progress: ProgressCallback | None = None,
        cancel_event: threading.Event | None = None,
    ) -> dict[str, Any]:
        """Run one job and block until it finishes, is cancelled, or fails."""
        if not job_id:
            raise ValueError("job_id must not be empty")
        payload = {
            "type": "run",
            "id": job_id,
            "engine": "stem-fission",
            "operation": operation,
            "model": model,
            "input": str(Path(input_path)),
            "output_dir": str(Path(output_dir)),
            "params": params,
        }
        channel = self._register(job_id)
        cancel_sent = False
        try:
            self._send(payload)
            while True:
                if cancel_event is not None and cancel_event.is_set() and not cancel_sent:
                    cancel_sent = True
                    self.cancel(job_id)
                try:
                    message = channel.get(timeout=0.2)
                except queue.Empty:
                    if self._process is not None and self._process.poll() is not None:
                        raise EngineCrashed(
                            "engine_crashed",
                            "Le moteur s'est arrêté pendant le traitement. " + self._tail_hint(),
                        ) from None
                    continue
                kind = message.get("type")
                if kind == "progress":
                    if on_progress is not None:
                        current = message.get("current")
                        total = message.get("total")
                        on_progress(
                            str(message.get("phase", "")),
                            int(current) if isinstance(current, (int, float)) else None,
                            int(total) if isinstance(total, (int, float)) else None,
                        )
                elif kind == "result":
                    return message
                elif kind == "cancelled":
                    raise EngineCancelled()
                elif kind == "error":
                    raise EngineError(
                        str(message.get("code", "engine_error")),
                        str(message.get("message", "Erreur inconnue du moteur.")),
                    )
                elif kind == "_eof":
                    raise EngineCrashed(
                        "engine_crashed",
                        "Le moteur s'est arrêté pendant le traitement. " + self._tail_hint(),
                    )
                else:
                    log.debug("message ignoré pendant le job %s : %s", job_id, kind)
        finally:
            self._unregister(job_id)

    def cancel(self, job_id: str) -> None:
        """Best-effort cancellation request; safe to call from another thread."""
        if not job_id or not self.is_running():
            return
        try:
            self._send({"type": "cancel", "id": job_id})
        except (EngineCrashed, OSError):
            pass

    def wait_until_exit(self, timeout: float | None = None) -> int | None:
        if self._process is None:
            return None
        try:
            return self._process.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            return None
