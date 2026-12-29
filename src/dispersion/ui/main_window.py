"""Main window of Dispersion of Light."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from PySide6.QtCore import QStandardPaths, Qt, QUrl
from PySide6.QtGui import QBrush, QColor, QDesktopServices, QDragEnterEvent, QDropEvent
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QComboBox,
    QFileDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QStackedWidget,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from dispersion.audio.ffmpeg import AudioInfo, probe_audio
from dispersion.catalog import ModelSpec, load_models
from dispersion.core import model_store
from dispersion.core.errors import DispersionError
from dispersion.core.job import JobResult, JobSpec, new_job_id
from dispersion.paths import FFmpegNotFoundError, FFmpegTools, find_ffmpeg
from dispersion.ui import style
from dispersion.ui.batch_runner import BatchThread
from dispersion.ui.widgets import (
    PrismMark,
    SpectrumStrip,
    format_duration,
    format_elapsed,
    format_go,
)

INPUT_FILTER = (
    "Fichiers audio (*.wav *.wave *.flac *.mp3 *.ogg *.oga *.opus *.m4a *.aac *.wma "
    "*.aif *.aiff *.aifc *.mp4 *.mov *.mkv *.webm);;Tous les fichiers (*)"
)

PHASE_ROW_LABELS = {
    "probe": "Analyse",
    "decode": "Décodage",
    "download": "Téléchargement",
    "model": "Chargement…",
    "prepare": "Lecture…",
    "separating": "Séparation",
    "finalize": "Finalisation",
    "publish": "Écriture",
    "done": "Terminé",
}


@dataclass(eq=False)
class QueueItem:
    path: Path
    info: AudioInfo
    status: str = "pending"  # pending | running | done | error | cancelled
    job_id: str | None = None
    result: JobResult | None = None
    error: str | None = None


def _set_property(widget: QWidget, name: str, value: object) -> None:
    widget.setProperty(name, value)
    widget.style().unpolish(widget)
    widget.style().polish(widget)


class MainWindow(QMainWindow):
    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._models = load_models()
        self._items: list[QueueItem] = []
        self._thread: BatchThread | None = None
        self._tools: FFmpegTools | None = None
        self._last_result_dir: Path | None = None
        self._batch_items: list[QueueItem] = []
        self._batch_total = 0
        self._batch_processed = 0
        self._batch_cancelled = False
        self._cancel_requested = False
        self._fatal_message: str | None = None
        self.stem_checks: dict[str, QCheckBox] = {}

        self.setWindowTitle("Dispersion of Light")
        self.setMinimumSize(1060, 720)
        self.resize(1220, 820)
        self.setAcceptDrops(True)
        self._build_ui()
        self._on_model_changed()
        self._update_export_hint()
        self._update_controls()

    # ------------------------------------------------------------------ UI
    def _build_ui(self) -> None:
        root = QWidget()
        root.setObjectName("root")
        self.setCentralWidget(root)
        outer = QVBoxLayout(root)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        outer.addWidget(SpectrumStrip())

        body = QVBoxLayout()
        body.setContentsMargins(28, 20, 28, 18)
        body.setSpacing(16)
        outer.addLayout(body, 1)
        body.addLayout(self._build_header())

        content = QHBoxLayout()
        content.setSpacing(16)
        content.addWidget(self._build_files_card(), 1)
        content.addWidget(self._build_settings_card())
        body.addLayout(content, 1)
        body.addLayout(self._build_bottom_bar())

    def _build_header(self) -> QHBoxLayout:
        header = QHBoxLayout()
        header.setSpacing(12)
        header.addWidget(PrismMark(size=42))
        titles = QVBoxLayout()
        titles.setSpacing(1)
        title = QLabel("Dispersion of Light")
        title.setObjectName("appTitle")
        subtitle = QLabel("Studio de séparation de stems · traitement local sur GPU")
        subtitle.setObjectName("appSubtitle")
        titles.addWidget(title)
        titles.addWidget(subtitle)
        header.addLayout(titles)
        header.addStretch(1)
        self.runtime_chip = QLabel("Moteur · prêt à démarrer")
        self.runtime_chip.setObjectName("chip")
        self.runtime_chip.setToolTip("Le moteur d'inférence démarre au lancement de la séparation.")
        header.addWidget(self.runtime_chip, 0, Qt.AlignmentFlag.AlignVCenter)
        return header

    def _build_files_card(self) -> QFrame:
        self.files_card = QFrame()
        self.files_card.setProperty("card", True)
        layout = QVBoxLayout(self.files_card)
        layout.setContentsMargins(18, 16, 18, 16)
        layout.setSpacing(10)

        header = QHBoxLayout()
        header.setSpacing(6)
        title = QLabel("FICHIERS")
        title.setObjectName("sectionTitle")
        self.count_label = QLabel("Aucun fichier")
        self.count_label.setObjectName("hint")
        header.addWidget(title)
        header.addSpacing(6)
        header.addWidget(self.count_label)
        header.addStretch(1)
        self.add_button = QPushButton("Ajouter…")
        self.add_button.setToolTip("Ajouter des fichiers audio (Ctrl+O)")
        self.add_button.clicked.connect(self._choose_files)
        self.remove_button = QPushButton("Retirer")
        self.remove_button.setObjectName("ghostButton")
        self.remove_button.clicked.connect(self._remove_selected)
        self.clear_button = QPushButton("Vider")
        self.clear_button.setObjectName("ghostButton")
        self.clear_button.clicked.connect(self._clear_all)
        header.addWidget(self.add_button)
        header.addWidget(self.remove_button)
        header.addWidget(self.clear_button)
        layout.addLayout(header)

        self.stack = QStackedWidget()
        self.stack.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        hint = QLabel(
            "Déposez vos fichiers audio ici\n\n"
            "WAV · FLAC · MP3 · OGG Vorbis / Opus · M4A · AAC · AIFF · WMA\n"
            "ou cliquez sur « Ajouter… »"
        )
        hint.setObjectName("dropHint")
        hint.setAlignment(Qt.AlignmentFlag.AlignCenter)
        hint.setWordWrap(True)
        hint.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.stack.addWidget(hint)

        self.table = QTableWidget(0, 4)
        self.table.setHorizontalHeaderLabels(["Fichier", "Format", "Durée", "État"])
        self.table.verticalHeader().setVisible(False)
        self.table.verticalHeader().setDefaultSectionSize(40)
        self.table.setShowGrid(False)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.table.setAcceptDrops(False)
        self.table.viewport().setAcceptDrops(False)
        self.table.setWordWrap(False)
        self.table.setTextElideMode(Qt.TextElideMode.ElideMiddle)
        header_view = self.table.horizontalHeader()
        header_view.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        header_view.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        header_view.setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        header_view.setSectionResizeMode(3, QHeaderView.ResizeMode.ResizeToContents)
        header_view.setHighlightSections(False)
        header_view.setDefaultAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        self.table.itemSelectionChanged.connect(self._update_controls)
        self.table.cellDoubleClicked.connect(self._on_row_activated)
        self.stack.addWidget(self.table)
        layout.addWidget(self.stack, 1)
        return self.files_card

    def _build_settings_card(self) -> QFrame:
        card = QFrame()
        card.setProperty("card", True)
        card.setFixedWidth(384)
        card_layout = QVBoxLayout(card)
        card_layout.setContentsMargins(0, 0, 0, 0)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setStyleSheet(
            "QScrollArea { background: transparent; border: none; } "
            "QScrollArea > QWidget > QWidget { background: transparent; }"
        )
        inner = QWidget()
        layout = QVBoxLayout(inner)
        layout.setContentsMargins(20, 16, 20, 12)
        layout.setSpacing(7)
        scroll.setWidget(inner)
        card_layout.addWidget(scroll)

        layout.addWidget(self._section_title("MOTEUR"))
        layout.addWidget(self._field_label("Modèle"))
        self.model_combo = QComboBox()
        self.model_combo.setAccessibleName("Modèle")
        self.model_combo.setSizeAdjustPolicy(
            QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon
        )
        self.model_combo.setMinimumContentsLength(8)
        self.model_combo.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self.model_combo.setMinimumWidth(0)
        for model in self._models.values():
            self.model_combo.addItem(self._model_combo_label(model), model.id)
        self.model_combo.currentIndexChanged.connect(self._on_model_changed)
        layout.addWidget(self.model_combo)

        self.model_description = QLabel("")
        self.model_description.setObjectName("modelDescription")
        self.model_description.setWordWrap(True)
        self.model_description.setMinimumWidth(0)
        layout.addWidget(self.model_description)

        meta_row = QHBoxLayout()
        meta_row.setSpacing(8)
        self.model_meta = QLabel("")
        self.model_meta.setObjectName("hint")
        self.installed_badge = QLabel("")
        self.installed_badge.setObjectName("installedBadge")
        meta_row.addWidget(self.model_meta)
        meta_row.addStretch(1)
        meta_row.addWidget(self.installed_badge)
        layout.addLayout(meta_row)
        layout.addWidget(self._divider())

        layout.addWidget(self._section_title("STEMS À PRODUIRE"))
        self.stems_widget = QWidget()
        self.stems_layout = QGridLayout(self.stems_widget)
        self.stems_layout.setContentsMargins(0, 0, 0, 0)
        self.stems_layout.setHorizontalSpacing(12)
        self.stems_layout.setVerticalSpacing(4)
        self.stems_layout.setColumnStretch(0, 1)
        self.stems_layout.setColumnStretch(1, 1)
        layout.addWidget(self.stems_widget)
        layout.addWidget(self._divider())

        layout.addWidget(self._section_title("QUALITÉ"))
        self.quality_combo = QComboBox()
        self.quality_combo.setAccessibleName("Qualité")
        self.quality_combo.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self.quality_combo.setMinimumWidth(0)
        layout.addWidget(self.quality_combo)
        self.quality_hint = QLabel("")
        self.quality_hint.setObjectName("hint")
        self.quality_hint.setWordWrap(True)
        self.quality_hint.setMinimumWidth(0)
        layout.addWidget(self.quality_hint)
        layout.addWidget(self._divider())

        layout.addWidget(self._section_title("SORTIE"))
        layout.addWidget(self._field_label("Dossier de destination"))
        folder_row = QHBoxLayout()
        folder_row.setSpacing(6)
        self.output_edit = QLineEdit()
        self.output_edit.setAccessibleName("Dossier de destination")
        self.output_edit.setMinimumWidth(0)
        self.output_edit.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.output_edit.setText(self._default_output_dir())
        self.output_edit.setToolTip(
            "Chaque morceau est écrit dans un sous-dossier : <morceau>/<stem>.wav"
        )
        self.browse_button = QPushButton("…")
        self.browse_button.setFixedWidth(36)
        self.browse_button.setToolTip("Choisir un dossier")
        self.browse_button.clicked.connect(self._choose_output_dir)
        folder_row.addWidget(self.output_edit, 1)
        folder_row.addWidget(self.browse_button)
        layout.addLayout(folder_row)

        layout.addWidget(self._field_label("Format des stems"))
        self.export_combo = QComboBox()
        self.export_combo.setAccessibleName("Format des stems")
        self.export_combo.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self.export_combo.setMinimumWidth(0)
        self.export_combo.addItem("WAV 32 bits float — sans perte (recommandé)", "wav32f")
        self.export_combo.addItem("WAV 24 bits — compatible DAW", "wav24")
        self.export_combo.addItem("FLAC — sans perte compressé", "flac")
        self.export_combo.currentIndexChanged.connect(self._update_export_hint)
        layout.addWidget(self.export_combo)
        self.export_hint = QLabel("")
        self.export_hint.setObjectName("hint")
        self.export_hint.setWordWrap(True)
        self.export_hint.setMinimumWidth(0)
        layout.addWidget(self.export_hint)

        layout.addStretch(1)
        privacy = QLabel(
            "Traitement 100 % local · vos fichiers audio ne sont jamais envoyés en ligne."
        )
        privacy.setObjectName("hint")
        privacy.setWordWrap(True)
        privacy.setMinimumWidth(0)
        layout.addWidget(privacy)
        return card

    def _build_bottom_bar(self) -> QHBoxLayout:
        bar = QHBoxLayout()
        bar.setSpacing(10)
        left = QVBoxLayout()
        left.setSpacing(6)
        status_row = QHBoxLayout()
        status_row.setSpacing(8)
        self.status_label = QLabel("Ajoutez des fichiers pour commencer.")
        self.status_label.setObjectName("statusLabel")
        self.status_label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.status_label.setMinimumWidth(0)
        self.counter_label = QLabel("")
        self.counter_label.setObjectName("counterLabel")
        status_row.addWidget(self.status_label, 1)
        status_row.addWidget(self.counter_label, 0)
        left.addLayout(status_row)
        self.progress_bar = QProgressBar()
        self.progress_bar.setTextVisible(False)
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setValue(0)
        self.progress_bar.setFixedHeight(8)
        left.addWidget(self.progress_bar)
        bar.addLayout(left, 1)

        self.open_button = QPushButton("Ouvrir le dossier")
        self.open_button.setToolTip("Ouvrir le dossier du dernier traitement terminé")
        self.open_button.clicked.connect(self._open_output_dir)
        self.cancel_button = QPushButton("Annuler")
        self.cancel_button.setObjectName("cancelButton")
        self.cancel_button.clicked.connect(self._cancel_batch)
        self.launch_button = QPushButton("Lancer la séparation")
        self.launch_button.setObjectName("primaryButton")
        self.launch_button.clicked.connect(self._launch_batch)
        bar.addWidget(self.open_button, 0, Qt.AlignmentFlag.AlignBottom)
        bar.addWidget(self.cancel_button, 0, Qt.AlignmentFlag.AlignBottom)
        bar.addWidget(self.launch_button, 0, Qt.AlignmentFlag.AlignBottom)
        return bar

    @staticmethod
    def _section_title(text: str) -> QLabel:
        label = QLabel(text)
        label.setObjectName("sectionTitle")
        return label

    @staticmethod
    def _field_label(text: str) -> QLabel:
        label = QLabel(text)
        label.setObjectName("fieldLabel")
        return label

    @staticmethod
    def _divider() -> QFrame:
        line = QFrame()
        line.setFixedHeight(1)
        line.setStyleSheet(f"background: {style.BORDER}; border: none;")
        return line

    @staticmethod
    def _default_output_dir() -> str:
        music = QStandardPaths.writableLocation(QStandardPaths.StandardLocation.MusicLocation)
        base = Path(music) if music else Path.home()
        return str(base / "Dispersion")

    def _model_combo_label(self, model: ModelSpec) -> str:
        size = format_go(model.total_size)
        if model.kind == "dereverb":
            return f"Déréverbération v1-Large · {size}"
        tag = "Rapide" if model.id == "v1-Small" else "Qualité maximale"
        return f"{model.id} · {tag} · {size}"

    # ------------------------------------------------------------ model UI
    def current_model(self) -> ModelSpec:
        return self._models[str(self.model_combo.currentData())]

    def selected_stems(self) -> tuple[str, ...]:
        model = self.current_model()
        return tuple(
            stem
            for stem in model.stems
            if stem in self.stem_checks and self.stem_checks[stem].isChecked()
        )

    def _on_model_changed(self, *_args: object) -> None:
        model = self.current_model()
        self.model_description.setText(model.description)
        self.model_meta.setText(
            f"~{model.vram_gb:g} Go de VRAM · {format_go(model.total_size)} de poids"
        )

        self.quality_combo.blockSignals(True)
        self.quality_combo.clear()
        for option in model.quality:
            self.quality_combo.addItem(f"{option.label} — {option.detail}", option.id)
        default_index = self.quality_combo.findData(model.default_quality)
        self.quality_combo.setCurrentIndex(max(0, default_index))
        self.quality_combo.blockSignals(False)

        if model.kind == "dereverb":
            quality_hint = "À utiliser sur des voix isolées, par exemple le stem « Voix » produit par Stem Fission."
        elif model.id == "v1-Small":
            quality_hint = "Le plus rapide, environ 40× plus rapide que v1-Large. « Rapide » convient à la plupart des essais."
        else:
            quality_hint = "Chaque stem est calculé par son propre réseau : décocher des stems réduit le temps de calcul."

        self.quality_hint.setText(quality_hint)
        self._populate_stems(model)
        self._refresh_installed_badge()
        self._update_controls()

    def _populate_stems(self, model: ModelSpec) -> None:
        while self.stems_layout.count():
            item = self.stems_layout.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.deleteLater()
        self.stem_checks = {}
        for index, stem in enumerate(model.stems):
            checkbox = QCheckBox(model.label_for(stem))
            checkbox.setChecked(True)
            checkbox.setAccessibleName(model.label_for(stem))
            if stem == model.residual:
                if model.kind == "dereverb":
                    checkbox.setToolTip("Calculé comme le mix d'entrée moins les voix sèches.")
                else:
                    checkbox.setToolTip(
                        "Calculé comme le mix d'entrée moins les voix, la batterie et la basse."
                    )
            elif model.kind == "separate" and model.residual is None:
                checkbox.setToolTip("Stem prédit conjointement avec les autres par v1-Small.")
            checkbox.toggled.connect(self._update_controls)
            self.stem_checks[stem] = checkbox
            self.stems_layout.addWidget(checkbox, index // 2, index % 2)

    def _refresh_installed_badge(self) -> None:
        model = self.current_model()
        if model_store.is_installed(model):
            self.installed_badge.setText("Poids installés")
            _set_property(self.installed_badge, "state", "ok")
            tooltip = f"Poids disponibles dans {model_store.model_dir(model)}"
        else:
            self.installed_badge.setText("Téléchargement auto")
            _set_property(self.installed_badge, "state", "warn")
            tooltip = (
                f"{format_go(model.total_size)} seront téléchargés au premier lancement "
                f"dans {model_store.model_dir(model)}"
            )
        self.installed_badge.setToolTip(tooltip)

    def _update_export_hint(self, *_args: object) -> None:
        export_format = self.export_combo.currentData()
        extension = {"wav32f": "wav", "wav24": "wav", "flac": "flac"}.get(str(export_format), "wav")
        self.export_hint.setText(
            f"Chaque morceau est écrit dans <dossier>/<morceau>/<stem>.{extension}."
        )

    # -------------------------------------------------------------- files
    def _get_tools(self) -> FFmpegTools | None:
        if self._tools is None:
            try:
                self._tools = find_ffmpeg()
            except FFmpegNotFoundError as exc:
                self._set_status(str(exc), error=True)
                return None
        return self._tools

    def _choose_files(self) -> None:
        if self._is_running():
            return
        start_dir = str(self._items[0].path.parent) if self._items else str(Path.home())
        files, _ = QFileDialog.getOpenFileNames(
            self, "Ajouter des fichiers audio", start_dir, INPUT_FILTER
        )
        if files:
            self.add_files([Path(path) for path in files])

    def add_files(self, paths: list[Path]) -> None:
        """Probe and append audio files to the queue (also the drop target)."""
        if self._is_running() or not paths:
            return
        tools = self._get_tools()
        if tools is None:
            return
        existing = {item.path.resolve() for item in self._items}
        errors: list[str] = []
        added = 0
        duplicates = 0
        for raw_path in paths:
            path = Path(raw_path)
            if not path.is_file():
                errors.append(f"{path.name} : fichier introuvable")
                continue
            resolved = path.resolve()
            if resolved in existing:
                duplicates += 1
                continue
            try:
                info = probe_audio(resolved, tools)
            except DispersionError as exc:
                errors.append(f"{path.name} : {exc.message}")
                continue
            if info.channels > 2:
                errors.append(
                    f"{path.name} : {info.channels} canaux détectés (mono ou stéréo uniquement)"
                )
                continue
            item = QueueItem(path=resolved, info=info)
            self._items.append(item)
            existing.add(resolved)
            self._append_row(item)
            added += 1
        self._refresh_file_list_state()
        if added:
            self._set_status(
                f"{added} fichier{'s' if added > 1 else ''} ajouté{'s' if added > 1 else ''}."
            )
        if errors:
            summary = "\n".join(errors[:8])
            if len(errors) > 8:
                summary += f"\n… et {len(errors) - 8} autre(s)."
            QMessageBox.warning(self, "Fichiers ignorés", summary)
        elif duplicates and not added:
            self._set_status("Fichier déjà présent dans la liste.")

    def _append_row(self, item: QueueItem) -> None:
        row = self.table.rowCount()
        self.table.insertRow(row)
        info = item.info
        name_item = QTableWidgetItem(item.path.name)
        name_item.setToolTip(str(item.path))
        extension = item.path.suffix.lstrip(".").upper() or "AUDIO"
        format_item = QTableWidgetItem(extension)
        format_item.setToolTip(
            f"{info.codec or 'codec inconnu'} · {info.sample_rate} Hz · {info.channels} canal(aux)"
        )
        duration_item = QTableWidgetItem(format_duration(info.duration_s))
        status_item = QTableWidgetItem("En attente")
        status_item.setForeground(QBrush(QColor(style.MUTED)))
        status_item.setToolTip("En attente de traitement")
        for column, table_item in enumerate((name_item, format_item, duration_item, status_item)):
            self.table.setItem(row, column, table_item)

    def _set_row_status(
        self, item: QueueItem, text: str, color: str, tooltip: str | None = None
    ) -> None:
        try:
            row = self._items.index(item)
        except ValueError:
            return
        status_item = self.table.item(row, 3)
        if status_item is None:
            return
        status_item.setText(text)
        status_item.setForeground(QBrush(QColor(color)))
        if tooltip is not None:
            status_item.setToolTip(tooltip)

    def _refresh_file_list_state(self) -> None:
        count = len(self._items)
        self.count_label.setText(
            "Aucun fichier" if count == 0 else f"{count} fichier{'s' if count > 1 else ''}"
        )
        self.stack.setCurrentIndex(1 if count else 0)
        self._update_controls()

    def _choose_output_dir(self) -> None:
        if self._is_running():
            return
        start = self.output_edit.text().strip() or str(Path.home())
        directory = QFileDialog.getExistingDirectory(self, "Dossier de destination", start)
        if directory:
            self.output_edit.setText(directory)

    def _remove_selected(self) -> None:
        if self._is_running():
            return
        rows = sorted(
            {index.row() for index in self.table.selectionModel().selectedRows()}, reverse=True
        )
        if not rows:
            return
        for row in rows:
            if 0 <= row < len(self._items):
                self._items.pop(row)
                self.table.removeRow(row)
        self._refresh_file_list_state()
        self._set_status("Sélection retirée.")

    def _clear_all(self) -> None:
        if self._is_running():
            return
        self._items.clear()
        self.table.setRowCount(0)
        self._last_result_dir = None
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setValue(0)
        self.counter_label.setText("")
        self._refresh_file_list_state()
        self._set_status("Liste vidée. Ajoutez des fichiers pour commencer.")

    def _on_row_activated(self, row: int, _column: int) -> None:
        if 0 <= row < len(self._items):
            item = self._items[row]
            if item.status == "done" and item.result is not None:
                self._open_output_dir(item.result.output_dir)

    def _open_output_dir(self, directory: Path | None = None) -> None:
        target = directory or self._last_result_dir
        if target is not None and Path(target).is_dir():
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(target)))

    # ----------------------------------------------------------- drag/drop
    def _set_drag_active(self, active: bool) -> None:
        _set_property(self.files_card, "dragActive", active)

    def dragEnterEvent(self, event: QDragEnterEvent) -> None:  # noqa: N802 - Qt override
        if not self._is_running() and event.mimeData().hasUrls():
            event.acceptProposedAction()
            self._set_drag_active(True)
        else:
            event.ignore()

    def dragLeaveEvent(self, event) -> None:  # noqa: N802 - Qt override
        self._set_drag_active(False)
        super().dragLeaveEvent(event)

    def dropEvent(self, event: QDropEvent) -> None:  # noqa: N802 - Qt override
        self._set_drag_active(False)
        if self._is_running():
            event.ignore()
            return
        paths = [
            Path(url.toLocalFile())
            for url in event.mimeData().urls()
            if url.isLocalFile() and url.toLocalFile()
        ]
        if paths:
            event.acceptProposedAction()
            self.add_files(paths)
        else:
            event.ignore()

    # -------------------------------------------------------------- state
    def _is_running(self) -> bool:
        return self._thread is not None

    def _set_status(self, text: str, *, error: bool = False, tooltip: str | None = None) -> None:
        self.status_label.setText(text)
        self.status_label.setToolTip(tooltip if tooltip is not None else text)
        self.status_label.setStyleSheet(f"color: {style.DANGER};" if error else "")

    def _set_runtime_chip(self, runtime: dict) -> None:
        if runtime.get("cuda_available"):
            name = str(runtime.get("device_name") or "GPU CUDA").replace("NVIDIA ", "")
            bf16 = " · BF16" if runtime.get("bf16") else ""
            self.runtime_chip.setText(f"{name} · CUDA{bf16}")
            _set_property(self.runtime_chip, "state", "ok")
            self.runtime_chip.setToolTip(
                f"Worker prêt · PyTorch {runtime.get('torch', '?')} · protocole v1"
            )
        else:
            self.runtime_chip.setText("CPU uniquement · lent")
            _set_property(self.runtime_chip, "state", "warn")
            self.runtime_chip.setToolTip(
                "CUDA n'est pas disponible : la séparation fonctionnera mais sera très lente."
            )
        self.runtime_chip.style().unpolish(self.runtime_chip)
        self.runtime_chip.style().polish(self.runtime_chip)

    def _update_controls(self, *_args: object) -> None:
        running = self._is_running()
        editable = not running
        self.add_button.setEnabled(editable)
        self.clear_button.setEnabled(editable and bool(self._items))
        has_selection = editable and bool(self.table.selectionModel().selectedRows())
        self.remove_button.setEnabled(has_selection)
        for widget in (
            self.model_combo,
            self.quality_combo,
            self.output_edit,
            self.browse_button,
            self.export_combo,
            *self.stem_checks.values(),
        ):
            widget.setEnabled(editable)
        retryable = any(item.status in ("pending", "error", "cancelled") for item in self._items)
        self.launch_button.setEnabled(editable and retryable and bool(self.selected_stems()))
        self.cancel_button.setEnabled(running)
        self.open_button.setEnabled(
            editable and self._last_result_dir is not None and self._last_result_dir.is_dir()
        )
        self.table.setEnabled(editable)

    def _set_progress_busy(self) -> None:
        self.progress_bar.setRange(0, 0)

    def _set_progress_percent(self, fraction: float | None) -> None:
        if self.progress_bar.minimum() == 0 and self.progress_bar.maximum() == 0:
            self.progress_bar.setRange(0, 100)
        if fraction is not None:
            self.progress_bar.setValue(int(max(0.0, min(1.0, fraction)) * 100))

    # -------------------------------------------------------------- batch
    def _launch_batch(self) -> None:
        if self._is_running():
            return
        model = self.current_model()
        stems = self.selected_stems()
        if not stems:
            self._set_status("Sélectionnez au moins un stem à produire.", error=True)
            self._update_controls()
            return
        tools = self._get_tools()
        if tools is None:
            return
        output_text = self.output_edit.text().strip()
        if not output_text:
            self._set_status("Choisissez un dossier de destination.", error=True)
            return
        output_dir = Path(output_text).expanduser()
        quality = str(self.quality_combo.currentData())
        export_format = str(self.export_combo.currentData())
        pending_items = [
            item for item in self._items if item.status in ("pending", "error", "cancelled")
        ]
        if not pending_items:
            self._set_status(
                "Tous les fichiers sont déjà traités. Ajoutez-en d'autres ou videz la liste."
            )
            return

        jobs: list[tuple[str, JobSpec]] = []
        for item in pending_items:
            job_id = new_job_id()
            spec = JobSpec(
                job_id=job_id,
                input_path=item.path,
                model_id=model.id,
                stems=stems,
                quality=quality,
                output_dir=output_dir,
                export_format=export_format,
            )
            item.status = "pending"
            item.job_id = job_id
            item.result = None
            item.error = None
            self._set_row_status(item, "En attente", style.MUTED, "En attente de traitement")
            jobs.append((job_id, spec))

        self._batch_items = pending_items
        self._batch_total = len(pending_items)
        self._batch_processed = 0
        self._batch_cancelled = False
        self._cancel_requested = False
        self._fatal_message = None
        self.counter_label.setText(f"0 / {self._batch_total}")
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setValue(0)
        self._set_status("Démarrage du moteur…")

        thread = BatchThread(jobs, self._models, tools=tools, parent=self)
        thread.runtime_ready.connect(self._on_runtime_ready)
        thread.job_started.connect(self._on_job_started)
        thread.progress.connect(self._on_progress)
        thread.job_finished.connect(self._on_job_finished)
        thread.job_failed.connect(self._on_job_failed)
        thread.job_cancelled.connect(self._on_job_cancelled)
        thread.batch_error.connect(self._on_batch_error)
        thread.batch_finished.connect(self._on_batch_finished)
        thread.finished.connect(thread.deleteLater)
        self._thread = thread
        self._update_controls()
        thread.start()

    def _cancel_batch(self) -> None:
        if self._thread is None:
            return
        self.cancel_button.setEnabled(False)
        self._cancel_requested = True
        self._set_status("Annulation demandée…")
        self._thread.cancel()

    def _item_for_job(self, job_id: str) -> QueueItem | None:
        for item in self._items:
            if item.job_id == job_id:
                return item
        return None

    def _on_runtime_ready(self, runtime: dict) -> None:
        self._set_runtime_chip(runtime)

    def _on_job_started(self, job_id: str) -> None:
        item = self._item_for_job(job_id)
        if item is None:
            return
        item.status = "running"
        self._set_row_status(item, "Démarrage…", style.INFO, "Le moteur démarre")
        self._set_status(f"{item.path.name} · démarrage du moteur…")
        self._set_progress_busy()

    def _on_progress(self, job_id: str, phase: str, fraction: object, message: str) -> None:
        item = self._item_for_job(job_id)
        if item is None or item.status != "running":
            return
        if isinstance(fraction, (int, float)):
            self._set_progress_percent(float(fraction))
        elif phase in ("probe", "decode", "model", "prepare", "finalize"):
            self._set_progress_busy()
        short = PHASE_ROW_LABELS.get(phase, "En cours")
        self._set_row_status(item, short, style.INFO, message)
        if message:
            self._set_status(message)

    def _on_job_finished(self, job_id: str, result: JobResult) -> None:
        item = self._item_for_job(job_id)
        if item is None:
            return
        item.status = "done"
        item.result = result
        item.error = None
        self._last_result_dir = result.output_dir
        self._batch_processed += 1
        self.counter_label.setText(f"{self._batch_processed} / {self._batch_total}")
        self._set_row_status(item, "Terminé", style.SUCCESS, str(result.output_dir))
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setValue(100)
        self._set_status(
            f"{item.path.name} · terminé en {format_elapsed(result.elapsed_s)} · "
            f"{len(result.files)} stem(s) → {result.output_dir.name}"
        )
        self._refresh_installed_badge()
        self._update_controls()

    def _on_job_failed(self, job_id: str, _code: str, message: str) -> None:
        item = self._item_for_job(job_id)
        if item is None:
            return
        item.status = "error"
        item.error = message
        self._batch_processed += 1
        self.counter_label.setText(f"{self._batch_processed} / {self._batch_total}")
        self._set_row_status(item, "Erreur", style.DANGER, message)
        self._set_status(f"{item.path.name} : {message}", error=True)

    def _on_job_cancelled(self, job_id: str) -> None:
        item = self._item_for_job(job_id)
        if item is None:
            return
        item.status = "cancelled"
        self._batch_cancelled = True
        self._batch_processed += 1
        self.counter_label.setText(f"{self._batch_processed} / {self._batch_total}")
        self._set_row_status(item, "Annulé", style.MUTED, "Traitement annulé par l'utilisateur")
        if self.progress_bar.maximum() == 0:
            self.progress_bar.setRange(0, 100)
            self.progress_bar.setValue(0)

    def _on_batch_error(self, _code: str, message: str) -> None:
        self._fatal_message = message

    def _on_batch_finished(self) -> None:
        self._thread = None
        cancelled = self._batch_cancelled or self._cancel_requested
        if self._fatal_message:
            for item in self._batch_items:
                if item.status in ("pending", "running"):
                    item.status = "error"
                    item.error = self._fatal_message
                    self._set_row_status(item, "Interrompu", style.DANGER, self._fatal_message)
        elif cancelled:
            for item in self._batch_items:
                if item.status == "running":
                    item.status = "pending"
                    self._set_row_status(
                        item, "En attente", style.MUTED, "En attente de traitement"
                    )
        self.progress_bar.setRange(0, 100)
        if self._fatal_message:
            self.progress_bar.setValue(0)
            self._set_status(self._fatal_message, error=True)
        elif cancelled:
            self.progress_bar.setValue(0)
            self._set_status(
                "Traitement annulé. Les fichiers restants sont conservés dans la file."
            )
        else:
            done = sum(1 for item in self._batch_items if item.status == "done")
            failed = sum(1 for item in self._batch_items if item.status == "error")
            if failed:
                if done == 0:
                    self.progress_bar.setValue(0)
                self._set_status(
                    f"Terminé avec erreurs · {done} réussi(s), {failed} en échec.", error=True
                )
            elif done:
                self.progress_bar.setValue(100)
                self._set_status(
                    f"Terminé · {done} fichier{'s' if done > 1 else ''} traité{'s' if done > 1 else ''}."
                )
            else:
                self.progress_bar.setValue(0)
        self._refresh_installed_badge()
        self._update_controls()

    # -------------------------------------------------------------- close
    def closeEvent(self, event) -> None:  # noqa: N802 - Qt override
        if self._thread is not None:
            self._cancel_batch()
            self._thread.wait(1500)
            if self._thread is not None and not self._thread.isFinished():
                self._set_status("Annulation en cours… Réessayez de fermer dans un instant.")
                event.ignore()
                return
            if self._thread is not None and self._thread.isFinished():
                self._thread = None
        event.accept()
