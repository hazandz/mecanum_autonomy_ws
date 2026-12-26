set -eu
umask 077
cd "$W"
test ! -e "$F/events.jsonl"
sha256sum --quiet -c "$F/before.sha256"
python3 -B pins40.py
mkdir "$F/home" "$F/tmp" "$F/cache" "$F/mpl"
exec taskset -c 12 env -i PATH=/usr/bin:/bin LANG=C.UTF-8 W="$W" X="$X" T="$T" S="$S" E="$E" E39="$E39" F="$F" D="$D" P="$P" J="$J" HOME="$F/home" TMPDIR="$F/tmp" XDG_CACHE_HOME="$F/cache" MPLCONFIGDIR="$F/mpl" TORCH_HOME="$F/cache" OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 MKL_NUM_THREADS=1 NUMEXPR_NUM_THREADS=1 BLIS_NUM_THREADS=1 "$X/.venv/bin/python" -IBu "$W/once.py"
