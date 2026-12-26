"""Chẩn đoán 2D cô lập, một lần duy nhất."""
import os,sys,hashlib,time,math,json,platform,signal
from pathlib import Path
from collections import Counter
from decimal import Decimal,localcontext
W=Path(__file__).parent
R=W.parent
D=Path(os.environ['TMPDIR']).parent
def read(path):return json.loads(path.read_text())
cfg=read(W/'design.json')
assert __debug__ and sys.flags.isolated and sys.dont_write_bytecode
assert D==R/'evidence'/('PPO-C2-04-R2-'+cfg['job_id']) and W.name=='PPO_C2_04_R2_'+cfg['job_id']
S=R/('PPO_C2_02_R1_'+cfg['pilot'])
E=R/'evidence'/('PPO-C2-02-R1-'+cfg['pilot'])
P=E/'P1_2'
C=S/'C/round2'
def elapsed():
    return max(time.monotonic()-cfg['monotonic_start_conservative'],time.clock_gettime(time.CLOCK_BOOTTIME)-cfg['worker_start_boot'])
def budget():
    b=time.clock_gettime(time.CLOCK_BOOTTIME)-cfg['worker_start_boot']
    m=time.monotonic()-cfg['monotonic_start_conservative']
    assert abs(b-m)<1 and max(b,m)<cfg['stop_eval_elapsed']
def create(name):
    path=D/name
    assert path.resolve()==path and path.parent==D and not path.is_symlink()
    budget()
    return path.open('xb',buffering=0)
def emit(f,x):
    data=(js(x)+'\n').encode()
    budget()
    assert f.write(data)==len(data)
budget()
signal.alarm(int(1800-elapsed()))
def digest(f):
    budget()
    assert f.resolve()==f
    return hashlib.sha256(f.read_bytes()).hexdigest()
def verify():
    assert digest(E/'manifest.sha256')==cfg['manifest']
    for file,n in [(E/'manifest.sha256',288),(D/'lock.sha256',None)]:
        lines=file.read_text().splitlines()
        assert n is None or len(lines)==n
        for line in lines:
            h,s=line.split('  ')
            f=R/s
            assert f.resolve()==f and f.is_relative_to(R) and digest(f)==h
    assert digest(C/'proxy.py')=='b9812b94d72bc3dbbfbaa624f3ee80d632541f1c4726d9d4ad5a1464594b7835'
    assert digest(P/cfg['model'])=='4efea91ea66cba4df2dc291e95cb263acd9ed30ab2265053b6f4f8a36a29d4d1'
assert digest(D/'lock.sha256')==os.environ['LOCK']
verify()
sys.path.insert(0,str(C))
import proxy as p
import numpy as np
import torch as th
import stable_baselines3 as sb
import cloudpickle
th.set_num_threads(1)
th.set_num_interop_threads(1)
th.use_deterministic_algorithms(True)
assert p.__file__==str(C/'proxy.py') and platform.python_version()=='3.12.3'
print(platform.python_version(),time.monotonic(),elapsed())
for module,v in [(np,'1.26.4'),(th,'2.7.1+cpu'),(sb,'2.7.0'),(p.gym,'1.2.0'),(cloudpickle,'3.1.3')]:
    assert module.__version__==v and Path(module.__file__).resolve().is_relative_to(Path(sys.prefix))
    print(module.__name__,v)
assert th.get_num_threads()==th.get_num_interop_threads()==1
print(th.__config__.parallel_info())
assert list(p.V)==[.25,.2,.8] and list(p.A)==[.5,.5,1.]
verify()
def eq(a,b):np.testing.assert_array_equal(a,b)
exec(compile((W/'pure.py').read_text(),str(W/'pure.py'),'exec'))
def save(name,x):
    with create(name) as f: emit(f,x)
def weights(m):
    return hashlib.sha256(b''.join(k.encode()+x.numpy().tobytes() for k,x in m.policy.state_dict().items())).hexdigest()
def same(x,y,tag):
    if x!=y:
        raise ValueError((tag,[k for k in x.keys()|y.keys() if k not in x or k not in y or x[k]!=y[k]]))
# Đọc kết quả từ bên trong R1 khi hàm trả về, không sửa frame hoặc hàm.
sample_code=p.Diagnostics.sample.__code__
def capture(frame,event,out):
    if event=='return' and frame.f_code is sample_code:
        budget()
        a=frame.f_locals
        b=frame.f_back.f_locals
        t=a['t']
        assert b['t']==t and a['healthy']
        ticks.append(dict(t=t,d=str(a['d']),issued=a['v'],contact=a['contact'],healthy=a['healthy'],
                          bad=out.active,hold=out.start,span=0 if out.start is None else t-out.start,
                          q=b['q'],xy_exact=list(map(str,b['exact'][:2])),avg=b['avg'],fraction=b['f'],path=out.path))
