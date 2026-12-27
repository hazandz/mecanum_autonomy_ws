"""Đọc theo symbol và section ELF32 little endian, đối chiếu hash manifest độc lập với readelf."""
import struct,hashlib,sys,yaml,rfc8785
from pathlib import Path
d=Path(sys.argv[1])
for p in sorted(d.glob('*.elf')):
 b=p.read_bytes()
 assert b[:6]==b'\x7fELF\x01\x01' and struct.unpack_from('<H',b,18)[0]==40
 h=struct.unpack_from('<16sHHIIIIIHHHHHH',b)
 secs=[struct.unpack_from('<10I',b,h[6]+i*h[11]) for i in range(h[12])]
 found=[]
 for s in secs:
  if s[1]!=2:continue
  strings=secs[s[6]][4]
  for pos in range(s[4],s[4]+s[5],s[9]):
   name,va,size,_,__,sec=struct.unpack_from('<IIIBBH',b,pos)
   if b[strings+name:strings+name+29].split(b'\0')[0]!=b'mecanum_hardware_config_hash':continue
   addr=secs[sec][4]+va-secs[sec][3];assert size==32
   found.append(b[addr:addr+32]);print(p.name,hashlib.sha256(b).hexdigest(),hex(addr),found[-1].hex())
 assert len(found)==1
for p in sorted(d.glob('hardware_manifest*.yaml')):
 j=yaml.safe_load(p.read_bytes())
 print(p.name,hashlib.sha256(p.read_bytes()).hexdigest(),hashlib.sha256(b'mecanum_hardware_config_hash/v1\0'+rfc8785.dumps(j)).hexdigest())
