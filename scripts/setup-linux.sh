#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(dirname -- "${BASH_SOURCE[0]}")"
PROJECT_ROOT="$(cd -- "$SCRIPT_DIR/.." && pwd)"

if ! command -v uv >/dev/null 2>&1; then
    printf '%s\n' "uv nao encontrado. Instale-o seguindo https://docs.astral.sh/uv/getting-started/installation/." >&2
    exit 1
fi

cd "$PROJECT_ROOT"

uv python install 3.15
uv sync --python 3.15 --locked

printf '%s\n' "Ambiente configurado. Execute: uv run python -m game_inventory"
