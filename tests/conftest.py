"""Shared test fixtures: generated audio files, FFmpeg tools and isolated data dirs."""

from __future__ import annotations

import os
import sys
from pathlib import Path

# Must be set before pytest-qt creates QApplication.
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest  # noqa: E402

from dispersion.paths import FFmpegTools, find_ffmpeg  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parent))

from helpers import make_audio  # noqa: E402


@pytest.fixture(scope="session")
def tools() -> FFmpegTools:
    return find_ffmpeg()


@pytest.fixture(autouse=True)
def isolated_app_dirs(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Every test gets its own data/temp directories unless it overrides them."""
    monkeypatch.setenv("DISPERSION_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("DISPERSION_TEMP_DIR", str(tmp_path / "temp"))


@pytest.fixture
def wav_f32(tmp_path: Path, tools: FFmpegTools) -> Path:
    return make_audio(tools, tmp_path / "tone.wav", seconds=1.5, codec="pcm_f32le")


@pytest.fixture
def wav_mono(tmp_path: Path, tools: FFmpegTools) -> Path:
    return make_audio(tools, tmp_path / "mono.wav", seconds=1.0, channels=1, codec="pcm_s16le")


@pytest.fixture
def ogg_vorbis(tmp_path: Path, tools: FFmpegTools) -> Path:
    return make_audio(
        tools, tmp_path / "tone.ogg", seconds=1.5, codec="libvorbis", extra=["-q:a", "4"]
    )


@pytest.fixture
def ogg_opus(tmp_path: Path, tools: FFmpegTools) -> Path:
    return make_audio(
        tools,
        tmp_path / "tone_opus.ogg",
        seconds=1.5,
        sample_rate=48000,
        codec="libopus",
        extra=["-b:a", "128k"],
    )
