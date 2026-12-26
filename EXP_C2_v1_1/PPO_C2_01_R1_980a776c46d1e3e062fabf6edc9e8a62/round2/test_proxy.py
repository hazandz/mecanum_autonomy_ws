"""Đối chiếu fixture tách khỏi phép tính của proxy."""
from copy import deepcopy
from dataclasses import replace,asdict
from pathlib import Path
from unittest.mock import Mock
import hashlib, json, math, os, sys, traceback
import numpy as np
import pytest
import proxy as p
import mock as m

HERE = Path(__file__).parent
OUT = Path(os.environ["TMPDIR"]).parent
Z = np.zeros(3,"f")


def act(*values):
    return np.array(values,"f")


def fresh(case="origin"):
    e = p.Proxy(case)
    e.reset(seed=42)
    return e


def check(label,actual,expected,tol=1e-6):
    error = float(np.max(np.abs(np.asarray(actual,dtype=float)-expected)))
    print(label, "thực",actual,"chuẩn",expected,"sai số tối đa",error,"ngưỡng",tol)
    assert error<=tol,label


def test_T01():
    for case,cmd,count in [("origin",act(1,1,1),3),("near",act(1,0,0),1),
                           ("settle",Z,10),("origin",Z,100)]:
        e = fresh(case)
        for _ in range(count):
            _,_,_,_,info = e.step(cmd)
        old = e.state
        print(case,count,old.v,info["reason"],old.diag.start,len(old.history))
        assert info["reason"]=={3:None,1:"collision",10:"goal",100:"stuck"}[count]
        if old.done:
            with pytest.raises(p.gym.error.ResetNeeded):
                e.step(Z)
        obs,i = e.reset(seed=42,options={"case":"origin"})
        clean = fresh()
        assert old.epoch+1==e.state.epoch
        assert replace(e.state,epoch=1)==clean.state
        assert obs.tobytes()==clean.reset(seed=42)[0].tobytes() and not obs[75:].any()
        assert i=={"tick":0} and e.state.distance==2 and not e.state.contact


def test_T02():
    for case,expected in [("left",[.1,1,0]),("north",[.1,0,1]),("settle",[0,0,1])]:
        check(case,fresh(case).reset(seed=42)[0][72:75],expected)
    check("cap",p.reference((0,0,0),(-11,0)),[1,0,-1])


def ray_oracle(pose):
    # Tìm giao bằng tham số từng cạnh, dùng góc sinh độc lập theo độ.
    x,y,yaw = pose
    buckets = [[] for _ in range(72)]
    for deg in range(-180,180):
        phi = math.radians(deg)+yaw
        lengths = [(w-o)/v for w in (-4,4) for o,v in
                   [(x,math.cos(phi)),(y,math.sin(phi))] if abs(v)>1e-14 and (w-o)/v>0]
        bucket = next(j for j in range(72) if -180+5*j<=deg<-175+5*j)
        buckets[bucket].append(min(8,min(lengths)))
    assert all(len(b)==5 for b in buckets)
    return np.array([min(b)/8 for b in buckets])


def test_T03(monkeypatch):
    raw = p.rays((0,0,0))
    check("trục",raw[::90],[4]*4)
    for angle,index in [(-180,0),(-175,1),(-1,35),(0,36),(179,71)]:
        r = raw.copy()
        r[angle+180] = .4
        s,_ = p.sectors(p.ANGLES,r,(.1,8))
        check(str(angle),[s.argmin(),s.min()],[index,.05])
    for pose in [(0,0,0),(3.77,0,0),(-3.7,-3.7,math.pi/4)]:
        r = p.rays(pose)
        s,c = p.sectors(p.ANGLES,r,(.1,8))
        ref = ray_oracle(pose)
        check(str(pose),np.max(abs(s-ref)),0,1e-12)
        check("c",c,max(0,8*ref.min()-.23))
        print("no-return",np.isinf(r).sum())
        if pose[0]<0:
            assert np.isinf(r).any()
    e = fresh()
    old = e.state
    for invalid in [raw[:-1],np.full(360,np.inf),*[np.r_[bad,raw[1:]] for bad in (np.nan,.09,8.1,-np.inf)]]:
        monkeypatch.setattr(p,"rays",lambda pose:invalid)
        with pytest.raises(ValueError,match="tia"):
            e.step(Z)
        assert e.state is old
    for a,l in [(p.ANGLES+.01,(.1,8)),(p.ANGLES,(0,8))]:
        with pytest.raises(ValueError,match="lưới"):
            p.sectors(a,raw,l)


