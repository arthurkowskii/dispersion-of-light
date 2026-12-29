"""Tiny protocol worker used to exercise EngineClient without importing torch."""

from __future__ import annotations

import json
import os
import sys
import threading


def emit(payload: dict) -> None:
    sys.stdout.write(json.dumps(payload, separators=(",", ":")) + "\n")
    sys.stdout.flush()


def run_job(message: dict, cancel_event: threading.Event) -> None:
    message_id = message.get("id")
    target = message.get("input")
    if target == "crash":
        sys.stderr.write("fake worker crashing on purpose\n")
        sys.stderr.flush()
        os._exit(3)
    if target == "fail":
        emit({"type": "error", "id": message_id, "code": "boom", "message": "Échec simulé."})
        return
    steps = int(message.get("params", {}).get("steps", 10))
    emit(
        {"type": "progress", "id": message_id, "phase": "separating", "current": 0, "total": steps}
    )
    cancelled = False
    for step in range(1, steps + 1):
        if cancel_event.wait(0.02):
            cancelled = True
            break
        emit(
            {
                "type": "progress",
                "id": message_id,
                "phase": "separating",
                "current": step,
                "total": steps,
            }
        )
    if cancelled:
        emit({"type": "cancelled", "id": message_id})
    else:
        emit(
            {
                "type": "result",
                "id": message_id,
                "outputs": [{"stem": "vocals", "path": "x.wav", "frames": 1, "sample_rate": 44100}],
                "audio": {"frames": 1, "sample_rate": 44100, "channels": 2},
                "metrics": {"device": "fake"},
            }
        )


def main() -> int:
    cancel_event = threading.Event()
    active: threading.Thread | None = None
    protocol = int(os.environ.get("FAKE_PROTOCOL", "1"))
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        message = json.loads(line)
        kind = message.get("type")
        message_id = message.get("id")
        if kind == "hello":
            emit(
                {
                    "type": "hello",
                    "id": message_id,
                    "protocol_version": protocol,
                    "runtime": {
                        "torch": "fake-worker",
                        "device_name": "Fake GPU",
                        "cuda_available": True,
                    },
                    "engines": ["stem-fission"],
                }
            )
        elif kind == "run":
            cancel_event.clear()
            active = threading.Thread(target=run_job, args=(message, cancel_event), daemon=True)
            active.start()
        elif kind == "cancel":
            cancel_event.set()
        elif kind == "shutdown":
            cancel_event.set()
            if active is not None:
                active.join(timeout=2.0)
            break
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
