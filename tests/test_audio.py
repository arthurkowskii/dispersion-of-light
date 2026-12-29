from __future__ import annotations

import threading
import time
from pathlib import Path

import pytest
from helpers import ffmpeg_run, make_audio

from dispersion.audio import (
    check_wav_capacity,
    decode_to_wav_float32,
    encode_audio,
    inspect_reference_wav,
    probe_audio,
)
from dispersion.audio.ffmpeg import run_tool
from dispersion.core.errors import CancelledError, DispersionError


@pytest.mark.parametrize(
    ("filename", "options"),
    [
        ("tone_pcm16.wav", {"codec": "pcm_s16le"}),
        ("tone_pcm24.wav", {"codec": "pcm_s24le"}),
        ("tone_f32.wav", {"codec": "pcm_f32le"}),
        ("tone.flac", {"codec": "flac"}),
        ("tone.mp3", {"codec": "libmp3lame", "extra": ["-q:a", "4"]}),
        ("tone_vorbis.ogg", {"codec": "libvorbis", "extra": ["-q:a", "4"]}),
        ("tone_opus.ogg", {"sample_rate": 48000, "codec": "libopus", "extra": ["-b:a", "128k"]}),
        ("tone.opus", {"sample_rate": 48000, "codec": "libopus", "extra": ["-b:a", "128k"]}),
        ("tone.m4a", {"codec": "aac", "extra": ["-b:a", "128k"]}),
        ("tone.wma", {"codec": "wmav2", "extra": ["-b:a", "128k"]}),
        ("tone.aiff", {"codec": "pcm_s16be"}),
    ],
)
def test_import_matrix_probes_and_decodes_every_format(
    tmp_path: Path, tools, filename: str, options: dict
) -> None:
    source = make_audio(tools, tmp_path / filename, seconds=0.8, **options)
    info = probe_audio(source, tools)
    expected_rate = options.get("sample_rate", 44100)
    assert info.channels == 2
    assert info.sample_rate == expected_rate
    assert info.duration_s is not None and info.duration_s > 0.5

    decoded = decode_to_wav_float32(
        source, tmp_path / "work" / "input.wav", stream_index=info.stream_index, tools=tools
    )
    compat = inspect_reference_wav(decoded)
    assert compat is not None
    assert compat.channels == 2
    assert compat.sample_rate == expected_rate
    assert compat.sample_format == 3  # float32
    duration = compat.frames / compat.sample_rate
    # Lossy codecs may add or trim a few milliseconds of encoder delay/padding.
    assert 0.6 <= duration <= 1.05
    assert (tmp_path / "work" / "input.wav.part").exists() is False


def test_decode_preserves_exact_frame_count_for_pcm(tmp_path: Path, tools) -> None:
    source = make_audio(tools, tmp_path / "exact.wav", seconds=1.0, codec="pcm_s16le")
    original = inspect_reference_wav(source)
    assert original is not None
    decoded = decode_to_wav_float32(source, tmp_path / "decoded.wav", tools=tools)
    result = inspect_reference_wav(decoded)
    assert result is not None
    assert result.frames == original.frames
    assert result.sample_rate == original.sample_rate


def test_opus_decoded_rate_is_48k_even_with_opus_extension(tmp_path: Path, tools) -> None:
    source = make_audio(
        tools,
        tmp_path / "voice.opus",
        seconds=0.5,
        sample_rate=48000,
        channels=1,
        codec="libopus",
        extra=["-b:a", "64k"],
    )
    info = probe_audio(source, tools)
    assert info.sample_rate == 48000
    assert info.channels == 1
    decoded = decode_to_wav_float32(
        source, tmp_path / "decoded.wav", stream_index=info.stream_index, tools=tools
    )
    compat = inspect_reference_wav(decoded)
    assert compat is not None
    assert compat.channels == 1
    assert compat.sample_rate == 48000


