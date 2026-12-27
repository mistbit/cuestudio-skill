"""Pure HTTP free media & arXiv search utilities (no Playwright or Remotion required)."""

from __future__ import annotations

import html
import ipaddress
import os
import re
import uuid
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import Any, Literal
from urllib.parse import quote, urlparse

import httpx

_USER_AGENT = "CueStudioSDK/0.2 (+https://github.com/mistbit/cuestudio-skill)"
_BLOCKED_HOSTS = frozenset(
    {
        "localhost",
        "metadata.google.internal",
        "metadata",
        "kubernetes.default",
        "kubernetes.default.svc",
    }
)
_HTML_TAG_RE = re.compile(r"<[^>]+>")


def is_safe_http_url(raw: str) -> bool:
    """Return True if `raw` is a public http/https URL (rejecting loopback/private/link-local hosts)."""
    text = (raw or "").strip()
    if not text or len(text) > 2048:
        return False
    parsed = urlparse(text)
    if parsed.scheme.lower() not in ("http", "https"):
        return False
    host = (parsed.hostname or "").strip().lower()
    if not host or host in _BLOCKED_HOSTS:
        return False
    if host.endswith(".local") or host.endswith(".internal"):
        return False
    try:
        ip = ipaddress.ip_address(host.strip("[]"))
        if (
            ip.is_private
            or ip.is_loopback
            or ip.is_link_local
            or ip.is_reserved
            or ip.is_multicast
            or ip.is_unspecified
        ):
            return False
    except ValueError:
        pass
    return True


def validate_public_http_url(raw: str) -> str:
    """Validate and normalize a public http/https URL."""
    text = (raw or "").strip()
    if text and not re.match(r"^[a-zA-Z][a-zA-Z0-9+.-]*://", text):
        text = f"https://{text}"
    if not is_safe_http_url(text):
        raise ValueError("请输入合法的公网 http/https 网址（禁止访问本机或内网地址）。")
    return text


def strip_html(text: str) -> str:
    return re.sub(r"\s+", " ", html.unescape(_HTML_TAG_RE.sub("", text or ""))).strip()


def media_provider_status() -> list[dict[str, Any]]:
    """Return availability status of external media search providers."""
    return [
        {
            "id": "openverse",
            "label": "Openverse",
            "kind": "image",
            "requires_key": False,
            "configured": True,
            "note": "免 Key · CC 开源图片库",
        },
        {
            "id": "wikimedia",
            "label": "Wikimedia Commons",
            "kind": "both",
            "requires_key": False,
            "configured": True,
            "note": "免 Key · 维基共享高清图文与开源视频",
        },
        {
            "id": "nasa",
            "label": "NASA 影像库",
            "kind": "video",
            "requires_key": False,
            "configured": True,
            "note": "免 Key · 公共领域超算模拟、航天与科研高清视频",
        },
        {
            "id": "archive",
            "label": "Internet Archive",
            "kind": "video",
            "requires_key": False,
            "configured": True,
            "note": "免 Key · 计算机史与公开学术视频归档",
        },
        {
            "id": "pexels",
            "label": "Pexels",
            "kind": "both",
            "requires_key": True,
            "configured": bool(os.getenv("PEXELS_API_KEY", "").strip()),
            "note": "照片与 1080p 视频片段（需配置 PEXELS_API_KEY）",
        },
        {
            "id": "pixabay",
            "label": "Pixabay",
            "kind": "both",
            "requires_key": True,
            "configured": bool(os.getenv("PIXABAY_API_KEY", "").strip()),
            "note": "照片、插画与视频片段（需配置 PIXABAY_API_KEY）",
        },
    ]


