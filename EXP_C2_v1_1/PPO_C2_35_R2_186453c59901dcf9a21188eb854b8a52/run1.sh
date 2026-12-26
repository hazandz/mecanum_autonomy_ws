set -eu
cd "$S"
exec taskset -c 12 env -i PATH=/usr/bin:/bin LANG=C.UTF-8 HOME="$D/home" TMPDIR="$D/tmp" XDG_CACHE_HOME="$D/cache" MPLCONFIGDIR="$D/mpl" TORCH_HOME="$D/cache" OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 MKL_NUM_THREADS=1 NUMEXPR_NUM_THREADS=1 BLIS_NUM_THREADS=1 "$(dirname "$S")/.venv/bin/python" -IBu "$S/evaluate1.py"
