import time
from xml.etree import ElementTree
from policy import ROOT, REPO, INSTALL, LOG, SHA, TREE, safe, sha, require, parse

BINDING = 'eb8bffd2abc79357a7fb59efc6a3edeb418d8f093b3bfb537dc9cbef8f286704'
FILE = ROOT/'evidence/binding.json'
CATEGORIES = ('PROTECTED_AUTHORITY','PROTECTED_CANONICAL','PROTECTED_ACTIVE',
              'ARCHIVE_CANDIDATE','DUPLICATE_CANDIDATE','REGENERABLE','TEMPORARY','UNKNOWN')


def index(path, task, category, provenance, refs=()):
    p = safe(path, (ROOT/'evidence',ROOT/'audit',LOG))
    require(category in CATEGORIES and provenance and task, 'metadata')
    h = sha(p)
    return dict(id=h, task=task, path=str(p), sha256=h, source=SHA, size=p.stat().st_size,
                observed=time.time(), category=category, protected=True, provenance=provenance,
                validation='HASHED', refs=list(refs), retention='DRY_RUN_KEEP')


def junit(path):
    root = ElementTree.parse(path)
    rows = root.findall('.//testcase')
    require(rows and not any(root.findall('.//'+k) for k in ('error','failure','skipped'))
            and all(t.get('status','run') == 'run' for t in rows), 'JUnit incomplete')
    return len(rows)


def verify():
    raw = safe(FILE).read_bytes()
    import hashlib
    require(hashlib.sha256(raw).hexdigest() == BINDING, 'binding changed')
    b = parse(raw)
    require((b['source_commit'], b['tree'], b['install_prefix'], b['build_exit']) ==
            (SHA,TREE,str(INSTALL),0), 'build provenance')
    for path, h in b['input_sha256'].items():
        require(sha(safe(path,(ROOT, REPO, INSTALL, LOG))) == h, 'drift '+path)
    installed = {str(p) for p in INSTALL.rglob('*') if p.is_file() or p.is_symlink()}
    require(installed == {k for k in b['input_sha256'] if k.startswith(str(INSTALL)+'/')},
            'install closure')
    require(b['junit'] and all(sha(p)==h for p,h in b['junit'].items()), 'JUnit drift')
    return {p:junit(p) for p in b['junit']}
