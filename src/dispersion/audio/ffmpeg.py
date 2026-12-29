"""FFmpeg/ffprobe subprocess wrappers for probing, decoding and exporting audio."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from dispersion.core.errors import CancelledError, DispersionError
from dispersion.paths import FFmpegTools, find_ffmpeg

FLOAT32_WAV_LIMIT_BYTES = 3_900_000_000
WAV24_LIMIT_BYTES = 3_900_000_000


@dataclass(frozen=True)
class AudioInfo:
    path: Path
    format_name: str
    codec: str
    sample_rate: int
    channels: int
    channel_layout: str
    duration_s: float | None
    stream_index: int
    stream_count: int
    bit_depth: int | None = None


def _creation_flags() -> int:
    if sys.platform == "win32":
        return getattr(subprocess, "CREATE_NO_WINDOW", 0)
    return 0


def _last_error_line(stderr: str) -> str:
    lines = [line.strip() for line in stderr.splitlines() if line.strip()]
    return lines[-1] if lines else "erreur inconnue"


def run_tool(
    command: list[str],
    *,
    cancel_event: threading.Event | None = None,
    timeout: float | None = None,
) -> subprocess.CompletedProcess[str]:
    """Run ffmpeg/ffprobe, polling so cancellation can kill the child promptly."""
    try:
        process = subprocess.Popen(
            command,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            errors="replace",
            creationflags=_creation_flags(),
        )
    except OSError as exc:
        raise DispersionError(
            "ffmpeg_missing", f"Impossible de lancer {command[0]} : {exc}"
        ) from exc

    started = time.monotonic()
    while True:
        try:
            stdout, stderr = process.communicate(timeout=0.2)
            break
        except subprocess.TimeoutExpired:
            if cancel_event is not None and cancel_event.is_set():
                process.kill()
                process.communicate()
                raise CancelledError() from None
            if timeout is not None and time.monotonic() - started > timeout:
                process.kill()
                process.communicate()
                raise DispersionError(
                    "ffmpeg_timeout", "ffmpeg ne répond pas (délai dépassé)."
                ) from None
    return subprocess.CompletedProcess(command, process.returncode, stdout, stderr)


def _parse_float(value: Any) -> float | None:
    try:
        parsed = float(value)
    except (TypeError, ValueError):
        return None
    return parsed if parsed > 0 else None


def probe_audio(path: str | os.PathLike[str], tools: FFmpegTools | None = None) -> AudioInfo:
    """Read stream metadata with ffprobe. The first audio stream is selected."""
    source = Path(path)
    if not source.is_file():
        raise DispersionError("audio_not_found", f"Fichier introuvable : {source}")
    tools = tools or find_ffmpeg()
    command = [
        str(tools.ffprobe),
        "-v",
        "error",
        "-print_format",
        "json",
        "-show_format",
        "-show_streams",
        "-select_streams",
        "a",
        str(source),
    ]
    result = run_tool(command, timeout=60)
    if result.returncode != 0:
        raise DispersionError(
            "audio_probe_failed",
            f"Format audio non reconnu ou fichier corrompu : {_last_error_line(result.stderr)}",
        )
    try:
        payload = json.loads(result.stdout or "{}")
    except json.JSONDecodeError as exc:
        raise DispersionError("audio_probe_failed", "Réponse ffprobe illisible.") from exc

    streams = [s for s in payload.get("streams", []) if s.get("codec_type") == "audio"]
    if not streams:
        raise DispersionError("no_audio_stream", "Aucune piste audio trouvée dans ce fichier.")
    stream = streams[0]
    try:
        sample_rate = int(stream["sample_rate"])
        channels = int(stream["channels"])
        stream_index = int(stream["index"])
    except (KeyError, TypeError, ValueError) as exc:
        raise DispersionError("audio_probe_failed", "Métadonnées audio incomplètes.") from exc
    if sample_rate <= 0 or channels <= 0:
        raise DispersionError("audio_probe_failed", "Fréquence ou nombre de canaux invalide.")

    duration = _parse_float(stream.get("duration"))
    if duration is None:
        duration = _parse_float(payload.get("format", {}).get("duration"))
    bit_depth = None
    for key in ("bits_per_raw_sample", "bits_per_sample"):
        raw_bits = stream.get(key)
        if raw_bits not in (None, "", "0"):
            try:
                bit_depth = int(raw_bits)
                break
            except (TypeError, ValueError):
                pass

    return AudioInfo(
        path=source,
        format_name=str(payload.get("format", {}).get("format_name", "")),
        codec=str(stream.get("codec_name", "")),
        sample_rate=sample_rate,
        channels=channels,
        channel_layout=str(stream.get("channel_layout", "")),
        duration_s=duration,
        stream_index=stream_index,
        stream_count=len(streams),
        bit_depth=bit_depth,
    )


def check_wav_capacity(
    *,
    duration_s: float | None,
    sample_rate: int,
    channels: int,
    limit_bytes: int = FLOAT32_WAV_LIMIT_BYTES,
) -> None:
    """Reject files whose float32 PCM would exceed the RIFF/WAV 4 GiB limit."""
    if duration_s is None:
        return
    estimated = int(duration_s * sample_rate * channels * 4) + 4096
    if estimated > limit_bytes:
        raise DispersionError(
            "file_too_long",
            "Fichier trop long pour la limite WAV actuelle (4 Go par piste). "
            "Réduisez la durée ou la fréquence d'échantillonnage.",
        )


def decode_to_wav_float32(
    source: str | os.PathLike[str],
    destination: str | os.PathLike[str],
    *,
    stream_index: int | None = None,
    cancel_event: threading.Event | None = None,
    tools: FFmpegTools | None = None,
) -> Path:
    """Decode any FFmpeg-supported audio file to float32 WAV, preserving rate/channels."""
    tools = tools or find_ffmpeg()
    source_path = Path(source)
    dest = Path(destination)
    dest.parent.mkdir(parents=True, exist_ok=True)
    part = dest.with_name(dest.name + ".part")
    part.unlink(missing_ok=True)
    stream_map = f"0:{stream_index}" if stream_index is not None else "0:a:0"
    command = [
        str(tools.ffmpeg),
        "-hide_banner",
        "-nostdin",
        "-y",
        "-v",
        "error",
        "-i",
        str(source_path),
        "-map",
        stream_map,
        "-vn",
        "-sn",
        "-dn",
        "-c:a",
        "pcm_f32le",
        "-f",
        "wav",
        str(part),
    ]
    result = run_tool(command, cancel_event=cancel_event)
    if result.returncode != 0:
        part.unlink(missing_ok=True)
        raise DispersionError(
            "audio_decode_failed",
            f"Impossible de décoder {source_path.name} : {_last_error_line(result.stderr)}",
        )
    os.replace(part, dest)
    return dest


def encode_audio(
    source: str | os.PathLike[str],
    destination: str | os.PathLike[str],
    export_format: str,
    *,
    cancel_event: threading.Event | None = None,
    tools: FFmpegTools | None = None,
) -> Path:
    """Encode a float32 WAV into WAV 24-bit or FLAC, writing atomically."""
    if export_format not in ("wav24", "flac"):
        raise DispersionError("invalid_format", f"Format d'export inconnu : {export_format}")
    tools = tools or find_ffmpeg()
    dest = Path(destination)
    dest.parent.mkdir(parents=True, exist_ok=True)
    part = dest.with_name(dest.name + ".part")
    part.unlink(missing_ok=True)
    if export_format == "wav24":
        codec_args = ["-c:a", "pcm_s24le", "-rf64", "auto", "-f", "wav"]
    else:
        codec_args = ["-c:a", "flac", "-sample_fmt", "s32", "-compression_level", "5", "-f", "flac"]
    command = [
        str(tools.ffmpeg),
        "-hide_banner",
        "-nostdin",
        "-y",
        "-v",
        "error",
        "-i",
        str(source),
        "-map",
        "0:a:0",
        "-vn",
        "-sn",
        "-dn",
        *codec_args,
        str(part),
    ]
    result = run_tool(command, cancel_event=cancel_event)
    if result.returncode != 0:
        part.unlink(missing_ok=True)
        raise DispersionError(
            "audio_export_failed",
            f"Impossible d'exporter {dest.name} : {_last_error_line(result.stderr)}",
        )
    os.replace(part, dest)
    return dest
