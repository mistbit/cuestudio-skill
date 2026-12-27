#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ALL_PLUGINS=(cuestudio-voiceover cuestudio-open-director cuestudio-publisher)
SELECTED=()
TARGET="antigravity"
PROJECT_DIR="$(pwd)"
CUESTUDIO_REPO="${CUESTUDIO_ROOT:-}"

usage() {
  cat <<EOF
Usage: $(basename "$0") [--all | --plugin NAME ...] [--target antigravity|claude|codex|project] [--project DIR] [--repo PATH]

Install one or more CueStudio plugins/skills without modifying CueStudio source files
or editing ~/.gemini/config/config.json.

Available plugins:
  cuestudio-voiceover
  cuestudio-open-director
  cuestudio-publisher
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

if [[ ${#SELECTED[@]} -eq 0 ]]; then
  SELECTED=("${ALL_PLUGINS[@]}")
fi

for plugin in "${SELECTED[@]}"; do
  installer="$ROOT_DIR/plugins/$plugin/install.sh"
  if [[ ! -f "$installer" ]]; then
    echo "Unknown plugin: $plugin" >&2
    usage >&2
    exit 1
  fi
  args=(--target "$TARGET" --project "$PROJECT_DIR")
  if [[ -n "$CUESTUDIO_REPO" ]]; then
    args+=(--repo "$CUESTUDIO_REPO")
  fi
  bash "$installer" "${args[@]}"
done