def test_T04():
    for case,sign,axis,expect in [
        ("origin",1,0,[.0025,0,0]),("north",1,0,[0,.0025,0]),
        ("north",1,1,[-.0025,0,0]),("origin",1,1,[0,.0025,0]),
        ("origin",-1,1,[0,-.0025,0]),("origin",1,2,[0,0,.005]),("origin",-1,2,[0,0,-.005])]:
        e = fresh(case)
        orig = e.state.p
        a = Z.copy()
        a[axis] = sign
        obs,*_ = e.step(a)
        check((case,a),np.subtract(e.state.p,orig),expect,1e-12)
        check("v",e.state.v[axis],sign*(.1 if axis==2 else .05))
        check("lịch sử",obs[78:],a*np.array([.2,.25,.125]))
    e = fresh()
    e.step(act(1,1,1))
    q = np.zeros(3)
    for i in range(20):
        t = (i+.5)*.005
        angle = (i*i+(i+1)**2)*.005**2/4
        q += .005*t*np.array([.5*(math.cos(angle)-math.sin(angle)),
                              .5*(math.cos(angle)+math.sin(angle)),1])
    check("h/2",e.state.p,q,1e-7)
    for sign in [1,-1]:
        for _ in range(18):
            e.step(act(sign,sign,sign))
            assert math.hypot(*e.state.v[:2])<=math.hypot(.25,.20)
        check("bão hòa",e.state.v,sign*np.array([.25,.2,.8]))
    print("đếm bão hòa",e.state.saturation)
    assert min(e.state.saturation)>0
    for bad in [Z.astype(float),Z[:2],Z[None,:],act(1.001,0,0),act(0,-1.01,0),act(0,0,np.nan),act(np.inf,0,1)]:
        with pytest.raises(ValueError,match="action"):
            e.step(bad)


def pair():
    e = fresh()
    e.step(act(.5,1,-1))
    s = e.state
    scan = p.Sample(1,10,(p.ANGLES,p.rays(s.p),(.1,8)))
    od = p.Sample(1,10,(s.estimate,s.measured))
    cmd = p.Sample(1,10,s.issued)
    def encode(record):
        return p.assemble(1,10,e.goal,record["scan"],record["odom"],record["cmd"])[0]
    data = dict(scan=scan,odom=od,cmd=cmd,oracle=s.p)
    a = encode(data)
    data["oracle"] = (3.,-1.,2.)
    b = encode(data)
    for key in ("scan","odom","cmd"):
        for tag in (dict(tick=9),dict(tick=11),dict(epoch=2)):
            with pytest.raises(ValueError,match="epoch/tick"):
                encode({**data,key:replace(data[key],**tag)})
    return a,b


def test_T05(monkeypatch):
    a,b = pair()
    assert a.tobytes()==b.tobytes()
    print("obs",hashlib.sha256(a.tobytes()).hexdigest())
    e = fresh()
    shifted = fresh()
    shifted.state = replace(shifted.state,p=(1.,-1.,.5))
    x = e.step(act(1,0,0))[0]
    y = shifted.step(act(1,0,0))[0]
    assert np.array_equal(x[72:],y[72:]) and not np.array_equal(x[:72],y[:72])
    vx,vy,w = e.state.measured
    mid = w*.025
    check("ước lượng",e.state.estimate,[(vx*math.cos(mid)-vy*math.sin(mid))*.05,
          (vx*math.sin(mid)+vy*math.cos(mid))*.05,w*.05],1e-14)
    assert e.state.p!=e.state.estimate
    # Cùng dữ liệu cảm biến qua step thật khi thay riêng kênh kín.
    frozen = p.rays((0.,0.,0.))
    monkeypatch.setattr(p,"rays",lambda _:frozen.copy())
    one,two = fresh(),fresh()
    two.state = replace(two.state,p=(1.,-1.,.5),distance=math.sqrt(2))
    a1,r1,*_ = one.step(act(1,0,0))
    a2,r2,*_ = two.step(act(1,0,0))
    assert a1.tobytes()==a2.tobytes() and r1!=r2
    print("cùng scan khác oracle",r1,r2,hashlib.sha256(a1.tobytes()).hexdigest())
    stable = x.copy()
    e.reset(seed=11)
    assert np.array_equal(stable,x) and x.dtype==np.float32
    for case in ("left","origin"):
        print("nhiễu",case,p.measure(11,case,10,Z))
    check("đo",x[75:78],np.array([vx/.25,vy/.2,w/.8]))
    assert p.measure(11,"left",10,Z)!=p.measure(11,"origin",10,Z)
    p.measure(11,"left",20,Z)
    assert p.measure(11,"left",10,Z)==p.measure(11,"left",10,Z)


