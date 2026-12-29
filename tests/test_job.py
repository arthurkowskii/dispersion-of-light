from __future__ import annotations

import threading
from pathlib import Path

import pytest
from fakes import FakeEngine
from helpers import make_audio

import dispersion.core.job as job_module
from dispersion.audio import inspect_reference_wav, probe_audio
from dispersion.catalog import get_model
from dispersion.core.engine_client import EngineCancelled, EngineError
from dispersion.core.errors import CancelledError, DispersionError
from dispersion.core.job import JobSpec, ProgressUpdate, run_job


def _spec(source: Path, output_dir: Path, **overrides) -> JobSpec:
    values = {
        "job_id": "job-1",
        "input_path": source,
        "model_id": "v1-Small",
        "stems": ("vocals", "drums", "bass", "other"),
        "quality": "medium",
        "output_dir": output_dir,
        "export_format": "wav32f",
    }
    values.update(overrides)
    return JobSpec(**values)


@pytest.fixture
def engine(monkeypatch: pytest.MonkeyPatch) -> FakeEngine:
    fake = FakeEngine()
    monkeypatch.setattr(job_module.model_store, "is_installed", lambda _model: True)
    return fake


def _temp_contents() -> list[Path]:
    from dispersion.paths import temp_root

    root = temp_root()
    return list(root.iterdir()) if root.exists() else []


def test_compatible_wav_takes_fast_path_and_publishes_float32(
    tmp_path: Path, wav_f32: Path, tools, engine: FakeEngine
) -> None:
    progress: list[ProgressUpdate] = []
    output_root = tmp_path / "separated"
    spec = _spec(wav_f32, output_root, stems=("vocals", "drums"), export_format="wav32f")

    result = run_job(spec, engine=engine, on_progress=progress.append)

    assert len(engine.calls) == 1
    call = engine.calls[0]
    assert call["input_path"] == wav_f32.resolve()  # no temp transcode for a compatible WAV
    assert call["operation"] == "separate"
    assert call["model"] == "v1-Small"
    assert call["params"] == {"stems": ["vocals", "drums"], "quality": "medium"}

    assert result.output_dir == output_root / "tone"
    assert [path.name for path in result.files] == ["vocals.wav", "drums.wav"]
    source_info = inspect_reference_wav(wav_f32)
    assert source_info is not None
    for path in result.files:
        info = inspect_reference_wav(path)
        assert info is not None
        assert info.frames == source_info.frames
        assert info.sample_rate == source_info.sample_rate
        assert info.bits == 32 and info.sample_format == 3
    assert result.audio["frames"] == source_info.frames
    assert result.audio["sample_rate"] == source_info.sample_rate
    phases = [update.phase for update in progress]
    assert phases[0] == "probe"
    assert "separating" in phases
    assert "publish" in phases
    assert phases[-1] == "done"
    assert progress[-1].fraction == 1.0
    assert _temp_contents() == []


@pytest.mark.parametrize(
    ("filename", "options", "expected_rate"),
    [
        ("tone.ogg", {"codec": "libvorbis", "extra": ["-q:a", "4"]}, 44100),
        (
            "tone_opus.ogg",
            {"sample_rate": 48000, "codec": "libopus", "extra": ["-b:a", "128k"]},
            48000,
        ),
        (
            "tone_opus.opus",
            {"sample_rate": 48000, "codec": "libopus", "extra": ["-b:a", "128k"]},
            48000,
        ),
        ("tone.mp3", {"codec": "libmp3lame", "extra": ["-q:a", "4"]}, 44100),
        ("tone.m4a", {"codec": "aac", "extra": ["-b:a", "128k"]}, 44100),
        ("tone.flac", {"codec": "flac"}, 44100),
        ("tone.aiff", {"codec": "pcm_s16be"}, 44100),
    ],
)
def test_compressed_and_container_formats_are_decoded_then_separated(
    tmp_path: Path, tools, engine: FakeEngine, filename: str, options: dict, expected_rate: int
) -> None:
    source = make_audio(tools, tmp_path / filename, seconds=0.7, **options)
    output_root = tmp_path / "out"
    progress: list[ProgressUpdate] = []

    result = run_job(
        _spec(source, output_root, stems=("vocals",)),
        engine=engine,
        on_progress=progress.append,
    )

    call = engine.calls[0]
    assert call["input_path"].name == "input.wav"
    assert call["input_path"].parent != source.parent  # decoded into the private job dir
    decoded = inspect_reference_wav(call["input_path"]) if call["input_path"].exists() else None
    assert decoded is None  # temp dir cleaned after publication
    assert [update.phase for update in progress if update.phase == "decode"] == ["decode"]
    assert result.output_dir.parent == output_root
    assert len(result.files) == 1
    stem_info = inspect_reference_wav(result.files[0])
    assert stem_info is not None
    assert stem_info.sample_rate == expected_rate
    assert stem_info.channels == 2
    assert result.audio["frames"] == stem_info.frames
    assert result.audio["sample_rate"] == expected_rate
    assert _temp_contents() == []


