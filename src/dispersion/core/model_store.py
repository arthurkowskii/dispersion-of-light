"""Model weight storage: download with resume, size and SHA-256 verification."""

from __future__ import annotations

import hashlib
import os
import threading
import time
import urllib.error
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from dispersion.catalog import ModelFile, ModelSpec
from dispersion.core.errors import CancelledError, DispersionError
from dispersion.paths import models_dir

CHUNK_SIZE = 1024 * 1024
REPORT_INTERVAL_S = 0.1
REPORT_BYTES = 8 * 1024 * 1024
USER_AGENT = "DispersionOfLight/0.1"


@dataclass(frozen=True)
class ModelProgress:
    model_id: str
    file_name: str
    file_index: int
    file_count: int
    bytes_done: int
    bytes_total: int


ProgressCallback = Callable[[ModelProgress], None]


def model_dir(model: ModelSpec) -> Path:
    return models_dir() / model.engine_id / model.id


def _final_path(model: ModelSpec, model_file: ModelFile) -> Path:
    return model_dir(model) / model_file.filename


def missing_files(model: ModelSpec) -> list[ModelFile]:
    missing: list[ModelFile] = []
    for item in model.files:
        path = _final_path(model, item)
        try:
            if path.is_file() and path.stat().st_size == item.size:
                continue
        except OSError:
            pass
        missing.append(item)
    return missing


def is_installed(model: ModelSpec) -> bool:
    return not missing_files(model)


def installed_bytes(model: ModelSpec) -> int:
    total = 0
    for item in model.files:
        path = _final_path(model, item)
        try:
            if path.is_file() and path.stat().st_size == item.size:
                total += item.size
        except OSError:
            pass
    return total


def sha256_file(path: Path, cancel_event: threading.Event | None = None) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        while True:
            if cancel_event is not None and cancel_event.is_set():
                raise CancelledError()
            block = handle.read(CHUNK_SIZE)
            if not block:
                break
            digest.update(block)
    return digest.hexdigest()


def verify_installed(model: ModelSpec) -> list[str]:
    """Return a list of human-readable problems for the installed files."""
    problems: list[str] = []
    for item in model.files:
        path = _final_path(model, item)
        if not path.is_file():
            problems.append(f"{item.filename} manquant")
            continue
        if path.stat().st_size != item.size:
            problems.append(f"{item.filename} : taille incorrecte")
            continue
        if sha256_file(path) != item.sha256:
            problems.append(f"{item.filename} : empreinte SHA-256 incorrecte")
    return problems


def _open_url(request: urllib.request.Request, timeout: float = 30.0):
    return urllib.request.urlopen(request, timeout=timeout)  # noqa: S310 - fixed catalog URLs


