"""Host-side job pipeline: probe, decode, run the worker, publish outputs atomically."""

from __future__ import annotations

import logging
import os
import shutil
import tempfile
import threading
import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from dispersion.audio.ffmpeg import (
    check_wav_capacity,
    decode_to_wav_float32,
    encode_audio,
    probe_audio,
)
from dispersion.audio.wav import inspect_reference_wav
from dispersion.catalog import ModelSpec, get_engine, get_model
from dispersion.core import model_store
from dispersion.core.engine_client import EngineClient
from dispersion.core.errors import CancelledError, DispersionError
from dispersion.core.model_store import ModelProgress
from dispersion.paths import FFmpegNotFoundError, FFmpegTools, find_ffmpeg, temp_root

log = logging.getLogger("dispersion.job")

EXPORT_FORMATS = ("wav32f", "wav24", "flac")


@dataclass(frozen=True)
class JobSpec:
    job_id: str
    input_path: Path
    model_id: str
    stems: tuple[str, ...]
    quality: str
    output_dir: Path
    export_format: str = "wav32f"


@dataclass(frozen=True)
class ProgressUpdate:
    phase: str
    fraction: float | None
    message: str
    current: int | None = None
    total: int | None = None


@dataclass(frozen=True)
class JobResult:
    job_id: str
    input_path: Path
    output_dir: Path
    files: tuple[Path, ...]
    model_id: str
    stems: tuple[str, ...]
    audio: dict[str, Any]
    metrics: dict[str, Any]
    elapsed_s: float


ProgressUpdateCallback = Callable[[ProgressUpdate], None]


def _noop_update(_update: ProgressUpdate) -> None:
    return None


def normalize_stems(model: ModelSpec, stems: list[str] | tuple[str, ...]) -> tuple[str, ...]:
    if not stems:
        raise DispersionError("invalid_params", "Sélectionnez au moins un stem.")
    unknown = [stem for stem in stems if stem not in model.stems]
    if unknown:
        raise DispersionError(
            "invalid_params", f"Stem inconnu pour {model.id} : {', '.join(unknown)}"
        )
    return tuple(stem for stem in model.stems if stem in stems)


def _safe_directory_name(name: str) -> str:
    cleaned = name.strip().rstrip(" .")
    return cleaned or "audio"


def _create_unique_directory(root: Path, name: str) -> Path:
    root.mkdir(parents=True, exist_ok=True)
    base = _safe_directory_name(name)
    for index in range(1, 10_000):
        candidate = root / (base if index == 1 else f"{base} ({index})")
        try:
            candidate.mkdir(exist_ok=False)
            return candidate
        except FileExistsError:
            continue
    raise DispersionError("output_error", "Impossible de créer un dossier de sortie unique.")


def _copy_atomic(source: Path, destination: Path) -> None:
    part = destination.with_name(destination.name + ".part")
    part.unlink(missing_ok=True)
    try:
        shutil.copyfile(source, part)
        os.replace(part, destination)
    except OSError as exc:
        part.unlink(missing_ok=True)
        raise DispersionError("output_error", f"Impossible d'écrire {destination} : {exc}") from exc


def _format_go(value: int) -> str:
    return f"{value / 1_000_000_000:.2f} Go".replace(".", ",")


