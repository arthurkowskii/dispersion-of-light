"""Stem Fission engine adapter: instrumented reference pipeline.

The upstream code is vendored unmodified in ``src/stem_fission``. This adapter only
overrides ``_separate_song`` to report chunk progress and observe a cancellation
event. The chunking, windowing and weighting are copied line for line from the
reference so that outputs stay numerically identical.
"""

from __future__ import annotations

import gc
import os
import threading
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

import torch
import torch.nn.functional as F

from dispersion.audio.ffmpeg import FLOAT32_WAV_LIMIT_BYTES
from dispersion.catalog import ModelSpec, get_model
from dispersion.core import model_store
from dispersion.core.errors import CancelledError, DispersionError
from stem_fission.audio import _load_wav, save_wav
from stem_fission.pipeline import CHUNK_LENGTH, QUALITY, StemSeparator

ProgressFn = Callable[[str, int | None, int | None], None]
ChunkFn = Callable[[int, int], None]


def _noop_progress(_phase: str, _current: int | None, _total: int | None) -> None:
    return None


def _noop_chunk(_current: int, _total: int) -> None:
    return None


class InstrumentedSeparator(StemSeparator):
    """StemSeparator with per-chunk progress and cooperative cancellation."""

    _on_chunk: ChunkFn = staticmethod(_noop_chunk)
    _cancel_event: threading.Event | None = None

    def _check_cancel(self) -> None:
        if self._cancel_event is not None and self._cancel_event.is_set():
            raise CancelledError()

    def _separate_song(self, mixture: torch.Tensor) -> dict[str, torch.Tensor]:
        # Copied from stem_fission.pipeline.StemSeparator._separate_song (commit 68b464e).
        samples = mixture.shape[-1]
        hop = CHUNK_LENGTH // self.overlap
        margin = CHUNK_LENGTH - hop
        padding = margin if self.extend_edges and samples > 2 * margin else 0
        if self.extend_edges:
            starts = [
                *range(0, padding + samples, hop)
            ]  # chunks that start after the song hold only padding
        else:
            last = max(0, samples - CHUNK_LENGTH)
            starts = [*range(0, last, hop), last]
        mixture = F.pad(mixture, (padding, padding), mode="reflect")

        names = [stem for stems in self.separators for stem in stems]
        total = torch.zeros(len(names), *mixture.shape)
        weight = torch.zeros(mixture.shape[-1])
        total_chunks = len(starts)
        self._on_chunk(0, total_chunks)
        for index, start in enumerate(starts):
            self._check_cancel()
            end = min(start + CHUNK_LENGTH, mixture.shape[-1])
            window = self._window(end - start, first=start == 0, last=end == mixture.shape[-1])
            estimates = window * self._separate_chunk(mixture[:, start:end].to(self.device))
            total[..., start:end] += estimates.cpu()
            weight[start:end] += window.cpu()
            self._on_chunk(index + 1, total_chunks)
        return dict(zip(names, (total / weight)[..., padding : padding + samples], strict=True))


def resolve_requested_stems(
    model: ModelSpec, requested: list[str] | tuple[str, ...]
) -> tuple[str, ...]:
    """Validate stems and return them in the model's canonical order."""
    if not requested:
        raise DispersionError("invalid_params", "Sélectionnez au moins un stem.")
    unknown = [stem for stem in requested if stem not in model.stems]
    if unknown:
        raise DispersionError(
            "invalid_params", f"Stem inconnu pour {model.id} : {', '.join(unknown)}"
        )
    return tuple(stem for stem in model.stems if stem in requested)


def effective_stems(model: ModelSpec, requested: tuple[str, ...]) -> tuple[str, ...]:
    """Stems the network must produce before the requested subset is published.

    - Models with a residual stem need every non-residual stem to compute it.
    - Joint models without residual (v1-Small) always predict all stems in one pass;
      loading them all keeps the model warm when the UI selection changes, and the
      runner simply returns the requested subset.
    """
    if model.residual is not None:
        return model.stems if model.residual in requested else requested
    return model.stems


