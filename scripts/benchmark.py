"""Benchmark Stem Fission on this machine (time, VRAM, worker/host RAM).

Usage:
    uv run python scripts/benchmark.py --suite standard
    uv run python scripts/benchmark.py --suite full
"""

from __future__ import annotations

import argparse
import gc
import json
import os
import shutil
import struct
import threading
import time
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import psutil

from dispersion.catalog import get_model
from dispersion.core import model_store
from dispersion.core.engine_client import EngineClient
from dispersion.core.job import JobSpec, new_job_id, run_job
from dispersion.paths import find_ffmpeg

ROOT = Path(__file__).resolve().parents[1]
INPUT_DIR = ROOT / "benchmarks" / "input"
OUT_DIR = ROOT / "benchmarks" / "out"


@dataclass(frozen=True)
class BenchCase:
    name: str
    model_id: str
    quality: str
    seconds: float
    sample_rate: int


STANDARD = [
    BenchCase("small_medium_3min_44k", "v1-Small", "medium", 180, 44100),
    BenchCase("small_medium_5min_48k", "v1-Small", "medium", 300, 48000),
    BenchCase("small_medium_5min_96k", "v1-Small", "medium", 300, 96000),
    BenchCase("large_medium_3min_44k", "v1-Large", "medium", 180, 44100),
]
RAM_CURVE = [
    BenchCase("small_medium_1min_44k", "v1-Small", "medium", 60, 44100),
    BenchCase("small_medium_2min_44k", "v1-Small", "medium", 120, 44100),
    BenchCase("small_medium_3min_44k", "v1-Small", "medium", 180, 44100),
]
EXTRA = [
    BenchCase("small_medium_1min_44k", "v1-Small", "medium", 60, 44100),
    BenchCase("small_medium_2min_44k", "v1-Small", "medium", 120, 44100),
    BenchCase("small_highest_3min_44k", "v1-Small", "highest", 180, 44100),
    BenchCase("large_highest_30s_44k", "v1-Large", "highest", 30, 44100),
]
SUITES = {
    "standard": STANDARD,
    "ram": RAM_CURVE,
    "extra": EXTRA,
    "full": STANDARD + [case for case in EXTRA if case not in RAM_CURVE],
}


def _write_wav_float32(path: Path, samples: np.ndarray, sample_rate: int) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    interleaved = np.ascontiguousarray(samples.T, dtype="<f4")
    data = interleaved.tobytes()
    channels = samples.shape[0]
    frame_size = channels * 4
    fmt = b"fmt " + struct.pack(
        "<IHHIIHH", 16, 3, channels, sample_rate, sample_rate * frame_size, frame_size, 32
    )
    body = b"WAVE" + fmt + b"data" + struct.pack("<I", len(data)) + data
    path.write_bytes(b"RIFF" + struct.pack("<I", len(body)) + body)


def generate_mix(path: Path, seconds: float, sample_rate: int) -> Path:
    """Deterministic, music-like stereo synthetic mix (vocals, bass, drums, pad)."""
    if path.exists():
        return path
    total = int(seconds * sample_rate)
    left = np.zeros(total, dtype=np.float32)
    right = np.zeros(total, dtype=np.float32)
    rng = np.random.default_rng(1234)
    block = 60 * sample_rate  # one-minute blocks keep peak generation memory low
    for offset in range(0, total, block):
        end = min(total, offset + block)
        t = np.arange(offset, end, dtype=np.float64) / sample_rate
        vibrato = 330.0 + 10.0 * np.sin(2 * np.pi * 0.6 * t)
        vocals = (
            0.16
            * np.sin(2 * np.pi * np.cumsum(vibrato) / sample_rate)
            * (0.65 + 0.35 * np.sin(2 * np.pi * 0.27 * t) ** 2)
        )
        bass = 0.22 * np.sin(2 * np.pi * 82.4 * t) + 0.07 * np.sin(2 * np.pi * 164.8 * t)
        drums = np.zeros(end - offset, dtype=np.float64)
        beat_times = np.arange(np.ceil(t[0] / 0.5) * 0.5, t[-1], 0.5)
        for beat in beat_times:
            start = int((beat - t[0]) * sample_rate)
            n = min(end - offset - start, int(0.2 * sample_rate))
            if n <= 0 or start < 0:
                continue
            tt = np.arange(n) / sample_rate
            drums[start : start + n] += (
                0.35 * np.sin(2 * np.pi * (55 + 55 * np.exp(-tt * 35)) * tt) * np.exp(-tt * 22)
            )
        hat_times = np.arange(np.ceil(t[0] / 0.25) * 0.25, t[-1], 0.25)
        for hat in hat_times:
            start = int((hat - t[0]) * sample_rate)
            n = min(end - offset - start, int(0.03 * sample_rate))
            if n <= 0 or start < 0:
                continue
            tt = np.arange(n) / sample_rate
            drums[start : start + n] += 0.07 * rng.standard_normal(n) * np.exp(-tt * 130)
        pad_l = 0.09 * np.sin(2 * np.pi * 523.25 * t) + 0.05 * np.sin(2 * np.pi * 659.25 * t)
        pad_r = 0.09 * np.sin(2 * np.pi * 587.33 * t) + 0.05 * np.sin(2 * np.pi * 783.99 * t)
        left[offset:end] = (vocals + bass + drums + pad_l).astype(np.float32)
        right[offset:end] = (vocals + bass + drums + pad_r).astype(np.float32)
    peak = max(float(np.abs(left).max()), float(np.abs(right).max()), 1e-9)
    scale = np.float32(0.85 / peak)
    samples = np.empty((2, total), dtype=np.float32)
    samples[0] = left * scale
    samples[1] = right * scale
    del left, right
    gc.collect()
    _write_wav_float32(path, samples, sample_rate)
    return path


