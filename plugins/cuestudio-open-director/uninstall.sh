#!/usr/bin/env bash
set -euo pipefail

PLUGIN_NAME="cuestudio-open-director"
SKILL_NAME="open-director"
TARGET="antigravity"
PROJECT_DIR="$(pwd)"

usage() {
  cat <<EOF
Usage: $(basename "$0") [--target antigravity|claude|codex|project] [--project DIR]

Removes only the installed copy of '$PLUGIN_NAME' / '$SKILL_NAME'.
Never deletes the source bundle or touches ~/.gemini/config/config.json.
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

case "$TARGET" in
  antigravity) DEST="$HOME/.gemini/config/plugins/$PLUGIN_NAME" ;;
  claude) DEST="$HOME/.claude/skills/$SKILL_NAME" ;;
  codex) DEST="$HOME/.codex/skills/$SKILL_NAME" ;;
  project) DEST="$PROJECT_DIR/.agents/skills/$SKILL_NAME" ;;
  *)
    echo "Unsupported target: $TARGET (use antigravity|claude|codex|project)" >&2
    exit 1
    ;;
esac

if [[ -e "$DEST" ]]; then
  rm -rf "$DEST"
  echo "Removed -> $DEST"
  if [[ "$TARGET" == "antigravity" ]]; then
    echo "Note: refresh or restart Antigravity UI if the plugin card is still cached."
  fi
else
  echo "Not installed (nothing to remove): $DEST"
fi
