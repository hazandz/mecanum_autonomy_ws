set -eu
umask 077
out=evidence/$1
mkdir "$out" "$out/SYNTHETIC"
stamp(){ python3 -IB -c 'import time;print(time.monotonic_ns())'; }
step(){
 local tag=$1
 shift
 printf '%s ' "$(stamp)" >>"$out/results"
 printf '%q ' "$@" >>"$out/results"
 local rc=0
 "$@" >"$out/$tag.log" 2>&1 || rc=$?
 printf 'exit=%s end=%s\n' "$rc" "$(stamp)" >>"$out/results"
 tail -20 "$out/$tag.log"
 return "$rc"
}
step build bash src/build.sh "$out/build"
step regression "$out/build/generate" "$out/SYNTHETIC"
step test python3 -IB src/suite.py "$out"
