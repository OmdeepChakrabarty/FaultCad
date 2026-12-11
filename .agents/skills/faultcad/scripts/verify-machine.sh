#!/usr/bin/env bash
set -euo pipefail

if [ "$#" -lt 1 ]; then
  echo "Usage: $0 <machine-dir>" >&2
  exit 2
fi

MACHINE_DIR="$1"
pnpm faultcad verify "$MACHINE_DIR" --json
pnpm faultcad export "$MACHINE_DIR" --json
