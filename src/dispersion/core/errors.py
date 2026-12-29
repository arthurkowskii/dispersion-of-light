"""Shared error types for host, audio and worker code."""

from __future__ import annotations


class CancelledError(Exception):
    """Raised when the user cancels an operation."""


class DispersionError(RuntimeError):
    """A user-facing failure with a stable machine-readable code."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
