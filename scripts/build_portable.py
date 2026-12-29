"""Build a self-contained portable Windows folder in dist/DispersionOfLight.

This is not an installer yet: it bundles a standalone CPython runtime, the app's
runtime site-packages, FFmpeg and launchers so the app runs without uv or a system
Python. Model weights stay in %LOCALAPPDATA%/DispersionOfLight/models and are
downloaded on first use (or reused if already present).

Usage:
    uv run python scripts/build_portable.py
"""

from __future__ import annotations

import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DIST = ROOT / "dist" / "DispersionOfLight"
VENV_SITE = ROOT / ".venv" / "Lib" / "site-packages"

EXCLUDED_PREFIXES = (
    "ruff",
    "pytest",
    "_pytest",
    "psutil",
    "iniconfig",
    "pluggy",
    "pygments",
    "colorama",
)
EXCLUDED_EXACT = {
    "__pycache__",
    ".pytest_cache",
}
EXCLUDED_SUFFIXES = (".pyc", ".pyo")


def _base_runtime() -> Path:
    cfg = ROOT / ".venv" / "pyvenv.cfg"
    if not cfg.is_file():
        raise SystemExit("Environnement .venv introuvable. Lancez `uv sync` d'abord.")
    home = None
    for line in cfg.read_text(encoding="utf-8").splitlines():
        if line.lower().startswith("home = "):
            home = Path(line.split("=", 1)[1].strip())
            break
    if home is None or not home.exists():
        raise SystemExit("Impossible de localiser le runtime Python de base depuis pyvenv.cfg.")
    # uv's home points to a folder containing the versioned runtime directory.
    if (home / "python.exe").is_file():
        return home
    candidates = sorted(home.glob("cpython-3.12.*-windows-x86_64-none"), reverse=True)
    candidates = [candidate for candidate in candidates if (candidate / "python.exe").is_file()]
    if not candidates:
        raise SystemExit(f"Aucun runtime CPython 3.12 trouvé dans {home}.")
    return candidates[0]


def _site_ignore(directory: str, names: list[str]) -> set[str]:
    ignored: set[str] = set()
    for name in names:
        if name in EXCLUDED_EXACT or name.endswith(EXCLUDED_SUFFIXES) or name.endswith(".pth"):
            ignored.add(name)
            continue
        if any(
            name == prefix or name.startswith(prefix + "-") or name.startswith(prefix + ".")
            for prefix in EXCLUDED_PREFIXES
        ):
            ignored.add(name)
    return ignored


def _write_launchers() -> None:
    launch = DIST / "Lancer Dispersion.cmd"
    launch.write_text(
        "@echo off\r\n"
        "setlocal\r\n"
        'cd /d "%~dp0"\r\n'
        'start "" "runtime\\pythonw.exe" -m dispersion gui\r\n',
        encoding="utf-8",
    )
    cli = DIST / "dispersion.cmd"
    cli.write_text(
        '@echo off\r\nsetlocal\r\n"%~dp0runtime\\python.exe" -m dispersion %*\r\n',
        encoding="utf-8",
    )
    readme = DIST / "README.txt"
    readme.write_text(
        "Dispersion of Light - version portable Windows\r\n"
        "================================================\r\n\r\n"
        "- Double-cliquez sur « Lancer Dispersion.cmd » pour ouvrir l'interface.\r\n"
        "- Ligne de commande : dispersion.cmd doctor | models | run ...\r\n"
        "- Les poids des modèles sont stockés dans %LOCALAPPDATA%\\DispersionOfLight\\models\r\n"
        "  et téléchargés au premier usage (Small 1,77 Go, Large 4,14 Go, déréverbération 3,63 Go).\r\n"
        "- Le dossier « runtime » contient Python 3.12, PyTorch CUDA, PySide6 et FFmpeg.\r\n"
        "  Ne le déplacez pas séparément des lanceurs.\r\n"
        "- Licences : voir le dossier licenses/ (application MIT, Stem Fission MIT,\r\n"
        "  avertissements Qt/PySide6 LGPL, FFmpeg, PyTorch/CUDA).\r\n"
        "- Ce dossier est portable, pas encore un installateur signé. Il n'a pas été testé\r\n"
        "  sur une machine Windows vierge ni avec un autre pilote NVIDIA.\r\n",
        encoding="utf-8",
    )


