from pathlib import Path
p=Path('src/packet.py')
s=p.read_text().replace("'preflight_hang','save_failure'","'preflight_hang','save_failure','term_missing','term_wrong','term_crash','term_late','term_io','term_inconsistent'")
s=s.replace('  worker=os.fork()',"""  idread,idwrite=os.pipe2(os.O_NONBLOCK|os.O_CLOEXEC)
  worker=os.fork()""")
s=s.replace('   try:answer=finish(ctx,result,trace,fault,live)',"""   os.close(idread)
   record=receipts.describe('terminal',ctx['session'])
   if fault=='term_wrong':record['birth']+=1
   if fault!='term_missing':receipts.emit(idwrite,record)
   os.close(idwrite)
   try:answer=finish(ctx,result,trace,fault,live)""")
s=s.replace('   raw=dump(answer)',"""   if fault=='term_crash':os._exit(86)
   if fault=='term_inconsistent':answer['seal']='0'*64
   if fault=='term_late':time.sleep(8)
   raw=dump(answer)""")
s=s.replace('  os.close(writer)\n  audit=[]',"""  os.close(writer)
  os.close(idwrite)
  audit=[]
  records=[]
  answer={}
  verified=False""")
s=s.replace("   require(monitor(worker,limit-50000000", """   if fault=='term_late':limit=min(limit,t+5*SEC)
   require(monitor(worker,limit-50000000""")
s=s.replace("""   require(now()<limit,'outer/deadline')
  except Exception as e:answer=dict(accepted=False,error=reason(e),status='EVIDENCE_INCOMPLETE')
  finally:os.close(reader)
  return dict(answer,trace=trace,terminal=audit,finished=now())""","""   require(now()<limit,'outer/deadline')
  except Exception as e:answer=dict(accepted=False,error=reason(e),status='EVIDENCE_INCOMPLETE')
  finally:os.close(reader)
  home=session(ctx['session'])
  try:
   records=receipts.read_pipe(idread)
   rec,=records
   _,_,who,parent,uid,birth,fd=audit[0]
   ref=receipts.describe('terminal',ctx['session'])
   ref.update(pid=worker,parent=os.getpid(),birth=birth,at=rec['at'])
   require(rec==ref and who==worker and parent==os.getpid() and uid==os.getuid()
           and rec['exe']==ctx['executable'] and fd>=0 and audit[0][1]=='pin'
           and t<=rec['at']<=audit[-1][0],'terminal/identity')
   require([x[1] for x in audit]==['pin','reap','residue'] and audit[1][2:]==[worker,0]
           and audit[-1][2]=={} and rec['at']<=audit[1][0],'terminal/reap')
   verified=True
  except Exception as e:
   answer=dict(accepted=False,status='EVIDENCE_INCOMPLETE',error=reason(e),worker_result=answer)
  finally:os.close(idread)
  limit=min(limit,result.get('deadline',cap))
  return closure(ctx,home,result,trace,audit,records,verified,answer,limit,fault)""")
s+="""

def closure(ctx,home,result,trace,audit,records,verified,answer,limit,fault):
 # ACK.json và readback.json là biên nhận trung gian. Watchdog còn giữ flock.
 # Chỉ xác nhận sau khi lưu, đồng bộ và đọc lại hồ sơ sau reap cuối.
 hashes={}
 state=st.ZONE/'state'/ctx['packet']
 status='EVIDENCE_INCOMPLETE'
 try:
  require(load(state)==dump(ctx),'final/state')
  hashes['consume']=sha(load(state))
  for name in ('launch.json','outer.json','pending.json','supervisor.json','incomplete.json',
               'failure.json','ACK.json','ACK.sha256','readback.json','writer/manager.json'):
   if os.path.lexists(home/name):hashes[name]=sha(load(home/name))
  if verified and 'ack' in answer:
   ack=parse(load(home/'ACK.json'))
   seal=parse(load(home/'readback.json'))
   outer=parse(load(home/'outer.json'))
   require(outer['context']==ctx and outer['trace']==parse(dump(trace)) and outer['transaction']==result,
           'final/outer')
   require(ack['context']==dict(ctx,consume=hashes['consume'],pin=list(st.pin(home)))
           and ack['context']==parse(load(home/'launch.json')) and hashes['launch.json']==ack['launch']
           and hashes['pending.json']==result['pending'] and hashes['supervisor.json']==ack['supervisor_sha256']
           and hashes['outer.json']==ack['watchdog']==seal['watchdog']
           and hashes['ACK.json']==load(home/'ACK.sha256').decode()==answer['ack']==seal['ack']
           and hashes['readback.json']==answer['seal'],'final/hash')
   require(ack==dict(parse(load(home/'pending.json')),watchdog=hashes['outer.json'],
            transaction_reaped=True,recorded=ack['recorded']) and
           seal==dict(watchdog=ack['watchdog'],ack=answer['ack'],session=ctx['session'],
                      packet=ctx['packet'],readback=answer['readback'],deadline=limit,errors=ack['errors'])
           and ack['first']==answer['first']==next(iter(ack['errors']),None)
           and answer['diagnosis']==ack['diagnosis'] and answer['accepted'] is (not ack['errors'])
           and answer['session']==ctx['session'] and ack['deadline']==limit==answer['deadline']
           and ack['prepared']<=outer['at']<=ack['recorded']<=seal['readback']<=answer['committed']
           <=audit[1][0]<=audit[-1][0]<limit,'final/binding')
   require(ack['evidence']==receipts.evidence(home,ack['context'],ack['manager_sha256']),'final/accounting')
   status='RECORDED'
  else:require(not answer.get('accepted'),'final/missing')
  finished=now()
  accepted=status=='RECORDED' and answer.get('accepted') is True
  doc=dict(context=ctx,trace=trace,terminal=audit,records=records,verified=verified,finished=finished,
           deadline=limit,files=hashes,result=answer,status=status,
           cleanup='VERIFIED' if accepted else 'CLEANUP_UNKNOWN')
  if fault=='term_io':raise OSError('final/io')
  h=save(home/'closure.json',dump(doc))
  require(load(home/'closure.json')==dump(doc) and sha(load(home/'closure.json'))==h,'final/readback')
  if status=='RECORDED':
   require(now()<limit,'final/timeout')
   final=dict(closure=h,session=ctx['session'],packet=ctx['packet'],deadline=limit,
              accepted=accepted,finished=finished,readback=now())
   key=save(home/'final.json',dump(final))
   require(sha(load(home/'final.json'))==key and sha(load(home/'closure.json'))==h
           and load(state)==dump(ctx) and now()<limit,'final/seal')
   return dict(answer,trace=trace,terminal=audit,finished=finished,closure=h,final=key,confirmed=now())
  return dict(answer,accepted=False,trace=trace,terminal=audit,finished=finished,closure=h,status=status)
 except Exception as e:
  failed=dict(context=ctx,accepted=False,error=reason(e),trace=trace,terminal=audit,records=records,
              verified=verified,files=hashes,result=answer,finished=now(),deadline=limit,
              status='EVIDENCE_INCOMPLETE',cleanup='CLEANUP_UNKNOWN')
  try:failed['negative']=save(home/'closure-failure.json',dump(failed))
  except Exception as err:failed['storage_error']=reason(err)
  return failed
"""
p.write_text(s)
