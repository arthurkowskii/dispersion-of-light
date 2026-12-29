"""Engine and model catalog.

The catalog is split in two resources on purpose: engine manifests describe
operations, while the model catalog describes downloadable weights. Adding a model
to an existing engine does not require touching the UI or the execution protocol.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any

from dispersion.core.errors import DispersionError
from dispersion.paths import resources_dir


class CatalogError(DispersionError):
    """Raised when bundled catalog resources or a requested entry are invalid."""

    def __init__(self, message: str) -> None:
        super().__init__("catalog_error", message)


@dataclass(frozen=True)
class ModelFile:
    filename: str
    size: int
    sha256: str


@dataclass(frozen=True)
class QualityOption:
    id: str
    label: str
    detail: str


@dataclass(frozen=True)
class EngineOperation:
    id: str
    label: str


@dataclass(frozen=True)
class EngineSpec:
    id: str
    name: str
    version: str
    protocol_version: int
    runtime: str
    max_channels: int
    description: str
    operations: tuple[EngineOperation, ...]


@dataclass(frozen=True)
class ModelSpec:
    id: str
    name: str
    engine_id: str
    kind: str
    description: str
    stems: tuple[str, ...]
    stem_labels: dict[str, str]
    residual: str | None
    vram_gb: float
    quality: tuple[QualityOption, ...]
    default_quality: str
    files: tuple[ModelFile, ...]
    base_url: str

    @property
    def total_size(self) -> int:
        return sum(item.size for item in self.files)

    def url_for(self, filename: str) -> str:
        return self.base_url.rstrip("/") + "/" + filename

    def quality_ids(self) -> tuple[str, ...]:
        return tuple(option.id for option in self.quality)

    def label_for(self, stem_id: str) -> str:
        return self.stem_labels.get(stem_id, stem_id)


def _require(data: dict[str, Any], key: str) -> Any:
    if key not in data:
        raise CatalogError(f"champ de catalogue manquant : {key}")
    return data[key]


@lru_cache(maxsize=1)
def load_engines() -> dict[str, EngineSpec]:
    engines_dir = resources_dir() / "engines"
    engines: dict[str, EngineSpec] = {}
    for path in sorted(engines_dir.glob("*.json")):
        raw = json.loads(path.read_text(encoding="utf-8"))
        operations = tuple(
            EngineOperation(id=item["id"], label=item["label"])
            for item in _require(raw, "operations")
        )
        engine = EngineSpec(
            id=_require(raw, "id"),
            name=_require(raw, "name"),
            version=_require(raw, "version"),
            protocol_version=int(_require(raw, "protocol_version")),
            runtime=_require(raw, "runtime"),
            max_channels=int(_require(raw, "max_channels")),
            description=_require(raw, "description"),
            operations=operations,
        )
        engines[engine.id] = engine
    if not engines:
        raise CatalogError("aucun manifeste de moteur trouvé")
    return engines


def get_engine(engine_id: str = "stem-fission") -> EngineSpec:
    try:
        return load_engines()[engine_id]
    except KeyError as exc:
        raise CatalogError(f"moteur inconnu : {engine_id}") from exc


@lru_cache(maxsize=1)
def load_models() -> dict[str, ModelSpec]:
    raw = json.loads((resources_dir() / "models.json").read_text(encoding="utf-8"))
    base_url = _require(raw, "base_url")
    models: dict[str, ModelSpec] = {}
    for item in _require(raw, "models"):
        files = tuple(
            ModelFile(
                filename=entry["filename"],
                size=int(entry["size"]),
                sha256=entry["sha256"],
            )
            for entry in _require(item, "files")
        )
        quality = tuple(
            QualityOption(id=entry["id"], label=entry["label"], detail=entry["detail"])
            for entry in _require(item, "quality")
        )
        model = ModelSpec(
            id=_require(item, "id"),
            name=_require(item, "name"),
            engine_id=_require(item, "engine_id"),
            kind=_require(item, "kind"),
            description=_require(item, "description"),
            stems=tuple(_require(item, "stems")),
            stem_labels=dict(item.get("stem_labels", {})),
            residual=item.get("residual"),
            vram_gb=float(_require(item, "vram_gb")),
            quality=quality,
            default_quality=_require(item, "default_quality"),
            files=files,
            base_url=base_url,
        )
        if model.default_quality not in model.quality_ids():
            raise CatalogError(f"qualité par défaut invalide pour {model.id}")
        if model.residual is not None and model.residual not in model.stems:
            raise CatalogError(f"résidu inconnu pour {model.id}")
        if model.engine_id not in load_engines():
            raise CatalogError(f"moteur inconnu pour {model.id} : {model.engine_id}")
        models[model.id] = model
    if not models:
        raise CatalogError("aucun modèle dans le catalogue")
    return models


def get_model(model_id: str) -> ModelSpec:
    try:
        return load_models()[model_id]
    except KeyError as exc:
        raise CatalogError(f"modèle inconnu : {model_id}") from exc


def models_for_kind(kind: str) -> list[ModelSpec]:
    return [model for model in load_models().values() if model.kind == kind]


def catalog_paths() -> tuple[Path, Path]:
    return resources_dir() / "models.json", resources_dir() / "engines" / "stem_fission.json"
