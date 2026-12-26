from meter import *
src=(P(os.environ['P'])/'candidate.py').read_text()
a=src[:src.index('def static_checks()')].replace('from pins import manifest,plancheck','').replace("plan=read(S/'config.json')","plan=read(F/'plan.json')").replace("frozen=read(W/'plan.json')\nassert frozen==plancheck()","frozen=plan")
b=src[src.index('samples=[]'):src.index('def budget()')]
d=src[src.index('class Sink:'):src.index(' ref=next(events)',src.index('def load_policy'))]
with (W/'once.py').open('x') as f:
 f.write(a+b+d+' assert std==read(os.environ["E39"]+"/preflight.json")["std"]\n return pol,fp,ck,h\n')
