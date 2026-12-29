from __future__ import annotations

import re

import pytest

from dispersion.catalog import get_engine, get_model, load_engines, load_models
from dispersion.core.errors import DispersionError
from dispersion.engines.stem_fission_runner import effective_stems, resolve_requested_stems
from stem_fission.models import MODELS


def test_engine_manifest_is_consistent() -> None:
    assert set(load_engines()) == {"stem-fission"}
    engine = get_engine("stem-fission")
    assert engine.protocol_version == 1
    assert engine.max_channels == 2
    assert {operation.id for operation in engine.operations} == {"separate", "dereverb"}


def test_model_catalog_matches_upstream_weight_files() -> None:
    catalog = load_models()
    assert set(catalog) == set(MODELS) == {"v1-Small", "v1-Large", "dereverb-v1-Large"}
    for model_id, upstream in MODELS.items():
        model = get_model(model_id)
        upstream_files = {upstream.encoder_weights, *upstream.separator_weights.values()}
        assert {item.filename for item in model.files} == upstream_files
        assert model.total_size == sum(item.size for item in model.files)
        for item in model.files:
            assert re.fullmatch(r"[0-9a-f]{64}", item.sha256)
            assert item.size > 0
        assert model.default_quality in model.quality_ids()
        assert set(model.quality_ids()) <= {"medium", "high", "highest"}
        assert model.engine_id == "stem-fission"


def test_catalog_metadata_defaults() -> None:
    small = get_model("v1-Small")
    large = get_model("v1-Large")
    dereverb = get_model("dereverb-v1-Large")
    assert small.default_quality == "medium"
    assert small.quality_ids() == ("medium", "highest")
    assert small.residual is None
    assert large.default_quality == "highest"
    assert large.quality_ids() == ("medium", "high", "highest")
    assert large.residual == "other"
    assert dereverb.kind == "dereverb"
    assert dereverb.stems == ("vocals", "reverb")
    assert dereverb.default_quality == "highest"
    assert small.total_size < large.total_size
    assert small.vram_gb < large.vram_gb


def test_unknown_catalog_entries_raise() -> None:
    with pytest.raises(DispersionError) as model_exc:
        get_model("nope")
    assert model_exc.value.code == "invalid_params" or "inconnu" in model_exc.value.message
    with pytest.raises(DispersionError):
        get_engine("nope")


def test_resolve_requested_stems_orders_and_validates() -> None:
    large = get_model("v1-Large")
    assert resolve_requested_stems(large, ["other", "vocals"]) == ("vocals", "other")
    assert resolve_requested_stems(large, ("bass",)) == ("bass",)
    with pytest.raises(DispersionError) as empty:
        resolve_requested_stems(large, [])
    assert empty.value.code == "invalid_params"
    with pytest.raises(DispersionError) as unknown:
        resolve_requested_stems(large, ["vocals", "piano"])
    assert unknown.value.code == "invalid_params"


def test_effective_stems_for_residual_models() -> None:
    small = get_model("v1-Small")
    large = get_model("v1-Large")
    dereverb = get_model("dereverb-v1-Large")

    # Small predicts every stem in one pass: no extra network is needed and the
    # separator stays warm when the selection changes.
    assert effective_stems(small, ("other",)) == small.stems
    assert effective_stems(small, ("vocals", "bass")) == small.stems

    # Large computes "other" as mix - vocals - drums - bass: all networks are needed.
    assert effective_stems(large, ("vocals", "other")) == large.stems
    assert effective_stems(large, ("other",)) == large.stems
    assert effective_stems(large, ("vocals", "bass")) == ("vocals", "bass")

    assert effective_stems(dereverb, ("vocals", "reverb")) == dereverb.stems
    assert effective_stems(dereverb, ("vocals",)) == ("vocals",)
