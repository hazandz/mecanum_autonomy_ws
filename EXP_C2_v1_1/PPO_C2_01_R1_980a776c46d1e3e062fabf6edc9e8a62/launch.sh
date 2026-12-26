set -euC
S=$(realpath "$(dirname "$0")")
R=$(dirname "$S")
E=$R/evidence/PPO-C2-01-R1-${S##*_}
F=$E/$1
cd "$F"
now=$(cut -d. -f1 /proc/uptime)
test "$now" -lt 6050
set -x
timeout -k 3 180 env -i PATH=/usr/bin:/bin HOME="$F/home" TMPDIR="$F/tmp" XDG_CACHE_HOME="$F/cache" MPLCONFIGDIR="$F/cache/mpl" PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 MKL_NUM_THREADS=1 ATTEMPT="$1" "$R/.venv/bin/python" -IBu "$S/run.py" "$1" "$2"