def test_T06():
    for c,u,expected in [(.3,0,.04),(.15,0,-.06),(.3,.25,-.01)]:
        parts = p.terms(.025,c,(u,0,0),p.ZERO,None)
        check((c,u),list(parts.values()),[.05,-.01,0 if c==.3 else -.1,-.05 if u else 0,0])
        check("tổng",sum(parts.values()),expected)
    for vx,n in [(0,100),(1,2)]:
        e = fresh("wall")
        initial = (0.,.1,0.)
        e.state = replace(e.state,v=initial,measured=initial,issued=initial)
        actual = expected = 0.
        print("T06",initial,"u_prev=[0,.5,0] action",[vx,.5,0])
        for j in range(1,n+1):
            _,r,done,trunc,info = e.step(act(vx,.5,0))
            x = 1.76+.0025*vx*j*j
            d = math.hypot(x,.01*j)
            prev = math.hypot(1.76+.0025*vx*(j-1)**2,.01*(j-1))
            oracle = [2*(prev-d),-.01,-.2*(.29+.0025*vx*j*j)/.3,
                      -.002*vx,-15 if vx and j==2 else 0]
            assert np.allclose(list(info["parts"].values()),oracle,atol=1e-10,rtol=0)
            assert abs(r-sum(oracle))<=1e-10 and info["raw"]==r
            assert done==bool(vx and j==2) and not trunc
            actual += .995**(j-1)*r
            expected += .995**(j-1)*sum(oracle)
            if j in (1,2,100):
                print(j,e.state.p,e.state.issued,info)
        check("chiết khấu",actual,expected,1e-10)


