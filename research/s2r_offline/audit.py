def endpoints(pub,sub,state):
 if not pub:return 'NO_PUBLISHER'
 if len(pub)!=1 or len(sub)!=1:return 'AMBIGUOUS'
 for a,name in zip([pub[0],sub[0]],['safety_lifecycle','mecanum_uart_bridge']):
  if tuple(a[:3])!=('/' ,name,'mecanum_nav_rl_interfaces/msg/SafetyLifecycleState'):return 'ENDPOINT'
  if tuple(a[3:])!=('RELIABLE','VOLATILE',10):return 'QOS'
 return {1:'UNCONFIGURED',2:'INACTIVE',3:'ACTIVE_RECHECK_SAMPLES'}.get(state,'UNKNOWN')
def epoch(old,new,age):
 # Mô tả quan hệ hai mẫu trong log. Không tạo identity hay gửi reset.
 if not 0<=age<=0.6:return 'STALE'
 if any(type(v)!=int or not 0<=v<=m for entry in (old,new) for v,m in zip(entry,[2**64-1,2**32-1,2**32-1],strict=True)):return 'INVALID'
 if new[0]<old[0]:return 'REGRESSION'
 if new[0]==old[0]:return 'REFRESH_ONLY' if old==new else 'CONFLICT'
 if new[1]==old[1]:return 'NO_EPOCH_CHANGE'
 return 'EPOCH_CHANGED_PROVENANCE_REQUIRED'
