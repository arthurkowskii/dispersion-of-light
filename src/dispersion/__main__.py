"""Command line entry point: ``dispersion [gui|run|models|download|doctor]``."""

from __future__ import annotations

import argparse
import signal
import sys
import threading
from pathlib import Path

from dispersion import __version__
from dispersion.audio.ffmpeg import run_tool
from dispersion.catalog import get_engine, get_model, load_models
from dispersion.core import model_store
from dispersion.core.engine_client import EngineClient
from dispersion.core.errors import CancelledError, DispersionError
from dispersion.core.job import EXPORT_FORMATS, JobSpec, ProgressUpdate, new_job_id, run_job
from dispersion.paths import app_data_dir, find_ffmpeg, models_dir


def _reconfigure_stdio() -> None:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass


def _format_size(num_bytes: int) -> str:
    return f"{num_bytes / 1_000_000_000:.2f} Go".replace(".", ",")


def _print_models() -> int:
    for model in load_models().values():
        installed = model_store.is_installed(model)
        state = "installé" if installed else "à télécharger"
        quality = ", ".join(f"{q.id} ({q.label})" for q in model.quality)
        print(f"{model.id} — {model.name} [{state}]")
        print(f"  Type      : {model.kind}")
        print(f"  Stems     : {', '.join(f'{s} ({model.label_for(s)})' for s in model.stems)}")
        print(f"  Qualité   : {quality} — défaut : {model.default_quality}")
        print(f"  Poids     : {_format_size(model.total_size)} · VRAM ~{model.vram_gb:g} Go")
        print(f"  Dossier   : {model_store.model_dir(model)}")
        print()
    return 0