@pytest.mark.parametrize(
    ("export_format", "extension", "codec"),
    [("wav24", ".wav", "pcm_s24le"), ("flac", ".flac", "flac")],
)
def test_export_formats_are_encoded_on_publish(
    tmp_path: Path,
    wav_f32: Path,
    tools,
    engine: FakeEngine,
    export_format: str,
    extension: str,
    codec: str,
) -> None:
    source_info = inspect_reference_wav(wav_f32)
    assert source_info is not None
    result = run_job(
        _spec(wav_f32, tmp_path / "out", stems=("vocals",), export_format=export_format),
        engine=engine,
    )
    assert [path.name for path in result.files] == [f"vocals{extension}"]
    info = probe_audio(result.files[0], tools)
    assert info.codec == codec
    if export_format == "wav24":
        assert info.bit_depth == 24
    assert not list(result.output_dir.glob("*.part"))
    assert _temp_contents() == []


def test_output_directory_collision_gets_numbered_suffix(
    tmp_path: Path, wav_f32: Path, engine: FakeEngine
) -> None:
    first = run_job(_spec(wav_f32, tmp_path / "out", stems=("vocals",)), engine=engine)
    second = run_job(
        _spec(wav_f32, tmp_path / "out", stems=("vocals",), job_id="job-2"), engine=engine
    )
    assert first.output_dir.name == "tone"
    assert second.output_dir.name == "tone (2)"
    assert (first.output_dir / "vocals.wav").is_file()
    assert (second.output_dir / "vocals.wav").is_file()


def test_multichannel_input_is_rejected_before_engine(
    tmp_path: Path, tools, engine: FakeEngine
) -> None:
    source = make_audio(
        tools, tmp_path / "surround.wav", seconds=0.2, channels=6, codec="pcm_f32le"
    )
    output_root = tmp_path / "out"
    with pytest.raises(DispersionError) as exc:
        run_job(_spec(source, output_root), engine=engine)
    assert exc.value.code == "unsupported_channels"
    assert engine.calls == []
    assert not output_root.exists()
    assert _temp_contents() == []


def test_corrupt_file_fails_cleanly(tmp_path: Path, engine: FakeEngine) -> None:
    source = tmp_path / "broken.ogg"
    source.write_bytes(b"not an audio file")
    with pytest.raises(DispersionError) as exc:
        run_job(_spec(source, tmp_path / "out"), engine=engine)
    assert exc.value.code == "audio_probe_failed"
    assert engine.calls == []
    assert not (tmp_path / "out").exists()


def test_invalid_parameters_are_rejected(tmp_path: Path, wav_f32: Path, engine: FakeEngine) -> None:
    cases = [
        {"stems": ()},
        {"stems": ("nope",)},
        {"quality": "ultra"},
        {"export_format": "mp3"},
    ]
    for overrides in cases:
        with pytest.raises(DispersionError) as exc:
            run_job(_spec(wav_f32, tmp_path / "out", **overrides), engine=engine)
        assert exc.value.code == "invalid_params"
    assert engine.calls == []


