#!/usr/bin/env python3
"""Standalone Bilibili / YouTube publisher CLI powered directly by cuestudio-sdk."""

from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import os
import re
import subprocess
import sys
from datetime import datetime
from pathlib import Path
from typing import Any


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

from cuestudio_sdk.media import resolve_ffmpeg, resolve_ffprobe  # noqa: E402
from cuestudio_sdk.paths import load_sdk_env, sdk_cache_dir, sdk_config_dir, sdk_env_file  # noqa: E402
from cuestudio_sdk.publishing import bilibili as bili_sdk  # noqa: E402
from cuestudio_sdk.publishing import youtube as yt_sdk  # noqa: E402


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
        return [
            {"start": float(item.get("start") or 0.0), "title": str(item["title"]).strip()}
            for item in data
            if isinstance(item, dict) and item.get("title")
        ]
    if isinstance(data, dict):
        fps = float(data.get("fps") or 30.0) or 30.0
        if isinstance(data.get("chapters"), list) and data["chapters"]:
            out = []
            for ch in data["chapters"]:
                if not isinstance(ch, dict) or not ch.get("title"):
                    continue
                start = float(ch.get("start") or 0.0) if "start" in ch else float(ch.get("start_frame") or 0.0) / fps
                out.append({"start": max(0.0, start), "title": str(ch["title"]).strip()})
            return out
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
                out.append({"start": max(0.0, float(ln.get("start_sec") or 0.0)), "title": sc})
            return out
    return []


def _extract_auto_cover(video_path: Path, cover_sec: float | None, out_dir: Path) -> Path:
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
    return cover


def _receipt_path(video_path: Path, platform: str, version: str) -> Path:
    return video_path.parent / ".publishes" / platform / f"{version}.json"


