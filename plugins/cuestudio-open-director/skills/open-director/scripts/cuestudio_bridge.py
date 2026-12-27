#!/usr/bin/env python3
"""Open Director bridge: probes rendering engines, searches free media/arXiv, and delegates audio to voiceover_bridge."""

from __future__ import annotations

import argparse
import importlib.util
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any


def _find_voiceover_bridge() -> Path | None:
    here = Path(__file__).resolve().parent
    candidates = [
        here / "voiceover_bridge.py",
        # Monorepo sibling source fallback (before install.sh copies it).
        here.parents[3] / "cuestudio-voiceover" / "skills" / "voiceover" / "scripts" / "voiceover_bridge.py",
        Path.home() / ".gemini" / "config" / "plugins" / "cuestudio-voiceover" / "skills" / "voiceover" / "scripts" / "voiceover_bridge.py",
        Path.home() / ".claude" / "skills" / "voiceover" / "scripts" / "voiceover_bridge.py",
        Path.home() / ".codex" / "skills" / "voiceover" / "scripts" / "voiceover_bridge.py",
    ]
    for cand in candidates:
        if cand.is_file():
            return cand.resolve()
    return None


def _load_voiceover_module() -> Any:
    vo_path = _find_voiceover_bridge()
    if vo_path is None:
        return None
    spec = importlib.util.spec_from_file_location("cuestudio_voiceover_bridge", vo_path)
    if spec is None or spec.loader is None:
        return None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _find_cuestudio_root(explicit: str | None = None) -> Path | None:
    vo = _load_voiceover_module()
    if vo is not None:
        return vo.find_cuestudio_root(explicit)
    candidates: list[Path] = []
    if explicit:
        candidates.append(Path(explicit).expanduser())
    env_root = os.getenv("CUESTUDIO_ROOT", "").strip()
    if env_root:
        candidates.append(Path(env_root).expanduser())
    script_dir = Path(__file__).resolve()
    for hint_file in (
        script_dir.parent.parent / ".cuestudio_root",
        script_dir.parent.parent.parent.parent / ".cuestudio_root",
    ):
        if hint_file.is_file():
            hint = hint_file.read_text(encoding="utf-8").strip()
            if hint:
                candidates.append(Path(hint).expanduser())
    cwd = Path.cwd().resolve()
    candidates.extend([cwd, *cwd.parents[:4], *script_dir.parents[:6]])
    home = Path.home()
    candidates.extend(
        [
            home / "OpenSourceProjects" / "OpenAiVideoFactory",
            home / "OpenSourceProjects" / "cuestudio",
            home / "Projects" / "cuestudio",
        ]
    )
    for cand in candidates:
        try:
            resolved = cand.resolve()
        except OSError:
            continue
        if (resolved / "explainer" / "alignment.py").is_file() and (
            resolved / "explainer" / "providers" / "__init__.py"
        ).is_file():
            return resolved
    return None


def _extract_repo_arg(argv: list[str]) -> str | None:
    for idx, tok in enumerate(argv):
        if tok == "--repo" and idx + 1 < len(argv):
            return argv[idx + 1]
        if tok.startswith("--repo="):
            return tok.split("=", 1)[1]
    return None


def _maybe_reexec_venv(repo: Path | None) -> None:
    if repo is None or os.getenv("_OPEN_DIRECTOR_REEXEC") == "1":
        return
    venv_dir = (repo / ".venv").resolve()
    venv_py = repo / ".venv" / "bin" / "python"
    if not venv_py.is_file() or Path(sys.prefix).resolve() == venv_dir:
        return
    env = os.environ.copy()
    env["_OPEN_DIRECTOR_REEXEC"] = "1"
    os.execve(str(venv_py), [str(venv_py), __file__, *sys.argv[1:]], env)


def _attach_repo(repo: Path) -> None:
    if str(repo) not in sys.path:
        sys.path.insert(0, str(repo))
    try:
        from dotenv import load_dotenv

        load_dotenv(repo / ".env", override=False)
    except Exception:
        pass