def control(o,arm,phase,pair):
    d_hat=10*float(o[72])
    mask=d_hat<=.15
    x=o.copy()
    if arm=='B' and mask:
        if phase==0:pair=o[73:75].copy()
        x[73:75]=pair
        phase=(phase+1)%5
    else:phase,pair=0,None
    assert not th.is_grad_enabled() and not model.policy.training
    raw=model.policy.get_distribution(th.tensor(x[None])).distribution.mean.numpy()[0].copy()
    clipped=np.clip(raw,-1,1)
    eq(clipped,model.predict(x,deterministic=True)[0])
    action=clipped*np.float32(.5) if arm=='C' and mask else clipped.copy()
    return x,d_hat,mask,phase,pair,raw,clipped,action
cases=read(P/'eval.json')[:16]
ids=['E%02d'%i for i in range(16)]
assert [c['id'] for c in cases]==ids
pilot={k:[] for k in ids}
with (P/'eval_steps.jsonl').open() as f:
    for line in f:
        if '"arm":"Final"' in line:
            z=json.loads(line)
            if z['case'] in pilot:
                pilot[z['case']].append({k:v for k,v in z.items() if k not in ('arm','step','attempt')})
gold={z['case']:z for z in read(P/'results.json')[:48] if z['arm']=='Final'}
assert sum(map(len,pilot.values()))==3089 and list(gold)==ids
verify()
model=sb.PPO.load(P/cfg['model'],device='cpu')
verify()
model.policy.set_training_mode(False)
assert model.seed==11 and model.n_envs==1 and model.get_vec_normalize_env() is None
assert actor(model)==read(P/'ck50/COMPLETE.json')['actor']
initial=weights(model)
print('Mô hình',initial,actor(model))
save('versions.json',dict(python=platform.python_version(),numpy=np.__version__,torch=th.__version__,
    sb3=sb.__version__,gym=p.gym.__version__,cloudpickle=cloudpickle.__version__,threads=th.__config__.parallel_info(),seed=model.seed))
attempt=n=0
baseline={}
summaries=[]
with th.no_grad(),create('counts.jsonl') as counts,create('steps.jsonl') as log:
    for arm in cfg['order']:
        group=[]
        for c in cases:
            key=c['id']
            budget()
            assert attempt<48
            attempt+=1
            emit(counts,dict(attempt=attempt,arm=arm,case=key,n=n,start=time.monotonic(),config=c))
            bind(c)
            e=p.Proxy()
            budget()
            o,_=e.reset(seed=c['noise'],options={'case':key})
            check_obs(o)
            rows=[]
            phase,pair=0,None
            prefix=0
            changed=False
            if arm=='A':baseline[key]=[]
            for i in range(300):
                budget()
                old=e.state
                assert old.tick==10*i and not old.done
                eq(o[72:75],np.array(p.reference(old.estimate,e.goal),dtype='f'))
                x,dhat,mask,phase,pair,raw,clip,a=control(o,arm,phase,pair)
                effective=not (np.array_equal(x,o) and np.array_equal(clip,a))
                if arm!='A' and not changed:
                    eq(o,baseline[key][i]['obs'])
                changed=changed or effective
                ticks=[]
                budget()
                assert n<14400
                n+=1
                emit(counts,dict(attempt=attempt,i=i+1,n=n,start=time.monotonic()))
                budget()
                sys.setprofile(capture)
                try:nxt,r,term,trunc,info=e.step(a)
                finally:sys.setprofile(None)
                assert len(ticks)==10 or ticks[-1]['contact']
                row=record(e,old,o,a,nxt,r,term,trunc,info)
                row['raw']=raw
                core=json.loads(js(row))
                extra=dict(arm=arm,attempt=attempt,n=n,i=i+1,actor_obs=x,d_hat=dhat,mask=mask,
                           effective=effective,phase_next=phase,clipped=clip,target_before=p.decode(clip),
                           d0=old.distance,bad0=old.diag.active,ticks=ticks,
                           censored=i==299 and not (term or trunc))
                emit(log,dict(**row,**extra))
                if arm=='A':
                    same(core,pilot[key][i],(key,i))
                    baseline[key].append(core)
                elif not changed:
                    same(core,baseline[key][i],(arm,key,i))
                    prefix+=1
                rows.append(row)
                o=nxt
                if term or trunc:break
            res=summary(rows,c)
            assert res['censored']==extra['censored']
            if arm=='A':
                assert len(rows)==len(pilot[key]) and res['entries'] and res['end']=='stuck'
                same(json.loads(js(res)),{k:v for k,v in gold[key].items() if k not in
                     ('arm','attempt','reset_s','inference_s','env_s','elapsed','cpu','peak_kib','free','clock')},key)
            group.append(res)
            summaries.append(dict(arm=arm,prefix=prefix if arm!='A' else None,**res))
            budget()
            print(arm,key,len(rows),res['end'],prefix,n,elapsed())
            e.close()
            del e
        if arm=='A':
            assert n==3089 and attempt==16
            score=json.loads(js(aggregate(group)))
            same(score,read(P/'scores.json')['arms']['Final'],'Final')
            save('A_match.json',dict(n=n,score=score,exact=True))
        assert weights(model)==initial and not model.policy.training
assert attempt==48 and n<=14400
verify()
save('results.json',summaries)
save('finish.json',dict(attempt=attempt,n=n,elapsed_upper_s=elapsed(),mono=time.monotonic(),weights_before=initial,weights_after=weights(model),actor=actor(model)))
