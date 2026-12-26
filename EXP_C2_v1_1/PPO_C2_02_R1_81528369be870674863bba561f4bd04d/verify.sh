set -eu -o pipefail
pwd -P
git --no-optional-locks status --short --branch
git rev-parse HEAD HEAD^{tree} 3fbfb42acd79d0ab1a14f407b61734027e3b8077^{tree}
cd /home/hazan/ppo_experiments/EXP_C2_v1_1
S=PPO_C2_01_R1_980a776c46d1e3e062fabf6edc9e8a62/round2
E=evidence/PPO-C2-01-R1-980a776c46d1e3e062fabf6edc9e8a62
sha256sum "$S/proxy.py" "$S/../t06.json" "$E/audit/round2.md" "$E/round2/manifest.sha256" requirements.lock evidence.sha256 wheels.sha256 .venv/bin/python evidence/PPO-C2-02-ed9f337fb99499383e4eb547e3b25661/manifest.sha256
for f in "$E/round2/manifest.sha256" evidence.sha256 wheels.sha256; do sha256sum --check "$f" | grep -c ': OK$'; done
.venv/bin/python -IB - <<'PY'
import sys,importlib.metadata as m,importlib.util as u
print(sys.executable,sys.version)
for a in ['gymnasium','stable_baselines3','torch','numpy','pytest']:print(a,u.find_spec(a).origin,m.version(a))
PY