def _download_once(
    url: str,
    part: Path,
    item: ModelFile,
    *,
    file_index: int,
    file_count: int,
    model_id: str,
    base_done: int,
    total_size: int,
    on_progress: ProgressCallback | None,
    cancel_event: threading.Event | None,
    opener,
) -> None:
    offset = part.stat().st_size if part.exists() else 0
    if offset > item.size:
        part.unlink(missing_ok=True)
        offset = 0
    headers = {"User-Agent": USER_AGENT}
    if offset:
        headers["Range"] = f"bytes={offset}-"
    request = urllib.request.Request(url, headers=headers)
    try:
        response = opener(request)
    except urllib.error.HTTPError as exc:
        if exc.code == 416 and offset:
            part.unlink(missing_ok=True)
            raise _RestartDownload("plage de reprise invalide") from exc
        raise DispersionError(
            "download_failed",
            f"Téléchargement de {item.filename} impossible (HTTP {exc.code}).",
        ) from exc
    except (urllib.error.URLError, OSError) as exc:
        raise DispersionError(
            "download_failed",
            f"Téléchargement de {item.filename} impossible : {exc}",
        ) from exc

    with response:
        status = getattr(response, "status", None)
        if offset and status == 200:
            # The server ignored Range: start over instead of corrupting the file.
            offset = 0
        mode = "ab" if offset and status != 200 else "wb"
        if mode == "wb":
            offset = 0
        last_report = 0.0
        last_bytes = -1
        reported_end = False

        def report(done: int, force: bool = False) -> None:
            nonlocal last_report, last_bytes, reported_end
            if on_progress is None:
                return
            now = time.monotonic()
            is_end = done >= item.size
            if (
                not force
                and not is_end
                and done - last_bytes < REPORT_BYTES
                and now - last_report < REPORT_INTERVAL_S
            ):
                return
            last_report = now
            last_bytes = done
            reported_end = is_end
            on_progress(
                ModelProgress(
                    model_id=model_id,
                    file_name=item.filename,
                    file_index=file_index,
                    file_count=file_count,
                    bytes_done=base_done + done,
                    bytes_total=total_size,
                )
            )

        report(offset, force=True)
        with part.open(mode) as handle:
            while True:
                if cancel_event is not None and cancel_event.is_set():
                    raise CancelledError()
                try:
                    block = response.read(CHUNK_SIZE)
                except OSError as exc:
                    raise DispersionError(
                        "download_failed",
                        f"Téléchargement interrompu pour {item.filename} : {exc}",
                    ) from exc
                if not block:
                    break
                handle.write(block)
                offset += len(block)
                if offset > item.size:
                    raise DispersionError(
                        "download_failed",
                        f"{item.filename} dépasse la taille attendue.",
                    )
                report(offset)
        if offset != item.size:
            raise DispersionError(
                "download_incomplete",
                f"Téléchargement incomplet pour {item.filename} ({offset} / {item.size} octets).",
            )
        if not reported_end:
            report(offset, force=True)


class _RestartDownload(Exception):
    pass


def _download_file(
    model: ModelSpec,
    item: ModelFile,
    *,
    file_index: int,
    base_done: int,
    on_progress: ProgressCallback | None,
    cancel_event: threading.Event | None,
    opener,
) -> None:
    final = _final_path(model, item)
    final.parent.mkdir(parents=True, exist_ok=True)
    part = final.with_name(final.name + ".part")
    url = model.url_for(item.filename)

    for attempt in range(2):
        try:
            _download_once(
                url,
                part,
                item,
                file_index=file_index,
                file_count=len(model.files),
                model_id=model.id,
                base_done=base_done,
                total_size=model.total_size,
                on_progress=on_progress,
                cancel_event=cancel_event,
                opener=opener,
            )
        except _RestartDownload:
            if attempt == 1:
                raise DispersionError(
                    "download_failed", f"Téléchargement de {item.filename} impossible."
                ) from None
            continue

        digest = sha256_file(part, cancel_event)
        if digest != item.sha256:
            part.unlink(missing_ok=True)
            if attempt == 1:
                raise DispersionError(
                    "checksum_mismatch",
                    f"Empreinte SHA-256 incorrecte pour {item.filename}. Téléchargement annulé.",
                )
            continue
        os.replace(part, final)
        return


def ensure_model(
    model: ModelSpec,
    *,
    on_progress: ProgressCallback | None = None,
    cancel_event: threading.Event | None = None,
    opener=None,
) -> Path:
    """Ensure every weight file is present and verified; return the model directory."""
    opener = opener or _open_url
    missing = missing_files(model)
    target = model_dir(model)
    target.mkdir(parents=True, exist_ok=True)
    completed = sum(item.size for item in model.files) - sum(item.size for item in missing)
    for index, item in enumerate(model.files, start=1):
        if item not in missing:
            continue
        if cancel_event is not None and cancel_event.is_set():
            raise CancelledError()
        _download_file(
            model,
            item,
            file_index=index,
            base_done=completed,
            on_progress=on_progress,
            cancel_event=cancel_event,
            opener=opener,
        )
        completed += item.size
    return target
