#!/usr/bin/env python3
"""Standalone Open Director CLI powered directly by cuestudio-sdk (zero CueStudio repo required)."""

from __future__ import annotations

import argparse
import importlib.util
import json
import os
import shutil
import sys
from pathlib import Path


def _bootstrap_sdk() -> None:
    if importlib.util.find_spec("cuestudio_sdk") is not None:
        return
    for parent in Path(__file__).resolve().parents[:6]:
        src_dir = parent / "src"
        if (src_dir / "cuestudio_sdk" / "__init__.py").is_file():
            sys.path.insert(0, str(src_dir))
            return
    if os.getenv("_CUESTUDIO_SDK_REEXEC") != "1":
        venv_raw = os.getenv("CUESTUDIO_SDK_VENV", "").strip()
        venv_dir = Path(venv_raw).expanduser() if venv_raw else (Path.home() / ".local" / "share" / "cuestudio-skill" / ".venv")
        venv_py = venv_dir / "bin" / "python"
        if venv_py.is_file():
            env = os.environ.copy()
            env["_CUESTUDIO_SDK_REEXEC"] = "1"
            os.execve(str(venv_py), [str(venv_py), __file__, *sys.argv[1:]], env)
    print(
        "Error: cuestudio-sdk is not installed. Run `./install.sh` from cuestudio-skill or `pip install cuestudio-sdk`.",
        file=sys.stderr,
    )
    raise SystemExit(1)


_bootstrap_sdk()

from cuestudio_sdk.mastering import master_video  # noqa: E402
from cuestudio_sdk.media import find_browser_executable, resolve_ffmpeg, resolve_ffprobe  # noqa: E402
from cuestudio_sdk.media_search import search_arxiv_papers, search_external_media  # noqa: E402
from cuestudio_sdk.paths import aligner_model_id, load_sdk_env, sdk_cache_dir, sdk_config_dir  # noqa: E402
from cuestudio_sdk.providers import (  # noqa: E402
    EDGE_SPEAKER_CATALOG,
    HTTP_SPEAKER_CATALOG,
    MLX_SPEAKER_CATALOG,
    OPENAI_SPEAKER_CATALOG,
    VOLC_SPEAKER_CATALOG,
    is_edge_tts_available,
    is_volc_configured,
)
from cuestudio_sdk.providers.base import resolve_hf_model_dir  # noqa: E402
from cuestudio_sdk.sfx import SUPPORTED_SFX  # noqa: E402
from cuestudio_sdk.voiceover_pipeline import synthesize_storyboard_audio  # noqa: E402


def cmd_status(_args: argparse.Namespace) -> int:
    load_sdk_env()
    try:
        ff = resolve_ffmpeg()
    except FileNotFoundError:
        ff = shutil.which("ffmpeg")
    try:
        ffprobe = resolve_ffprobe()
    except FileNotFoundError:
        ffprobe = shutil.which("ffprobe")
    aligner_cached = False
    try:
        resolve_hf_model_dir(aligner_model_id(), required_files=("model.safetensors",))
        aligner_cached = True
    except Exception:
        aligner_cached = False
    info = {
        "sdk_mode": "standalone",
        "python": sys.executable,
        "config_dir": str(sdk_config_dir()),
        "cache_dir": str(sdk_cache_dir()),
        "tools": {
            "ffmpeg": ff,
            "ffprobe": ffprobe,
            "node": shutil.which("node"),
            "npm": shutil.which("npm"),
            "chrome": find_browser_executable(),
            "blender": shutil.which("blender"),
            "manim": shutil.which("manim"),
        },
        "audio_foundation": {
            "volc_configured": is_volc_configured(),
            "edge_tts_available": is_edge_tts_available(),
            "mlx_available": importlib.util.find_spec("mlx_audio") is not None,
            "local_forced_aligner_cached": aligner_cached,
        },
    }
    print(json.dumps(info, ensure_ascii=False, indent=2))
    return 0


def cmd_media_search(args: argparse.Namespace) -> int:
    load_sdk_env()
    if args.kind == "arxiv":
        res = {"items": search_arxiv_papers(args.query, limit=args.limit)}
    else:
        res = search_external_media(args.query, kind=args.kind, limit=args.limit)
    print(json.dumps(res, ensure_ascii=False, indent=2))
    return 0


def cmd_voices(_args: argparse.Namespace) -> int:
    load_sdk_env()
    payload = {
        "volc_configured": is_volc_configured(),
        "edge_tts_available": is_edge_tts_available(),
        "supported_sfx": sorted(SUPPORTED_SFX),
        "catalogs": {
            "volc": VOLC_SPEAKER_CATALOG,
            "mlx": MLX_SPEAKER_CATALOG,
            "edge": EDGE_SPEAKER_CATALOG,
            "openai": OPENAI_SPEAKER_CATALOG,
            "http": HTTP_SPEAKER_CATALOG,
        },
    }
    print(json.dumps(payload, ensure_ascii=False, indent=2))
    return 0


def cmd_audio(args: argparse.Namespace) -> int:
    load_sdk_env()
    summary = synthesize_storyboard_audio(
        args.spec,
        args.out,
        provider=args.provider,
        speaker=args.speaker,
        cache_dir=args.cache_dir,
    )
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0


def cmd_master(args: argparse.Namespace) -> int:
    load_sdk_env()
    report = master_video(
        args.video,
        args.audio,
        args.out,
        srt_path=args.srt,
        burn_srt=bool(args.burn_srt),
        target_lufs=float(args.lufs),
        qa_sheet=args.qa_sheet,
    )
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="Standalone Open Director CLI backed by cuestudio-sdk.")
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("status", help="Inspect rendering engines & audio foundation.")
    sub.add_parser("voices", help="List available TTS voices and supported SFX names.")

    s_media = sub.add_parser("media-search", help="Search Openverse / Wikimedia / NASA / Archive / arXiv.")
    s_media.add_argument("--query", required=True)
    s_media.add_argument("--kind", choices=["all", "image", "video", "arxiv"], default="all")
    s_media.add_argument("--limit", type=int, default=8)

    s_audio = sub.add_parser("audio", help="Synthesize voice, align cues, mix SFX/BGM -> timeline.json.")
    s_audio.add_argument("--spec", required=True)
    s_audio.add_argument("--out", required=True)
    s_audio.add_argument("--provider")
    s_audio.add_argument("--speaker")
    s_audio.add_argument("--cache-dir")

    s_master = sub.add_parser("master", help="Master video with audio to broadcast LUFS + QA sheet.")
    s_master.add_argument("--video", required=True)
    s_master.add_argument("--audio", required=True)
    s_master.add_argument("--out", required=True)
    s_master.add_argument("--srt")
    s_master.add_argument("--burn-srt", action="store_true")
    s_master.add_argument("--lufs", type=float, default=-13.0)
    s_master.add_argument("--qa-sheet")
    return p


def main() -> int:
    args = build_parser().parse_args()
    if args.cmd == "status":
        return cmd_status(args)
    if args.cmd == "media-search":
        return cmd_media_search(args)
    if args.cmd == "voices":
        return cmd_voices(args)
    if args.cmd == "audio":
        return cmd_audio(args)
    if args.cmd == "master":
        return cmd_master(args)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