def test_T07():
    e = fresh("settle")
    for i in range(10):
        _,r,term,trunc,info = e.step(Z)
        assert term==(i==9) and not trunc
    print("giữ",e.state.diag,info)
    assert info["reason"]=="goal" and e.state.diag.longest==100
    d = p.Diagnostics().sample(0,.14,p.ZERO)
    for t in range(1,150):
        d = d.sample(t,.16 if t==50 else .1,(.04,0,.06) if t==50 else p.ZERO)
    print("mất giữ",d)
    assert d.events[1]==(50,("xa","nhanh","quay")) and d.entries==2
    assert d.start==51 and d.longest==98 and d.kind=="hạ tốc"
    d = d.sample(150,.1,p.ZERO).sample(151,.1,p.ZERO)
    assert d.longest==100
    d = d.sample(152,.1,(.04,0,0))
    for t in range(153,355):
        d = d.sample(t,.16 if t<=253 else .1,p.ZERO)
    assert d.kind=="chậm từ trước" and d.longest==100
    print("đã chậm",d)
    for gap,expected in [(0,"hạ tốc"),(100,"hạ tốc"),(101,"chậm từ trước")]:
        d = p.Diagnostics().sample(0,.2,(.04,0,0))
        for t in range(1,gap+102):
            d = d.sample(t,.2 if t<=gap else .15,(.03,0,.05))
        assert d.longest==100 and d.kind==expected
        print("cách mốc hạ tốc",gap,d.kind)
    d = d.sample(203,.15,(.03,0,.05),healthy=False)
    assert d.start is None and d.active==("lỗi",)
    e = fresh("slow")
    for _ in range(10):
        _,_,_,_,info = e.step(act(.08,0,0))
    print("chậm",e.state.v,info,e.state.diag)
    check("v chậm",e.state.v[0],.02)
    assert info["reason"]=="goal" and e.state.diag.kind=="luôn chậm"
    assert p.outside(4,0) and p.outside(0,-4) and not p.outside(-3.77,3.77)
    assert p.finish(True,True,True,True,12000)==("collision",True,False)
    assert p.finish(False,True,True,True,12000)==("goal",True,False)
    assert p.finish(False,False,True,True,12000)==("OOB",True,False)
    assert p.finish(False,False,False,True,12000)==("stuck",True,False)
    hist = [(i*10,(0.,0.),1.) for i in range(101)]
    assert p.stuck(hist) and not p.stuck(hist[1:])
    for dx,dy,want in [(.1,0,False),(.06,.08,False),(.099,0,True)]:
        hist[30] = (300,(dx,dy),1.)
        assert p.stuck(hist)==want
    hist[-1] = (1000,(0.,0.),.9)
    assert not p.stuck(hist)
    e = fresh("near")
    obs,_,term,trunc,info = e.step(act(1,0,0))
    print("chạm",e.state,info)
    assert term and not trunc and e.state.v==p.ZERO and e.state.p[0]==3.77
    check("lệnh chạm",obs[78:],[.14,0,0])
    check("đoạn",e.state.diag.path,.001)
    assert p.move(e.state.p,p.ZERO,Z)[-1]
    for axis in [0,1]:
        for sign in [-1,1]:
            pose = [0.,0.,0.]
            pose[axis] = sign*3.769
            v = np.zeros(3)
            v[axis] = sign*.2
            q,_,_,fraction,hit = p.move(pose,v,v)
            assert hit and q[axis]==sign*3.77 and not p.outside(*q[:2])
            check("giao",fraction,.5,1e-12)
    assert not p.move((3.77-.001-1e-12,0,0),(.1,0,0),np.array([.1,0,0]))[-1]
    e = fresh("left")
    assert e.state.diag.ratio is None
    e.step(act(0,1,0))
    check("ngang",[e.state.diag.ratio,e.state.diag.aligned],[1,.0025])
    e = fresh("left")
    e.step(act(0,-1,0))
    check("ngang ngược hướng",[e.state.diag.ratio,e.state.diag.aligned],[1,-.0025])
    x = p.Diagnostics().travel((0,0,0),(0,.002,0),(0,.2,0),.01,(0,.001))
    assert x.aligned==0
    e = fresh("near")
    e.step(act(1,1,0))
    check("dừng tại chạm",[e.state.diag.path,e.state.diag.ratio],
          [math.sqrt(2)*.001,1/math.sqrt(2)])


def vec_boundary(case,step,timeout):
    from stable_baselines3.common.vec_env import DummyVecEnv
    env = p.Proxy(case)
    vec = DummyVecEnv([lambda:env])
    vec.seed(42)
    start = vec.reset()
    assert vec.num_envs==1 and vec.envs[0] is env
    env.state = replace(env.state,tick=(step-1)*10)
    cmd = act(1,0,0) if not timeout else act(0,1,0)
    nxt,reward,done,infos = vec.step(cmd[None])
    info = infos[0]
    last = info["terminal_observation"]
    assert done[0] and info["TimeLimit.truncated"]==timeout
    assert info["reason"]==("horizon" if timeout else "collision")
    assert np.array_equal(nxt,start) and not np.array_equal(last,nxt[0])
    assert not np.shares_memory(nxt,last)
    assert abs(info["raw"]-reward[0])<1e-6 and env.state.epoch==2
    saved = (last.tobytes(),deepcopy(info["parts"]),nxt.tobytes())
    vec.step(Z[None])
    vec.reset()
    assert saved==(last.tobytes(),info["parts"],nxt.tobytes())
    print("auto-reset",case,step,info["reason"],reward,last[78:],nxt[0,78:])
    vec.close()


