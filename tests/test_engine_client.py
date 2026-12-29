from __future__ import annotations

import sys
import threading
import time
from pathlib import Path

import pytest

import dispersion.core.engine_client as engine_client_module
from dispersion.core.engine_client import (
    EngineCancelled,
    EngineClient,
    EngineCrashed,
    EngineError,
    EngineProtocolError,
    default_worker_command,
)
from dispersion.core.protocol import PROTOCOL_VERSION

FAKE_WORKER = str(Path(__file__).resolve().parent / "fake_worker.py")


def _fake_client(env: dict[str, str] | None = None, logs: list[str] | None = None) -> EngineClient:
    return EngineClient(
        command=[sys.executable, FAKE_WORKER],
        env=env,
        on_log=(logs.append if logs is not None else None),
    )


def _run_kwargs(input_path: str = "ok", *, steps: int = 5) -> dict:
    return {
        "operation": "separate",
        "model": "v1-Small",
        "input_path": input_path,
        "output_dir": "unused",
        "params": {"stems": ["vocals"], "steps": steps},
    }


def test_hello_and_successful_progress_run() -> None:
    progress: list[tuple[str, int | None, int | None]] = []
    with _fake_client() as client:
        hello = client.hello()
        assert hello["protocol_version"] == PROTOCOL_VERSION
        assert client.engines == ["stem-fission"]
        assert client.runtime_info["device_name"] == "Fake GPU"
        assert client.is_running()
        result = client.run(
            "job-1", on_progress=lambda p, c, t: progress.append((p, c, t)), **_run_kwargs(steps=4)
        )
        assert result["type"] == "result"
        assert result["outputs"][0]["stem"] == "vocals"
        assert progress[0] == ("separating", 0, 4)
        assert progress[-1] == ("separating", 4, 4)
        assert len(progress) == 5
    # After shutdown the worker is gone.
    assert not client.is_running()


def test_cancel_is_acknowledged_and_worker_stays_usable() -> None:
    cancel = threading.Event()
    timer = threading.Timer(0.15, cancel.set)
    timer.start()
    try:
        with _fake_client() as client:
            client.hello()
            started = time.monotonic()
            with pytest.raises(EngineCancelled):
                client.run("job-slow", cancel_event=cancel, **_run_kwargs(steps=200))
            elapsed = time.monotonic() - started
            assert elapsed < 2.5
            # The worker must still accept a new job after a cooperative cancel.
            result = client.run("job-next", **_run_kwargs(steps=2))
            assert result["type"] == "result"
    finally:
        timer.cancel()


def test_worker_structured_error() -> None:
    with _fake_client() as client:
        client.hello()
        with pytest.raises(EngineError) as exc:
            client.run("job-fail", **_run_kwargs("fail"))
        assert exc.value.code == "boom"
        assert exc.value.message == "Échec simulé."
        assert client.is_running()


def test_worker_crash_is_reported_with_stderr_hint() -> None:
    with _fake_client() as client:
        client.hello()
        with pytest.raises(EngineCrashed) as exc:
            client.run("job-crash", **_run_kwargs("crash"))
        assert exc.value.code == "engine_crashed"
        time.sleep(0.1)
        assert "crashing on purpose" in exc.value.message


def test_protocol_mismatch_is_rejected() -> None:
    with _fake_client(env={"FAKE_PROTOCOL": "99"}) as client:
        with pytest.raises(EngineProtocolError) as exc:
            client.hello()
        assert exc.value.code == "protocol_mismatch"


def test_missing_command_reports_engine_start_failed() -> None:
    client = EngineClient(command=["definitely-not-a-real-binary-xyz"])
    with pytest.raises(EngineCrashed) as exc:
        client.start()
    assert exc.value.code == "engine_start_failed"


def test_stderr_is_forwarded_to_log_callback() -> None:
    logs: list[str] = []
    with _fake_client(logs=logs) as client:
        client.hello()
        with pytest.raises(EngineCrashed):
            client.run("job-crash", **_run_kwargs("crash"))
        time.sleep(0.1)
    assert any("crashing on purpose" in line for line in logs)


def test_default_worker_command_prefers_python_over_pythonw(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    python = tmp_path / "python.exe"
    pythonw = tmp_path / "pythonw.exe"
    python.write_bytes(b"")
    pythonw.write_bytes(b"")
    monkeypatch.setattr(engine_client_module.sys, "executable", str(pythonw))
    assert default_worker_command()[0] == str(python)
    assert default_worker_command()[1:] == ["-m", "dispersion.worker"]
    python.unlink()
    assert default_worker_command()[0] == str(pythonw)


def test_real_worker_hello_and_missing_weights_error(tmp_path: Path, wav_f32: Path) -> None:
    output_dir = tmp_path / "raw"
    with EngineClient() as client:
        hello = client.hello(timeout=120)
        assert hello["protocol_version"] == PROTOCOL_VERSION
        assert "stem-fission" in hello["engines"]
        runtime = hello["runtime"]
        assert runtime["torch"].startswith("2.11")
        assert runtime["cuda_available"] is True
        assert runtime["device_name"]
        with pytest.raises(EngineError) as exc:
            client.run(
                "job-no-weights",
                operation="separate",
                model="v1-Small",
                input_path=wav_f32,
                output_dir=output_dir,
                params={"stems": ["vocals"], "quality": "medium"},
            )
        assert exc.value.code == "missing_weights"
        # Worker survived the structured error.
        assert client.is_running()
        assert client.hello(timeout=30)["protocol_version"] == PROTOCOL_VERSION
