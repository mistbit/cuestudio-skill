#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ALL_PLUGINS=(cuestudio-voiceover cuestudio-open-director cuestudio-publisher)
SELECTED=()
TARGET="antigravity"
PROJECT_DIR="$(pwd)"
EXTRAS=""
SKIP_SDK=0
SDK_VENV="${CUESTUDIO_SDK_VENV:-$HOME/.local/share/cuestudio-skill/.venv}"

usage() {
  cat <<EOF
Usage: $(basename "$0") [--all | --plugin NAME ...] [--target antigravity|claude|codex|project] [--project DIR] [--extras edge|mlx|openai|all] [--skip-sdk]

Installs the standalone cuestudio-sdk runtime and selected CueStudio plugins/skills.
No CueStudio repository checkout is required.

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
    --extras)
      EXTRAS="${2:-}"
      shift 2
      ;;
    --skip-sdk)
      SKIP_SDK=1
      shift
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

if [[ "$SKIP_SDK" -eq 0 && -f "$ROOT_DIR/pyproject.toml" ]]; then
  SPEC="$ROOT_DIR"
  if [[ -n "$EXTRAS" ]]; then
    SPEC="${ROOT_DIR}[${EXTRAS}]"
  fi
  echo "==> Installing standalone cuestudio-sdk -> $SDK_VENV"
  mkdir -p "$(dirname "$SDK_VENV")"
  if command -v uv >/dev/null 2>&1; then
    if [[ ! -x "$SDK_VENV/bin/python" ]]; then
      uv venv "$SDK_VENV"
    fi
    uv pip install --python "$SDK_VENV/bin/python" -e "$SPEC"
  else
    if [[ ! -x "$SDK_VENV/bin/python" ]]; then
      python3 -m venv "$SDK_VENV"
    fi
    "$SDK_VENV/bin/python" -m pip install --upgrade pip
    "$SDK_VENV/bin/python" -m pip install -e "$SPEC"
  fi
fi

for plugin in "${SELECTED[@]}"; do
  installer="$ROOT_DIR/plugins/$plugin/install.sh"
  if [[ ! -f "$installer" ]]; then
    echo "Unknown plugin: $plugin" >&2
    usage >&2
    exit 1
  fi
  bash "$installer" --target "$TARGET" --project "$PROJECT_DIR"
done
