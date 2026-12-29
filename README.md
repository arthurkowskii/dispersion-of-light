# Dispersion of Light

Séparateur de stems local et accéléré par GPU, basé sur [Stem Fission](https://github.com/facebookresearch/stem-fission) (Meta) — PySide6, PyTorch CUDA et FFmpeg.

![Aperçu de l'interface](docs/ui-preview.png)

## Démarrage rapide

Prérequis : Windows 10/11 x64, GPU NVIDIA CUDA, [uv](https://docs.astral.sh/uv/) et FFmpeg (`ffmpeg` + `ffprobe`).

```powershell
uv sync
powershell -ExecutionPolicy Bypass -File scripts/setup_ffmpeg.ps1
uv run dispersion doctor
uv run dispersion          # interface graphique (ou launch.cmd)
```

Les poids des modèles sont téléchargés au premier usage dans `%LOCALAPPDATA%\DispersionOfLight\models` (Small, Large, déréverbération).

```powershell
uv run dispersion run "morceau.flac" --model v1-Small --output-dir separated
```

Version portable : `uv run python scripts/build_portable.py`, puis `dist\DispersionOfLight\Lancer Dispersion.cmd`.

## Documentation

- [`doc.md`](doc.md) — spécifications, architecture, état du projet, guide pour les prochains agents et roadmap.
- [`docs/architecture.md`](docs/architecture.md) — détail du protocole worker et de l'extensibilité.
- [`docs/benchmark.md`](docs/benchmark.md) — mesures de temps, RAM et VRAM sur RTX 5070.

## Statut

v0.1.0 — MVP fonctionnel (Windows + CUDA). Voir les limites connues et la roadmap dans [`doc.md`](doc.md).

## Licence

MIT. Stem Fission : MIT (Meta). Voir [`third_party/stem-fission/`](third_party/stem-fission/).