class _Sampler(threading.Thread):
    def __init__(self, pid: int, host_pid: int) -> None:
        super().__init__(daemon=True)
        self._worker = psutil.Process(pid)
        self._host = psutil.Process(host_pid)
        self._stop_event = threading.Event()
        self.worker_peak = 0
        self.host_peak = 0

    def _worker_tree_rss(self) -> int:
        total = 0
        try:
            processes = [self._worker, *self._worker.children(recursive=True)]
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            return 0
        for process in processes:
            try:
                total += process.memory_info().rss
            except (psutil.NoSuchProcess, psutil.AccessDenied):
                pass
        return total

    def run(self) -> None:
        while not self._stop_event.is_set():
            self.worker_peak = max(self.worker_peak, self._worker_tree_rss())
            try:
                self.host_peak = max(self.host_peak, self._host.memory_info().rss)
            except (psutil.NoSuchProcess, psutil.AccessDenied):
                pass
            self._stop_event.wait(0.05)

    def stop(self) -> None:
        self._stop_event.set()
        self.join(timeout=1.0)


def run_case(client: EngineClient, case: BenchCase, *, keep_outputs: bool) -> dict:
    model = get_model(case.model_id)
    source = generate_mix(
        INPUT_DIR / f"bench_{int(case.seconds)}s_{case.sample_rate}.wav",
        case.seconds,
        case.sample_rate,
    )
    output_root = OUT_DIR / "bench_runs"
    spec = JobSpec(
        job_id=new_job_id(),
        input_path=source,
        model_id=case.model_id,
        stems=model.stems,
        quality=case.quality,
        output_dir=output_root,
        export_format="wav32f",
    )
    sampler = _Sampler(client.pid, os.getpid())
    sampler.start()
    started = time.perf_counter()
    try:
        result = run_job(spec, engine=client, model=model, tools=find_ffmpeg())
    finally:
        sampler.stop()
    elapsed = time.perf_counter() - started
    metrics = result.metrics
    row = {
        "case": case.name,
        "model": case.model_id,
        "quality": case.quality,
        "audio_seconds": case.seconds,
        "sample_rate": case.sample_rate,
        "elapsed_s": round(elapsed, 2),
        "inference_s": metrics.get("inference_s"),
        "load_model_s": metrics.get("load_model_s"),
        "model_reused": metrics.get("model_reused"),
        "worker_peak_rss_mb": round(sampler.worker_peak / (1024 * 1024), 1),  # worker process tree
        "host_peak_rss_mb": round(sampler.host_peak / (1024 * 1024), 1),
        "cuda_peak_allocated_mb": metrics.get("cuda_peak_allocated_mb"),
        "cuda_peak_reserved_mb": metrics.get("cuda_peak_reserved_mb"),
        "x_realtime": round(case.seconds / elapsed, 2) if elapsed > 0 else None,
        "outputs_frames": result.audio.get("frames"),
        "outputs_sample_rate": result.audio.get("sample_rate"),
    }
    if not keep_outputs:
        shutil.rmtree(result.output_dir, ignore_errors=True)
    return row


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--suite", choices=tuple(SUITES), default="standard")
    parser.add_argument("--keep-outputs", action="store_true")
    parser.add_argument("--json", type=Path, default=OUT_DIR / "benchmark.json")
    args = parser.parse_args()

    cases = list(SUITES[args.suite])
    rows: list[dict] = []
    with EngineClient() as client:
        hello = client.hello()
        runtime = hello["runtime"]
        print(
            f"Runtime: {runtime.get('device_name')} · torch {runtime.get('torch')} · CUDA={runtime.get('cuda_available')}"
        )
        for case in cases:
            model = get_model(case.model_id)
            if not model_store.is_installed(model):
                print(f"[skip] {case.name}: {model.id} weights not installed")
                continue
            print(
                f"[run ] {case.name}: {case.seconds:.0f}s @ {case.sample_rate} Hz, {model.id}/{case.quality}…",
                flush=True,
            )
            try:
                row = run_case(client, case, keep_outputs=args.keep_outputs)
            except Exception as exc:  # noqa: BLE001 - benchmark should record failures and continue
                print(f"[fail] {case.name}: {exc}")
                rows.append({"case": case.name, "error": str(exc)})
                continue
            rows.append(row)
            print(
                f"       total={row['elapsed_s']}s inference={row['inference_s']}s load={row['load_model_s']}s "
                f"workerRSS={row['worker_peak_rss_mb']}MB hostRSS={row['host_peak_rss_mb']}MB "
                f"VRAMalloc={row['cuda_peak_allocated_mb']}MB VRAMreserved={row['cuda_peak_reserved_mb']}MB "
                f"({row['x_realtime']}× temps réel)",
                flush=True,
            )
    metadata = {
        "generated_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "device": runtime.get("device_name"),
        "torch": runtime.get("torch"),
        "gpu_total_vram_mb": 12227,
        "rows": rows,
    }
    args.json.parent.mkdir(parents=True, exist_ok=True)
    args.json.write_text(json.dumps(metadata, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"Résultats écrits dans {args.json}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
