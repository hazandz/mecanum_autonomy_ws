set -euCo pipefail
test "$(pwd -P)" = /home/hazan/codex-lanes/PPO
test "$(git --no-optional-locks status --short --branch)" = '## HEAD (no branch)'
test "$(git rev-parse HEAD)" = e9e1cc0244e0026d36d6957ee98b175b567da573
test "$(git rev-parse HEAD^{tree})" = 7d57d30f04de0df205b4934d970f1679a0ece19e
pwd -P
git --no-optional-locks status --short --branch
git rev-parse HEAD HEAD^{tree}
(
cd "$R"
test -z "$(find "$S" "$E" "$W" "$D" -type l -print -quit)"
printf '%s  %s\n' 4589873f0dc0cbc187d22fe9ca58d217baeb238dc1d18625ebd1cf45b63db982 "$E/manifest.sha256" b9812b94d72bc3dbbfbaa624f3ee80d632541f1c4726d9d4ad5a1464594b7835 "$S/C/round2/proxy.py" 4efea91ea66cba4df2dc291e95cb263acd9ed30ab2265053b6f4f8a36a29d4d1 "$P/ck50/model.zip" | sha256sum --check
test "$(wc -l < "$E/manifest.sha256")" = 288
sha256sum --check --quiet "$E/manifest.sha256"
echo '288/288'
)
cat /proc/uptime
date -Ins