def search_arxiv_papers(query: str, *, limit: int = 3) -> list[dict[str, Any]]:
    """Query arXiv public Atom API and prefer entries that expose an HTML full-text page."""
    clean_q = (query or "").strip()
    if not clean_q:
        return []
    per = max(1, min(int(limit), 5))
    with httpx.Client(timeout=12.0, follow_redirects=True, headers={"User-Agent": _USER_AGENT}) as client:
        resp = client.get(
            "https://export.arxiv.org/api/query",
            params={"search_query": f"all:{clean_q}", "start": 0, "max_results": per},
        )
        resp.raise_for_status()
        root = ET.fromstring(resp.text)

        ns = {"atom": "http://www.w3.org/2005/Atom"}
        papers: list[dict[str, Any]] = []
        for entry in root.findall("atom:entry", ns)[:per]:
            raw_id = (entry.findtext("atom:id", "", ns) or "").strip()
            m = re.search(r"arxiv\.org/abs/([A-Za-z0-9.\-]+)", raw_id)
            if not m:
                continue
            arxiv_id = m.group(1)
            title = re.sub(r"\s+", " ", (entry.findtext("atom:title", "", ns) or "").strip())
            summary = re.sub(r"\s+", " ", (entry.findtext("atom:summary", "", ns) or "").strip())[:320]
            html_cand = f"https://arxiv.org/html/{arxiv_id}"
            abs_url = f"https://arxiv.org/abs/{arxiv_id}"
            has_html = False
            try:
                chk = client.head(html_cand, timeout=6.0)
                has_html = chk.status_code == 200
            except Exception:
                has_html = False
            papers.append(
                {
                    "arxiv_id": arxiv_id,
                    "title": title,
                    "summary": summary,
                    "url": html_cand if has_html else abs_url,
                    "abs_url": abs_url,
                    "has_html": has_html,
                }
            )
    papers.sort(key=lambda p: bool(p["has_html"]), reverse=True)
    return papers


def _search_openverse(query: str, limit: int) -> list[dict[str, Any]]:
    with httpx.Client(timeout=15.0, follow_redirects=True, headers={"User-Agent": _USER_AGENT}) as client:
        resp = client.get(
            "https://api.openverse.org/v1/images/",
            params={"q": query, "page_size": max(1, min(limit, 20)), "mature": "false"},
        )
        resp.raise_for_status()
        payload = resp.json()

    results: list[dict[str, Any]] = []
    for item in payload.get("results") or []:
        if not isinstance(item, dict):
            continue
        dl_url = str(item.get("url") or "").strip()
        if not is_safe_http_url(dl_url):
            continue
        thumb = str(item.get("thumbnail") or dl_url).strip()
        creator = str(item.get("creator") or "").strip()
        lic = str(item.get("license") or "CC").upper()
        lic_ver = str(item.get("license_version") or "").strip()
        lic_label = f"{lic} {lic_ver}".strip() if lic else "Open License"
        results.append(
            {
                "id": f"openverse:{item.get('id') or uuid.uuid4().hex[:8]}",
                "source": "openverse",
                "kind": "image",
                "title": str(item.get("title") or query).strip()[:120] or query,
                "thumb_url": thumb if is_safe_http_url(thumb) else dl_url,
                "download_url": dl_url,
                "page_url": str(item.get("foreign_landing_url") or dl_url).strip(),
                "author": creator,
                "license": lic_label,
                "attribution": (
                    f"Openverse · {creator} ({lic_label})" if creator else f"Openverse ({lic_label})"
                ),
                "width": int(item.get("width") or 0),
                "height": int(item.get("height") or 0),
                "duration_sec": 0.0,
            }
        )
    return results


def _query_wikimedia_raw(gsrsearch: str, limit: int) -> dict[str, Any]:
    with httpx.Client(timeout=15.0, follow_redirects=True, headers={"User-Agent": _USER_AGENT}) as client:
        resp = client.get(
            "https://commons.wikimedia.org/w/api.php",
            params={
                "action": "query",
                "generator": "search",
                "gsrsearch": gsrsearch,
                "gsrnamespace": 6,
                "gsrlimit": max(1, min(limit, 20)),
                "prop": "imageinfo",
                "iiprop": "url|size|mime|extmetadata",
                "iiurlwidth": 640,
                "format": "json",
            },
        )
        resp.raise_for_status()
        payload = resp.json()
    return ((payload.get("query") or {}).get("pages") or {}) if isinstance(payload, dict) else {}


