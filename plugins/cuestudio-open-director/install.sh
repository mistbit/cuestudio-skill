#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PLUGIN_NAME="cuestudio-open-director"
SKILL_NAME="open-director"
TARGET="antigravity"
PROJECT_DIR="$(pwd)"

usage() {
  cat <<EOF
Usage: $(basename "$0") [--target antigravity|claude|codex|project] [--project DIR]

Installs the standalone '$PLUGIN_NAME' plugin (uses cuestudio-sdk; no CueStudio repo required).
EOF
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --target) TARGET="${2:-}"; shift 2 ;;
    --project) PROJECT_DIR="${2:-}"; shift 2 ;;
    -h|--help) usage; exit 0 ;;
    *) echo "Unknown option: $1" >&2; usage >&2; exit 1 ;;
  esac
done

case "$TARGET" in
  antigravity)
    DEST="$HOME/.gemini/config/plugins/$PLUGIN_NAME"
    mkdir -p "$(dirname "$DEST")"
    rm -rf "$DEST"
    mkdir -p "$DEST"
    cp "$SCRIPT_DIR/plugin.json" "$SCRIPT_DIR/README.md" "$SCRIPT_DIR/install.sh" "$SCRIPT_DIR/uninstall.sh" "$DEST/"
    cp -R "$SCRIPT_DIR/assets" "$DEST/assets"
    cp -R "$SCRIPT_DIR/skills" "$DEST/skills"
    chmod +x "$DEST/install.sh" "$DEST/uninstall.sh" "$DEST/skills/$SKILL_NAME/scripts/cuestudio_bridge.py"
    python3 -m json.tool "$DEST/plugin.json" >/dev/null
    echo "Installed Antigravity plugin -> $DEST"
    ;;
  claude)
    DEST="$HOME/.claude/skills/$SKILL_NAME"
    mkdir -p "$(dirname "$DEST")"; rm -rf "$DEST"; cp -R "$SCRIPT_DIR/skills/$SKILL_NAME" "$DEST"
    chmod +x "$DEST/scripts/cuestudio_bridge.py"
    echo "Installed Claude skill -> $DEST"
    ;;
  codex)
    DEST="$HOME/.codex/skills/$SKILL_NAME"
    mkdir -p "$(dirname "$DEST")"; rm -rf "$DEST"; cp -R "$SCRIPT_DIR/skills/$SKILL_NAME" "$DEST"
    chmod +x "$DEST/scripts/cuestudio_bridge.py"
    echo "Installed Codex skill -> $DEST"
    ;;
  project)
    DEST="$PROJECT_DIR/.agents/skills/$SKILL_NAME"
    mkdir -p "$(dirname "$DEST")"; rm -rf "$DEST"; cp -R "$SCRIPT_DIR/skills/$SKILL_NAME" "$DEST"
    chmod +x "$DEST/scripts/cuestudio_bridge.py"
    echo "Installed project skill -> $DEST"
    ;;
  *) echo "Unsupported target: $TARGET" >&2; exit 1 ;;
esac
