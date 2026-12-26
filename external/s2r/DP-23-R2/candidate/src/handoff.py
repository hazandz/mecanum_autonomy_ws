"""Một đích callback ổn định suốt đời server, kể cả khi bind đồng thời."""
from threading import Lock
from collections import deque
from wire import require

class Handoff:
 def __init__(self):
  self.lock=Lock()
  self.pending=deque()
  self.last=self.sink=self.error=None
  self.closed=False
  self.delivered=0
 def __call__(self,row):
  with self.lock:
   try:
    require(not self.closed and self.error is None,'post/stopped')
    world,link,i,t,data=row
    require(data is not None and (self.last is None or self.last==(world,link,i-1,t-10000000)),'post/iteration')
    self.last=world,link,i,t
    if self.sink is None:
     require(len(self.pending)<3500,'post/overflow')
     self.pending.append(row)
    else:
     self.sink(row)
     self.delivered+=1
   except BaseException as e:
    if self.error is None:self.error=e
    raise
 def bind(self,sink):
  with self.lock:
   require(not self.closed and self.sink is None and self.error is None,'post/bind')
   self.sink=sink
   try:
    while self.pending:
     sink(self.pending[0])
     self.pending.popleft()
     self.delivered+=1
   except BaseException as e:
    self.error=e
    raise
 def stop(self):
  with self.lock:
   self.closed=True
   if self.error:raise self.error
   require(not self.pending and self.sink is not None and self.delivered,'post/incomplete')
   return [self.delivered,list(self.last)]
