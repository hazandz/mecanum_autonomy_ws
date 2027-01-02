#!/bin/bash
set -eu
cd -- "$(dirname -- "$0")/.."
exec /usr/bin/python3 -I -B -u "$PWD/demo/present.py" 3d "$@"
