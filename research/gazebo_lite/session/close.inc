 log('Kết thúc',len(clock),len(scans),tf)

 def owned():
  return [(x,Path('/proc/'+x+'/comm').read_text().strip()) for x in (cg/'cgroup.procs').read_text().split() if Path('/proc/'+x+'/comm').exists()]
 okstop=False
 try:
  if not pub or not clock:raise RuntimeError('Thiếu điều kiện đóng phiên')
  zero_start=time.monotonic_ns()
  send('shutdown',zero)
  if not __debug__:raise RuntimeError('Thiếu kiểm tra bắt buộc')
  log('Trước stop',owned())
  target,=[int(x) for x,k in owned() if k=='ruby']
  args=Path(f'/proc/{target}/cmdline').read_bytes()
  assert world.encode() in args and b'gz' in args
  assert children['gazebo'].poll() is None
  child=os.pidfd_open(target)
  try:
   import select
   part=os.environ['GZ_PARTITION']
   assert part==cg.name[:-8] and part.startswith('b23-lite-b2edc5a8-')
   assert ('GZ_PARTITION='+part).encode() in Path(f'/proc/{target}/environ').read_bytes().split(b'\0')
   # Xác minh cả hai đầu vào đã nhận zero. Không chạy thêm tick.
   for name in ('VelocityControl','MecanumDrive'):
    if name not in readers:
     assert seq==1
     readers[name]=open(Path.home()/(name+'.csv'))
    f=readers[name]
    limit=time.monotonic()+1.
    while time.monotonic()<limit:
     index=f.tell();row=f.readline()
     if not row.endswith('\n'):
      f.seek(index);time.sleep(.0003);continue
     tag,mono,ns0,it,num,*values=row.strip().split(',')
     if tag!='rx':continue
     assert int(num)==0 and int(ns0)==clock[-1] and len(values)==3 and not any(map(float,values)) and int(mono)>=zero_start
     log('Nhận zero cuối',name,mono,ns0)
     break
    else:raise TimeoutError(name)
   # Chỉ chờ actor sau receipt zero, khi thế giới tạm dừng.
   # Chỉ chờ callback cuối khi đã có hai receipt zero. Không phát thêm lệnh hay tiến clock.
   if clock[-1]%100000000==0:
    final_ns=clock[-1]
    wait(lambda:final_ns in raw)
    assert clock[-1]==final_ns
    log('Đã nhận scan cuối',final_ns,time.monotonic_ns())
   if "control" in children:ctrl.stdin.close();ctrl.wait(timeout=3)
   actor.stdin.close()
   try:arc=actor.wait(timeout=5)
   except sp.TimeoutExpired:
    actor.send_signal(signal.SIGINT);arc=actor.wait(timeout=5)
    if arc==0:arc=-1
   log('actor rc',arc,actor.pid,time.monotonic_ns())
   # Ngừng các client ROS của phiên khi máy chủ còn sống.
   for name in ('bridge','rsp'):
    client=children[name]
    assert client.poll() is None and str(client.pid) in [x for x,k in owned()]
    log('SIGINT client',name,client.pid,time.monotonic_ns())
    client.send_signal(signal.SIGINT)
    assert client.wait(timeout=5)==0
    log('Đã đóng client',name,time.monotonic_ns())
   assert children['control'].returncode==0
   root=Path.home()
   assert root.resolve()==(Path.cwd()/'home').resolve()
   assert not any(root.glob('close.*'))
   request=time.monotonic_ns()
   key=f'{part} {target} {clock[-1]} {epoch} {request}'
   log('Yêu cầu Stop khi tạm dừng',key)
   with (root/'close.new').open('x') as f:print(key,file=f)
   os.link(root/'close.new',root/'close.request')
   assert select.select([child],[],[],5)[0]
   exited=time.monotonic_ns()
   log('Đã thoát',target,exited)
   ack,=(root/'close.ack').read_text().splitlines()
   echoed,begin,done=ack.rsplit(' ',2)
   assert echoed==key and request<=int(begin)<=int(done)<=exited
   render,=(root/'close.render').read_text().splitlines()
   who,when=map(int,render.split())
   assert who==target and int(begin)<=when<=exited
   log('ACK Stop đồng bộ và RenderTeardown',ack,render)
   journal,=root.glob('.gz/sim/log/*/server_console.log')
   recorded=journal.read_text()
   assert 'Stopping Gazebo' not in recorded and 'Server received signal' not in recorded
   assert all(v in recorded for v in ['Shutting down gz-sim-server','SensorsPrivate::RenderThread stopped'])
   log('Đã xác nhận nhật ký server',target)
  finally:os.close(child)
  children['gazebo'].wait(timeout=5)
  log('Thoát gazebo',children['gazebo'].returncode,owned())
  okstop=children['gazebo'].returncode==0 and 'process has finished cleanly' in Path('gazebo.log').read_text() and not any(a in Path('gazebo.log').read_text() for a in ('SIGINT','SIGTERM','SIGKILL','Segmentation fault','process has died','Stack trace'))
 except Exception as e:
  log('Lỗi dừng',repr(e))
  if actor.poll() is None:
   actor.stdin.close()
   actor.wait(timeout=5)
 for name,p in reversed(children.items()):
  if p.poll() is None:
   okstop=False
   log('SIGINT',name);os.killpg(p.pid,signal.SIGINT)
 for name,p in children.items():
  try:p.wait(timeout=6)
  except sp.TimeoutExpired:
   log('SIGTERM',name);os.killpg(p.pid,signal.SIGTERM);p.wait(timeout=2)
   okstop=False
  log(name,'rc',p.returncode)
 # SIGINT có thể đã đóng context khi spin_once bị ngắt. Vẫn giữ lỗi gốc.
 context=node.context
 node.destroy_node()
 rclpy.try_shutdown(context=context)
 assert not context.ok()
 met();log('end',datetime.datetime.now().astimezone().isoformat(),owned())
 if not (okstop and all(p.returncode==0 for p in children.values()) and sorted(x for x,k in owned())==sorted([str(os.getpid()),os.environ['MONITOR']])):raise RuntimeError("Phiên đóng không hợp lệ")
