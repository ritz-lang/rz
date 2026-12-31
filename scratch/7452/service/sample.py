import socket,re,sys,time,collections
s=socket.socket(socket.AF_UNIX); s.connect(sys.argv[1]); s.settimeout(5)
def rd():
    b=b''
    while not b.endswith(b'(qemu) '): b+=s.recv(65536)
    return b.decode(errors='replace')
rd(); out=open(sys.argv[3],'w'); end=time.time()+float(sys.argv[2])
while time.time()<end:
    s.sendall(b'info registers -a\n'); t=rd()
    for m in re.finditer(r'CPU#(\d+)\s*\n(.*?)(?=CPU#|\(qemu\))',t,re.S):
        g=m.group(2); rip=re.search(r'RIP=(\w+)',g); cs=re.search(r'CS =(\w+)',g); hlt=re.search(r'HLT=(\d)',g); cr3=re.search(r'CR3=(\w+)',g)
        out.write(f"{time.time():.3f} {m.group(1)} {rip.group(1)} {cs.group(1)} {hlt.group(1)} {cr3.group(1)}\n")
    time.sleep(0.005)
