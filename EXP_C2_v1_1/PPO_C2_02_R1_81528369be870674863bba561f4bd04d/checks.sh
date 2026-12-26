set -eu -o pipefail
mkdir "$F" "$F"/{tmp,home,cache}
cd "$F"
exec > "$F/check.log" 2>&1
set -x
cat /proc/uptime
cp "$W/pilot.py" "$F/source.txt"
for f in "$C/round2"/*; do cmp "$S/${f##*/}" "$f"; done
cmp "$C/t06.json" "$S/../t06.json"
sha256sum "$W"/*.py "$W"/*.sh "$C/t06.json" "$C/round2"/* > inputs.sha256
sha256sum -c inputs.sha256
for mode in prepare regression fixtures; do
    rc=0
    isolated_python "$W/pilot.py" "$mode" > "$mode.log" 2>&1 || rc=$?
    echo "$rc" > "$mode.exit"
    cat /proc/uptime
    if [ "$mode" = prepare ] && [ "$rc" -ne 0 ]; then exit "$rc"; fi
done
test "$(cat regression.exit)" = 0 && test "$(cat fixtures.exit)" = 0 || exit 1
sha256sum -c inputs.sha256
cat inputs.sha256 > lock.sha256
sha256sum "$F"/{ppo.json,design.json,eval.json,train.jsonl,probe.json,regression.log,fixtures.log,t06.jsonl} >> lock.sha256
sha256sum -c lock.sha256
sha256sum lock.sha256
