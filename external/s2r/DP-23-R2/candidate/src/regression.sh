set -eu
cd "$C/r1"
out="$C/$1"
mkdir "$out" "$out/SYNTHETIC"
step(){
 echo "$@" "$(python3 -IB -c 'import time;print(time.monotonic_ns())')"
 rc=0
 "$@" || rc=$?
 echo "exit=$rc" "$(python3 -IB -c 'import time;print(time.monotonic_ns())')"
 return "$rc"
}
step "$P" -IB t01.py
step bash src/build.sh "$out/gen"
step "$out/gen/generate" "$out/SYNTHETIC"
step "$P" -IB src/suite.py "$out"
for f in callbacks.ndjson comparison.ndjson; do
 step cmp "$out/$f" "$C/first/$f"
done
cd "$C"
step "$P" -IB src/tests.py "$1"
