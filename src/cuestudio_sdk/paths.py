"""Neutral runtime path resolution, atomic JSON persistence, and endpoint helpers."""

from __future__ import annotations

import ipaddress
import json
import os
import tempfile
from pathlib import Path
from typing import Any, Literal
from urllib.parse import urlsplit

LLMProvider = Literal["openai", "anthropic", "gemini"]

DEFAULT_ALIGNER_MODEL = "mlx-community/Qwen3-ForcedAligner-0.6B-8bit"
DEFAULT_ALIGNER_REVISION = "0e1a68e91d815300c7c9754b2a7639378b23db15"
DEFAULT_CUSTOM_VOICE_MODEL = "mlx-community/Qwen3-TTS-12Hz-1.7B-CustomVoice-8bit"
DEFAULT_CUSTOM_VOICE_REVISION = "41d3337e8b7f2843a75841595fc14e4b9a7a4b96"
VALID_TTS_PROVIDERS: tuple[str, ...] = ("volc", "mlx", "edge", "openai", "http")


def sdk_config_dir() -> Path:
    """Return user config directory (defaults to ~/.config/cuestudio-skill)."""
    raw = os.getenv("CUESTUDIO_SDK_HOME", "").strip()
    if raw:
        return Path(raw).expanduser().resolve()
    xdg = os.getenv("XDG_CONFIG_HOME", "").strip()
    base = Path(xdg).expanduser() if xdg else (Path.home() / ".config")
    return (base / "cuestudio-skill").resolve()


def sdk_cache_dir() -> Path:
    """Return writable cache directory, honoring STUDIO_CACHE_DIR / CUESTUDIO_SDK_CACHE."""
    for var in ("STUDIO_CACHE_DIR", "CUESTUDIO_SDK_CACHE"):
        raw = os.getenv(var, "").strip()
        if raw:
            return Path(raw).expanduser().resolve()
    xdg = os.getenv("XDG_CACHE_HOME", "").strip()
    base = Path(xdg).expanduser() if xdg else (Path.home() / ".cache")
    return (base / "cuestudio-skill").resolve()


def sdk_data_dir() -> Path:
    """Return user data directory (defaults to ~/.local/share/cuestudio-skill)."""
    raw = os.getenv("CUESTUDIO_SDK_DATA", "").strip()
    if raw:
        return Path(raw).expanduser().resolve()
    xdg = os.getenv("XDG_DATA_HOME", "").strip()
    base = Path(xdg).expanduser() if xdg else (Path.home() / ".local" / "share")
    return (base / "cuestudio-skill").resolve()


def sdk_env_file() -> Path:
    """Return default standalone .env path."""
    return sdk_config_dir() / ".env"


def load_sdk_env(*extra_env_files: Path | str | None) -> None:
    """Load environment defaults without overriding already-set process variables."""
    try:
        from dotenv import load_dotenv
    except ImportError:
        return
    for candidate in (*extra_env_files, sdk_env_file()):
        if not candidate:
            continue
        p = Path(candidate).expanduser()
        if p.is_file():
            load_dotenv(p, override=False)


def aligner_model_id() -> str:
    return os.getenv("STUDIO_ALIGNER_MODEL", "").strip() or DEFAULT_ALIGNER_MODEL


def resolve_hf_cache_dir(project_root: Path | str | None = None) -> Path:
    """Resolve optional local HuggingFace hub cache directory."""
    raw = os.getenv("STUDIO_HF_CACHE", "").strip()
    if raw:
        return Path(raw).expanduser().resolve()
    if project_root is not None:
        return (Path(project_root).resolve() / ".cache" / "huggingface" / "hub").resolve()
    return (sdk_cache_dir() / "huggingface" / "hub").resolve()


def save_json(path: Path | str, value: Any) -> Path:
    """Atomically write a UTF-8 JSON document."""
    dest = Path(path)
    dest.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=dest.parent, delete=False) as f:
        json.dump(value, f, ensure_ascii=False, indent=2)
        f.write("\n")
    tmp = Path(f.name)
    tmp.replace(dest)
    return dest


def is_local_endpoint(url: str) -> bool:
    """Return True for loopback, private LAN, Docker host, or bare local hostnames."""
    try:
        host = (urlsplit(url.strip()).hostname or "").lower().rstrip(".")
    except ValueError:
        return False
    if not host:
        return False
    if host in ("127.0.0.1", "localhost", "::1", "host.docker.internal"):
        return True
    if host.endswith(".local") or "." not in host:
        return True
    try:
        ip = ipaddress.ip_address(host)
        return ip.is_private or ip.is_loopback or ip.is_link_local
    except ValueError:
        return False


def normalize_provider(value: str | None) -> LLMProvider:
    raw = (value or "openai").strip().lower()
    if raw == "anthropic":
        return "anthropic"
    if raw == "gemini":
        return "gemini"
    return "openai"