def _search_wikimedia(query: str, kind: Literal["all", "image", "video"], limit: int) -> list[dict[str, Any]]:
    results: list[dict[str, Any]] = []
    if kind in ("all", "image"):
        img_limit = limit if kind == "image" else max(2, limit // 2)
        pages = _query_wikimedia_raw(query, img_limit)
        for page_id, page in pages.items():
            if not isinstance(page, dict):
                continue
            infos = page.get("imageinfo") or []
            if not infos or not isinstance(infos[0], dict):
                continue
            info = infos[0]
            mime = str(info.get("mime") or "").lower()
            if mime not in ("image/jpeg", "image/png", "image/webp"):
                continue
            dl_url = str(info.get("url") or "").strip()
            if not is_safe_http_url(dl_url):
                continue
            thumb = str(info.get("thumburl") or dl_url).strip()
            meta = info.get("extmetadata") or {}
            artist = strip_html(str((meta.get("Artist") or {}).get("value") or ""))[:60]
            lic = strip_html(str((meta.get("LicenseShortName") or {}).get("value") or "")) or "Commons"
            raw_title = str(page.get("title") or "").replace("File:", "").rsplit(".", 1)[0]
            results.append(
                {
                    "id": f"wikimedia:img:{page_id}",
                    "source": "wikimedia",
                    "kind": "image",
                    "title": raw_title[:120] or query,
                    "thumb_url": thumb if is_safe_http_url(thumb) else dl_url,
                    "download_url": dl_url,
                    "page_url": str(info.get("descriptionurl") or dl_url).strip(),
                    "author": artist,
                    "license": lic,
                    "attribution": f"Wikimedia Commons · {artist or lic}",
                    "width": int(info.get("width") or 0),
                    "height": int(info.get("height") or 0),
                    "duration_sec": 0.0,
                }
            )

    if kind in ("all", "video"):
        vid_limit = limit if kind == "video" else max(2, limit // 2)
        pages = _query_wikimedia_raw(f"filetype:video {query}", vid_limit)
        for page_id, page in pages.items():
            if not isinstance(page, dict):
                continue
            infos = page.get("imageinfo") or []
            if not infos or not isinstance(infos[0], dict):
                continue
            info = infos[0]
            mime = str(info.get("mime") or "").lower()
            if not mime.startswith("video/"):
                continue
            dl_url = str(info.get("url") or "").strip()
            if not is_safe_http_url(dl_url):
                continue
            thumb = str(info.get("thumburl") or "").strip()
            meta = info.get("extmetadata") or {}
            artist = strip_html(str((meta.get("Artist") or {}).get("value") or ""))[:60]
            lic = strip_html(str((meta.get("LicenseShortName") or {}).get("value") or "")) or "Commons"
            raw_title = str(page.get("title") or "").replace("File:", "").rsplit(".", 1)[0]
            try:
                dur = round(float(info.get("duration") or 0.0), 1)
            except (TypeError, ValueError):
                dur = 0.0
            results.append(
                {
                    "id": f"wikimedia:vid:{page_id}",
                    "source": "wikimedia",
                    "kind": "video",
                    "title": raw_title[:120] or query,
                    "thumb_url": thumb if is_safe_http_url(thumb) else "",
                    "download_url": dl_url,
                    "page_url": str(info.get("descriptionurl") or dl_url).strip(),
                    "author": artist,
                    "license": lic,
                    "attribution": f"Wikimedia Video · {artist or lic}",
                    "width": int(info.get("width") or 0),
                    "height": int(info.get("height") or 0),
                    "duration_sec": dur,
                }
            )
    return results


def _search_nasa(query: str, limit: int) -> list[dict[str, Any]]:
    per = max(2, min(limit, 8))
    with httpx.Client(timeout=15.0, follow_redirects=True, headers={"User-Agent": _USER_AGENT}) as client:
        resp = client.get(
            "https://images-api.nasa.gov/search",
            params={"q": query, "media_type": "video", "page_size": per},
        )
        resp.raise_for_status()
        raw_items = ((resp.json().get("collection") or {}).get("items") or [])[: min(per, 6)]

        def _hydrate(raw_it: dict[str, Any]) -> dict[str, Any] | None:
            data0 = (raw_it.get("data") or [{}])[0] if isinstance(raw_it.get("data"), list) else {}
            nasa_id = str(data0.get("nasa_id") or "").strip()
            col_href = str(raw_it.get("href") or "").strip()
            if not nasa_id or not is_safe_http_url(col_href):
                return None
            col_resp = client.get(col_href, timeout=10.0)
            col_resp.raise_for_status()
            assets = col_resp.json()
            if not isinstance(assets, list):
                return None
            mp4s = [
                re.sub(r"^http://", "https://", str(u).strip(), flags=re.IGNORECASE)
                for u in assets
                if isinstance(u, str) and str(u).strip().lower().endswith(".mp4")
            ]
            if not mp4s:
                return None
            dl_url = ""
            for suffix in ("~medium.mp4", "~large.mp4", "~small.mp4", "~orig.mp4"):
                match = next((u for u in mp4s if u.lower().endswith(suffix)), "")
                if match:
                    dl_url = match
                    break
            dl_url = dl_url or mp4s[0]
            if not is_safe_http_url(dl_url):
                return None
            links = raw_it.get("links") or []
            thumb = ""
            for lk in links:
                if isinstance(lk, dict) and lk.get("render") == "image":
                    thumb = str(lk.get("href") or "").strip()
                    break
            center = str(data0.get("center") or "NASA").strip()
            title = str(data0.get("title") or nasa_id).strip()[:120]
            return {
                "id": f"nasa:{nasa_id}",
                "source": "nasa",
                "kind": "video",
                "title": title,
                "thumb_url": thumb if is_safe_http_url(thumb) else "",
                "download_url": dl_url,
                "page_url": f"https://images.nasa.gov/details/{nasa_id}",
                "author": center,
                "license": "Public Domain (NASA)",
                "attribution": f"NASA · {center}",
                "width": 1280,
                "height": 720,
                "duration_sec": 0.0,
            }

        results: list[dict[str, Any]] = []
        with ThreadPoolExecutor(max_workers=4) as pool:
            for item in pool.map(_hydrate, [it for it in raw_items if isinstance(it, dict)]):
                if item is not None:
                    results.append(item)
        return results


def _search_internet_archive(query: str, limit: int) -> list[dict[str, Any]]:
    per = max(2, min(limit, 8))
    with httpx.Client(timeout=15.0, follow_redirects=True, headers={"User-Agent": _USER_AGENT}) as client:
        resp = client.get(
            "https://archive.org/advancedsearch.php",
            params={
                "q": f"mediatype:movies AND format:MPEG4 AND ({query})",
                "fl[]": ["identifier", "title", "creator", "licenseurl", "runtime"],
                "sort[]": "downloads desc",
                "rows": per,
                "output": "json",
            },
        )
        resp.raise_for_status()
        docs = ((resp.json().get("response") or {}).get("docs") or [])[: min(per, 6)]

        def _hydrate(doc: dict[str, Any]) -> dict[str, Any] | None:
            ident = str(doc.get("identifier") or "").strip()
            if not ident:
                return None
            meta_resp = client.get(f"https://archive.org/metadata/{ident}/files", timeout=10.0)
            meta_resp.raise_for_status()
            files = meta_resp.json().get("result") or []
            mp4s = [
                f
                for f in files
                if isinstance(f, dict)
                and str(f.get("name") or "").lower().endswith(".mp4")
                and not str(f.get("name") or "").lower().endswith("_512kb.mp4")
                and int(f.get("size") or 0) <= 150_000_000
            ]
            if not mp4s:
                mp4s = [
                    f
                    for f in files
                    if isinstance(f, dict) and str(f.get("name") or "").lower().endswith(".mp4")
                ]
            if not mp4s:
                return None
            best = max(
                mp4s,
                key=lambda f: (
                    int(f.get("height") or 0) if int(f.get("height") or 0) <= 1080 else 720,
                    -int(f.get("size") or 0),
                ),
            )
            fname = str(best.get("name") or "").lstrip("/")
            dl_url = f"https://archive.org/download/{ident}/{quote(fname)}"
            if not is_safe_http_url(dl_url):
                return None
            creator = doc.get("creator")
            if isinstance(creator, list):
                creator = creator[0] if creator else ""
            creator_str = str(creator or "").strip()[:60]
            try:
                dur = round(float(best.get("length") or 0.0), 1)
            except (TypeError, ValueError):
                dur = 0.0
            title_val = doc.get("title")
            if isinstance(title_val, list):
                title_val = title_val[0] if title_val else ident
            return {
                "id": f"archive:{ident}",
                "source": "archive",
                "kind": "video",
                "title": str(title_val or ident).strip()[:120],
                "thumb_url": f"https://archive.org/services/img/{ident}",
                "download_url": dl_url,
                "page_url": f"https://archive.org/details/{ident}",
                "author": creator_str,
                "license": "Internet Archive",
                "attribution": f"Internet Archive · {creator_str or ident}",
                "width": int(best.get("width") or 0),
                "height": int(best.get("height") or 0),
                "duration_sec": dur,
            }

        results: list[dict[str, Any]] = []
        with ThreadPoolExecutor(max_workers=4) as pool:
            for item in pool.map(_hydrate, [d for d in docs if isinstance(d, dict)]):
                if item is not None:
                    results.append(item)
        return results


def _search_pexels(query: str, kind: Literal["all", "image", "video"], limit: int) -> list[dict[str, Any]]:
    api_key = os.getenv("PEXELS_API_KEY", "").strip()
    if not api_key:
        return []
    headers = {"Authorization": api_key, "User-Agent": _USER_AGENT}
    per_page = max(2, min(limit, 15))
    results: list[dict[str, Any]] = []

    with httpx.Client(timeout=15.0, follow_redirects=True, headers=headers) as client:
        if kind in ("all", "image"):
            resp = client.get(
                "https://api.pexels.com/v1/search",
                params={"query": query, "per_page": per_page},
            )
            resp.raise_for_status()
            for p in resp.json().get("photos") or []:
                if not isinstance(p, dict):
                    continue
                src = p.get("src") or {}
                dl_url = str(src.get("large2x") or src.get("original") or src.get("large") or "").strip()
                if not is_safe_http_url(dl_url):
                    continue
                photographer = str(p.get("photographer") or "").strip()
                results.append(
                    {
                        "id": f"pexels:img:{p.get('id')}",
                        "source": "pexels",
                        "kind": "image",
                        "title": str(p.get("alt") or query).strip()[:120] or query,
                        "thumb_url": str(src.get("medium") or src.get("small") or dl_url).strip(),
                        "download_url": dl_url,
                        "page_url": str(p.get("url") or dl_url).strip(),
                        "author": photographer,
                        "license": "Pexels License",
                        "attribution": f"Pexels · {photographer}" if photographer else "Pexels",
                        "width": int(p.get("width") or 0),
                        "height": int(p.get("height") or 0),
                        "duration_sec": 0.0,
                    }
                )
        if kind in ("all", "video"):
            resp = client.get(
                "https://api.pexels.com/videos/search",
                params={"query": query, "per_page": per_page},
            )
            resp.raise_for_status()
            for v in resp.json().get("videos") or []:
                if not isinstance(v, dict):
                    continue
                files = [
                    f
                    for f in (v.get("video_files") or [])
                    if isinstance(f, dict) and str(f.get("file_type") or "").lower() == "video/mp4"
                ]
                if not files:
                    continue
                preferred = [f for f in files if int(f.get("height") or 9999) <= 1080] or files
                best = max(preferred, key=lambda f: (int(f.get("height") or 0), int(f.get("width") or 0)))
                dl_url = str(best.get("link") or "").strip()
                if not is_safe_http_url(dl_url):
                    continue
                user = (v.get("user") or {}) if isinstance(v.get("user"), dict) else {}
                author = str(user.get("name") or "").strip()
                results.append(
                    {
                        "id": f"pexels:vid:{v.get('id')}",
                        "source": "pexels",
                        "kind": "video",
                        "title": f"{query} #{v.get('id')}",
                        "thumb_url": str(v.get("image") or "").strip(),
                        "download_url": dl_url,
                        "page_url": str(v.get("url") or dl_url).strip(),
                        "author": author,
                        "license": "Pexels License",
                        "attribution": f"Pexels Video · {author}" if author else "Pexels Video",
                        "width": int(best.get("width") or v.get("width") or 0),
                        "height": int(best.get("height") or v.get("height") or 0),
                        "duration_sec": float(v.get("duration") or 0.0),
                    }
                )
    return results


def _search_pixabay(query: str, kind: Literal["all", "image", "video"], limit: int) -> list[dict[str, Any]]:
    api_key = os.getenv("PIXABAY_API_KEY", "").strip()
    if not api_key:
        return []
    per_page = max(3, min(limit, 15))
    results: list[dict[str, Any]] = []

    with httpx.Client(timeout=15.0, follow_redirects=True, headers={"User-Agent": _USER_AGENT}) as client:
        if kind in ("all", "image"):
            resp = client.get(
                "https://pixabay.com/api/",
                params={"key": api_key, "q": query, "per_page": per_page, "image_type": "photo", "safesearch": "true"},
            )
            resp.raise_for_status()
            for h in resp.json().get("hits") or []:
                if not isinstance(h, dict):
                    continue
                dl_url = str(h.get("largeImageURL") or h.get("webformatURL") or "").strip()
                if not is_safe_http_url(dl_url):
                    continue
                user = str(h.get("user") or "").strip()
                tags = str(h.get("tags") or query).strip()
                results.append(
                    {
                        "id": f"pixabay:img:{h.get('id')}",
                        "source": "pixabay",
                        "kind": "image",
                        "title": tags[:120] or query,
                        "thumb_url": str(h.get("previewURL") or h.get("webformatURL") or dl_url).strip(),
                        "download_url": dl_url,
                        "page_url": str(h.get("pageURL") or dl_url).strip(),
                        "author": user,
                        "license": "Pixabay License",
                        "attribution": f"Pixabay · {user}" if user else "Pixabay",
                        "width": int(h.get("imageWidth") or 0),
                        "height": int(h.get("imageHeight") or 0),
                        "duration_sec": 0.0,
                    }
                )
        if kind in ("all", "video"):
            resp = client.get(
                "https://pixabay.com/api/videos/",
                params={"key": api_key, "q": query, "per_page": per_page, "safesearch": "true"},
            )
            resp.raise_for_status()
            for h in resp.json().get("hits") or []:
                if not isinstance(h, dict):
                    continue
                videos = h.get("videos") or {}
                variant = videos.get("large") or videos.get("medium") or videos.get("small") or {}
                dl_url = str(variant.get("url") or "").strip()
                if not is_safe_http_url(dl_url):
                    continue
                user = str(h.get("user") or "").strip()
                tags = str(h.get("tags") or query).strip()
                results.append(
                    {
                        "id": f"pixabay:vid:{h.get('id')}",
                        "source": "pixabay",
                        "kind": "video",
                        "title": tags[:120] or query,
                        "thumb_url": str(variant.get("thumbnail") or h.get("userImageURL") or "").strip(),
                        "download_url": dl_url,
                        "page_url": str(h.get("pageURL") or dl_url).strip(),
                        "author": user,
                        "license": "Pixabay License",
                        "attribution": f"Pixabay Video · {user}" if user else "Pixabay Video",
                        "width": int(variant.get("width") or 0),
                        "height": int(variant.get("height") or 0),
                        "duration_sec": float(h.get("duration") or 0.0),
                    }
                )
    return results


def search_external_media(
    query: str,
    *,
    kind: Literal["all", "image", "video"] = "all",
    sources: list[str] | None = None,
    limit: int = 12,
) -> dict[str, Any]:
    """Search configured external media repositories concurrently with graceful per-provider fallback."""
    clean_query = (query or "").strip()
    if not clean_query:
        raise ValueError("请输入素材检索关键词。")
    bounded_limit = max(1, min(int(limit or 12), 24))
    provider_map = {p["id"]: p for p in media_provider_status()}
    requested = [s.strip().lower() for s in (sources or []) if s and s.strip()]
    if not requested:
        requested = [pid for pid, p in provider_map.items() if p["configured"]]
    else:
        requested = [pid for pid in requested if pid in provider_map]

    active_sources: list[str] = []
    for pid in requested:
        info = provider_map[pid]
        if not info["configured"]:
            continue
        if kind == "video" and info["kind"] == "image":
            continue
        if kind == "image" and info["kind"] == "video":
            continue
        active_sources.append(pid)

    items: list[dict[str, Any]] = []
    errors: dict[str, str] = {}
    if active_sources:
        per_source = max(4, min(15, bounded_limit))

        def _run_one(src_id: str) -> list[dict[str, Any]]:
            if src_id == "openverse":
                return _search_openverse(clean_query, per_source)
            if src_id == "wikimedia":
                return _search_wikimedia(clean_query, kind, per_source)
            if src_id == "nasa":
                return _search_nasa(clean_query, per_source)
            if src_id == "archive":
                return _search_internet_archive(clean_query, per_source)
            if src_id == "pexels":
                return _search_pexels(clean_query, kind, per_source)
            if src_id == "pixabay":
                return _search_pixabay(clean_query, kind, per_source)
            return []

        with ThreadPoolExecutor(max_workers=len(active_sources)) as pool:
            futs = {pool.submit(_run_one, sid): sid for sid in active_sources}
            by_source: dict[str, list[dict[str, Any]]] = {}
            for fut in as_completed(futs):
                sid = futs[fut]
                try:
                    by_source[sid] = fut.result()
                except Exception as exc:
                    errors[sid] = str(exc) or exc.__class__.__name__

            max_len = max((len(v) for v in by_source.values()), default=0)
            for idx in range(max_len):
                for sid in active_sources:
                    bucket = by_source.get(sid) or []
                    if idx < len(bucket):
                        items.append(bucket[idx])
                        if len(items) >= bounded_limit:
                            break
                if len(items) >= bounded_limit:
                    break

    return {
        "query": clean_query,
        "kind": kind,
        "items": items[:bounded_limit],
        "providers": list(provider_map.values()),
        "errors": errors,
    }
