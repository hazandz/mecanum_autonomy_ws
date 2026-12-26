from pathlib import Path
import hashlib,json,time,os
R=Path('/home/hazan/ppo_experiments/EXP_C2_v1_1')
J='3f5caf5392a6302ccfc6cb893a6b099d'
W=R/('PPO_C2_16_'+J)
D=R/'evidence'/('PPO-C2-16-'+J)
E=R/'evidence/PPO-C2-10-b4fd9006913a8c7663faf92f23d3b083'
S=R/'PPO_C2_10_b4fd9006913a8c7663faf92f23d3b083/round1'
P=R/'evidence/PPO-C2-02-R1-81528369be870674863bba561f4bd04d'
L=R/'evidence/PPO-C2-06-e6cf6b868a59b38d94bf65e3b3eb7fe4'
def elapsed():return max(time.clock_gettime(7)-95515,time.monotonic()-92823)
def sha(p):
 assert p.resolve(strict=True)==p and p.is_relative_to(R) and p.is_file(),p
 with p.open('rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()
def verify():
 for root,name,count,h in [(E,'manifest',262,'bb5741c85f86b73edbecdc1a2192ebfeb4938e32e73c7d4b96dcdfacd3da08a0'),(E,'round1/lock',53,'57d5f13d33e0afb8123c314b37e7e9b6d2750fa3ba8bda2fb0107b4e0e5693bd'),(P,'manifest',288,'4589873f0dc0cbc187d22fe9ca58d217baeb238dc1d18625ebd1cf45b63db982'),(L,'manifest',406,'b6a977e08274e1d9c086aec9a5ff84b15d96c4b86e60833677d4fe0fe57c9b8c'),(L,'round1/lock',31,'cfa23ffb95870f16cc3b0fd6acf940111cafd0ada901c38ec4cad9074c42f2ba')]:
  m=root/(name+'.sha256')
  assert sha(m)==h,(m,sha(m))
  lines=m.read_text().splitlines()
  assert len(lines)==count
  for line in lines:
   hh,file=line.split(maxsplit=1)
   assert sha(R/file)==hh,file
  print(name,count,h)
 assert sha(P/'P1_2/ck50/model.zip')=='4efea91ea66cba4df2dc291e95cb263acd9ed30ab2265053b6f4f8a36a29d4d1'
 assert sha(S/'C/round2/proxy.py')=='b9812b94d72bc3dbbfbaa624f3ee80d632541f1c4726d9d4ad5a1464594b7835'
 print('F R1 OK',elapsed())
