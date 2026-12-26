import os,sys,hashlib,json,sqlite3,time,subprocess,gzip,math,struct,base64,statistics,itertools,re
from pathlib import Path as P
from collections import Counter,defaultdict
from decimal import Decimal as D
os.sched_setaffinity(0,{12})
def need(ok,*why):
 if not ok:raise ValueError(why)
def enc(x):return json.dumps(x,ensure_ascii=False,separators=(',',':'),allow_nan=False).encode()
def sha(b):return hashlib.sha256(b).hexdigest()
def H(x):return sha(enc(x))
def read(p):return json.loads(p.read_bytes())
def digest(p):
 with p.open('rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()
def gap(a,b,box):
 wall=3.77-max(map(abs,(*a[:2],*b[:2])))
 if box is None:return wall
 l,r,d,u=box
 x,y=a[:2];dx=b[0]-x;dy=b[1]-y
 low,high=0.,1.
 for c,v,lo,hi in [(x,dx,l,r),(y,dy,d,u)]:
  if v:
   s,t=sorted([(lo-c)/v,(hi-c)/v])
   low=max(s,low);high=min(t,high)
  elif c<lo or c>hi:high=-1
 if low<=high:return min(wall,-.23)
 def end(i,j):return math.hypot(max(l-i,0,i-r),max(d-j,0,j-u))
 best=min(end(x,y),end(*b[:2]))
 if dx or dy:
  for i in (l,r):
   for j in (d,u):
    z=((i-x)*dx+(j-y)*dy)/(dx*dx+dy*dy)
    if 0<z<1:best=min(best,math.hypot(x+z*dx-i,y+z*dy-j))
 return min(wall,best-.23)
def reader(f):
 with (gzip.open(f,'rb') if f.suffix=='.gz' else f.open('rb')) as stream:
  for line in stream:
   need(line.endswith(b'\n'))
   yield json.loads(line)
def take(stream):
 a=next(stream,None);need(a is not None,'thiếu dòng');return a
import numpy as np
X,F,K,R,S,W,T,G=[P(os.environ[k]) for k in 'XFKRSWTG']
J=os.environ['J']
def guard():
 need(not (F/'STOP').exists() and time.clock_gettime(7)-213542.50<1110)
def rand(k,n,t):
 return np.random.Generator(np.random.PCG64([t,*k.encode(),n])).normal(0,[.002,.002,.005])
def stream(k,n):
 return sha(np.array([rand(k,n,10*j) for j in range(1,301)],dtype='<f8').tobytes())
