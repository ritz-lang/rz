import sys,zlib,struct,re
for f in sys.argv[1:]:
    w,h=map(int,re.search(r'(\d+)x(\d+)',f).groups()); d=open(f,'rb').read()
    raw=bytearray(); prev=bytes(w*3)
    for y in range(h):
        r=d[y*w*4:(y+1)*w*4]; row=bytearray(w*3)
        row[0::3]=r[0::4];row[1::3]=r[1::4];row[2::3]=r[2::4]
        raw.append(2); raw+=bytes((a-b)&255 for a,b in zip(row,prev)); prev=bytes(row)
    c=lambda t,b:struct.pack('>I',len(b))+t+b+struct.pack('>I',zlib.crc32(t+b))
    open(f[:-4]+'png','wb').write(b'\x89PNG\r\n\x1a\n'+c(b'IHDR',struct.pack('>IIBBBBB',w,h,8,2,0,0,0))+c(b'IDAT',zlib.compress(bytes(raw),9))+c(b'IEND',b''))
