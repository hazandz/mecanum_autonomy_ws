set -euo pipefail
cd /home/hazan/codex-lanes/PPO
pwd -P
git --no-optional-locks status --short --branch
git rev-parse HEAD 'HEAD^{tree}' '3fbfb42acd79d0ab1a14f407b61734027e3b8077^{tree}'
git diff --check
cd /home/hazan/ppo_experiments/EXP_C2_v1_1
E=evidence/PPO-C2-01-R1-980a776c46d1e3e062fabf6edc9e8a62
sha256sum "$E/round2/manifest.sha256" "$E/audit/round2.md" PPO_C2_01_R1_980a776c46d1e3e062fabf6edc9e8a62/round2/proxy.py requirements.lock evidence.sha256 wheels.sha256
sha256sum -c "$E/round2/manifest.sha256" evidence.sha256 wheels.sha256
sha256sum .venv/bin/python
find .venv -type f -print0 | sort -z | xargs -0 sha256sum | sha256sum
