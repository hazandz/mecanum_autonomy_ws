set -eu
umask 077
export X=/home/hazan/ppo_experiments/EXP_C2_v1_1 J=b32e92c3a2740ee671cb2ab43954ca29
export W=$X/PPO_C2_46_$J F=$X/evidence/PPO-C2-46-$J
export Z=$X/PPO_C2_45_R1_e843331690161f64fb6a72915c77554b V=$X/evidence/PPO-C2-45-R1-e843331690161f64fb6a72915c77554b
export U=$X/evidence/PPO-C2-44-57368d153138701038b0b994f3691d2d
export Y=$X/PPO_C2_44_57368d153138701038b0b994f3691d2d
export D=$(echo $X/evidence/PPO-C2-35-R2-*) S=$(echo $X/PPO_C2_35_R2*) E=$(echo $X/evidence/PPO-C2-38-*) E39=$(echo $X/evidence/PPO-C2-39-*) P=$(echo $X/PPO_C2_39_*) T=$(echo $X/PPO_C2_18_R1*/round1)
export TMPDIR=$F/tmp MPLCONFIGDIR=$F/mpl XDG_CACHE_HOME=$F/cache
export PYTHONDONTWRITEBYTECODE=1 OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 MKL_NUM_THREADS=1 NUMEXPR_NUM_THREADS=1 BLIS_NUM_THREADS=1 GIT_OPTIONAL_LOCKS=0
taskset -pc 12 $$ >/dev/null
cd "$W"