def run_job(
    spec: JobSpec,
    *,
    engine: EngineClient,
    model: ModelSpec | None = None,
    tools: FFmpegTools | None = None,
    on_progress: ProgressUpdateCallback | None = None,
    cancel_event: threading.Event | None = None,
) -> JobResult:
    """Execute one separation job end to end.

    The original input is never modified. Intermediate files live in a private
    temporary directory and outputs are published in a brand-new directory; on any
    failure or cancellation nothing is left half-written in the destination.
    """
    progress = on_progress or _noop_update
    cancel = cancel_event or threading.Event()
    started = time.perf_counter()
    model = model or get_model(spec.model_id)
    engine_spec = get_engine(model.engine_id)
    if engine_spec.protocol_version != 1:
        log.debug("engine %s uses protocol %s", engine_spec.id, engine_spec.protocol_version)

    stems = normalize_stems(model, spec.stems)
    if spec.quality not in model.quality_ids():
        raise DispersionError(
            "invalid_params", f"Qualité inconnue pour {model.id} : {spec.quality}"
        )
    if spec.export_format not in EXPORT_FORMATS:
        raise DispersionError("invalid_params", f"Format d'export inconnu : {spec.export_format}")
    source = Path(spec.input_path)
    if not source.is_file():
        raise DispersionError("audio_not_found", f"Fichier introuvable : {source}")

    def emit(
        phase: str,
        fraction: float | None,
        message: str,
        current: int | None = None,
        total: int | None = None,
    ) -> None:
        update = ProgressUpdate(
            phase=phase,
            fraction=None if fraction is None else max(0.0, min(1.0, fraction)),
            message=message,
            current=current,
            total=total,
        )
        try:
            progress(update)
        except Exception:  # noqa: BLE001 - a broken observer must not abort a job
            log.exception("callback de progression en erreur")

    def check_cancel() -> None:
        if cancel.is_set():
            raise CancelledError()

    try:
        tools = tools or find_ffmpeg()
    except FFmpegNotFoundError as exc:
        raise DispersionError("ffmpeg_missing", str(exc)) from exc

    work_dir: Path | None = None
    target_dir: Path | None = None
    try:
        # 1. Weights: download with resume only when needed.
        if not model_store.is_installed(model):
            initial_done = model_store.installed_bytes(model)
            total_bytes = model.total_size
            emit(
                "download",
                initial_done / total_bytes if total_bytes else None,
                f"Téléchargement du modèle {model.name}…",
            )

            def on_download(item: ModelProgress) -> None:
                fraction = item.bytes_done / item.bytes_total if item.bytes_total else None
                percent = int((fraction or 0.0) * 100)
                emit(
                    "download",
                    fraction,
                    f"Téléchargement de {model.name} · {percent} % "
                    f"({_format_go(item.bytes_done)} / {_format_go(item.bytes_total)})",
                )

            model_store.ensure_model(model, on_progress=on_download, cancel_event=cancel)
        check_cancel()

        # 2. Source analysis and size guard.
        emit("probe", None, "Analyse du fichier…")
        info = probe_audio(source, tools)
        if info.channels > engine_spec.max_channels:
            raise DispersionError(
                "unsupported_channels",
                f"{source.name} : {info.channels} canaux détectés. "
                "Stem Fission accepte le mono et le stéréo ; convertissez le fichier en stéréo d'abord.",
            )
        check_wav_capacity(duration_s=info.duration_s, sample_rate=info.sample_rate, channels=2)
        check_cancel()

        if not engine.is_running():
            engine.start()
        if not engine.engines:
            engine.hello()
        if "stem-fission" not in engine.engines:
            raise DispersionError(
                "engine_not_available", "Le moteur Stem Fission n'est pas disponible."
            )

        # 3. Prepare a WAV the reference loader can read. Compatible WAVs take a fast path.
        temp_root().mkdir(parents=True, exist_ok=True)
        work_dir = Path(tempfile.mkdtemp(prefix="job-", dir=str(temp_root())))
        raw_dir = work_dir / "raw"
        raw_dir.mkdir()

        compat = inspect_reference_wav(source)
        if compat is not None and compat.channels <= engine_spec.max_channels:
            worker_input = source
            expected_rate = compat.sample_rate
        else:
            emit("decode", None, "Décodage audio…")
            working = work_dir / "input.wav"
            decode_to_wav_float32(
                source,
                working,
                stream_index=info.stream_index,
                cancel_event=cancel,
                tools=tools,
            )
            decoded = inspect_reference_wav(working)
            if decoded is None:
                raise DispersionError(
                    "audio_decode_failed", "Le décodage n'a pas produit un WAV valide."
                )
            if decoded.channels > engine_spec.max_channels:
                raise DispersionError(
                    "unsupported_channels",
                    "Le flux audio décodé dépasse deux canaux ; format non pris en charge.",
                )
            worker_input = working
            expected_rate = decoded.sample_rate
        check_cancel()

        # 4. Run the engine worker.
        def on_worker_progress(phase: str, current: int | None, total: int | None) -> None:
            if phase == "model":
                emit("model", None, "Chargement du modèle en mémoire GPU…")
            elif phase == "load_audio":
                emit("prepare", None, "Lecture de l'audio…")
            elif phase == "separating":
                fraction = None
                text = "Séparation en cours…"
                if total:
                    fraction = current / total if current is not None else None
                    text = f"Séparation en cours · chunk {current}/{total}"
                emit("separating", fraction, text, current, total)
            elif phase == "writing":
                emit("finalize", None, "Finalisation des stems…")
            else:
                emit(phase, None, "")

        emit("separating", 0.0, "Préparation du moteur…")
        result = engine.run(
            spec.job_id,
            operation=model.kind,
            model=model.id,
            input_path=worker_input,
            output_dir=raw_dir,
            params={"stems": list(stems), "quality": spec.quality},
            on_progress=on_worker_progress,
            cancel_event=cancel,
        )
        check_cancel()

        # 5. Validate what the worker claims before publishing anything.
        outputs = result.get("outputs")
        if not isinstance(outputs, list) or not outputs:
            raise DispersionError("engine_protocol", "Le moteur n'a produit aucun stem.")
        by_stem: dict[str, dict[str, Any]] = {}
        for entry in outputs:
            if not isinstance(entry, dict) or not isinstance(entry.get("stem"), str):
                raise DispersionError("engine_protocol", "Sortie de moteur invalide.")
            by_stem[entry["stem"]] = entry
        missing = [stem for stem in stems if stem not in by_stem]
        if missing:
            raise DispersionError(
                "engine_protocol", f"Stems manquants dans le résultat : {', '.join(missing)}"
            )
        audio = result.get("audio") or {}
        frames = int(audio.get("frames", 0))
        sample_rate = int(audio.get("sample_rate", 0))
        if frames <= 0 or sample_rate <= 0:
            raise DispersionError(
                "engine_protocol", "Métadonnées audio invalides dans le résultat."
            )
        if sample_rate != expected_rate:
            raise DispersionError(
                "engine_protocol",
                f"Fréquence d'échantillonnage inattendue : {sample_rate} Hz au lieu de {expected_rate} Hz.",
            )
        raw_paths: dict[str, Path] = {}
        for stem in stems:
            entry = by_stem[stem]
            raw_path = Path(str(entry.get("path", "")))
            if raw_path.parent.resolve() != raw_dir.resolve() or not raw_path.is_file():
                raise DispersionError("engine_protocol", f"Fichier de sortie invalide pour {stem}.")
            if int(entry.get("frames", 0)) != frames:
                raise DispersionError(
                    "engine_protocol", f"Le stem {stem} n'a pas la bonne longueur."
                )
            raw_paths[stem] = raw_path

        # 6. Publish atomically into a fresh output directory.
        check_cancel()
        emit("publish", 0.0, "Enregistrement des stems…")
        target_dir = _create_unique_directory(Path(spec.output_dir), source.stem)
        published: list[Path] = []
        extension = {"wav32f": ".wav", "wav24": ".wav", "flac": ".flac"}[spec.export_format]
        try:
            for index, stem in enumerate(stems):
                check_cancel()
                destination = target_dir / f"{stem}{extension}"
                if spec.export_format == "wav32f":
                    _copy_atomic(raw_paths[stem], destination)
                else:
                    encode_audio(
                        raw_paths[stem],
                        destination,
                        spec.export_format,
                        cancel_event=cancel,
                        tools=tools,
                    )
                published.append(destination)
                emit(
                    "publish",
                    (index + 1) / len(stems),
                    f"Écriture de {model.label_for(stem).lower()}…",
                )
        except BaseException:
            shutil.rmtree(target_dir, ignore_errors=True)
            target_dir = None
            raise
    finally:
        if work_dir is not None:
            shutil.rmtree(work_dir, ignore_errors=True)

    elapsed = time.perf_counter() - started
    result_obj = JobResult(
        job_id=spec.job_id,
        input_path=source,
        output_dir=target_dir,
        files=tuple(published),
        model_id=model.id,
        stems=stems,
        audio=dict(result.get("audio") or {}),
        metrics={**dict(result.get("metrics") or {}), "host_total_s": round(elapsed, 3)},
        elapsed_s=round(elapsed, 3),
    )
    emit("done", 1.0, f"Terminé · {len(published)} stem(s) écrit(s)")
    return result_obj


def new_job_id() -> str:
    return uuid.uuid4().hex
