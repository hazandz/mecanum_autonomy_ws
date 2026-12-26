set -eu -o pipefail
cd "$F"
test ! -e start.json
test ! -e run.log
sha256sum -c lock.sha256
limit=$((12400-$(cut -d. -f1 /proc/uptime)))
test "$limit" -gt 5
rc=0
isolated_python "$W/pilot.py" run >run.log 2>&1 || rc=$?
echo "$rc" >run.exit
exit "$rc"
