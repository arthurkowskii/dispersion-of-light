from __future__ import annotations

import hashlib
import threading
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

import pytest

from dispersion.catalog import ModelFile, ModelSpec, QualityOption
from dispersion.core import model_store
from dispersion.core.errors import CancelledError, DispersionError


class _RangeServer(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, server_address, handler_class) -> None:  # noqa: ANN001
        super().__init__(server_address, handler_class)
        self.files: dict[str, bytes] = {}
        self.requests: list[tuple[str, str | None]] = []


class _RangeHandler(BaseHTTPRequestHandler):
    server: _RangeServer

    def do_GET(self) -> None:  # noqa: N802
        self.server.requests.append((self.path, self.headers.get("Range")))
        data = self.server.files.get(self.path)
        if data is None:
            self.send_error(404)
            return
        range_header = self.headers.get("Range")
        if range_header and range_header.startswith("bytes="):
            start = int(range_header.removeprefix("bytes=").split("-", 1)[0])
            body = data[start:]
            self.send_response(206)
            self.send_header("Content-Range", f"bytes {start}-{len(data) - 1}/{len(data)}")
        else:
            body = data
            self.send_response(200)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Content-Type", "application/octet-stream")
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
        return None


@pytest.fixture
def http_server() -> Iterator[_RangeServer]:
    server = _RangeServer(("127.0.0.1", 0), _RangeHandler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield server
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


def _make_spec(base_url: str, files: list[tuple[str, bytes]]) -> ModelSpec:
    model_files = tuple(
        ModelFile(filename=name, size=len(data), sha256=hashlib.sha256(data).hexdigest())
        for name, data in files
    )
    return ModelSpec(
        id="test-model",
        name="Test Model",
        engine_id="stem-fission",
        kind="separate",
        description="",
        stems=("vocals",),
        stem_labels={"vocals": "Voix"},
        residual=None,
        vram_gb=0.1,
        quality=(QualityOption(id="medium", label="Rapide", detail="1×"),),
        default_quality="medium",
        files=model_files,
        base_url=base_url,
    )


def test_download_verify_progress_and_idempotence(
    tmp_path: Path, http_server: _RangeServer
) -> None:
    first = b"encoder-bytes-" * 120_000  # ~1.8 MB, spans several chunks
    second = b"separator-bytes-" * 8_000
    http_server.files = {"/enc.bin": first, "/sep.bin": second}
    base_url = f"http://127.0.0.1:{http_server.server_port}/"
    spec = _make_spec(base_url, [("enc.bin", first), ("sep.bin", second)])
    progress: list[model_store.ModelProgress] = []

    target = model_store.ensure_model(spec, on_progress=progress.append)

    assert target == tmp_path / "data" / "models" / "stem-fission" / "test-model"
    assert (target / "enc.bin").read_bytes() == first
    assert (target / "sep.bin").read_bytes() == second
    assert model_store.is_installed(spec)
    assert model_store.verify_installed(spec) == []
    assert model_store.missing_files(spec) == []
    assert model_store.installed_bytes(spec) == spec.total_size
    assert progress, "expected download progress"
    assert progress[-1].bytes_done == spec.total_size == progress[-1].bytes_total
    assert progress[-1].file_name == "sep.bin"
    assert any(item.file_name == "enc.bin" for item in progress)
    assert not list(target.glob("*.part"))

    requests_before = len(http_server.requests)
    second_progress: list[model_store.ModelProgress] = []
    model_store.ensure_model(spec, on_progress=second_progress.append)
    assert len(http_server.requests) == requests_before
    assert second_progress == []


def test_resume_uses_http_range(tmp_path: Path, http_server: _RangeServer) -> None:
    data = bytes(range(256)) * 1200  # 307200 bytes
    http_server.files = {"/model.bin": data}
    spec = _make_spec(f"http://127.0.0.1:{http_server.server_port}/", [("model.bin", data)])
    target_dir = model_store.model_dir(spec)
    target_dir.mkdir(parents=True, exist_ok=True)
    part = target_dir / "model.bin.part"
    part.write_bytes(data[:123_456])

    model_store.ensure_model(spec)

    assert (target_dir / "model.bin").read_bytes() == data
    assert not part.exists()
    ranged = [request for request in http_server.requests if request[0] == "/model.bin"]
    assert ranged and ranged[0][1] == "bytes=123456-"


def test_checksum_mismatch_retries_then_fails_without_leaving_files(
    tmp_path: Path, http_server: _RangeServer
) -> None:
    data = b"x" * 50_000
    expected = b"y" * 50_000
    http_server.files = {"/bad.bin": data}
    spec = _make_spec(f"http://127.0.0.1:{http_server.server_port}/", [("bad.bin", expected)])

    with pytest.raises(DispersionError) as exc:
        model_store.ensure_model(spec)

    assert exc.value.code == "checksum_mismatch"
    target_dir = model_store.model_dir(spec)
    assert not (target_dir / "bad.bin").exists()
    assert not (target_dir / "bad.bin.part").exists()
    assert len([r for r in http_server.requests if r[0] == "/bad.bin"]) == 2

    # Once the server serves the expected bytes, a later attempt succeeds.
    http_server.files["/bad.bin"] = expected
    model_store.ensure_model(spec)
    assert (target_dir / "bad.bin").read_bytes() == expected


def test_cancel_keeps_partial_for_resume(tmp_path: Path, http_server: _RangeServer) -> None:
    data = b"z" * 40_000
    http_server.files = {"/model.bin": data}
    spec = _make_spec(f"http://127.0.0.1:{http_server.server_port}/", [("model.bin", data)])
    cancel = threading.Event()

    def on_progress(_item: model_store.ModelProgress) -> None:
        cancel.set()

    with pytest.raises(CancelledError):
        model_store.ensure_model(spec, on_progress=on_progress, cancel_event=cancel)

    target_dir = model_store.model_dir(spec)
    assert not (target_dir / "model.bin").exists()
    assert (target_dir / "model.bin.part").exists()

    cancel.clear()
    model_store.ensure_model(spec, cancel_event=cancel)
    assert (target_dir / "model.bin").read_bytes() == data
    assert not (target_dir / "model.bin.part").exists()


def test_verify_detects_truncated_and_corrupted_files(
    tmp_path: Path, http_server: _RangeServer
) -> None:
    data = b"a" * 10_000
    http_server.files = {"/model.bin": data}
    spec = _make_spec(f"http://127.0.0.1:{http_server.server_port}/", [("model.bin", data)])
    model_store.ensure_model(spec)
    final = model_store.model_dir(spec) / "model.bin"

    final.write_bytes(b"b" * len(data))
    problems = model_store.verify_installed(spec)
    assert len(problems) == 1 and "SHA-256" in problems[0]

    final.write_bytes(b"short")
    assert model_store.verify_installed(spec) == ["model.bin : taille incorrecte"]
    assert model_store.missing_files(spec) == list(spec.files)
    assert model_store.installed_bytes(spec) == 0


def test_http_error_is_reported(tmp_path: Path, http_server: _RangeServer) -> None:
    data = b"present"
    spec = _make_spec(f"http://127.0.0.1:{http_server.server_port}/", [("absent.bin", data)])
    http_server.files = {}
    with pytest.raises(DispersionError) as exc:
        model_store.ensure_model(spec)
    assert exc.value.code == "download_failed"
    assert "404" in exc.value.message
