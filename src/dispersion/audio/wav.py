"""WAV header inspection used to skip needless decoding of compatible inputs.

Mirrors the PCM formats accepted by Stem Fission's own reference WAV loader:
PCM 16/24/32-bit and float32, with one or two channels.
"""

from __future__ import annotations

import struct
from dataclasses import dataclass
from pathlib import Path

PCM = 1
FLOAT = 3
EXTENSIBLE = 0xFFFE
MAX_HEADER_CHUNK = 1 << 20


@dataclass(frozen=True)
class WavCompat:
    sample_format: int
    bits: int
    channels: int
    sample_rate: int
    frames: int


def _parse_fmt(fmt: bytes) -> tuple[int, int, int, int] | None:
    if len(fmt) < 16:
        return None
    sample_format, channels, sample_rate, _, _, bits = struct.unpack_from("<HHIIHH", fmt)
    if sample_format == EXTENSIBLE:
        if len(fmt) < 26:
            return None
        (sample_format,) = struct.unpack_from("<H", fmt, 24)
    return sample_format, channels, sample_rate, bits


def inspect_reference_wav(path: str | Path) -> WavCompat | None:
    """Return WAV details when the reference loader can read the file, else None."""
    source = Path(path)
    try:
        file_size = source.stat().st_size
        with source.open("rb") as handle:
            header = handle.read(12)
            if len(header) < 12 or header[:4] != b"RIFF" or header[8:12] != b"WAVE":
                return None
            fmt_chunk: bytes | None = None
            data_size: int | None = None
            data_offset: int | None = None
            while data_size is None:
                chunk_header = handle.read(8)
                if len(chunk_header) < 8:
                    break
                name = chunk_header[:4]
                (size,) = struct.unpack("<I", chunk_header[4:])
                if name == b"data":
                    data_size = size
                    data_offset = handle.tell()
                    break
                if name == b"fmt " and size <= MAX_HEADER_CHUNK:
                    fmt_chunk = handle.read(size)
                    if size % 2:
                        handle.seek(1, 1)
                else:
                    handle.seek(size + (size % 2), 1)
    except OSError:
        return None
    if fmt_chunk is None or data_size is None or data_offset is None:
        return None
    parsed = _parse_fmt(fmt_chunk)
    if parsed is None:
        return None
    sample_format, channels, sample_rate, bits = parsed
    if (sample_format, bits) not in ((PCM, 16), (PCM, 24), (PCM, 32), (FLOAT, 32)):
        return None
    if channels not in (1, 2) or sample_rate <= 0:
        return None
    width = bits // 8
    frame_size = channels * width
    available = max(0, min(data_size, file_size - data_offset))
    frames = available // frame_size
    if frames <= 0:
        return None
    return WavCompat(
        sample_format=sample_format,
        bits=bits,
        channels=channels,
        sample_rate=sample_rate,
        frames=frames,
    )


def is_reference_compatible_wav(path: str | Path) -> bool:
    return inspect_reference_wav(path) is not None
