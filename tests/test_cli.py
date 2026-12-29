from __future__ import annotations

import pytest

from dispersion.__main__ import main


def test_models_command_lists_catalog(capsys) -> None:
    assert main(["models"]) == 0
    out = capsys.readouterr().out
    assert "v1-Small" in out
    assert "v1-Large" in out
    assert "dereverb-v1-Large" in out
    assert "à télécharger" in out


def test_version_flag(capsys) -> None:
    with pytest.raises(SystemExit) as exc:
        main(["--version"])
    assert exc.value.code == 0
    assert "0.1.0" in capsys.readouterr().out


def test_run_rejects_unknown_stems_before_starting_engine(capsys) -> None:
    code = main(["run", "missing.wav", "--model", "v1-Small", "--stems", "vocals", "nope"])
    captured = capsys.readouterr()
    assert code == 2
    assert "inconnu" in captured.err


def test_run_rejects_invalid_quality(capsys) -> None:
    code = main(["run", "missing.wav", "--model", "v1-Small", "--quality", "high"])
    captured = capsys.readouterr()
    assert code == 2
    assert "qualité" in captured.err.lower()


def test_download_rejects_unknown_model(capsys) -> None:
    code = main(["download", "not-a-model"])
    assert code == 2
    assert "inconnu" in capsys.readouterr().err