def cmd_status(_args: argparse.Namespace) -> int:
    load_sdk_env()
    bili = bili_sdk.bilibili_status(sdk_cache_dir(), channel="ai")
    try:
        yt_cfg = yt_sdk.oauth_config()
        yt_oauth_configured = True
        yt_redirect = yt_cfg.redirect_uri
        yt_error = ""
    except Exception as exc:
        yt_oauth_configured = False
        yt_redirect = ""
        yt_error = str(exc)

    try:
        yt_state = yt_sdk.status()
    except Exception as exc:
        yt_state = {"connected": False, "error": str(exc)}

    out = {
        "sdk_mode": "standalone",
        "config_dir": str(sdk_config_dir()),
        "cache_dir": str(sdk_cache_dir()),
        "env_file": str(sdk_env_file()),
        "bilibili": {
            "ready": bool(bili.get("ready")),
            "binary": bili.get("binary"),
            "cookies": bili.get("cookies"),
            "hints": {
                "install": "python3 publish_bridge.py bilibili-install",
                "login": "python3 publish_bridge.py bilibili-login",
                "seasons": "python3 publish_bridge.py bilibili-seasons",
            },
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


def cmd_bilibili_install(_args: argparse.Namespace) -> int:
    load_sdk_env()
    path = bili_sdk.install_biliup()
    print(json.dumps({"ok": True, "binary": str(path)}, ensure_ascii=False, indent=2))
    return 0


def cmd_bilibili_login(_args: argparse.Namespace) -> int:
    load_sdk_env()
    binary = bili_sdk.resolve_biliup_bin()
    if not binary:
        raise bili_sdk.BilibiliPublishError("未安装 biliup，请先运行 bilibili-install")
    cookies = bili_sdk.resolve_cookies_path()
    cookies.parent.mkdir(parents=True, exist_ok=True)
    proc = subprocess.run([str(binary), "-u", str(cookies), "login"], check=False)
    return int(proc.returncode)


def cmd_bilibili_seasons(_args: argparse.Namespace) -> int:
    load_sdk_env()
    res = bili_sdk.list_biliup_seasons_structured()
    print(json.dumps(res, ensure_ascii=False, indent=2))
    return 0


def cmd_bilibili_upload(args: argparse.Namespace) -> int:
    load_sdk_env()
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
        block = bili_sdk.format_chapters_block(chapters)
        if block and len((desc + "\n\n" + block).strip()) <= 2000:
            desc = (desc + "\n\n" + block).strip() if desc else block
    desc = desc[:2000].strip()

    tags = bili_sdk.normalize_tags(args.tags, fallback=("AI", "视频"))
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
            raise ValueError("--schedule is required when --mode scheduled.")
        dtime = bili_sdk.parse_schedule_time(args.schedule)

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

    binary = bili_sdk.resolve_biliup_bin()
    cookies_path = bili_sdk.resolve_cookies_path()

    if args.dry_run:
        cmd_preview: list[str] | None = None
        if binary is not None:
            try:
                cmd_preview = bili_sdk.build_biliup_command(
                    binary, cookies_path, payload, supported_flags=bili_sdk.probe_upload_flags(binary)
                )
            except bili_sdk.BilibiliPublishError as exc:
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
        raise bili_sdk.BilibiliPublishError("未安装 biliup，请先运行 bilibili-install")
    if not cookies_path.is_file():
        raise bili_sdk.BilibiliPublishError("尚未登录 B 站，请先运行 bilibili-login")

    cmd = bili_sdk.build_biliup_command(
        binary, cookies_path, payload, supported_flags=bili_sdk.probe_upload_flags(binary)
    )
    rc, lines, retries_done = bili_sdk.run_biliup_upload(
        cmd,
        on_line=lambda line: print(f"  [biliup] {line}", flush=True),
        on_retry=lambda n, mx, delay, _msg: print(f"  [biliup] transient error, retry {n}/{mx} in {delay:.1f}s", flush=True),
    )
    if rc != 0:
        raise bili_sdk.BilibiliPublishError(bili_sdk.format_upload_error(lines, retries_done=retries_done))

    parsed_ids = bili_sdk.parse_upload_output("\n".join(lines))
    season_ok = None
    season_err = ""
    if payload["section_id"] and (parsed_ids.get("bvid") or parsed_ids.get("aid")):
        vid = parsed_ids.get("bvid") or f"av{parsed_ids['aid']}"
        season_ok, season_err = bili_sdk._add_to_season(binary, cookies_path, payload["section_id"], vid)

    receipt = {
        "platform": "bilibili",
        "render_version": version,
        "video_path": str(video_path),
        "title": title,
        "publish_mode": args.mode,
        "dtime": dtime,
        "tid": payload["tid"],
        "tags": tags,
        "bvid": parsed_ids.get("bvid") or "",
        "aid": parsed_ids.get("aid") or "",
        "url": parsed_ids.get("url") or "",
        "season_added": season_ok,
        "season_error": season_err or None,
        "uploaded_at": datetime.now(bili_sdk.SHANGHAI_TZ).isoformat(timespec="seconds"),
    }
    receipt_file.parent.mkdir(parents=True, exist_ok=True)
    receipt_file.write_text(json.dumps(receipt, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"ok": True, "receipt": receipt}, ensure_ascii=False, indent=2))
    return 0


def cmd_youtube_upload(args: argparse.Namespace) -> int:
    load_sdk_env()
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
        ch_lines = yt_sdk._chapter_lines(chapters)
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
            cfg = yt_sdk.oauth_config()
            oauth_ok = True
            conn = yt_sdk.load_connection(cfg)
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

    cfg = yt_sdk.oauth_config()
    conn = yt_sdk.load_connection(cfg)
    if not conn:
        raise yt_sdk.YouTubePublishError("尚未连接 YouTube 账号，请先配置 OAuth 凭据并完成授权。")
    receipt = yt_sdk.publish_video_file(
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
    p = argparse.ArgumentParser(description="Standalone Bilibili / YouTube publisher CLI backed by cuestudio-sdk.")
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("status", help="Inspect Bilibili and YouTube auth/readiness status.")
    sub.add_parser("bilibili-install", help="Install biliup binary into standalone SDK data dir.")
    sub.add_parser("bilibili-login", help="Run interactive biliup login (QR/terminal).")
    sub.add_parser("bilibili-seasons", help="List Bilibili collections/seasons for --section-id.")

    s_bi = sub.add_parser("bilibili-upload", help="Upload or dry-run preview a local MP4 to Bilibili.")
    s_bi.add_argument("--video", required=True)
    s_bi.add_argument("--title", required=True)
    s_bi.add_argument("--desc", default="")
    s_bi.add_argument("--desc-file")
    s_bi.add_argument("--tags", default="")
    s_bi.add_argument("--cover")
    s_bi.add_argument("--auto-cover", action="store_true")
    s_bi.add_argument("--cover-sec", type=float)
    s_bi.add_argument("--tid", type=int, default=231)
    s_bi.add_argument("--tid-v2", type=int)
    s_bi.add_argument("--copyright", type=int, choices=[1, 2], default=1)
    s_bi.add_argument("--source", default="")
    s_bi.add_argument("--dynamic", default="")
    s_bi.add_argument("--mode", choices=["only_self", "scheduled", "public"], default="only_self")
    s_bi.add_argument("--schedule")
    s_bi.add_argument("--allow-reprint", action="store_true")
    s_bi.add_argument("--submit", choices=["web", "app", "b-cut-android"], default="web")
    s_bi.add_argument("--line", default="auto")
    s_bi.add_argument("--limit", type=int, default=3)
    s_bi.add_argument("--section-id", type=int)
    s_bi.add_argument("--extra-fields", default="")
    s_bi.add_argument("--chapters-from")
    s_bi.add_argument("--no-chapters", action="store_true")
    s_bi.add_argument("--force", action="store_true")
    s_bi.add_argument("--dry-run", action="store_true")

    s_yt = sub.add_parser("youtube-upload", help="Upload or dry-run preview a local MP4 to YouTube.")
    s_yt.add_argument("--video", required=True)
    s_yt.add_argument("--title", required=True)
    s_yt.add_argument("--desc", default="")
    s_yt.add_argument("--desc-file")
    s_yt.add_argument("--tags", default="")
    s_yt.add_argument("--cover")
    s_yt.add_argument("--auto-cover", action="store_true")
    s_yt.add_argument("--cover-sec", type=float)
    s_yt.add_argument("--category-id", default="28")
    s_yt.add_argument("--language", default="zh")
    s_yt.add_argument("--privacy", choices=["private", "unlisted", "public"], default="private")
    s_yt.add_argument("--chapters-from")
    s_yt.add_argument("--no-chapters", action="store_true")
    s_yt.add_argument("--srt")
    s_yt.add_argument("--dry-run", action="store_true")
    return p


def main() -> int:
    args = build_parser().parse_args()
    if args.cmd == "status":
        return cmd_status(args)
    if args.cmd == "bilibili-install":
        return cmd_bilibili_install(args)
    if args.cmd == "bilibili-login":
        return cmd_bilibili_login(args)
    if args.cmd == "bilibili-seasons":
        return cmd_bilibili_seasons(args)
    if args.cmd == "bilibili-upload":
        return cmd_bilibili_upload(args)
    if args.cmd == "youtube-upload":
        return cmd_youtube_upload(args)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