def test_reference_wav_detection_matches_supported_formats(tmp_path: Path, tools) -> None:
    f32 = make_audio(tools, tmp_path / "f32.wav", seconds=1.0, codec="pcm_f32le")
    pcm24 = make_audio(tools, tmp_path / "pcm24.wav", seconds=1.0, codec="pcm_s24le")
    pcm32 = make_audio(tools, tmp_path / "pcm32.wav", seconds=1.0, codec="pcm_s32le")
    mono = make_audio(tools, tmp_path / "mono.wav", seconds=1.0, channels=1, codec="pcm_s16le")
    u8 = make_audio(tools, tmp_path / "u8.wav", seconds=1.0, codec="pcm_u8")
    six_ch = make_audio(tools, tmp_path / "six.wav", seconds=0.2, channels=6, codec="pcm_f32le")

    for path, bits, channels in ((f32, 32, 2), (pcm24, 24, 2), (pcm32, 32, 2), (mono, 16, 1)):
        compat = inspect_reference_wav(path)
        assert compat is not None, path.name
        assert compat.bits == bits
        assert compat.channels == channels
        assert compat.frames > 0

    assert inspect_reference_wav(u8) is None
    assert inspect_reference_wav(six_ch) is None
    assert inspect_reference_wav(tmp_path / "missing.wav") is None


@pytest.mark.parametrize(
    ("export_format", "extension", "codec"),
    [("wav24", ".wav", "pcm_s24le"), ("flac", ".flac", "flac")],
)
def test_export_formats_keep_duration_and_rate(
    tmp_path: Path, tools, export_format: str, extension: str, codec: str
) -> None:
    source = make_audio(
        tools, tmp_path / "src.wav", seconds=0.75, sample_rate=48000, codec="pcm_f32le"
    )
    original = inspect_reference_wav(source)
    assert original is not None
    destination = encode_audio(
        source, tmp_path / "out" / f"stem{extension}", export_format, tools=tools
    )
    assert destination.is_file()
    assert not destination.with_name(destination.name + ".part").exists()
    info = probe_audio(destination, tools)
    assert info.codec == codec
    assert info.sample_rate == 48000
    if export_format == "wav24":
        assert info.bit_depth == 24
    decoded = decode_to_wav_float32(destination, tmp_path / "verify.wav", tools=tools)
    compat = inspect_reference_wav(decoded)
    assert compat is not None
    assert compat.frames == original.frames


def test_probe_rejects_missing_corrupt_and_silent_video(tmp_path: Path, tools) -> None:
    with pytest.raises(DispersionError) as missing:
        probe_audio(tmp_path / "nope.wav", tools)
    assert missing.value.code == "audio_not_found"

    corrupt = tmp_path / "corrupt.ogg"
    corrupt.write_bytes(b"this is not an ogg file")
    with pytest.raises(DispersionError) as bad:
        probe_audio(corrupt, tools)
    assert bad.value.code == "audio_probe_failed"

    video = tmp_path / "video_only.mp4"
    ffmpeg_run(
        tools,
        [
            "-f",
            "lavfi",
            "-i",
            "color=c=black:s=64x64:d=0.3",
            "-an",
            "-c:v",
            "libx264",
            "-pix_fmt",
            "yuv420p",
            str(video),
        ],
    )
    with pytest.raises(DispersionError) as no_audio:
        probe_audio(video, tools)
    assert no_audio.value.code == "no_audio_stream"


def test_decode_corrupt_file_leaves_no_partial_output(tmp_path: Path, tools) -> None:
    corrupt = tmp_path / "bad.ogg"
    corrupt.write_bytes(b"definitely not audio")
    dest = tmp_path / "out.wav"
    with pytest.raises(DispersionError) as exc:
        decode_to_wav_float32(corrupt, dest, tools=tools)
    assert exc.value.code == "audio_decode_failed"
    assert not dest.exists()
    assert not dest.with_name(dest.name + ".part").exists()


def test_check_wav_capacity_guard() -> None:
    check_wav_capacity(duration_s=300.0, sample_rate=96000, channels=2)  # 5 min at 96k is fine
    with pytest.raises(DispersionError) as exc:
        check_wav_capacity(duration_s=3 * 3600.0, sample_rate=96000, channels=2)
    assert exc.value.code == "file_too_long"


def test_run_tool_kills_child_on_cancel(tools) -> None:
    cancel = threading.Event()
    timer = threading.Timer(0.25, cancel.set)
    timer.start()
    started = time.monotonic()
    try:
        with pytest.raises(CancelledError):
            run_tool(
                [
                    str(tools.ffmpeg),
                    "-hide_banner",
                    "-nostdin",
                    "-v",
                    "error",
                    "-re",
                    "-f",
                    "lavfi",
                    "-i",
                    "anullsrc=r=44100:cl=stereo",
                    "-t",
                    "30",
                    "-f",
                    "null",
                    "-",
                ],
                cancel_event=cancel,
            )
    finally:
        timer.cancel()
    assert time.monotonic() - started < 5.0
