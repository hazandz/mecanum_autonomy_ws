"""Xuất băm nguồn và bằng chứng. Không sao chép checkpoint vào Git."""
import json
import hashlib
from pathlib import Path as P


def sha(path):
    return hashlib.sha256(P(path).read_bytes()).hexdigest()


def read(path):
    return json.loads(P(path).read_bytes())


def main():
    repo=P.home()/'codex-lanes/PPO'
    source=repo/'research/ppo2d/history153'
    root=P.cwd().parents[1]
    old=[root/'PPO-NEXTGEN'/'8c656a62089d1b6cb4a9ac1ae320c4a2',
         root/'PPO-NEXTGEN-02'/'4a828f0ab4b55b6f8eae46f639bff7b6',
         root/'PPO-NEXTGEN-03'/'b6c510d3db35cde4ba82b2a58a592956']
    pins=['fedd78ce7d16788595de953541e25c43d46ee1797a72f90335cb4b6cb06d2b8f',
          '1673c95298467b515807da75197ce3c379a2e1c5352766494f0da88bec25ef66',
          'bdb951bb48cb716b5bd2fb49e04fc6a02a4159af35042767e305495d8d155d01']
    history={}
    for d,pin in zip(old,pins,strict=True):
        assert sha(d/'SHA256SUMS')==pin
        history[d.name]={f:sha(d/f) for f in ['REPORT.md','METHODS.md','SHA256SUMS',
            'progress.csv','dev.lock','holdout.lock','criteria.lock']}
    docs=['AGENTS.md','docs/MECANUM_NAV_DRL_Architecture.docx',
          'docs/architecture/ACR_ROADMAP_B_TRAINING_SEMANTICS_AND_B1_SCOPE_L2.md',
          *['docs/governance/'+n+'.md' for n in ['PROJECT_EXECUTION_PLAN',
              'CANONICAL_SOURCE_REGISTRY','PROJECT_PROGRESS_LEDGER']]]
    code={f.name:sha(f) for f in source.glob('*.py')}
    assert all(sha(k)==v for k,v in code.items())
    criteria=read('criteria.lock')
    deps=dict(criteria['code'])
    deps.update(read('out/C1/config.json')['sources'])
    deps={k:v for k,v in deps.items() if k not in code and not k.startswith('PY2D-')}
    assert all(sha(old[-1]/k)==sha(k)==v for k,v in deps.items())
    runs={}
    for n in criteria['trains']:
        d=P('out')/n
        cfg=read(d/'config.json')
        refs={}
        assert cfg['train']==sha(d/'train.lock') and cfg['criteria']==sha('criteria.lock')
        for f in sorted(d.glob('ref*.json')):
            link=read(f)
            p=P(link['path'])
            assert sha(p/'manifest.json')==(p/'COMPLETE').read_text()==link['pin']
            assert sha(p/'weights.pt')==link['weights']
            refs[f.stem[3:]]=link
        runs[n]=dict(config=sha(d/'config.json'),params={k:v for k,v in cfg.items()
            if k not in ('sources','critic_from')},checkpoints=refs)
    meta=dict(job=P.cwd().name,base='36603327e85b17d80c9199d71af5a1f34f121439',
              ng3='216fdb9c0d28e42ea1dd84ed4589d6583cf3bdf7',
              docs={f:sha(repo/f) for f in docs},history=history,dependencies=deps,
              schemas=[read(p) for p in sorted(P('.').glob('PY2D-*.json'))],
              source=code,runs=runs,freeze=read('freeze.lock'),
              evidence={str(f):sha(f) for pat in ('*.lock','*.csv','*.log') for f in P('.').glob(pat)})
    with open('provenance4.json','x') as f:
        print(json.dumps(meta,sort_keys=True,ensure_ascii=False,indent=2),file=f)


if __name__=='__main__':
    main()
