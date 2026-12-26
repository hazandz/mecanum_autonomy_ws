step(){
 echo "$@" "$("$P" -IB -c 'import time;print(time.monotonic_ns())')"
 rc=0
 "$@" || rc=$?
 echo "exit=$rc" "$("$P" -IB -c 'import time;print(time.monotonic_ns())')"
 return "$rc"
}
step sha256sum --check --strict --quiet checkpoint/source.sha256
O="$D/SYNTHETIC/reg"
step bash src/build.sh linked
step cmp native/libingress.so linked/libingress.so
step cmp native/libprobe.so linked/libprobe.so
step cmp native/ingress.symbols linked/ingress.symbols
step cmp native/probe.symbols linked/probe.symbols
step cmp native/libhost.so linked/libhost.so
step cmp native/host.symbols linked/host.symbols
mkdir "$O/final" "$O/final/SYNTHETIC" "$O/verify"
cd "$B/candidate/r1"
step "$P" -IB t01.py
step bash src/build.sh "$O/final/gen"
step "$O/final/gen/generate" "$O/final/SYNTHETIC"
step "$P" -IB src/suite.py "$O/final"
cd "$C"
step diff -qr "$O"/final/SYNTHETIC "$B"/baseline/final/SYNTHETIC
for f in callbacks.ndjson comparison.ndjson summary.json;do step cmp "$O"/final/$f "$B"/baseline/final/$f;done
step "$P" -IB src/tests.py "$O/final"
"$P" -IB checkpoint/pack.py "$O"
step bash checks/compile "$O/verify"
step cmp checkpoint/new/mock.so "$O"/verify/mock.so
for file in common extended edges native wait;do step "$P" -IB checks/$file.py "$O/verify"; "$P" -IB checkpoint/pack.py "$O";done
step "$P" -IB checks/f2.py "$O/target"
step sha256sum --check --strict --quiet checkpoint/source.sha256