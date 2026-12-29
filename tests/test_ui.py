from __future__ import annotations

from pathlib import Path

import pytest
from fakes import FakeEngine
from helpers import make_audio

import dispersion.ui.batch_runner as batch_runner_module
import dispersion.ui.main_window as main_window_module
from dispersion.core import model_store
from dispersion.core.engine_client import EngineError
from dispersion.ui.app import apply_theme
from dispersion.ui.main_window import MainWindow


@pytest.fixture
def window(qtbot, qapp) -> MainWindow:
    apply_theme(qapp)
    win = MainWindow()
    qtbot.addWidget(win)
    win.show()
    return win


def _model_index(window: MainWindow, model_id: str) -> int:
    return window.model_combo.findData(model_id)


def test_initial_state(window: MainWindow) -> None:
    assert window.stack.currentIndex() == 0
    assert not window.launch_button.isEnabled()
    assert not window.cancel_button.isEnabled()
    assert not window.open_button.isEnabled()
    assert window.model_combo.count() == 3
    assert window.current_model().id == "v1-Small"
    assert sorted(window.stem_checks) == ["bass", "drums", "other", "vocals"]
    assert all(box.isChecked() for box in window.stem_checks.values())
    assert [window.quality_combo.itemData(i) for i in range(window.quality_combo.count())] == [
        "medium",
        "highest",
    ]
    assert window.quality_combo.currentData() == "medium"
    assert window.export_combo.currentData() == "wav32f"
    assert ".wav." in window.export_hint.text() or "<stem>.wav" in window.export_hint.text()
    assert window.output_edit.text().strip() != ""
    assert "prêt à démarrer" in window.runtime_chip.text()
    assert window.installed_badge.text() == "Téléchargement auto"
    assert window.installed_badge.property("state") == "warn"


