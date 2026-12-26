set -euC
R=/home/hazan/ppo_experiments/EXP_C2_v1_1
J=07a9f2dabd292c3d8d148842349a7cbd
D=$R/PPO_C2_22_$J
Z=$R/evidence/PPO-C2-22-$J
W=$R/PPO_C2_18_R1_cc66b61d870b25df0d168057e00742f1/round1
T=$R/PPO_C2_20_2bb410e3b529a58462765ccf95b7049a
P=$R/evidence/PPO-C2-02-R1-81528369be870674863bba561f4bd04d
export R J D Z W T P
umask 077

export HOME="$D/home" TMPDIR="$D/tmp" TMP="$D/tmp" TEMP="$D/tmp" XDG_CACHE_HOME="$D/cache" MPLCONFIGDIR="$D/cache/mpl" TORCH_HOME="$D/cache/torch" XDG_CONFIG_HOME="$D/home" XDG_DATA_HOME="$D/home" TORCHINDUCTOR_CACHE_DIR="$D/cache/inductor" 
export OMP_NUM_THREADS=1 MKL_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 BLIS_NUM_THREADS=1 NUMEXPR_NUM_THREADS=1 VECLIB_MAXIMUM_THREADS=1 CUDA_VISIBLE_DEVICES=""
py="$R/.venv/bin/python"
cd "$D"
left=$(python3 -IB -c 'import time;print(int(1380-max(time.clock_gettime(7)-187148,time.monotonic()-184456)))')
test "$left" -gt 60
case "$1" in
 fixture) limit=60; out="$D/fixture1" ;;
 run) limit="$left"; out="$Z/r1/run" ;;
 *) exit 7;;
esac
status=0
timeout --kill-after=5 "$limit" "$py" -IB "$D/sample1.py" "$1" > "$out.log" 2>&1 || status=$?
echo "$status" > "$out.exit"
tail -4 "$out.log"
exit "$status"
