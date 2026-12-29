"""End-to-end tests with real Stem Fission weights and CUDA.

Run with:
    $env:DISPERSION_INTEGRATION = "1"; uv run pytest -m integration -s
"""

from __future__ import annotations

import gc
import os
from pathlib import Path

import pytest
from helpers import make_audio

from dispersion.audio import inspect_reference_wav
from dispersion.catalog import get_model
from dispersion.core import model_store
from dispersion.core.engine_client import EngineClient
from dispersion.core.job import JobSpec, run_job

pytestmark = pytest.mark.skipif(
    os.environ.get("DISPERSION_INTEGRATION") != "1",
    reason="set DISPERSION_INTEGRATION=1 to run real-weight GPU tests",
)


def _use_real_models(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("DISPERSION_DATA_DIR", raising=False)


def test_real_worker_end_to_end_with_small(
    tmp_path: Path, tools, monkeypatch: pytest.MonkeyPatch
) -> None:
    _use_real_models(monkeypatch)
    model = get_model("v1-Small")
    if not model_store.is_installed(model):
        pytest.skip("v1-Small weights are not installed")
    import torch

    if not torch.cuda.is_available():
        pytest.skip("CUDA is required for integration tests")

    source = make_audio(tools, tmp_path / "song.wav", seconds=3.0, codec="pcm_f32le")
    source_info = inspect_reference_wav(source)
    assert source_info is not None
    spec = JobSpec(
        job_id="integration-small",
        input_path=source,
        model_id="v1-Small",
        stems=("vocals", "drums", "bass", "other"),
        quality="medium",
        output_dir=tmp_path / "out",
        export_format="wav32f",
    )
    phases: list[str] = []
    with EngineClient() as engine:
        hello = engine.hello()
        assert hello["runtime"]["cuda_available"] is True
        result = run_job(
            spec,
            engine=engine,
            model=model,
            tools=tools,
            on_progress=lambda update: phases.append(update.phase),
        )
    assert [path.name for path in result.files] == [
        "vocals.wav",
        "drums.wav",
        "bass.wav",
        "other.wav",
    ]
    for path in result.files:
        info = inspect_reference_wav(path)
        assert info is not None
        assert info.frames == source_info.frames
        assert info.sample_rate == source_info.sample_rate
        assert info.channels == 2
    assert result.metrics["device"] == "cuda"
    assert result.metrics["model_reused"] is False
    assert 0.0 < result.metrics["cuda_peak_allocated_mb"] < 12288
    assert "separating" in phases and phases[-1] == "done"
    assert not (tmp_path / "temp").exists() or list((tmp_path / "temp").iterdir()) == []


def test_instrumented_runner_matches_reference_outputs(
    tmp_path: Path, tools, monkeypatch: pytest.MonkeyPatch
) -> None:
    _use_real_models(monkeypatch)
    model = get_model("v1-Small")
    if not model_store.is_installed(model):
        pytest.skip("v1-Small weights are not installed")
    import torch

    from stem_fission.audio import _load_wav
    from stem_fission.pipeline import StemSeparator

    if not torch.cuda.is_available():
        pytest.skip("CUDA is required for integration tests")
    from dispersion.engines.stem_fission_runner import EngineRuntime

    # 8.01 s crosses the 2 * margin threshold and yields four overlapping chunks.
    source = make_audio(tools, tmp_path / "long.wav", seconds=8.01, codec="pcm_f32le")
    waveform, sample_rate = _load_wav(source)
    stems = ["vocals", "drums"]
    common = {
        "quality": "medium",
        "device": "cuda",
        "dtype": torch.bfloat16,
        "weights_dir": model_store.model_dir(model),
    }
    reference = StemSeparator.from_pretrained("v1-Small", stems=stems, **common)
    with torch.inference_mode():
        reference_out = reference.separate(waveform, sample_rate)
    del reference
    gc.collect()
    torch.cuda.empty_cache()

    runtime = EngineRuntime()
    events: list[tuple[str, int | None, int | None]] = []
    result = runtime.run(
        "v1-Small",
        stems,
        "medium",
        source,
        tmp_path / "raw",
        on_progress=lambda phase, current, total: events.append((phase, current, total)),
    )
    runtime.unload()

    separating = [(current, total) for phase, current, total in events if phase == "separating"]
    assert separating[0] == (0, 4)
    assert separating[-1] == (4, 4)
    by_stem = {entry["stem"]: Path(entry["path"]) for entry in result["outputs"]}
    for stem in stems:
        produced, produced_rate = _load_wav(by_stem[stem])
        assert produced_rate == sample_rate
        assert produced.shape == reference_out[stem].shape
        max_diff = (produced.float() - reference_out[stem].float()).abs().max().item()
        assert max_diff <= 2e-3, f"{stem}: écart max {max_diff} avec la référence"
    assert result["metrics"]["device"] == "cuda"
    assert result["audio"]["frames"] == waveform.shape[-1]


def test_real_worker_dereverb_when_installed(
    tmp_path: Path, tools, monkeypatch: pytest.MonkeyPatch
) -> None:
    _use_real_models(monkeypatch)
    model = get_model("dereverb-v1-Large")
    if not model_store.is_installed(model):
        pytest.skip("dereverb-v1-Large weights are not installed")
    import torch

    if not torch.cuda.is_available():
        pytest.skip("CUDA is required for integration tests")

    source = make_audio(tools, tmp_path / "vocals.wav", seconds=2.0, codec="pcm_f32le")
    source_info = inspect_reference_wav(source)
    assert source_info is not None
    spec = JobSpec(
        job_id="integration-dereverb",
        input_path=source,
        model_id=model.id,
        stems=("vocals", "reverb"),
        quality="medium",
        output_dir=tmp_path / "out",
        export_format="wav32f",
    )
    with EngineClient() as engine:
        engine.hello()
        result = run_job(spec, engine=engine, model=model, tools=tools)
    assert [path.name for path in result.files] == ["vocals.wav", "reverb.wav"]
    for path in result.files:
        info = inspect_reference_wav(path)
        assert info is not None
        assert info.frames == source_info.frames
        assert info.sample_rate == source_info.sample_rate
    assert result.metrics["device"] == "cuda"
    assert 0.0 < result.metrics["cuda_peak_allocated_mb"] < 12288
