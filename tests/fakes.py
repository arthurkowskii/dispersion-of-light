"""Test doubles for the engine worker, shared by unit and UI tests."""

from __future__ import annotations

import struct
import threading
import time
from pathlib import Path
from typing import Any

from dispersion.audio.wav import inspect_reference_wav
from dispersion.core.engine_client import EngineCancelled, EngineError


def write_wav_float32(path: Path, frames: int, sample_rate: int, channels: int = 2) -> None:
    """Write a tiny silent float32 WAV without pulling torch into UI tests."""
    data = b"\x00" * (frames * channels * 4)
    frame_size = channels * 4
    fmt = b"fmt " + struct.pack(
        "<IHHIIHH", 16, 3, channels, sample_rate, sample_rate * frame_size, frame_size, 32
    )
    body = b"WAVE" + fmt + b"data" + struct.pack("<I", len(data)) + data
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"RIFF" + struct.pack("<I", len(body)) + body)


class FakeEngine:
    """In-process stand-in for EngineClient used to test the host pipeline."""

    def __init__(self, *, chunks: int = 2, delay: float = 0.0) -> None:
        self.engines = ["stem-fission"]
        self.runtime_info = {
            "torch": "fake",
            "device_name": "Fake GPU",
            "cuda_available": True,
            "bf16": True,
            "device": "cuda",
        }
        self.chunks = chunks
        self.delay = delay
        self.started = False
        self.calls: list[dict[str, Any]] = []
        self.fail_with: EngineError | None = None
        self.invalid_frames = False
        self._running = False
        self.cancel_calls: list[str] = []

    def start(self) -> None:
        self.started = True
        self._running = True

    def is_running(self) -> bool:
        return self._running

    def hello(self) -> dict[str, Any]:
        self.start()
        return {
            "type": "hello",
            "protocol_version": 1,
            "runtime": dict(self.runtime_info),
            "engines": list(self.engines),
        }

    def cancel(self, job_id: str) -> None:
        self.cancel_calls.append(job_id)

    def shutdown(self) -> None:
        self._running = False

    def __enter__(self) -> FakeEngine:
        self.start()
        return self

    def __exit__(self, *_exc: object) -> None:
        self.shutdown()

    def run(
        self,
        job_id: str,
        *,
        operation: str,
        model: str,
        input_path: str | Path,
        output_dir: str | Path,
        params: dict[str, Any],
        on_progress=None,
        cancel_event: threading.Event | None = None,
    ) -> dict[str, Any]:
        self.calls.append(
            {
                "job_id": job_id,
                "operation": operation,
                "model": model,
                "input_path": Path(input_path),
                "output_dir": Path(output_dir),
                "params": dict(params),
            }
        )
        if self.fail_with is not None:
            raise self.fail_with
        info = inspect_reference_wav(input_path)
        if info is None:
            raise EngineError("invalid_audio", "FakeEngine attend un WAV compatible.")
        if on_progress:
            on_progress("model", None, None)
            on_progress("separating", 0, self.chunks)
        total = self.chunks
        if cancel_event is not None and self.delay:
            if cancel_event.wait(self.delay):
                raise EngineCancelled()
        for index in range(1, total + 1):
            if cancel_event is not None and cancel_event.is_set():
                raise EngineCancelled()
            if self.delay:
                time.sleep(min(self.delay, 0.02))
            if on_progress:
                on_progress("separating", index, total)
        if on_progress:
            on_progress("writing", None, None)
        stems = list(params.get("stems") or ["vocals"])
        out = Path(output_dir)
        out.mkdir(parents=True, exist_ok=True)
        outputs = []
        for stem in stems:
            path = out / f"{stem}.wav"
            frames = info.frames + (1 if self.invalid_frames else 0)
            write_wav_float32(path, frames, info.sample_rate)
            outputs.append(
                {
                    "stem": stem,
                    "path": str(path),
                    "frames": frames,
                    "sample_rate": info.sample_rate,
                    "peak": 0.0,
                }
            )
        return {
            "type": "result",
            "id": job_id,
            "outputs": outputs,
            "audio": {
                "sample_rate": info.sample_rate,
                "frames": info.frames,
                "channels": 2,
                "input_channels": info.channels,
            },
            "metrics": {"inference_s": 0.01, "device": "cuda"},
        }
