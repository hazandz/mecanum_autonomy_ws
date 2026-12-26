from integrity import *
import resource
monitor()
env=json.loads((R/'logs/target/command.json').read_text())['env']
for key in ['HOME','TMPDIR','TMP','TEMP','XDG_CACHE_HOME','XDG_CONFIG_HOME','XDG_DATA_HOME','ROS_LOG_DIR','ROS_HOME']:env[key]=str(O)
env.update(C=str(C),R=str(R),PYTHONPATH=str(R)+':'+env['PYTHONPATH'],PYTHONDONTWRITEBYTECODE='1')
for mode in sys.argv[1:]:
 assert mode in ('R3','R06c')
 cmd=['/usr/bin/python3','-Bs',str(O/'eviction.py'),mode]
 print(cmd,flush=True)
 result=subprocess.run(cmd,cwd=O,env=env,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,timeout=15)
 assert len(result.stdout)<100000
 print(result.stdout.decode(),result.returncode,resource.getrusage(resource.RUSAGE_CHILDREN).ru_oublock,flush=True)
 monitor()
 assert result.returncode==0
