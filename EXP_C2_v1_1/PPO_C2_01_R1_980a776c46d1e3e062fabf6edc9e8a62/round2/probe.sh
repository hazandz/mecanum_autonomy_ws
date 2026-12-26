set -euC
D=$(realpath "$(dirname "$0")")
S=$(dirname "$D")
R=$(dirname "$S")
F=$R/evidence/PPO-C2-01-R1-${S##*_}/round2
cd "$F"
test "$(cut -d. -f1 /proc/uptime)" -lt 6050
set -x
timeout -k 3 60 env -i PATH=/usr/bin:/bin HOME="$F/home" TMPDIR="$F/tmp" XDG_CACHE_HOME="$F/cache" OPENBLAS_NUM_THREADS=1 "$R/.venv/bin/python" -IBu "$D/boundary.py" "$1"
