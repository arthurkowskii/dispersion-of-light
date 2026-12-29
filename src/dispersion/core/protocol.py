"""Protocol shared by the UI host and the engine worker."""

from __future__ import annotations

import json
from typing import Any

PROTOCOL_VERSION = 1
MAX_MESSAGE_BYTES = 1_048_576


def encode_message(message: dict[str, Any]) -> str:
    """Serialize a protocol message as a single JSON line."""
    return json.dumps(message, ensure_ascii=False, separators=(",", ":")) + "\n"


def decode_message(line: str | bytes) -> dict[str, Any]:
    """Parse a protocol line and reject anything that is not a JSON object."""
    if isinstance(line, bytes):
        line = line.decode("utf-8")
    if len(line.encode("utf-8")) > MAX_MESSAGE_BYTES:
        raise ValueError("message exceeds the protocol size limit")
    payload = json.loads(line)
    if not isinstance(payload, dict):
        raise ValueError("protocol message must be a JSON object")
    return payload
