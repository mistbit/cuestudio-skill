#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ALL_PLUGINS=(cuestudio-voiceover cuestudio-open-director cuestudio-publisher)
SELECTED=()
TARGET="antigravity"
PROJECT_DIR="$(pwd)"

usage() {
  cat <<EOF
Usage: $(basename "$0") [--all | --plugin NAME ...] [--target antigravity|claude|codex|project] [--project DIR]

Removes installed copies of selected CueStudio plugins/skills.
Never deletes source files or modifies ~/.gemini/config/config.json.
EOF
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --all)
      SELECTED=("${ALL_PLUGINS[@]}")
      shift
      ;;
    --plugin)
      [[ $# -ge 2 ]] || { echo "Missing value for --plugin" >&2; exit 1; }
      SELECTED+=("$2")
      shift 2
      ;;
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

if [[ ${#SELECTED[@]} -eq 0 ]]; then
  SELECTED=("${ALL_PLUGINS[@]}")
fi

for plugin in "${SELECTED[@]}"; do
  uninstaller="$ROOT_DIR/plugins/$plugin/uninstall.sh"
  if [[ ! -f "$uninstaller" ]]; then
    echo "Unknown plugin: $plugin" >&2
    usage >&2
    exit 1
  fi
  bash "$uninstaller" --target "$TARGET" --project "$PROJECT_DIR"
done
