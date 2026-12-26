"""No commands or paths supplied by models are executed."""
import hashlib
import json
import os
import subprocess
import time
from pathlib import Path

ROOT = Path('/STATIC_AUDIT_HOME/b23-automation')
REPO = ROOT.with_name('b23-execution')
INSTALL = ROOT.with_name('b23-install')
LOG = ROOT.with_name('b23-build-logs')
SHA = 'e9e1cc0244e0026d36d6957ee98b175b567da573'
TREE = '7d57d30f04de0df205b4934d970f1679a0ece19e'
BRANCH = 'roadmap-b-b23-local-training-integration'
ORIGIN = 'https://github.com/hazandz/mecanum_autonomy_ws.git'
POLICY = '2e8a74bbe62b42312d9e61a3b1814ece2b96d9dafe567812cb976dd38b120b88'
CAMPAIGN = REPO/'artifacts/simulation/roadmap_b_b23/campaign.json'
CAM_HASH = 'c0adc1b3e619b40feeba63968961f1759b3574874eef7702a70f082c0f827a49'
LABEL = 'SIMULATED_TEST_DATA / NOT_RUNTIME_EVIDENCE / NOT_AUTHORIZED_FOR_LAUNCH'


class Blocked(Exception):
    pass


def require(ok, why):
    if not ok:
        raise Blocked(why)


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(',', ':'), allow_nan=False).encode()


def digest(value):
    return hashlib.sha256(canonical(value)).hexdigest()


def parse(raw):
    def unique(items):
        require(len(dict(items)) == len(items), 'duplicate key')
        return dict(items)
    value = json.loads(raw, object_pairs_hook=unique)
    canonical(value)
    return value


def safe(path, roots=(ROOT,), new=False):
    p = Path(path)
    require(p.is_absolute() and '..' not in p.parts and
            any(p.is_relative_to(r) for r in roots) and
            not set(p.parts).intersection({'final_test','.git','.codex','.ssh'}),
            'outside permitted roots')
    require(not p.is_symlink() and p.resolve(strict=not new) == p, 'path alias')
    if p.exists():
        st = p.stat()
        require(st.st_uid == os.getuid() and (p.is_dir() or
                (p.is_file() and st.st_nlink == 1)), 'unsafe owner/link/type')
    return p


def sha(path):
    with Path(path).open('rb') as f:
        return hashlib.file_digest(f, 'sha256').hexdigest()


def policy(role, action, capability='READ_ONLY', expires=None):
    raw = safe(ROOT/'config/policy.json').read_bytes()
    require(hashlib.sha256(raw).hexdigest() == POLICY, 'policy drift')
    p = parse(raw)
    require(expires is None or time.time() < expires, 'expired')
    require(capability in p['enabled'] and action in p['roles'].get(role, []),
            'action not granted by AUTO-01')
    require(role == 'SUPERVISOR' or capability == 'READ_ONLY', 'role escalation')
    return p


def source():
    paths = list(ROOT.glob('*.py'))
    for name in ('config','schemas','fixtures','tests'):
        paths.extend(p for p in safe(ROOT/name).rglob('*') if not p.is_dir() or p.is_symlink())
    return {str(p.relative_to(ROOT)):sha(safe(p)) for p in sorted(paths)
            if '__pycache__' not in p.parts}


def git_identity():
    env = dict(PATH='/usr/bin:/bin', GIT_OPTIONAL_LOCKS='0', GIT_CONFIG_NOSYSTEM='1',
               GIT_CONFIG_GLOBAL='/dev/null', LC_ALL='C')
    safe(REPO, (REPO,))
    def git(*args):
        return subprocess.check_output(['/usr/bin/git','-c','core.fsmonitor=false',
            '-C',str(REPO),*args], env=env, timeout=15).decode().strip()
    require([git('rev-parse','HEAD'), git('rev-parse','HEAD^{tree}'),
             git('branch','--show-current'),git('remote','get-url','origin'),
             git('status','--porcelain','--ignored','-uall')] ==
            [SHA,TREE,BRANCH,ORIGIN,''], 'Git drift')
    require(sha(safe(CAMPAIGN,(REPO,))) == CAM_HASH, 'campaign drift')
    return SHA, TREE