def test_T08():
    for terminal,timeout,index,expected in [(True,False,24,1),(True,False,1024,1),
                (False,True,24,2.99),(False,True,1024,2.99),(False,False,1024,2.99)]:
        trace = []
        reward = [1.]
        done = terminal or timeout
        raw,y = m.target(reward,terminal,timeout,2,100 if done else 2,trace)
        print("mock",index,done,trace,raw,reward)
        check((terminal,timeout),y,expected)
        assert raw==1 and y not in (4.98,100.5)
        assert trace==(["on_step","bootstrap","add"] if timeout else ["on_step","add"])
    vec_boundary("near",24,False)
    vec_boundary("near",1024,False)
    vec_boundary("origin",1200,True)
    # Chuỗi lệnh cố định, 6 chu kỳ, goal lệch trục. Không lấy mẫu từ policy.
    full = fresh("left")
    for i in range(1,1201):
        a = act(1 if ((i-1)//100)%2==0 else -1,0,0)
        _,_,terminated,truncated,info = full.step(a)
        assert not terminated and truncated==(i==1200)
        if i in (1024,1199,1200):
            print("horizon",i,terminated,truncated,info)
    assert info["reason"]=="horizon" and info["parts"]["terminal"]==0
    with pytest.raises(p.gym.error.ResetNeeded):
        full.step(Z)
    e = fresh()
    e.state = replace(e.state,tick=10230)
    assert e.step(Z)[2:4]==(False,False)
    print(m.cutoff(1024,1))
    assert not m.cutoff(1024,1)["episode_complete"] and "is_success" not in m.cutoff(1024,1)
    with pytest.raises(ValueError):
        m.cutoff(0,0)
    cases = m.Cases()
    for i in range(10):
        assert cases.reset()==cases.reset()==("S0",i)
        cases.action()
        cases.action()
        cases.after_segment(i+1)
    assert cases.reset()==("S1",10)


def test_T09(monkeypatch):
    e = fresh()
    e.step(Z)
    old = e.state
    def invalid(*args):
        raise RuntimeError("lỗi tính reward")
    monkeypatch.setattr(p,"terms",invalid)
    with pytest.raises(RuntimeError):
        e.step(Z)
    assert e.state is old
    for where in ("step","end"):
        trace = []
        consumer = Mock()
        try:
            m.fault_fixture(where,trace,consumer.commit)
            consumer.update()
        except RuntimeError as error:
            print(where,trace,traceback.format_exc())
            assert str(error)==("lỗi giữa đoạn" if where=="step" else "lỗi sau GAE")
        else:
            pytest.fail("không raise")
        consumer.commit.assert_not_called()
        consumer.update.assert_not_called()
        assert trace.count("add")== (1 if where=="step" else 2)
        assert trace==["on_rollout_start","step","on_step","add","step"]+(
            [] if where=="step" else ["on_step","add","GAE","on_rollout_end"])
    base = dict(state="COMPLETE",session=7,plan={"a":[1,2],"b":[3,4]},
                results=[("a",1),("a",2),("b",3),("b",4)])
    for err,patch in [("",{}),("hash",{}),("COMPLETE",dict(state="PARTIAL")),
            ("phiên",dict(session=8)),("case",dict(results=base["results"]+[("a",5)])),
            ("nhóm",dict(plan={"a":[1,2]},results=base["results"][:2])),
            ("cân bằng",dict(plan={"a":[1,2,3],"b":[4]},results=[("a",1),("a",2),("a",3),("b",4)]))]:
        packet = base|patch
        h = "0"*64 if err=="hash" else m.digest(packet)
        print("gói",err,h)
        if err:
            with pytest.raises(ValueError,match=err):
                m.verify(packet,h,7,{"a":2,"b":2})
        else:
            m.verify(packet,h,7,{"a":2,"b":2})


def test_T10():
    # Số chuẩn từ hình học, công thức một bước và chi phí giải tích.
    e = fresh("north")
    obs = e.step(act(0,1,0))[0]
    data = {"dấu vy":e.state.p[0],"lệnh cuối":obs[78:],"sector":obs[:72],
            "phạt":sum(p.terms(.025,.15,p.ZERO,p.ZERO,None).values()),
            "bootstrap":m.target([1],False,True,2,100,[])[1]}
    expected = {"dấu vy":-.0025,"lệnh cuối":[0,.25,0],
                "sector":ray_oracle((-.0025,0,math.pi/2)),"phạt":-.06,"bootstrap":2.99}
    def errors(row):
        return [k for k in expected if not np.allclose(row[k],expected[k],rtol=0,atol=1e-6)]
    assert not errors(data)
    for key,wrong in zip(expected,[.0025,[0,1,0],np.roll(obs[:72],1),.04,4.98]):
        found = errors(data|{key:wrong})
        print(key,found)
        assert found==[key]
    assert errors(data|{"bootstrap":100.5})==["bootstrap"]


def test_T11():
    import torch as th
    import gymnasium
    import stable_baselines3 as sb
    from stable_baselines3.common.vec_env import DummyVecEnv
    from stable_baselines3.common.distributions import DiagGaussianDistribution
    for package in (np,gymnasium,th,sb,pytest):
        print(package.__file__,package.__version__)
        assert package.__file__.startswith(sys.prefix+"/")
    assert th.version.cuda is None
    env = p.Proxy()
    vec = DummyVecEnv([lambda:env])
    assert vec.seed(42)==[42]
    assert np.array_equal(vec.reset()[0],fresh().reset(seed=42)[0])
    first = vec.step(act(.3,-.4,.6)[None])
    vec.seed(42)
    vec.reset()
    second = vec.step(act(.3,-.4,.6)[None])
    for a,b in zip(first,second):
        assert np.array_equal(a,b)
    assert env.observation_space.contains(first[0][0])
    cfg = json.loads((HERE/"config.json").read_text())
    cfg["policy_kwargs"].update(activation_fn=th.nn.Tanh,optimizer_class=th.optim.Adam)
    def fingerprint(model):
        h = hashlib.sha256()
        for name,value in model.policy.state_dict().items():
            h.update(name.encode()+value.cpu().numpy().tobytes())
        assert not model.policy.optimizer.state and model.num_timesteps==0
        assert all(param.grad is None for param in model.policy.parameters())
        return h.hexdigest()
    with th.no_grad():
        model = sb.PPO("MlpPolicy",vec,**cfg)
        policy = model.policy
        assert isinstance(policy.action_dist,DiagGaussianDistribution)
        assert model.n_envs==1 and model.get_env() is vec and not policy.squash_output
        assert model.get_vec_normalize_env() is None
        print("cấu hình",cfg,policy,policy.optimizer.defaults)
        print("mặc định",dict(clip_range_vf=model.clip_range_vf,
              sde_sample_freq=model.sde_sample_freq,rollout_buffer_class=model.rollout_buffer_class,
              rollout_buffer_kwargs=model.rollout_buffer_kwargs,tensorboard_log=model.tensorboard_log,
              verbose=model.verbose,ortho_init=policy.ortho_init,features=policy.features_extractor,
              share_features=policy.share_features_extractor,normalize_images=policy.normalize_images,
              squash_output=policy.squash_output,stats_window_size=model._stats_window_size,
              distribution=policy.action_dist,device=model.device))
        assert model.lr_schedule(0)==model.lr_schedule(1)==.0003
        assert model.clip_range(0)==model.clip_range(1)==.2
        check("log std",policy.log_std.numpy(),[-.7]*3)
        before = fingerprint(model)
        a,b = pair()
        def inference(policy,obs):
            action,value,logp = policy(th.tensor(obs[None]),deterministic=True)
            return action.numpy(),value.numpy(),logp.numpy()
        out = inference(policy,a)
        assert all(np.array_equal(x,y) for x,y in zip(out,inference(policy,b)))
        print("T05 actor, critic, logp",out)
        th.manual_seed(0)
        x = th.tensor(a[None])
        raw,_,logp = policy(x)
        preserve = raw.clone()
        clipped = np.clip(raw.numpy(),-1,1)
        assert not np.array_equal(clipped,raw.numpy())
        assert th.equal(raw,preserve)
        real = fresh()
        real.step(clipped[0])
        mu = out[0]
        oracle = -.5*np.sum(((raw.numpy()-mu)/math.exp(-.7))**2+math.log(2*math.pi)-1.4)
        check("logp thô",logp.item(),oracle,2e-6)
        print("Gaussian",raw.tolist(),"clip",clipped,"đích",clipped[0]*p.V,
              "phát",real.state.issued,"v",real.state.v,"đo",real.state.measured)
        file = OUT/("probe-"+os.environ["ATTEMPT"]+".zip")
        assert not file.exists()
        model.save(file)
        new = sb.PPO.load(file,device="cpu")
        after = fingerprint(new)
        print("trọng số",before,fingerprint(model),after)
        assert before==fingerprint(model)==after
        assert all(np.array_equal(x,y) for x,y in zip(out,inference(new.policy,a)))
        print("T11 sau cập nhật NOT_RUN, số cập nhật 0")
    vec.close()