class EngineRuntime:
    """Keeps one model warm inside the worker process."""

    def __init__(self) -> None:
        self._separator: InstrumentedSeparator | None = None
        self._cache_key: tuple[str, tuple[str, ...]] | None = None
        self._load_seconds: float = 0.0

    @staticmethod
    def _device() -> tuple[str, torch.dtype]:
        forced = os.environ.get("DISPERSION_DEVICE")
        if forced:
            device = forced
        else:
            device = "cuda" if torch.cuda.is_available() else "cpu"
        dtype = torch.bfloat16 if device.startswith("cuda") else torch.float32
        return device, dtype

    def runtime_info(self) -> dict[str, Any]:
        cuda_available = torch.cuda.is_available()
        info: dict[str, Any] = {
            "torch": torch.__version__,
            "python": ".".join(str(part) for part in __import__("sys").version_info[:3]),
            "cuda_available": cuda_available,
            "device": "cuda" if cuda_available else "cpu",
            "device_name": None,
            "bf16": False,
        }
        if cuda_available:
            info["device_name"] = torch.cuda.get_device_name(0)
            info["bf16"] = bool(torch.cuda.is_bf16_supported())
        return info

    def unload(self) -> None:
        self._separator = None
        self._cache_key = None
        gc.collect()
        if torch.cuda.is_available():
            torch.cuda.empty_cache()

    def _get_separator(
        self,
        model: ModelSpec,
        stems_for_model: tuple[str, ...],
        quality: str,
        on_progress: ProgressFn,
        cancel_event: threading.Event,
    ) -> tuple[InstrumentedSeparator, bool, float]:
        key = (model.id, stems_for_model)
        reused = self._cache_key == key and self._separator is not None
        if not reused:
            self.unload()
            if cancel_event.is_set():
                raise CancelledError()
            on_progress("model", None, None)
            device, dtype = self._device()
            started = time.perf_counter()
            try:
                separator = InstrumentedSeparator.from_pretrained(
                    model.id,
                    stems=list(stems_for_model),
                    quality=quality,
                    device=device,
                    dtype=dtype,
                    weights_dir=model_store.model_dir(model),
                )
            except Exception:
                self.unload()
                raise
            self._load_seconds = time.perf_counter() - started
            self._separator = separator
            self._cache_key = key
        separator = self._separator
        assert separator is not None
        passes, overlap = QUALITY[quality]
        separator.passes = passes
        separator.overlap = overlap
        return separator, reused, (0.0 if reused else self._load_seconds)

    def run(
        self,
        model_id: str,
        stems: list[str] | tuple[str, ...],
        quality: str | None,
        input_path: str | os.PathLike[str],
        output_dir: str | os.PathLike[str],
        on_progress: ProgressFn | None = None,
        cancel_event: threading.Event | None = None,
    ) -> dict[str, Any]:
        progress = on_progress or _noop_progress
        cancel = cancel_event or threading.Event()
        model = get_model(model_id)
        requested = resolve_requested_stems(model, stems)
        quality_id = quality or model.default_quality
        if quality_id not in model.quality_ids():
            raise DispersionError(
                "invalid_params", f"Qualité inconnue pour {model.id} : {quality_id}"
            )
        if not model_store.is_installed(model):
            raise DispersionError(
                "missing_weights",
                f"Les poids de {model.name} ne sont pas installés. Téléchargez-les d'abord.",
            )
        device, _ = self._device()
        if device.startswith("cuda"):
            if not torch.cuda.is_available():
                raise DispersionError(
                    "cuda_unavailable", "CUDA est demandé mais aucun GPU CUDA n'est disponible."
                )
            torch.cuda.reset_peak_memory_stats()

        stems_for_model = effective_stems(model, requested)
        started = time.perf_counter()
        if cancel.is_set():
            raise CancelledError()
        separator, reused, load_seconds = self._get_separator(
            model, stems_for_model, quality_id, progress, cancel
        )

        if cancel.is_set():
            raise CancelledError()
        progress("load_audio", None, None)
        loaded = _load_wav(Path(input_path))
        if loaded is None:
            raise DispersionError(
                "invalid_audio", "Le moteur attend un fichier WAV PCM ou float32 compatible."
            )
        waveform, sample_rate = loaded
        if not torch.isfinite(waveform).all():
            raise DispersionError(
                "invalid_audio", "Le signal d'entrée contient des valeurs NaN ou infinies."
            )
        frames = int(waveform.shape[-1])
        if frames <= 0:
            raise DispersionError("invalid_audio", "Le fichier audio est vide.")
        if frames * 2 * 4 + 4096 > FLOAT32_WAV_LIMIT_BYTES:
            raise DispersionError(
                "file_too_long",
                "Fichier trop long pour la limite WAV actuelle (4 Go par piste).",
            )

        def on_chunk(current: int, total: int) -> None:
            progress("separating", current, total)

        separator._on_chunk = on_chunk
        separator._cancel_event = cancel
        inference_started = time.perf_counter()
        try:
            full = separator.separate(waveform, sample_rate)
        finally:
            separator._on_chunk = _noop_chunk
            separator._cancel_event = None
        inference_seconds = time.perf_counter() - inference_started

        if cancel.is_set():
            raise CancelledError()
        progress("writing", None, None)
        write_started = time.perf_counter()
        out = Path(output_dir)
        out.mkdir(parents=True, exist_ok=True)
        outputs: list[dict[str, Any]] = []
        for stem in requested:
            if stem not in full:
                raise DispersionError(
                    "internal", f"Le moteur n'a pas produit le stem demandé : {stem}"
                )
            tensor = full[stem]
            if tensor.ndim != 2 or tensor.shape[0] != 2 or tensor.shape[1] != frames:
                raise DispersionError(
                    "internal",
                    f"Sortie inattendue pour {stem} : {list(tensor.shape)} au lieu de [2, {frames}].",
                )
            if not torch.isfinite(tensor).all():
                raise DispersionError("internal", f"Le stem {stem} contient des valeurs invalides.")
            target = out / f"{stem}.wav"
            save_wav(target, tensor.cpu(), sample_rate)
            outputs.append(
                {
                    "stem": stem,
                    "path": str(target),
                    "frames": int(tensor.shape[-1]),
                    "sample_rate": int(sample_rate),
                    "peak": float(tensor.abs().max().item()),
                }
            )
        write_seconds = time.perf_counter() - write_started
        metrics: dict[str, Any] = {
            "total_s": round(time.perf_counter() - started, 3),
            "load_model_s": round(load_seconds, 3),
            "inference_s": round(inference_seconds, 3),
            "write_s": round(write_seconds, 3),
            "model_reused": reused,
            "device": device,
        }
        if device.startswith("cuda"):
            torch.cuda.synchronize()
            metrics["cuda_peak_allocated_mb"] = round(
                torch.cuda.max_memory_allocated() / (1024 * 1024), 1
            )
            metrics["cuda_peak_reserved_mb"] = round(
                torch.cuda.max_memory_reserved() / (1024 * 1024), 1
            )
        return {
            "outputs": outputs,
            "metrics": metrics,
            "audio": {
                "sample_rate": int(sample_rate),
                "frames": frames,
                "channels": 2,
                "input_channels": int(waveform.shape[0]),
            },
        }
