"""Standalone unit tests for cuestudio-sdk (zero CueStudio repository dependency)."""

from __future__ import annotations

import numpy as np

from cuestudio_sdk.alignment import (
    build_char_alignment,
    compute_voice_rms_envelope,
    resolve_cue_time,
)
from cuestudio_sdk.audio_utils import (
    display_caption,
    normalized,
    parse_loudness_stderr,
    phrases,
)
from cuestudio_sdk.media import SubtitleCue, write_srt_file
from cuestudio_sdk.media_search import is_safe_http_url, validate_public_http_url
from cuestudio_sdk.pronunciation import resolve_spoken_text
from cuestudio_sdk.publishing.bilibili import (
    format_chapters_block,
    normalize_tags,
    parse_upload_output,
)
from cuestudio_sdk.security import sanitize_text
from cuestudio_sdk.sfx import SUPPORTED_SFX, get_sfx, mix_audio_track


def test_pronunciation_and_glossary() -> None:
    spoken, src = resolve_spoken_text(
        "升级至 v0.4.0，性能提升 12.5%。",
        None,
        {"v0.4.0": "零点四点零"},
    )
    assert src == "auto"
    assert "零点四点零" in spoken
    assert "百分之十二点五" in spoken


def test_alignment_and_captions() -> None:
    text = "先看三大王牌新功能！第一，侧边栏上线会话全文搜索。"
    parts = phrases(text, lang="zh")
    assert len(parts) >= 2
    assert display_caption("你好。", lang="zh") == "你好"
    offsets, spans = build_char_alignment(text, [("会话全文搜索", 1.2, 2.0)])
    t, _ = resolve_cue_time("会话全文搜索", text, offsets, spans, 3.0)
    assert abs(t - 1.2) < 1e-6


def test_sfx_and_mixer() -> None:
    assert "whoosh" in SUPPORTED_SFX
    clip = get_sfx("page_turn", 24000)
    assert clip.ndim == 1 and len(clip) > 100
    voice = np.zeros(24000, dtype=np.float32)
    voice[2000:10000] = 0.1
    mixed = mix_audio_track(voice, 24000, [(0, "whoosh", 0.4)], bgm_enabled=True, bgm_gain=0.1, stereo=True)
    assert mixed.shape == (24000, 2)
    rms = compute_voice_rms_envelope(voice, 24000, 30, 30)
    assert len(rms) == 30


def test_media_and_security() -> None:
    assert is_safe_http_url("https://arxiv.org/abs/2401.00001")
    assert not is_safe_http_url("http://127.0.0.1:8080/secret")
    assert validate_public_http_url("example.com/a") == "https://example.com/a"
    redacted = sanitize_text("Authorization: Bearer sk-1234567890abcdef token=xyz98765")
    assert "1234567890abcdef" not in redacted
    assert "xyz98765" not in redacted


def test_srt_and_loudness_parser(tmp_path) -> None:
    srt = tmp_path / "test.srt"
    write_srt_file([SubtitleCue(1, 0.0, 1.5, ["第一句"])], srt)
    content = srt.read_text(encoding="utf-8")
    assert "00:00:00,000 --> 00:00:01,500" in content
    lu, tp = parse_loudness_stderr("Summary:\n  Integrated loudness:\n    I: -13.2 LUFS\n  True peak:\n    Peak: -1.1 dBFS")
    assert lu == -13.2 and tp == -1.1


def test_bilibili_helpers() -> None:
    assert normalize_tags("AI, DeepSeek, AI, 开源") == ["AI", "DeepSeek", "开源"]
    parsed = parse_upload_output('ResponseData { code: 0, data: Some(Object {"aid": Number(117856167526454), "bvid": String("BV1UY2LzZEyX")}) }')
    assert parsed["bvid"] == "BV1UY2LzZEyX"
    assert parsed["aid"] == "117856167526454"
    block = format_chapters_block([{"start": 0, "title": "开场"}, {"start": 12.4, "title": "正文"}])
    assert "00:00 开场" in block and "00:12 正文" in block
    assert normalized("v0.4.0-rc.1") == "v040rc1"