def test_engine_failure_leaves_no_output_and_no_temp(
    tmp_path: Path, wav_f32: Path, engine: FakeEngine
) -> None:
    engine.fail_with = EngineError("cuda_oom", "Mémoire GPU insuffisante.")
    output_root = tmp_path / "out"
    with pytest.raises(EngineError) as exc:
        run_job(_spec(wav_f32, output_root), engine=engine)
    assert exc.value.code == "cuda_oom"
    assert not output_root.exists()
    assert _temp_contents() == []


def test_invalid_worker_output_is_rejected_and_cleaned(
    tmp_path: Path, wav_f32: Path, engine: FakeEngine
) -> None:
    engine.invalid_frames = True
    output_root = tmp_path / "out"
    with pytest.raises(DispersionError) as exc:
        run_job(_spec(wav_f32, output_root, stems=("vocals",)), engine=engine)
    assert exc.value.code == "engine_protocol"
    assert not output_root.exists()
    assert _temp_contents() == []


def test_cancel_before_start(tmp_path: Path, wav_f32: Path, engine: FakeEngine) -> None:
    cancel = threading.Event()
    cancel.set()
    output_root = tmp_path / "out"
    with pytest.raises(CancelledError):
        run_job(_spec(wav_f32, output_root), engine=engine, cancel_event=cancel)
    assert engine.calls == []
    assert not output_root.exists()
    assert _temp_contents() == []


def test_cancel_during_separation_cleans_everything(
    tmp_path: Path, wav_f32: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(job_module.model_store, "is_installed", lambda _model: True)
    cancel = threading.Event()
    slow_engine = FakeEngine(delay=0.2)
    output_root = tmp_path / "out"

    def on_progress(update: ProgressUpdate) -> None:
        if update.phase == "separating":
            cancel.set()

    with pytest.raises(CancelledError):
        run_job(
            _spec(wav_f32, output_root, stems=("vocals",)),
            engine=slow_engine,
            on_progress=on_progress,
            cancel_event=cancel,
        )
    assert not output_root.exists()
    assert _temp_contents() == []


def test_missing_weights_are_downloaded_with_progress(
    tmp_path: Path, wav_f32: Path, engine: FakeEngine, monkeypatch: pytest.MonkeyPatch
) -> None:
    model = get_model("v1-Small")
    monkeypatch.setattr(job_module.model_store, "is_installed", lambda _model: False)
    monkeypatch.setattr(job_module.model_store, "installed_bytes", lambda _model: 0)
    calls: list[object] = []

    def fake_ensure(spec, *, on_progress=None, cancel_event=None, opener=None):
        calls.append(spec.id)
        assert cancel_event is not None
        on_progress(
            job_module.ModelProgress(
                spec.id, spec.files[0].filename, 1, 2, spec.total_size // 2, spec.total_size
            )
        )
        on_progress(
            job_module.ModelProgress(
                spec.id, spec.files[-1].filename, 2, 2, spec.total_size, spec.total_size
            )
        )
        return tmp_path

    monkeypatch.setattr(job_module.model_store, "ensure_model", fake_ensure)
    progress: list[ProgressUpdate] = []
    result = run_job(
        _spec(wav_f32, tmp_path / "out", stems=("vocals",)),
        engine=engine,
        model=model,
        on_progress=progress.append,
    )
    assert calls == ["v1-Small"]
    downloads = [update for update in progress if update.phase == "download"]
    assert downloads and downloads[-1].fraction == 1.0
    assert "Go" in downloads[-1].message
    assert result.files[0].is_file()


def test_worker_cancel_exception_is_mapped_to_cancelled(
    tmp_path: Path, wav_f32: Path, engine: FakeEngine
) -> None:
    def failing_run(*_args, **_kwargs):
        raise EngineCancelled()

    engine.run = failing_run  # type: ignore[method-assign]
    with pytest.raises(CancelledError):
        run_job(_spec(wav_f32, tmp_path / "out", stems=("vocals",)), engine=engine)
    assert not (tmp_path / "out").exists()
    assert _temp_contents() == []
