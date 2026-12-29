"""Audio generation helpers for tests."""

from __future__ import annotations

import subprocess
from pathlib import Path

from dispersion.paths import FFmpegTools


def ffmpeg_run(tools: FFmpegTools, args: list[str]) -> subprocess.CompletedProcess[str]:
    result = subprocess.run(
        [str(tools.ffmpeg), "-hide_banner", "-nostdin", "-y", "-v", "error", *args],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    if result.returncode != 0:
        raise AssertionError(f"ffmpeg failed: {result.stderr}")
    return result


def make_audio(
    tools: FFmpegTools,
    path: Path,
    *,
    seconds: float = 1.0,
    frequency: int = 440,
    sample_rate: int = 44100,
    channels: int = 2,
    codec: str | None = None,
    extra: list[str] | None = None,
) -> Path:
    """Create a real audio file in the format implied by ``path``'s extension."""
    path.parent.mkdir(parents=True, exist_ok=True)
    args = [
        "-f",
        "lavfi",
        "-i",
        f"sine=frequency={frequency}:sample_rate={sample_rate}:duration={seconds}",
        "-ac",
        str(channels),
    ]
    if codec:
        args += ["-c:a", codec]
    if extra:
        args += extra
    args.append(str(path))
    ffmpeg_run(tools, args)
    return path