def main() -> int:
    if not VENV_SITE.is_dir():
        raise SystemExit("site-packages introuvable dans .venv. Lancez `uv sync` d'abord.")
    base = _base_runtime()
    print(f"Runtime de base : {base}")
    if DIST.exists():
        print(f"Suppression de l'ancien bundle : {DIST}")
        shutil.rmtree(DIST)
    DIST.mkdir(parents=True)

    runtime = DIST / "runtime"
    print("Copie du runtime Python…")
    shutil.copytree(base, runtime, ignore=shutil.ignore_patterns("__pycache__", "*.pyc", "*.pyo"))
    target_site = runtime / "Lib" / "site-packages"
    if target_site.exists():
        shutil.rmtree(target_site)
    target_site.mkdir(parents=True)

    print("Copie des dépendances (PyTorch CUDA, PySide6, numpy…)…")
    for entry in sorted(VENV_SITE.iterdir()):
        if (
            entry.name in EXCLUDED_EXACT
            or entry.name.endswith(EXCLUDED_SUFFIXES)
            or entry.name.endswith(".pth")
        ):
            continue
        if any(
            entry.name == prefix
            or entry.name.startswith(prefix + "-")
            or entry.name.startswith(prefix + ".")
            for prefix in EXCLUDED_PREFIXES
        ):
            continue
        target = target_site / entry.name
        if entry.is_dir():
            shutil.copytree(entry, target, ignore=_site_ignore)
        else:
            shutil.copy2(entry, target)

    print("Copie des paquets de l'application…")
    for package in ("dispersion", "stem_fission"):
        shutil.copytree(
            ROOT / "src" / package,
            target_site / package,
            ignore=shutil.ignore_patterns("__pycache__", "*.pyc", "*.pyo"),
        )

    print("Copie de FFmpeg…")
    ffmpeg_bin = ROOT / "tools" / "ffmpeg" / "bin"
    for name in ("ffmpeg.exe", "ffprobe.exe"):
        source = ffmpeg_bin / name
        if not source.is_file():
            raise SystemExit(f"{source} introuvable. Lancez scripts/setup_ffmpeg.ps1.")
        destination = runtime / "ffmpeg" / "bin" / name
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, destination)
    notices = DIST / "licenses"
    notices.mkdir(exist_ok=True)
    shutil.copy2(ROOT / "LICENSE", notices / "DispersionOfLight-LICENSE.txt")
    shutil.copy2(
        ROOT / "third_party" / "stem-fission" / "LICENSE", notices / "StemFission-LICENSE.txt"
    )
    shutil.copy2(
        ROOT / "third_party" / "stem-fission" / "LICENSE_PupuM2D", notices / "PupuM2D-LICENSE.txt"
    )
    shutil.copy2(
        ROOT / "third_party" / "stem-fission" / "NOTICE.md", notices / "THIRD-PARTY-NOTICES.md"
    )
    ffmpeg_licenses = ROOT / "tools" / "ffmpeg" / "licenses"
    if ffmpeg_licenses.is_dir():
        shutil.copytree(ffmpeg_licenses, notices / "ffmpeg-dev-build", dirs_exist_ok=True)
    # License files shipped inside PyTorch / PySide6 wheels.
    for pattern, folder in (
        ("torch-*.dist-info", "torch"),
        ("pyside6_essentials-*.dist-info", "pyside6"),
        ("shiboken6-*.dist-info", "shiboken6"),
    ):
        for dist_info in VENV_SITE.glob(pattern):
            for license_file in list(dist_info.glob("LICENSE*")) + list(
                dist_info.glob("licenses/*")
            ):
                if license_file.is_file():
                    dest = notices / folder / license_file.name
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(license_file, dest)

    _write_launchers()

    total = sum(path.stat().st_size for path in DIST.rglob("*") if path.is_file())
    print(f"Bundle prêt : {DIST}")
    print(f"Taille : {total / 1_000_000_000:.2f} Go")
    return 0


if __name__ == "__main__":
    sys.exit(main())
