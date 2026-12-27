#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
echo "==> Checking shell scripts (bash -n)"
while IFS= read -r sh_file; do
  bash -n "$sh_file"
  echo "  OK  ${sh_file#"$ROOT_DIR/"}"
done < <(find "$ROOT_DIR" -name "*.sh" -not -path "*/.git/*" | sort)

echo "==> Checking Python scripts (py_compile)"
while IFS= read -r py_file; do
  python3 -m py_compile "$py_file"
  echo "  OK  ${py_file#"$ROOT_DIR/"}"
done < <(find "$ROOT_DIR" -name "*.py" -not -path "*/.git/*" -not -path "*/__pycache__/*" | sort)

echo "==> Checking plugin.json manifests, SKILL.md frontmatter, and standalone SDK purity"
python3 - "$ROOT_DIR" <<'PY'
import ast
import json
import re
import sys
from pathlib import Path

root = Path(sys.argv[1])
allowed_keys = {
    "name", "displayName", "description", "logo", "suggestedPrompts",
    "version", "author", "homepage", "repository", "disabled",
}

plugins = sorted((root / "plugins").iterdir())
if not plugins:
    raise SystemExit("No plugins found under plugins/")

seen_names = set()
for pdir in plugins:
    if not pdir.is_dir():
        continue
    data = json.loads((pdir / "plugin.json").read_text(encoding="utf-8"))
    unknown = set(data.keys()) - allowed_keys
    if unknown:
        raise SystemExit(f"Unknown plugin.json keys in {pdir.name}: {sorted(unknown)}")
    name = data.get("name", "")
    if not name or not re.fullmatch(r"[a-z0-9-]+", name):
        raise SystemExit(f"Invalid plugin name in {pdir.name}: {name!r}")
    if name in seen_names:
        raise SystemExit(f"Duplicate plugin name: {name}")
    seen_names.add(name)
    logo = data.get("logo")
    if logo and not (pdir / logo).is_file():
        raise SystemExit(f"Missing logo asset in {pdir.name}: {logo}")
    if len(data.get("suggestedPrompts") or []) > 3:
        raise SystemExit(f"Too many suggestedPrompts (>3) in {pdir.name}")
    skills = list((pdir / "skills").glob("*/SKILL.md"))
    if not skills:
        raise SystemExit(f"No SKILL.md found under {pdir / 'skills'}")
    for skill_md in skills:
        txt = skill_md.read_text(encoding="utf-8")
        if not txt.startswith("---\n") or txt.find("\n---", 4) == -1:
            raise SystemExit(f"Invalid YAML frontmatter in {skill_md}")
        fm = txt[4:txt.find("\n---", 4)]
        if "name:" not in fm or "description:" not in fm:
            raise SystemExit(f"Frontmatter missing name/description in {skill_md}")
    print(f"  OK  plugins/{pdir.name} (name={name}, version={data.get('version')})")

# Ensure zero CueStudio host-app imports inside src/cuestudio_sdk or plugins/.
forbidden_roots = {
    "channels", "editorial", "job_progress", "pipeline_tasks", "media_utils",
    "explainer", "broadcast", "hexmedia", "narration", "llm_client", "tts_backends",
    "bilibili_publish", "youtube_publish",
}
for base in (root / "src" / "cuestudio_sdk", root / "plugins"):
    for py in sorted(base.rglob("*.py")):
        tree = ast.parse(py.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom) and node.module:
                top = node.module.split(".")[0]
                if top in forbidden_roots:
                    raise SystemExit(f"Forbidden CueStudio import {node.module!r} in {py.relative_to(root)}")
            elif isinstance(node, ast.Import):
                for a in node.names:
                    top = a.name.split(".")[0]
                    if top in forbidden_roots:
                        raise SystemExit(f"Forbidden CueStudio import {a.name!r} in {py.relative_to(root)}")
print("  OK  zero CueStudio host-app imports in SDK & plugins")

# Ensure bundled page-turn.wav asset is present.
if not (root / "src" / "cuestudio_sdk" / "assets" / "page-turn.wav").is_file():
    raise SystemExit("Missing src/cuestudio_sdk/assets/page-turn.wav")
print("  OK  SDK assets present")

# Check for leaked personal home paths or secrets.
forbidden_patterns = [
    re.compile(r"/Users/[A-Za-z0-9_.-]+/"),
    re.compile(r"STUDIO_YOUTUBE_CLIENT_SECRET\s*=\s*['\"]?[A-Za-z0-9_-]{8,}"),
    re.compile(r"SESSDATA\s*=\s*[A-Za-z0-9%]{10,}"),
]
for path in sorted(root.rglob("*")):
    if not path.is_file() or ".git" in path.parts or "__pycache__" in path.parts or ".pytest_cache" in path.parts:
        continue
    if path.name == "validate.sh":
        continue
    if path.suffix in {".md", ".py", ".sh", ".json", ".yml", ".yaml", ".svg", ".toml"}:
        content = path.read_text(encoding="utf-8", errors="ignore")
        for pat in forbidden_patterns:
            m = pat.search(content)
            if m:
                raise SystemExit(f"Forbidden pattern {pat.pattern!r} matched in {path.relative_to(root)}: {m.group(0)!r}")
print("  OK  no leaked home paths or credentials")
PY

echo "All validations passed."
