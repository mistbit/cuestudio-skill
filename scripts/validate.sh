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

echo "==> Checking plugin.json manifests and SKILL.md frontmatter"
python3 - "$ROOT_DIR" <<'PY'
import json
import re
import sys
from pathlib import Path

root = Path(sys.argv[1])
allowed_keys = {
    "name",
    "displayName",
    "description",
    "logo",
    "suggestedPrompts",
    "version",
    "author",
    "homepage",
    "repository",
    "disabled",
}

plugins = sorted((root / "plugins").iterdir())
if not plugins:
    raise SystemExit("No plugins found under plugins/")

seen_names = set()
for pdir in plugins:
    if not pdir.is_dir():
        continue
    manifest_path = pdir / "plugin.json"
    if not manifest_path.is_file():
        raise SystemExit(f"Missing plugin.json: {manifest_path}")
    data = json.loads(manifest_path.read_text(encoding="utf-8"))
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
    prompts = data.get("suggestedPrompts") or []
    if len(prompts) > 3:
        raise SystemExit(f"Too many suggestedPrompts (>3) in {pdir.name}")
    skills = list((pdir / "skills").glob("*/SKILL.md"))
    if not skills:
        raise SystemExit(f"No SKILL.md found under {pdir / 'skills'}")
    for skill_md in skills:
        txt = skill_md.read_text(encoding="utf-8")
        if not txt.startswith("---\n"):
            raise SystemExit(f"Missing YAML frontmatter in {skill_md}")
        end = txt.find("\n---", 4)
        if end == -1:
            raise SystemExit(f"Unterminated YAML frontmatter in {skill_md}")
        fm = txt[4:end]
        if "name:" not in fm or "description:" not in fm:
            raise SystemExit(f"Frontmatter missing name/description in {skill_md}")
    print(f"  OK  plugins/{pdir.name} (name={name}, skills={len(skills)})")

# Check for leaked personal home paths or secrets.
forbidden_patterns = [
    re.compile(r"/Users/[A-Za-z0-9_.-]+/"),
    re.compile(r"STUDIO_YOUTUBE_CLIENT_SECRET\s*=\s*['\"]?[A-Za-z0-9_-]{8,}"),
    re.compile(r"SESSDATA\s*=\s*[A-Za-z0-9%]{10,}"),
]
for path in sorted(root.rglob("*")):
    if not path.is_file() or ".git" in path.parts or "__pycache__" in path.parts:
        continue
    if path.name == "validate.sh":
        continue
    if path.suffix in {".md", ".py", ".sh", ".json", ".yml", ".yaml", ".svg"}:
        content = path.read_text(encoding="utf-8", errors="ignore")
        for pat in forbidden_patterns:
            m = pat.search(content)
            if m:
                raise SystemExit(f"Forbidden pattern {pat.pattern!r} matched in {path.relative_to(root)}: {m.group(0)!r}")
print("  OK  no leaked home paths or credentials")

# Check single-source-of-truth voiceover bridge exists.
vo_bridge = root / "plugins" / "cuestudio-voiceover" / "skills" / "voiceover" / "scripts" / "voiceover_bridge.py"
if not vo_bridge.is_file():
    raise SystemExit(f"Missing canonical voiceover bridge: {vo_bridge}")
print("  OK  canonical voiceover_bridge.py present")
PY

echo "All validations passed."
