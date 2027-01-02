"""Ghim phụ thuộc cục bộ và chứng cứ chọn, không xuất trọng số."""
import hashlib
import json
from pathlib import Path as P
import sys
sys.path.insert(0,".")
from exposure import read


def sha(path):
    return hashlib.sha256(P(path).read_bytes()).hexdigest()


def main():
    root = P.cwd().parents[1]
    old = [root/'PPO-NEXTGEN'/'8c656a62089d1b6cb4a9ac1ae320c4a2',
           root/'PPO-NEXTGEN-02'/'4a828f0ab4b55b6f8eae46f639bff7b6']
    history = {}
    for d in old:
        history[d.name] = {f:sha(d/f) for f in [
            'REPORT.md','METHODS.md','SHA256SUMS','progress.csv','episodes.csv',
            'criteria.lock','dev.lock','holdout.lock','freeze.lock']}
    deps = dict(read('criteria.lock')['code'])
    deps.update(read('out/MIX/config.json')['sources'])
    for f,v in deps.items():
        assert sha(f)==v
        if f not in ['dynamic.py','precheck.py']:
            assert sha(old[1]/f)==v
    docs = ['AGENTS.md','docs/MECANUM_NAV_DRL_Architecture.docx',
            'docs/architecture/ACR_ROADMAP_B_TRAINING_SEMANTICS_AND_B1_SCOPE_L2.md',
            *['docs/governance/'+s+'.md' for s in [
                'PROJECT_EXECUTION_PLAN','CANONICAL_SOURCE_REGISTRY','PROJECT_PROGRESS_LEDGER']]]
    source = P.home()/'codex-lanes/ppo-dynamic-20270102'
    run = {}
    for name in ['MIX','FIX']:
        d = P('out')/name
        cfg = read(d/'config.json')
        assert cfg['criteria']==sha('criteria.lock') and cfg['train']==sha(d/'train.lock')
        refs = {}
        for f in sorted(d.glob('ref*.json')):
            ref = read(f)
            cp = P(ref['path'])
            assert sha(cp/'manifest.json')==ref['pin']==(cp/'COMPLETE').read_text()
            assert sha(cp/'weights.pt')==ref['weights']
            refs[f.stem[3:]] = ref
        run[name] = dict(config_sha=sha(d/'config.json'),
            config={k:v for k,v in cfg.items() if k not in ('sources','critic_from')},cp=refs)
    meta = dict(job=read('job.json'),base='ae21f11463385c5619e96c79707b8e59be13841a',
                source_R2='9a3562179ede4eddd07d5c932fc87aa29ce79ee7',
                docs={f:sha(source/f) for f in docs},old=history,dependencies=deps,
                parent={k:v for k,v in read('criteria.lock')['parent'].items() if k!='path'},
                gyro=read('criteria.lock')['gyro'],runs=run,selected=read('freeze.lock'),
                hashes={str(f):sha(f) for f in sorted(P('.').glob('*.lock'))},
                source={f:sha(f) for f in ['precheck.py','dynamic.py','exposure.py','review.py',
                                          'finish_seal.py','provenance3.py','summary3.py']})
    with open('provenance3.json','x') as f:
        json.dump(meta,f,ensure_ascii=False,sort_keys=True,indent=2)
        f.write('\n')


if __name__=='__main__':
    main()
