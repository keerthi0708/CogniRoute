"""Basic security checks for incoming tasks.

These are simple, readable rules - a first line of defence, not a full WAF.
"""
import re

from backend import config


class TaskValidationError(ValueError):
    """Raised when a task is empty or looks unsafe."""


_CONTROL_CHARS = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")

_BLOCKED_PATTERNS = [
    (re.compile(r"<\s*script", re.I), "script tag detected"),
    (re.compile(r"ignore\s+(all\s+)?(previous|prior|above)\s+instructions", re.I),
     "prompt-injection phrase detected"),
    (re.compile(r"\b(drop|truncate)\s+table\b", re.I), "destructive SQL detected"),
    (re.compile(r"\brm\s+-rf\b", re.I), "destructive shell command detected"),
]


def validate_task(description) -> str:
    """Return the cleaned description or raise TaskValidationError."""
    if not isinstance(description, str):
        raise TaskValidationError("Task description must be text.")

    if _CONTROL_CHARS.search(description):
        raise TaskValidationError("Task contains invalid control characters.")

    cleaned = " ".join(description.split())  # trim + collapse whitespace

    if not cleaned:
        raise TaskValidationError("Task description must not be empty.")
    if len(cleaned) < config.MIN_DESCRIPTION_LENGTH:
        raise TaskValidationError(
            f"Task description is too short (minimum {config.MIN_DESCRIPTION_LENGTH} characters)."
        )
    if len(cleaned) > config.MAX_DESCRIPTION_LENGTH:
        raise TaskValidationError(
            f"Task description is too long (maximum {config.MAX_DESCRIPTION_LENGTH} characters)."
        )
    if not any(ch.isalnum() for ch in cleaned):
        raise TaskValidationError("Task description must contain letters or numbers.")

    for pattern, label in _BLOCKED_PATTERNS:
        if pattern.search(cleaned):
            raise TaskValidationError(f"Task rejected: {label}.")

    return cleaned
