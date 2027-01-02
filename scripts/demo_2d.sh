#!/usr/bin/env bash
set -eu
cd -- "$(dirname -- "$0")/.."
exec python3 -B -m demo.main 2d "$@"
