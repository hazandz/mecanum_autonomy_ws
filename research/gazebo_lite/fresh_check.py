from uncertainty import verify
from domain import need,dt,project
def check(row,k,parent,known):
 need(len(row)==25 and int(row[0])*dt==int(row[1])==k and row[2]==parent and int(row[3])>0 and row[3]!=parent and int(row[4])>0,'FRESH_SOURCE')
 need(known is None or known==row[2:4],'FRESH_ID')
 need(tuple(map(float.fromhex,row[5:12]))==(0,0,0,1,0,0,0),'FRESH_OFFSET')
 state=tuple(map(float.fromhex,row[12:]))
 verify(state)
 return project(state)