def test_switching_models_updates_stems_quality_and_badge(
    window: MainWindow, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(model_store, "is_installed", lambda _model: True)
    window.model_combo.setCurrentIndex(_model_index(window, "v1-Large"))
    assert window.current_model().id == "v1-Large"
    assert [window.quality_combo.itemData(i) for i in range(window.quality_combo.count())] == [
        "medium",
        "high",
        "highest",
    ]
    assert window.quality_combo.currentData() == "highest"
    assert window.installed_badge.text() == "Poids installés"
    assert window.installed_badge.property("state") == "ok"
    assert "VRAM" in window.model_meta.text()

    window.model_combo.setCurrentIndex(_model_index(window, "dereverb-v1-Large"))
    assert sorted(window.stem_checks) == ["reverb", "vocals"]
    assert window.stem_checks["vocals"].text() == "Voix sèches"
    assert window.stem_checks["reverb"].text() == "Réverbération"
    assert window.quality_combo.currentData() == "highest"
    assert "voix isolées" in window.quality_hint.text()

    window.export_combo.setCurrentIndex(window.export_combo.findData("flac"))
    assert "<stem>.flac" in window.export_hint.text()


def test_add_files_probes_and_rejects_bad_inputs(
    window: MainWindow, qtbot, tmp_path: Path, wav_f32: Path, tools, monkeypatch: pytest.MonkeyPatch
) -> None:
    warnings: list[str] = []
    monkeypatch.setattr(
        main_window_module.QMessageBox,
        "warning",
        staticmethod(lambda _parent, _title, text: warnings.append(text)),
    )
    six = make_audio(tools, tmp_path / "surround.wav", seconds=0.2, channels=6, codec="pcm_f32le")
    corrupt = tmp_path / "broken.ogg"
    corrupt.write_bytes(b"not audio")
    missing = tmp_path / "missing.wav"

    window.add_files([wav_f32, wav_f32, six, corrupt, missing])

    assert len(window._items) == 1
    assert window._items[0].path == wav_f32.resolve()
    assert window.table.rowCount() == 1
    assert window.stack.currentIndex() == 1
    assert window.count_label.text() == "1 fichier"
    assert window.table.item(0, 0).text() == wav_f32.name
    assert window.table.item(0, 1).text() == "WAV"
    assert window.table.item(0, 2).text() == "0:02"
    assert window.table.item(0, 3).text() == "En attente"
    assert window.launch_button.isEnabled()
    assert len(warnings) == 1
    assert "surround.wav" in warnings[0]
    assert "broken.ogg" in warnings[0]
    assert "missing.wav" in warnings[0]
    assert "2 canaux" not in warnings[0]

    # Adding a duplicate only is not a warning.
    warnings.clear()
    window.add_files([wav_f32])
    assert warnings == []
    assert len(window._items) == 1
    assert "déjà présent" in window.status_label.text()

    good2 = make_audio(
        tools, tmp_path / "second.mp3", seconds=0.5, codec="libmp3lame", extra=["-q:a", "4"]
    )
    window.add_files([good2])
    assert len(window._items) == 2
    assert window.count_label.text() == "2 fichiers"
    assert window.table.item(1, 1).text() == "MP3"


def test_remove_clear_and_stem_selection_controls(
    window: MainWindow, qtbot, wav_f32: Path, tools, monkeypatch: pytest.MonkeyPatch
) -> None:
    second = make_audio(tools, wav_f32.parent / "second.wav", seconds=0.5, codec="pcm_f32le")
    window.add_files([wav_f32, second])
    assert len(window._items) == 2

    # Unchecking every stem disables launch.
    for box in window.stem_checks.values():
        box.setChecked(False)
    assert not window.launch_button.isEnabled()
    window.stem_checks["vocals"].setChecked(True)
    assert window.launch_button.isEnabled()

    window.table.selectRow(0)
    qtbot.waitUntil(lambda: window.remove_button.isEnabled())
    window._remove_selected()
    assert len(window._items) == 1
    assert window._items[0].path.name == "second.wav"
    assert not window.remove_button.isEnabled()

    window._clear_all()
    assert window._items == []
    assert window.table.rowCount() == 0
    assert window.stack.currentIndex() == 0
    assert window.count_label.text() == "Aucun fichier"
    assert not window.launch_button.isEnabled()
    assert not window.clear_button.isEnabled()


def test_runtime_chip_states(window: MainWindow) -> None:
    window._on_runtime_ready(
        {
            "cuda_available": True,
            "device_name": "NVIDIA GeForce RTX 5070",
            "bf16": True,
            "torch": "2.11.0+cu130",
        }
    )
    assert window.runtime_chip.text() == "GeForce RTX 5070 · CUDA · BF16"
    assert window.runtime_chip.property("state") == "ok"
    window._on_runtime_ready({"cuda_available": False, "torch": "2.11.0"})
    assert window.runtime_chip.text() == "CPU uniquement · lent"
    assert window.runtime_chip.property("state") == "warn"


def test_batch_runs_through_fake_worker_and_publishes(
    window: MainWindow, qtbot, tmp_path: Path, wav_f32: Path, tools, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(model_store, "is_installed", lambda _model: True)
    fake = FakeEngine(chunks=3)
    monkeypatch.setattr(batch_runner_module, "EngineClient", lambda: fake)
    ogg = make_audio(
        tools, tmp_path / "voice.ogg", seconds=0.5, codec="libvorbis", extra=["-q:a", "4"]
    )
    window.add_files([wav_f32, ogg])
    output_root = tmp_path / "results"
    window.output_edit.setText(str(output_root))
    window._launch_batch()
    qtbot.waitUntil(lambda: window._thread is None, timeout=15000)

    states = [item.status for item in window._items]
    assert states == ["done", "done"], [item.error for item in window._items]
    for item in window._items:
        assert item.result is not None
        assert item.result.output_dir.is_dir()
        assert sorted(path.name for path in item.result.files) == [
            "bass.wav",
            "drums.wav",
            "other.wav",
            "vocals.wav",
        ]
    assert {item.result.output_dir.name for item in window._items} == {"tone", "voice"}
    assert window.counter_label.text() == "2 / 2"
    assert window.progress_bar.value() == 100
    assert window.open_button.isEnabled()
    assert window._last_result_dir is not None and window._last_result_dir.is_dir()
    assert "2 fichiers traités" in window.status_label.text()
    assert window.installed_badge.text() == "Poids installés"
    assert not window.launch_button.isEnabled()  # everything is done
    assert window.table.item(0, 3).text() == "Terminé"
    assert window.runtime_chip.property("state") == "ok"
    assert window.table.isEnabled()
    assert window.add_button.isEnabled()


def test_batch_fatal_error_interrupts_remaining_items(
    window: MainWindow, qtbot, tmp_path: Path, wav_f32: Path, tools, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(model_store, "is_installed", lambda _model: True)
    fake = FakeEngine()
    fake.fail_with = EngineError("engine_crashed", "Le moteur s'est arrêté.")
    monkeypatch.setattr(batch_runner_module, "EngineClient", lambda: fake)
    second = make_audio(tools, tmp_path / "second.wav", seconds=0.4, codec="pcm_f32le")
    window.add_files([wav_f32, second])
    window.output_edit.setText(str(tmp_path / "results"))
    window._launch_batch()
    qtbot.waitUntil(lambda: window._thread is None, timeout=10000)

    assert [item.status for item in window._items] == ["error", "error"]
    assert window.table.item(0, 3).text() == "Erreur"
    assert window.table.item(1, 3).text() == "Interrompu"
    assert window.progress_bar.value() == 0
    assert window.status_label.toolTip() == "Le moteur s'est arrêté."
    assert window.launch_button.isEnabled()  # error items can be retried
    assert not (tmp_path / "results").exists()


def test_cancel_stops_batch_and_keeps_remaining_pending(
    window: MainWindow, qtbot, tmp_path: Path, wav_f32: Path, tools, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(model_store, "is_installed", lambda _model: True)
    fake = FakeEngine(delay=1.5)
    monkeypatch.setattr(batch_runner_module, "EngineClient", lambda: fake)
    second = make_audio(tools, tmp_path / "second.wav", seconds=0.4, codec="pcm_f32le")
    window.add_files([wav_f32, second])
    window.output_edit.setText(str(tmp_path / "results"))
    window._launch_batch()
    qtbot.waitUntil(lambda: any(item.status == "running" for item in window._items), timeout=5000)
    assert window.cancel_button.isEnabled()
    window._cancel_batch()
    assert not window.cancel_button.isEnabled()
    qtbot.waitUntil(lambda: window._thread is None, timeout=10000)

    assert window._items[0].status == "cancelled"
    assert window.table.item(0, 3).text() == "Annulé"
    assert window._items[1].status == "pending"
    assert window.table.item(1, 3).text() == "En attente"
    assert "annulé" in window.status_label.text().lower()
    assert window.progress_bar.value() == 0
    assert window.launch_button.isEnabled()
    assert not window.cancel_button.isEnabled()
    assert fake.cancel_calls  # cancellation was forwarded to the engine client
    assert not (tmp_path / "results").exists()
