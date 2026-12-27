#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PLUGIN_NAME="cuestudio-open-director"
SKILL_NAME="open-director"
TARGET="antigravity"
PROJECT_DIR="$(pwd)"
CUESTUDIO_REPO="${CUESTUDIO_ROOT:-}"

usage() {
  cat <<EOF
Usage: $(basename "$0") [--target antigravity|claude|codex|project] [--project DIR] [--repo PATH]

Installs the portable '$PLUGIN_NAME' bundle without modifying CueStudio source files
or editing ~/.gemini/config/config.json.
EOF
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --target)
      TARGET="${2:-}"
      shift 2
      ;;
    --project)
      PROJECT_DIR="${2:-}"
      shift 2
      ;;
    --repo)
      CUESTUDIO_REPO="${2:-}"
      shift 2
      ;;
    -h|--help)
      usage
      exit 0
      ;;
    *)
      echo "Unknown option: $1" >&2
      usage >&2
      exit 1
      ;;
  esac
done

CANON_VO="$SCRIPT_DIR/../cuestudio-voiceover/skills/voiceover/scripts/voiceover_bridge.py"
if [[ ! -f "$CANON_VO" ]]; then
  CANON_VO="$SCRIPT_DIR/skills/$SKILL_NAME/scripts/voiceover_bridge.py"
fi

case "$TARGET" in
  antigravity)
    DEST="$HOME/.gemini/config/plugins/$PLUGIN_NAME"
    mkdir -p "$(dirname "$DEST")"
    rm -rf "$DEST"
    mkdir -p "$DEST"
    cp "$SCRIPT_DIR/plugin.json" "$SCRIPT_DIR/README.md" "$SCRIPT_DIR/install.sh" "$SCRIPT_DIR/uninstall.sh" "$DEST/"
    cp -R "$SCRIPT_DIR/assets" "$DEST/assets"
    cp -R "$SCRIPT_DIR/skills" "$DEST/skills"
    SCRIPTS_DEST="$DEST/skills/$SKILL_NAME/scripts"
    HINT_FILE="$DEST/skills/$SKILL_NAME/.cuestudio_root"
    ;;
  claude)
    DEST="$HOME/.claude/skills/$SKILL_NAME"
    mkdir -p "$(dirname "$DEST")"
    rm -rf "$DEST"
    cp -R "$SCRIPT_DIR/skills/$SKILL_NAME" "$DEST"
    SCRIPTS_DEST="$DEST/scripts"
    HINT_FILE="$DEST/.cuestudio_root"
    ;;
  codex)
    DEST="$HOME/.codex/skills/$SKILL_NAME"
    mkdir -p "$(dirname "$DEST")"
    rm -rf "$DEST"
    cp -R "$SCRIPT_DIR/skills/$SKILL_NAME" "$DEST"
    SCRIPTS_DEST="$DEST/scripts"
    HINT_FILE="$DEST/.cuestudio_root"
    ;;
  project)
    DEST="$PROJECT_DIR/.agents/skills/$SKILL_NAME"
    mkdir -p "$(dirname "$DEST")"
    rm -rf "$DEST"
    cp -R "$SCRIPT_DIR/skills/$SKILL_NAME" "$DEST"
    SCRIPTS_DEST="$DEST/scripts"
    HINT_FILE="$DEST/.cuestudio_root"
    ;;
  *)
    echo "Unsupported target: $TARGET (use antigravity|claude|codex|project)" >&2
    exit 1
    ;;
esac

if [[ -f "$CANON_VO" && "$CANON_VO" != "$SCRIPTS_DEST/voiceover_bridge.py" ]]; then
  cp "$CANON_VO" "$SCRIPTS_DEST/voiceover_bridge.py"
fi
chmod +x "$SCRIPTS_DEST/cuestudio_bridge.py"
if [[ -f "$SCRIPTS_DEST/voiceover_bridge.py" ]]; then
  chmod +x "$SCRIPTS_DEST/voiceover_bridge.py"
fi

if [[ "$TARGET" == "antigravity" ]]; then
  chmod +x "$DEST/install.sh" "$DEST/uninstall.sh"
  python3 -m json.tool "$DEST/plugin.json" >/dev/null
  echo "Installed Antigravity plugin -> $DEST"
  echo "Manage or uninstall in Antigravity Customizations, or run: $SCRIPT_DIR/uninstall.sh --target antigravity"
else
  echo "Installed $TARGET skill -> $DEST"
fi

resolve_repo() {
  local cand
  for cand in \
    "$CUESTUDIO_REPO" \
    "$(cd "$SCRIPT_DIR/../.." && pwd)" \
    "$PROJECT_DIR" \
    "$HOME/OpenSourceProjects/OpenAiVideoFactory" \
    "$HOME/OpenSourceProjects/cuestudio" \
    "$HOME/Projects/cuestudio"; do
    [[ -n "$cand" ]] || continue
    if [[ -f "$cand/explainer/alignment.py" && -f "$cand/explainer/providers/__init__.py" ]]; then
      (cd "$cand" && pwd)
      return 0
    fi
  done
  return 1
}

if REPO_ROOT="$(resolve_repo)"; then
  printf '%s\n' "$REPO_ROOT" > "$HINT_FILE"
  echo "Linked CueStudio foundation -> $REPO_ROOT"
else
  echo "Note: CueStudio repo not auto-detected. Re-run with --repo /path/to/cuestudio or set CUESTUDIO_ROOT." >&2
fi