def cmd_status(args: argparse.Namespace, repo: Path | None) -> int:
    chrome_paths = [
        "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
        shutil.which("google-chrome"),
        shutil.which("chromium"),
    ]
    chrome = next((p for p in chrome_paths if p and Path(p).is_file()), None)
    playwright_pkg = None
    if repo is not None:
        pw_dir = repo / ".tools" / "playwright-cli" / "node_modules" / "playwright"
        if pw_dir.is_dir():
            playwright_pkg = str(pw_dir)

    vo = _load_voiceover_module()
    if vo is not None:
        audio = vo.probe_audio_status(repo)
    else:
        audio = {
            "ffmpeg": shutil.which("ffmpeg"),
            "ffprobe": shutil.which("ffprobe"),
            "volc_configured": False,
            "edge_tts_available": False,
            "mlx_available": False,
            "local_forced_aligner_cached": False,
        }

    vo_path = _find_voiceover_bridge()
    info = {
        "cuestudio_root": str(repo) if repo else None,
        "python": sys.executable,
        "voiceover_bridge": str(vo_path) if vo_path else None,
        "tools": {
            "ffmpeg": audio["ffmpeg"],
            "ffprobe": audio["ffprobe"],
            "node": shutil.which("node"),
            "npm": shutil.which("npm"),
            "chrome": chrome,
            "playwright_node": playwright_pkg,
            "blender": shutil.which("blender"),
            "manim": shutil.which("manim"),
        },
        "audio_foundation": {
            "volc_configured": audio["volc_configured"],
            "edge_tts_available": audio["edge_tts_available"],
            "mlx_available": audio["mlx_available"],
            "local_forced_aligner_cached": audio["local_forced_aligner_cached"],
        },
    }
    print(json.dumps(info, ensure_ascii=False, indent=2))
    return 0


def cmd_media_search(args: argparse.Namespace, repo: Path | None) -> int:
    if repo is None:
        print("Error: CueStudio repository not found. Pass --repo or set CUESTUDIO_ROOT.", file=sys.stderr)
        return 1
    _attach_repo(repo)
    from explainer.media_assets import search_arxiv_papers, search_external_media

    if args.kind == "arxiv":
        res = {"items": search_arxiv_papers(args.query, limit=args.limit)}
    else:
        res = search_external_media(args.query, kind=args.kind, limit=args.limit)
    print(json.dumps(res, ensure_ascii=False, indent=2))
    return 0


def main() -> int:
    argv = sys.argv[1:]
    # Delegate voices / audio / master to the single-source voiceover_bridge.py.
    for tok in argv:
        if tok in {"voices", "audio", "master"}:
            vo_path = _find_voiceover_bridge()
            if vo_path is None:
                print(
                    "Error: voiceover_bridge.py not found. Reinstall via install.sh or install cuestudio-voiceover.",
                    file=sys.stderr,
                )
                return 1
            proc = subprocess.run([sys.executable, str(vo_path), *argv], check=False)
            return proc.returncode
        if not tok.startswith("-"):
            break

    raw_repo = _extract_repo_arg(argv)
    repo = _find_cuestudio_root(raw_repo)
    _maybe_reexec_venv(repo)

    p = argparse.ArgumentParser(description="Open Director bridge to CueStudio rendering, media search, and voiceover.")
    p.add_argument("--repo", help="Path to CueStudio repository root (or set CUESTUDIO_ROOT).")
    sub = p.add_subparsers(dest="cmd", required=True)

    s_status = sub.add_parser("status", help="Inspect available rendering engines & CueStudio foundation.")
    s_status.add_argument("--repo", dest="repo_sub", help=argparse.SUPPRESS)

    s_media = sub.add_parser("media-search", help="Search Openverse / Wikimedia / NASA / Archive / arXiv.")
    s_media.add_argument("--query", required=True)
    s_media.add_argument("--kind", choices=["all", "image", "video", "arxiv"], default="all")
    s_media.add_argument("--limit", type=int, default=8)
    s_media.add_argument("--repo", dest="repo_sub", help=argparse.SUPPRESS)

    # Documented passthrough commands handled above before argparse.
    sub.add_parser("voices", help="List available TTS voices and supported SFX names (via voiceover_bridge).")
    sub.add_parser("audio", help="Synthesize voice, forced-align cues, mix SFX/BGM (via voiceover_bridge).")
    sub.add_parser("master", help="Master video with audio to broadcast LUFS + QA sheet (via voiceover_bridge).")

    args = p.parse_args(argv)
    final_repo = _find_cuestudio_root(getattr(args, "repo_sub", None) or args.repo)
    if args.cmd == "status":
        return cmd_status(args, final_repo)
    if args.cmd == "media-search":
        return cmd_media_search(args, final_repo)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
