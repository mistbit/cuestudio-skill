"""Credential and secret redaction utilities."""

from __future__ import annotations

import re

_SECRET_PATTERNS = (
    (re.compile(r"sk-[A-Za-z0-9_\-]{8,}"), "sk-***"),
    (re.compile(r"(Bearer\s+)[A-Za-z0-9._\-]{8,}", re.I), r"\1***"),
    (re.compile(r"((?:api[_-]?key|token|secret|password)\s*[=:]\s*)([^\s'\",;]+)", re.I), r"\1***"),
    (
        re.compile(
            r'(["\']?(?:SESSDATA|bili_jct|DedeUserID__ckMd5|access_token|refresh_token|csrf)["\']?\s*[=:]\s*["\']?)([^\s\'",;}{]+)',
            re.I,
        ),
        r"\1***",
    ),
)


def sanitize_text(text: str, *, max_len: int = 800) -> str:
    """Redact API keys, tokens, cookies, and passwords from log/error text."""
    cleaned = str(text or "")
    for pattern, repl in _SECRET_PATTERNS:
        cleaned = pattern.sub(repl, cleaned)
    if max_len and len(cleaned) > max_len:
        cleaned = cleaned[: max_len - 1] + "…"
    return cleaned
