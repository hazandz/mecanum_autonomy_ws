import sys,os,math,json,traceback
from pathlib import Path
from decimal import Decimal as D,localcontext
sys.path[:0]=[os.getcwd(),str(Path(__file__).parent)]
import test_c2 as c
import reference as ref
import numpy as np
cases=json.loads((c.ROOT/'cases.json').read_text())
mid=c.BOUNDS['mid']
def drive(script):
    e,_=c.env('mid')
    rows=[]
    for a in c.commands(script):
        o,_,term,trunc,i=e.step(a)
        assert not term and not trunc
        rows.extend(e.last_ticks)
    return e,rows,o,i

def main():
    e,_,o,_=drive(cases['a'])
    failures=[]
    for name,pose,k in [('a',e.state.p,0),('b',tuple(cases['b']),30)]:
        j=k+180
        raw=c.p.rays(pose,c.MID)
        scan=c.p.sectors(c.p.ANGLES,raw,(.1,8.))[0]
        wall=ref.edges(pose,(-4,4,-4,4))
        box=ref.edges(pose,mid)
        truth=[min(u,v) for u,v in zip(wall,box)]
        expected=min(truth[j:j+5])/8
        theta=math.radians(k)+pose[2]
        print(name,pose,[float(x).hex() for x in pose], 'góc float',theta,'sin',math.sin(theta),'8eps',8*np.finfo(float).eps)
        with localcontext(prec=90):
            for cast in [D.from_float,lambda x:D(str(x))]:
                x,y,yaw=map(cast,pose)
                l,r,b,t=map(cast,mid)
                # tan(yaw)>yaw>0 nên dùng cận dưới cho ca a.
                slope=D(1)/D(3).sqrt() if k else yaw
                print('độ lệch mép trên',cast.__name__,y+(l-x)*slope-t)
        print('tia',raw[j:j+5].tolist(),'chuẩn',truth[j:j+5],'hộp',box[j:j+5])
        print('sector',j//5,repr(float(scan[j//5])),expected,'sai số',float(scan[j//5])-expected,'obs',float(o[36]) if not k else None)
        print('oracle tại bản đang xét',c.oracle.laser(pose,mid)[1][j//5])
        assert all(math.isinf(a) for a in box[j:j+5])
        if abs(scan[j//5]-expected)>c.T or (not k and abs(float(o[36])-expected)>c.OBS):
            failures.append(name)
    script=c.CFG['short']+cases['append']
    e,rows,o,i=drive(script)
    with localcontext(prec=90):
        rear=D('.33')
        index=next(j for j,row in enumerate(rows) if row[2][0]>rear)
        t,(u,v),(x,y),*_=rows[index]
        yc=v+(y-v)*(rear-u)/(x-u)
        def d(x,y):return ((D('.95')-x)**2+y*y).sqrt()
        nearest=min(d(*a[2]) for a in rows[index:])
        advance=next((a[0] for a in rows[index:] if a[2][0]>=x+D('.25') and d(*a[2])<=d(x,y)-D('.25')),None)
        print('A02',script,len(rows),t,x,y,rows[-1][2], 'hở',min(a[-1] for a in rows))
        print('giảm liên tục',d(rear,yc)-nearest,'giảm tick',d(x,y)-nearest,'chuẩn advance',advance)
        assert advance is None and d(rear,yc)-nearest>=D('.25')>d(x,y)-nearest
    try:
        m=c.classify(rows,e.goal,i['reason'],mid)
        print(m)
        assert not m['clean'] and m['pass_tick']==t and m['advance_tick'] is None
    except ValueError as ex:
        if str(ex)!='hai quy ước qua mặt sau không đồng nhất':raise
        traceback.print_exc(file=sys.stdout)
        failures.append('A02')
    print('sai khác',failures)
    return int(bool(failures))
if __name__=='__main__':sys.exit(main())
