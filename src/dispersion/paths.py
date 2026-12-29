"""Filesystem locations and bundled tool discovery."""

from __future__ import annotations

import os
import shutil
import sys
from dataclasses import dataclass
from pathlib import Path

APP_DIR_NAME = "DispersionOfLight"


class FFmpegNotFoundError(RuntimeError):
    """Raised when ffmpeg/ffprobe cannot be located."""


def project_root() -> Path:
    """Return the repository root when running from a source checkout."""
    return Path(__file__).resolve().parents[2]


def resources_dir() -> Path:
    return Path(__file__).resolve().parent / "resources"


def app_data_dir() -> Path:
    override = os.environ.get("DISPERSION_DATA_DIR")
    if override:
        return Path(override).expanduser().resolve()
    if sys.platform == "win32":
        base = os.environ.get("LOCALAPPDATA") or (Path.home() / "AppData" / "Local")
        return Path(base) / APP_DIR_NAME
    return Path.home() / ".local" / "share" / "dispersion-of-light"


def models_dir() -> Path:
    return app_data_dir() / "models"


def temp_root() -> Path:
    override = os.environ.get("DISPERSION_TEMP_DIR")
    if override:
        return Path(override).expanduser().resolve()
    base = os.environ.get("TEMP") or os.environ.get("TMP")
    if base:
        return Path(base) / APP_DIR_NAME
    return app_data_dir() / "tmp"


@dataclass(frozen=True)
class FFmpegTools:
    ffmpeg: Path
    ffprobe: Path
    directory: Path


def _candidate_dirs() -> list[Path]:
    candidates: list[Path] = []

    env_dir = os.environ.get("DISPERSION_FFMPEG_DIR")
    if env_dir:
        candidates.append(Path(env_dir).expanduser())

    # Runtime layout used by the packaged app: <app>/ffmpeg/bin, next to the runtime.
    candidates.append(Path(sys.prefix) / "ffmpeg")
    candidates.append(Path(sys.prefix) / "ffmpeg" / "bin")
    candidates.append(project_root() / "tools" / "ffmpeg")

    # A system install is a last resort, never the first choice.
    for name in ("ffmpeg", "ffprobe"):
        found = shutil.which(name)
        if found:
            candidates.append(Path(found).resolve().parent)

    return candidates


def find_ffmpeg() -> FFmpegTools:
    """Locate ffmpeg and ffprobe, preferring the tools bundled with the app."""
    seen: set[Path] = set()
    for candidate in _candidate_dirs():
        if candidate in seen or not candidate.exists():
            continue
        seen.add(candidate)
        dirs = [candidate, candidate / "bin"]
        for directory in dirs:
            ffmpeg = directory / ("ffmpeg.exe" if sys.platform == "win32" else "ffmpeg")
            ffprobe = directory / ("ffprobe.exe" if sys.platform == "win32" else "ffprobe")
            if ffmpeg.is_file() and ffprobe.is_file():
                return FFmpegTools(ffmpeg=ffmpeg, ffprobe=ffprobe, directory=directory)

    raise FFmpegNotFoundError(
        "ffmpeg/ffprobe introuvables. Installez-les dans tools/ffmpeg ou définissez "
        "DISPERSION_FFMPEG_DIR."
    )
