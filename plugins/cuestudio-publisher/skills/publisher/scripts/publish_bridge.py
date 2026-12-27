#!/usr/bin/env python3
"""Standalone CLI bridge for publishing any local MP4 to Bilibili or YouTube via CueStudio."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
from datetime import datetime
from pathlib import Path
from typing import Any


def find_cuestudio_root(explicit: str | None = None) -> Path | None:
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

    seen: set[str] = set()
    for cand in candidates:
        try:
            resolved = cand.resolve()
        except OSError:
            continue
        key = str(resolved)
        if key in seen:
            continue
        seen.add(key)
        if (resolved / "bilibili_publish.py").is_file() and (
            resolved / "youtube_publish.py"
        ).is_file():
            return resolved
    return None


def _maybe_reexec_venv(repo: Path | None) -> None:
    if repo is None or os.getenv("_CUESTUDIO_PUB_REEXEC") == "1":
        return
    venv_dir = (repo / ".venv").resolve()
    venv_py = repo / ".venv" / "bin" / "python"
    if not venv_py.is_file():
        return
    if Path(sys.prefix).resolve() == venv_dir:
        return
    env = os.environ.copy()
    env["_CUESTUDIO_PUB_REEXEC"] = "1"
    # Preserve symlink path so Python loads .venv/pyvenv.cfg and site-packages.
    os.execve(str(venv_py), [str(venv_py), __file__, *sys.argv[1:]], env)


def _extract_repo_arg(argv: list[str]) -> str | None:
    for idx, tok in enumerate(argv):
        if tok == "--repo" and idx + 1 < len(argv):
            return argv[idx + 1]
        if tok.startswith("--repo="):
            return tok.split("=", 1)[1]
    return None


def _attach_repo(repo: Path) -> None:
    if str(repo) not in sys.path:
        sys.path.insert(0, str(repo))
    try:
        from dotenv import load_dotenv

        load_dotenv(repo / ".env", override=False)
    except Exception:
        pass


def _video_fingerprint(video_path: Path) -> str:
    st = video_path.stat()
    h = hashlib.sha256()
    h.update(f"{st.st_size}:{st.st_mtime_ns}:".encode())
    with video_path.open("rb") as fh:
        h.update(fh.read(65536))
        if st.st_size > 65536:
            fh.seek(max(0, st.st_size - 65536))
            h.update(fh.read(65536))
    return f"v_{h.hexdigest()[:12]}"


def _load_desc(desc: str | None, desc_file: str | None) -> str:
    if desc_file:
        return Path(desc_file).expanduser().read_text(encoding="utf-8").strip()
    return (desc or "").strip()


def _load_chapters(path_str: str | None) -> list[dict[str, Any]]:
    if not path_str:
        return []
    p = Path(path_str).expanduser().resolve()
    if not p.is_file():
        raise FileNotFoundError(f"Chapters file not found: {p}")
    data = json.loads(p.read_text(encoding="utf-8"))
    if isinstance(data, list):
        out = []
        for item in data:
            if isinstance(item, dict) and item.get("title"):
                out.append({"start": float(item.get("start") or 0.0), "title": str(item["title"]).strip()})
        return out
    if isinstance(data, dict):
        fps = float(data.get("fps") or 30.0) or 30.0
        if isinstance(data.get("chapters"), list) and data["chapters"]:
            out = []
            for ch in data["chapters"]:
                if not isinstance(ch, dict) or not ch.get("title"):
                    continue
                if "start" in ch:
                    start = float(ch.get("start") or 0.0)
                else:
                    start = float(ch.get("start_frame") or 0.0) / fps
                out.append({"start": max(0.0, start), "title": str(ch["title"]).strip()})
            return out
        # Fallback for schema-free voiceover / open-director timeline.json grouped by `scene`.
        if isinstance(data.get("lines"), list):
            seen: set[str] = set()
            out = []
            for ln in data["lines"]:
                if not isinstance(ln, dict):
                    continue
                sc = str(ln.get("scene") or "").strip()
                if not sc or sc in seen:
                    continue
                seen.add(sc)
                start = float(ln.get("start_sec") or 0.0)
                out.append({"start": max(0.0, start), "title": sc})
            return out
    return []


def _extract_auto_cover(video_path: Path, cover_sec: float | None, out_dir: Path) -> Path:
    from media_utils import resolve_ffmpeg, resolve_ffprobe

    ff = resolve_ffmpeg()
    ffprobe = resolve_ffprobe()
    dur = 10.0
    try:
        probe = subprocess.run(
            [ffprobe, "-v", "error", "-show_entries", "format=duration", "-of", "default=noprint_wrappers=1:nokey=1", str(video_path)],
            capture_output=True,
            text=True,
            check=True,
        )
        dur = max(1.0, float(probe.stdout.strip()))
    except Exception:
        pass
    ts = max(0.2, min(dur - 0.2, float(cover_sec) if cover_sec is not None else dur * 0.12))
    out_dir.mkdir(parents=True, exist_ok=True)
    cover = out_dir / f"{video_path.stem}.cover.jpg"
    subprocess.run(
        [ff, "-hide_banner", "-v", "error", "-y", "-ss", f"{ts:.3f}", "-i", str(video_path), "-vframes", "1", "-q:v", "2", str(cover)],
        check=True,
    )
    if not cover.is_file() or cover.stat().st_size == 0:
        raise RuntimeError(f"Failed to extract cover frame at {ts:.2f}s")
    return cover


def _receipt_path(video_path: Path, platform: str, version: str) -> Path:
    return video_path.parent / ".publishes" / platform / f"{version}.json"


def _require_repo(repo: Path | None) -> Path:
    if repo is None:
        print("Error: CueStudio repository not found. Pass --repo or set CUESTUDIO_ROOT.", file=sys.stderr)
        raise SystemExit(1)
    _attach_repo(repo)
    return repo


def cmd_status(args: argparse.Namespace, repo: Path | None) -> int:
    root = _require_repo(repo)
    from bilibili_publish import bilibili_status
    import youtube_publish

    bili = bilibili_status(root / "output" / "hex2077", channel="ai")
    try:
        yt_cfg = youtube_publish.oauth_config()
        yt_oauth_configured = True
        yt_redirect = yt_cfg.redirect_uri
        yt_error = ""
    except Exception as exc:
        yt_oauth_configured = False
        yt_redirect = ""
        yt_error = str(exc)

    try:
        yt_state = youtube_publish.status()
    except Exception as exc:
        yt_state = {"connected": False, "error": str(exc)}

    out = {
        "cuestudio_root": str(root),
        "bilibili": {
            "ready": bool(bili.get("ready")),
            "binary": bili.get("binary"),
            "cookies": bili.get("cookies"),
            "hints": bili.get("hints"),
        },
        "youtube": {
            "oauth_configured": yt_oauth_configured,
            "redirect_uri": yt_redirect,
            "ready": bool(yt_oauth_configured and yt_state.get("connected")),
            "status": yt_state,
            "error": yt_error or None,
        },
    }
    print(json.dumps(out, ensure_ascii=False, indent=2))
    return 0


def cmd_bilibili_seasons(args: argparse.Namespace, repo: Path | None) -> int:
    _require_repo(repo)
    from bilibili_publish import list_biliup_seasons_structured

    res = list_biliup_seasons_structured()
    print(json.dumps(res, ensure_ascii=False, indent=2))
    return 0


def cmd_bilibili_upload(args: argparse.Namespace, repo: Path | None) -> int:
    _require_repo(repo)
    from bilibili_publish import (
        SHANGHAI_TZ,
        BilibiliPublishError,
        _add_to_season,
        build_biliup_command,
        format_chapters_block,
        format_upload_error,
        normalize_tags,
        parse_schedule_time,
        parse_upload_output,
        probe_upload_flags,
        resolve_biliup_bin,
        resolve_cookies_path,
        run_biliup_upload,
    )

    video_path = Path(args.video).expanduser().resolve()
    if not video_path.is_file() or video_path.stat().st_size == 0:
        raise FileNotFoundError(f"Video file not found or empty: {video_path}")

    version = _video_fingerprint(video_path)
    receipt_file = _receipt_path(video_path, "bilibili", version)
    if not args.dry_run and not args.force and receipt_file.is_file():
        existing = json.loads(receipt_file.read_text(encoding="utf-8"))
        print(json.dumps({"ok": True, "skipped_duplicate": True, "receipt": existing}, ensure_ascii=False, indent=2))
        return 0

    title = (args.title or "").strip()[:80].strip()
    if not title:
        raise ValueError("--title is required and must be non-empty.")

    desc = _load_desc(args.desc, args.desc_file)
    chapters = _load_chapters(args.chapters_from)
    if chapters and not args.no_chapters:
        block = format_chapters_block(chapters)
        if block and len((desc + "\n\n" + block).strip()) <= 2000:
            desc = (desc + "\n\n" + block).strip() if desc else block
    desc = desc[:2000].strip()

    tags = normalize_tags(args.tags, fallback=("AI", "视频"))
    cover_path: Path | None = None
    if args.cover:
        cand = Path(args.cover).expanduser().resolve()
        if not cand.is_file():
            raise FileNotFoundError(f"Cover file not found: {cand}")
        cover_path = cand
    elif args.auto_cover:
        cover_path = _extract_auto_cover(video_path, args.cover_sec, video_path.parent / ".publishes" / "covers")

    dtime: int | None = None
    if args.mode == "scheduled":
        if not args.schedule:
            raise ValueError("--schedule (e.g. '+5h' or '2026-12-24 18:00') is required when --mode scheduled.")
        dtime = parse_schedule_time(args.schedule)

    extra_fields_dict: dict[str, Any] = {}
    if args.extra_fields:
        parsed = json.loads(args.extra_fields)
        if not isinstance(parsed, dict):
            raise ValueError("--extra-fields must be a JSON object.")
        extra_fields_dict = parsed

    payload: dict[str, Any] = {
        "video_path": str(video_path),
        "cover_path": str(cover_path) if cover_path else "",
        "title": title,
        "desc": desc,
        "dynamic": (args.dynamic or "").strip()[:233],
        "tags": tags,
        "tid": int(args.tid),
        "tid_v2": int(args.tid_v2) if args.tid_v2 else None,
        "copyright": int(args.copyright),
        "source": (args.source or "").strip(),
        "publish_mode": args.mode,
        "dtime": dtime,
        "no_reprint": not bool(args.allow_reprint),
        "submit": args.submit,
        "line": args.line,
        "limit": int(args.limit),
        "section_id": int(args.section_id) if args.section_id else None,
        "extra_fields_dict": extra_fields_dict,
    }

    binary = resolve_biliup_bin()
    cookies_path = resolve_cookies_path()

    if args.dry_run:
        cmd_preview: list[str] | None = None
        if binary is not None:
            try:
                cmd_preview = build_biliup_command(
                    binary,
                    cookies_path,
                    payload,
                    supported_flags=probe_upload_flags(binary),
                )
            except BilibiliPublishError as exc:
                cmd_preview = [f"<warning: {exc}>"]
        print(
            json.dumps(
                {
                    "ok": True,
                    "dry_run": True,
                    "platform": "bilibili",
                    "render_version": version,
                    "biliup_installed": bool(binary),
                    "cookies_exists": cookies_path.is_file(),
                    "receipt_path": str(receipt_file),
                    "payload": payload,
                    "command_preview": cmd_preview,
                },
                ensure_ascii=False,
                indent=2,
            )
        )
        return 0

    if not binary:
        raise BilibiliPublishError("未安装 biliup，请先运行 ./studio bilibili install")
    if not cookies_path.is_file():
        raise BilibiliPublishError("尚未登录 B 站，请先运行 ./studio bilibili login")

    cmd = build_biliup_command(binary, cookies_path, payload, supported_flags=probe_upload_flags(binary))
    rc, lines, retries_done = run_biliup_upload(
        cmd,
        on_line=lambda line: print(f"  [biliup] {line}", flush=True),
        on_retry=lambda n, mx, delay, _msg: print(f"  [biliup] transient error, retry {n}/{mx} in {delay:.1f}s", flush=True),
    )
    if rc != 0:
        raise BilibiliPublishError(format_upload_error(lines, retries_done=retries_done))

    raw_out = "\n".join(lines)
    parsed = parse_upload_output(raw_out)
    aid_val = str(parsed.get("aid") or "").strip()
    if not aid_val:
        m_aid = re.search(r'"aid"\s*:\s*(?:Number\()?(\d+)', raw_out)
        if m_aid:
            aid_val = m_aid.group(1)
    season_ok = None
    season_err = ""
    if payload["section_id"] and (parsed.get("bvid") or aid_val):
        vid = parsed.get("bvid") or aid_val
        season_ok, season_err = _add_to_season(binary, cookies_path, payload["section_id"], vid)

    receipt = {
        "platform": "bilibili",
        "render_version": version,
        "video_path": str(video_path),
        "title": title,
        "publish_mode": args.mode,
        "dtime": dtime,
        "tid": payload["tid"],
        "tags": tags,
        "bvid": parsed.get("bvid") or "",
        "aid": aid_val,
        "url": parsed.get("url") or "",
        "season_added": season_ok,
        "season_error": season_err or None,
        "uploaded_at": datetime.now(SHANGHAI_TZ).isoformat(timespec="seconds"),
    }
    receipt_file.parent.mkdir(parents=True, exist_ok=True)
    receipt_file.write_text(json.dumps(receipt, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"ok": True, "receipt": receipt}, ensure_ascii=False, indent=2))
    return 0


def cmd_youtube_upload(args: argparse.Namespace, repo: Path | None) -> int:
    _require_repo(repo)
    import youtube_publish

    video_path = Path(args.video).expanduser().resolve()
    if not video_path.is_file() or video_path.stat().st_size == 0:
        raise FileNotFoundError(f"Video file not found or empty: {video_path}")

    version = _video_fingerprint(video_path)
    state_path = _receipt_path(video_path, "youtube", version)

    title = " ".join((args.title or "").split())[:100].rstrip()
    if not title:
        raise ValueError("--title is required and must be non-empty.")

    desc = _load_desc(args.desc, args.desc_file)
    chapters = _load_chapters(args.chapters_from)
    if chapters and not args.no_chapters:
        ch_lines = youtube_publish._chapter_lines(chapters)
        if ch_lines:
            block = "\n\nChapters:\n" + "\n".join(ch_lines)
            if len((desc + block).encode("utf-8")) <= 5000:
                desc = (desc + block).strip() if desc else block.strip()
    desc = desc.encode("utf-8")[:5000].decode("utf-8", errors="ignore").rstrip()

    raw_tags = re.split(r"[,，\n]+", args.tags or "")
    tags: list[str] = []
    seen: set[str] = set()
    budget = 0
    for rt in raw_tags:
        tag = " ".join(rt.strip().lstrip("#").split())
        cost = len(tag) + (2 if " " in tag else 0) + bool(tags)
        if tag and tag.casefold() not in seen and budget + cost <= 500:
            seen.add(tag.casefold())
            tags.append(tag)
            budget += cost

    cover_path: Path | None = None
    if args.cover:
        cand = Path(args.cover).expanduser().resolve()
        if not cand.is_file():
            raise FileNotFoundError(f"Cover file not found: {cand}")
        cover_path = cand
    elif args.auto_cover:
        cover_path = _extract_auto_cover(video_path, args.cover_sec, video_path.parent / ".publishes" / "covers")

    lang = (args.language or "zh").strip()
    snippet = {
        "title": title,
        "description": desc,
        "tags": tags,
        "categoryId": str(args.category_id),
        "defaultLanguage": lang,
        "defaultAudioLanguage": lang,
    }

    if args.dry_run:
        oauth_ok = False
        conn_ok = False
        auth_err = None
        try:
            cfg = youtube_publish.oauth_config()
            oauth_ok = True
            conn = youtube_publish.load_connection(cfg)
            conn_ok = bool(conn)
        except Exception as exc:
            auth_err = str(exc)
        print(
            json.dumps(
                {
                    "ok": True,
                    "dry_run": True,
                    "platform": "youtube",
                    "render_version": version,
                    "video_path": str(video_path),
                    "video_size_mb": round(video_path.stat().st_size / (1024 * 1024), 2),
                    "cover_path": str(cover_path) if cover_path else None,
                    "srt_sidecar": str(Path(args.srt).expanduser().resolve()) if args.srt else None,
                    "srt_note": "YouTube Data API v3 upload does not attach SRT directly; upload it in YouTube Studio." if args.srt else None,
                    "privacy_status": args.privacy,
                    "oauth_configured": oauth_ok,
                    "connected": conn_ok,
                    "auth_note": auth_err,
                    "state_path": str(state_path),
                    "snippet": snippet,
                },
                ensure_ascii=False,
                indent=2,
            )
        )
        return 0

    cfg = youtube_publish.oauth_config()
    conn = youtube_publish.load_connection(cfg)
    if not conn:
        raise youtube_publish.YouTubePublishError(
            "尚未连接 YouTube 账号，请先在 CueStudio 控制台完成 OAuth 授权。"
        )
    receipt = youtube_publish.publish_video_file(
        video_path=video_path,
        cover_path=cover_path,
        state_path=state_path,
        edition=video_path.stem,
        render_version=version,
        snippet=snippet,
        connection_id=str(conn["id"]),
        privacy_status=args.privacy,
        target_label="youtube",
        on_log=lambda msg: print(f"  {msg}", flush=True),
    )
    vid = str(receipt.get("video_id") or "").strip()
    if vid and not receipt.get("watch_url"):
        receipt["watch_url"] = f"https://www.youtube.com/watch?v={vid}"
    print(
        json.dumps(
            {
                "ok": True,
                "receipt": receipt,
                "srt_note": f"请前往 YouTube Studio 手动上传字幕：{args.srt}" if args.srt else None,
            },
            ensure_ascii=False,
            indent=2,
        )
    )
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="Standalone Bilibili / YouTube publisher bridge reusing CueStudio.")
    p.add_argument("--repo", help="Path to CueStudio repository root (or set CUESTUDIO_ROOT).")
    sub = p.add_subparsers(dest="cmd", required=True)

    s_st = sub.add_parser("status", help="Inspect Bilibili and YouTube auth/readiness status.")
    s_st.add_argument("--repo", dest="repo_sub", help=argparse.SUPPRESS)

    s_se = sub.add_parser("bilibili-seasons", help="List Bilibili collections/seasons for --section-id.")
    s_se.add_argument("--repo", dest="repo_sub", help=argparse.SUPPRESS)

    s_bi = sub.add_parser("bilibili-upload", help="Upload or dry-run preview a local MP4 to Bilibili.")
    s_bi.add_argument("--video", required=True)
    s_bi.add_argument("--title", required=True)
    s_bi.add_argument("--desc", default="")
    s_bi.add_argument("--desc-file")
    s_bi.add_argument("--tags", default="")
    s_bi.add_argument("--cover")
    s_bi.add_argument("--auto-cover", action="store_true", help="Extract a JPG cover frame automatically.")
    s_bi.add_argument("--cover-sec", type=float)
    s_bi.add_argument("--tid", type=int, default=231, help="Bilibili partition ID (e.g. 201 Science, 231 Tech).")
    s_bi.add_argument("--tid-v2", type=int)
    s_bi.add_argument("--copyright", type=int, choices=[1, 2], default=1)
    s_bi.add_argument("--source", default="")
    s_bi.add_argument("--dynamic", default="")
    s_bi.add_argument("--mode", choices=["only_self", "scheduled", "public"], default="only_self")
    s_bi.add_argument("--schedule", help="Required for --mode scheduled, e.g. '+5h'.")
    s_bi.add_argument("--allow-reprint", action="store_true")
    s_bi.add_argument("--submit", choices=["web", "app", "b-cut-android"], default="web")
    s_bi.add_argument("--line", default="auto")
    s_bi.add_argument("--limit", type=int, default=3)
    s_bi.add_argument("--section-id", type=int)
    s_bi.add_argument("--extra-fields", default="")
    s_bi.add_argument("--chapters-from", help="Path to timeline.json or [{start, title}] JSON.")
    s_bi.add_argument("--no-chapters", action="store_true")
    s_bi.add_argument("--force", action="store_true", help="Bypass duplicate upload receipt guard.")
    s_bi.add_argument("--dry-run", action="store_true")
    s_bi.add_argument("--repo", dest="repo_sub", help=argparse.SUPPRESS)

    s_yt = sub.add_parser("youtube-upload", help="Upload or dry-run preview a local MP4 to YouTube.")
    s_yt.add_argument("--video", required=True)
    s_yt.add_argument("--title", required=True)
    s_yt.add_argument("--desc", default="")
    s_yt.add_argument("--desc-file")
    s_yt.add_argument("--tags", default="")
    s_yt.add_argument("--cover")
    s_yt.add_argument("--auto-cover", action="store_true")
    s_yt.add_argument("--cover-sec", type=float)
    s_yt.add_argument("--category-id", default="28", help="YouTube category ID (28=Science & Tech, 25=News).")
    s_yt.add_argument("--language", default="zh", help="Default metadata/audio language (e.g. zh, en).")
    s_yt.add_argument("--privacy", choices=["private", "unlisted", "public"], default="private")
    s_yt.add_argument("--chapters-from", help="Path to timeline.json or [{start, title}] JSON.")
    s_yt.add_argument("--no-chapters", action="store_true")
    s_yt.add_argument("--srt", help="Optional SRT sidecar path (noted for manual Studio upload).")
    s_yt.add_argument("--dry-run", action="store_true")
    s_yt.add_argument("--repo", dest="repo_sub", help=argparse.SUPPRESS)

    return p


def main() -> int:
    raw_repo = _extract_repo_arg(sys.argv[1:])
    repo = find_cuestudio_root(raw_repo)
    _maybe_reexec_venv(repo)

    args = build_parser().parse_args()
    final_repo = find_cuestudio_root(getattr(args, "repo_sub", None) or args.repo)
    if args.cmd == "status":
        return cmd_status(args, final_repo)
    if args.cmd == "bilibili-seasons":
        return cmd_bilibili_seasons(args, final_repo)
    if args.cmd == "bilibili-upload":
        return cmd_bilibili_upload(args, final_repo)
    if args.cmd == "youtube-upload":
        return cmd_youtube_upload(args, final_repo)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