class _CliProgress:
    """Compact progress printer that overwrites a single stderr line."""

    def __init__(self) -> None:
        self._interactive = sys.stderr.isatty()
        self._last_inline = False
        self._last_key: tuple[str, int] | None = None

    def _finish_line(self) -> None:
        if self._last_inline:
            sys.stderr.write("\n")
            sys.stderr.flush()
            self._last_inline = False
            self._last_key = None

    def phase_line(self, text: str) -> None:
        self._finish_line()
        sys.stderr.write(f"  {text}\n")
        sys.stderr.flush()

    def __call__(self, update: ProgressUpdate) -> None:
        if update.phase in ("download", "separating", "publish") and update.fraction is not None:
            percent = int(update.fraction * 100)
            if update.phase == "download":
                text = f"Téléchargement {percent:3d} %"
            elif update.phase == "separating":
                text = f"Séparation {percent:3d} %"
                if update.total:
                    text += f" ({update.current}/{update.total})"
            else:
                text = f"Écriture {percent:3d} %"
            if self._interactive:
                if self._last_key != (update.phase, percent):
                    sys.stderr.write(f"\r  {text:<42}")
                    sys.stderr.flush()
                    self._last_inline = True
                    self._last_key = (update.phase, percent)
            else:
                key = (update.phase, percent // 10)
                if self._last_key != key:
                    sys.stderr.write(f"  {text}\n")
                    sys.stderr.flush()
                    self._last_key = key
            return
        if update.phase in ("probe", "decode", "model", "prepare", "finalize"):
            self._finish_line()
            if self._last_key != (update.phase, 0):
                sys.stderr.write(f"  {update.message}\n")
                sys.stderr.flush()
                self._last_key = (update.phase, 0)
            return
        if update.phase == "done":
            self._finish_line()
            sys.stderr.write(f"  {update.message}\n")
            sys.stderr.flush()

    def done(self) -> None:
        self._finish_line()


def _cmd_gui(_args: argparse.Namespace) -> int:
    from dispersion.ui.app import main as gui_main

    return gui_main()


def _cmd_run(args: argparse.Namespace) -> int:
    try:
        model = get_model(args.model)
    except DispersionError as exc:
        print(f"Erreur : {exc.message}", file=sys.stderr)
        return 2
    stems = tuple(args.stems) if args.stems else model.stems
    quality = args.quality or model.default_quality
    if quality not in model.quality_ids():
        print(
            f"Erreur : qualité {quality!r} invalide pour {model.id} "
            f"(choix : {', '.join(model.quality_ids())}).",
            file=sys.stderr,
        )
        return 2
    unknown = [stem for stem in stems if stem not in model.stems]
    if unknown:
        print(
            f"Erreur : stem(s) inconnu(s) pour {model.id} : {', '.join(unknown)}", file=sys.stderr
        )
        return 2
    output_dir = Path(args.output_dir).expanduser().resolve()

    cancel_event = threading.Event()
    previous_handler = None

    def on_sigint(_signum, _frame):
        if cancel_event.is_set():
            raise KeyboardInterrupt
        print("\nAnnulation demandée… (Ctrl+C à nouveau pour forcer)", file=sys.stderr)
        cancel_event.set()

    try:
        previous_handler = signal.signal(signal.SIGINT, on_sigint)
    except ValueError:
        previous_handler = None

    env = {"DISPERSION_DEVICE": args.device} if args.device else None
    printer = _CliProgress()
    failures = 0
    cancelled = False
    try:
        with EngineClient(env=env) as engine:
            hello = engine.hello()
            runtime = hello.get("runtime") or {}
            device_desc = runtime.get("device_name") or (
                "CUDA" if runtime.get("cuda_available") else "CPU"
            )
            print(
                f"Moteur prêt · {device_desc} · torch {runtime.get('torch', '?')}", file=sys.stderr
            )
            for raw_input in args.inputs:
                source = Path(raw_input).expanduser()
                if cancel_event.is_set():
                    cancelled = True
                    break
                print(f"\n▶ {source.name}", file=sys.stderr)
                spec = JobSpec(
                    job_id=new_job_id(),
                    input_path=source.resolve() if source.exists() else source,
                    model_id=model.id,
                    stems=stems,
                    quality=quality,
                    output_dir=output_dir,
                    export_format=args.format,
                )
                try:
                    result = run_job(
                        spec,
                        engine=engine,
                        model=model,
                        on_progress=printer,
                        cancel_event=cancel_event,
                    )
                except CancelledError:
                    printer.done()
                    print("  Annulé.", file=sys.stderr)
                    cancelled = True
                    break
                except DispersionError as exc:
                    printer.done()
                    failures += 1
                    print(f"  Échec ({exc.code}) : {exc.message}", file=sys.stderr)
                    continue
                printer.done()
                for path in result.files:
                    print(path)
                print(
                    f"  {result.elapsed_s:.1f} s · {result.audio.get('frames', 0)} frames · "
                    f"{result.audio.get('sample_rate', 0)} Hz · {result.output_dir}",
                    file=sys.stderr,
                )
    except DispersionError as exc:
        printer.done()
        print(f"Erreur ({exc.code}) : {exc.message}", file=sys.stderr)
        return 1
    finally:
        printer.done()
        if previous_handler is not None:
            try:
                signal.signal(signal.SIGINT, previous_handler)
            except ValueError:
                pass
    if cancelled:
        return 130
    return 1 if failures else 0


def _cmd_models(_args: argparse.Namespace) -> int:
    return _print_models()


def _cmd_download(args: argparse.Namespace) -> int:
    try:
        model = get_model(args.model)
    except DispersionError as exc:
        print(f"Erreur : {exc.message}", file=sys.stderr)
        return 2
    if model_store.is_installed(model) and not args.force:
        print(f"{model.name} est déjà installé dans {model_store.model_dir(model)}.")
        return 0
    if args.force:
        for path in model_store.model_dir(model).glob("*.part"):
            path.unlink(missing_ok=True)
    printer = _CliProgress()

    def on_progress(item: model_store.ModelProgress) -> None:
        fraction = item.bytes_done / item.bytes_total if item.bytes_total else None
        printer(ProgressUpdate("download", fraction, "Téléchargement…"))

    try:
        target = model_store.ensure_model(model, on_progress=on_progress)
    except CancelledError:
        printer.done()
        print("\nTéléchargement annulé (fichier partiel conservé pour reprise).", file=sys.stderr)
        return 130
    except DispersionError as exc:
        printer.done()
        print(f"Erreur ({exc.code}) : {exc.message}", file=sys.stderr)
        return 1
    printer.done()
    print(target)
    return 0


def _cmd_doctor(args: argparse.Namespace) -> int:
    status = 0
    print(f"Dispersion of Light {__version__}")
    print(f"Python          : {sys.version.split()[0]} ({sys.executable})")
    print(f"Dossier données : {app_data_dir()}")
    print(f"Dossier modèles : {models_dir()}")
    try:
        tools = find_ffmpeg()
        version_result = run_tool([str(tools.ffmpeg), "-version"], timeout=20)
        first_line = (
            version_result.stdout.splitlines()[0] if version_result.stdout else "version inconnue"
        )
        print(f"FFmpeg          : {tools.ffmpeg}")
        print(f"                  {first_line}")
        encoders = run_tool([str(tools.ffmpeg), "-hide_banner", "-encoders"], timeout=20).stdout
        for codec in ("libvorbis", "libopus", "flac", "pcm_s24le"):
            print(f"  encodeur {codec:<10}: {'oui' if codec in encoders else 'NON'}")
    except DispersionError as exc:
        status = 1
        print(f"FFmpeg          : ERREUR — {exc.message}")
    try:
        get_engine("stem-fission")
        print("Catalogue       : ok")
    except DispersionError as exc:
        status = 1
        print(f"Catalogue       : ERREUR — {exc.message}")
    try:
        with EngineClient() as engine:
            hello = engine.hello()
            runtime = hello.get("runtime") or {}
            print(
                f"Worker          : protocole v{hello.get('protocol_version')} · torch {runtime.get('torch')}"
            )
            print(
                f"GPU             : {runtime.get('device_name') or 'aucun'} · CUDA={runtime.get('cuda_available')}"
            )
            print(f"BF16            : {runtime.get('bf16')}")
            if not runtime.get("cuda_available"):
                print(
                    "                  (CUDA indisponible : le mode CPU fonctionnera mais sera très lent)"
                )
    except DispersionError as exc:
        status = 1
        print(f"Worker          : ERREUR — {exc.message}")
    print("Modèles :")
    for model in load_models().values():
        installed = model_store.is_installed(model)
        line = f"  {model.id:<20} {'installé' if installed else 'absent'} ({_format_size(model.total_size)})"
        print(line)
        if installed and args.verify:
            problems = model_store.verify_installed(model)
            if problems:
                status = 1
                for problem in problems:
                    print(f"    ✗ {problem}")
            else:
                print("    ✓ SHA-256 vérifié")
    return status


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="dispersion",
        description="Dispersion of Light — séparation de stems locale accélérée par GPU.",
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    sub = parser.add_subparsers(dest="command")

    gui = sub.add_parser("gui", help="ouvrir l'interface graphique (défaut sans argument)")
    gui.set_defaults(func=_cmd_gui)

    run = sub.add_parser("run", help="séparer un ou plusieurs fichiers en ligne de commande")
    run.add_argument("inputs", nargs="+", help="fichiers audio à traiter")
    run.add_argument("--model", default="v1-Small", help="modèle du catalogue (défaut : v1-Small)")
    run.add_argument("--stems", nargs="+", help="stems à produire (défaut : tous ceux du modèle)")
    run.add_argument("--quality", help="qualité (défaut : celle du modèle)")
    run.add_argument(
        "--output-dir", default="separated", help="dossier racine de sortie (défaut : separated)"
    )
    run.add_argument(
        "--format",
        choices=EXPORT_FORMATS,
        default="wav32f",
        help="format de sortie (défaut : wav32f)",
    )
    run.add_argument("--device", help="force le périphérique PyTorch (ex. cuda, cpu)")
    run.set_defaults(func=_cmd_run)

    models_cmd = sub.add_parser("models", help="lister les moteurs et modèles disponibles")
    models_cmd.set_defaults(func=_cmd_models)

    download = sub.add_parser("download", help="télécharger les poids d'un modèle")
    download.add_argument("model")
    download.add_argument("--force", action="store_true", help="supprimer les fichiers partiels")
    download.set_defaults(func=_cmd_download)

    doctor = sub.add_parser("doctor", help="vérifier FFmpeg, CUDA, le worker et les modèles")
    doctor.add_argument(
        "--verify", action="store_true", help="recalculer le SHA-256 des poids installés"
    )
    doctor.set_defaults(func=_cmd_doctor)

    return parser


def main(argv: list[str] | None = None) -> int:
    _reconfigure_stdio()
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.command is None:
        return _cmd_gui(args)
    return int(args.func(args))


if __name__ == "__main__":
    raise SystemExit(main())
