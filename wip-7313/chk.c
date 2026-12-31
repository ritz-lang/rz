#define _GNU_SOURCE
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>
#include <fcntl.h>
#include <errno.h>
#include <signal.h>
#include <pthread.h>
#include <poll.h>
#include <sys/mman.h>
#include <sys/socket.h>
#include <sys/sendfile.h>
#include <sys/stat.h>
#include <sys/wait.h>
#include <sys/uio.h>
#include <netinet/in.h>
#include <arpa/inet.h>
#define P(name, ...) do { printf("%-34s", name); printf(__VA_ARGS__); printf("\n"); fflush(stdout);} while (0)
static long R(long r){ return r<0 ? -errno : r; }
static void onusr(int s){(void)s;}
static volatile long wres;
static int gfd; static char big[300000];
static void *writer(void *a){ (void)a; wres = R(write(gfd, big, sizeof big)); close(gfd); return 0; }
static void *reader1(void *a){ static char c[4]; usleep(100000); long r=R(read(*(int*)a,c,4)); return (void*)r; }
int main(void){
  char b[70000]; int p[2], q[2]; loff_t off; long r;
  signal(SIGPIPE, SIG_IGN);
  int f = open("in", O_RDWR|O_CREAT|O_TRUNC, 0644); 
  for (int i=0;i<20000;i++) b[i]='a'+i%26;
  write(f,b,20000); lseek(f,0,0);
  int o = open("out", O_RDWR|O_CREAT|O_TRUNC, 0644);
  pipe(p); pipe(q);
  off=5; r=R(splice(f,&off,p[1],0,10,0)); P("in at offset","%ld off %ld pos %ld", r,(long)off,(long)lseek(f,0,1));
  off=100; r=R(splice(p[0],0,o,&off,4,0)); struct stat st; fstat(o,&st);
  P("out at offset","%ld off %ld pos %ld size %ld", r,(long)off,(long)lseek(o,0,1),(long)st.st_size);
  r=R(splice(p[0],0,o,0,100,0)); P("out rest","%ld pos %ld",r,(long)lseek(o,0,1));
  memset(b,0,200); pread(o,b,6,0); P("bytes","%.6s",b);
  lseek(f,0,2); P("in at EOF","%ld",R(splice(f,0,p[1],0,10,0)));
  P("empty, nonblock","%ld",R(splice(p[0],0,o,0,10,SPLICE_F_NONBLOCK)));
  P("empty tee, nonblock","%ld",R(tee(p[0],q[1],10,SPLICE_F_NONBLOCK)));
  P("same pipe","%ld",R(splice(p[0],0,p[1],0,10,0)));
  P("bad flags","%ld",R(splice(p[0],0,o,0,10,0x100)));
  P("zero bytes bad fds","%ld",R(splice(-1,0,-1,0,0,0)));
  P("wrong ends","%ld %ld",R(splice(p[1],0,o,0,1,0)),R(splice(f,0,p[0],0,1,0)));
  P("bad offset","%ld",R(splice(f,(loff_t*)8,p[1],0,1,0)));
  off=-1; P("negative offset","%ld",R(splice(f,&off,p[1],0,1,0)));
  int d=open(".",O_RDONLY); r=R(splice(d,0,p[1],0,1,0)); P("directory in","%s",r==-EINVAL||r==-EISDIR?"refused":"?");
  int op=open("in",O_PATH); P("O_PATH in","%ld",R(splice(op,0,p[1],0,1,0)));
  int n=open("/dev/null",O_WRONLY); write(p[1],"hello",5); P("to /dev/null","%ld",R(splice(p[0],0,n,0,10,0)));
  write(p[1],"hello",5); P("tee","%ld",R(tee(p[0],q[1],10,0)));
  memset(b,0,20); read(p[0],b,20); read(q[0],b+10,10); P("tee both","%s %s",b,b+10);
  write(p[1],"hello",5); P("pipe to pipe part","%ld",R(splice(p[0],0,q[1],0,3,0)));
  memset(b,0,20); read(p[0],b,20); read(q[0],b+10,10); P("both","%s %s",b,b+10);
  /* closed ends */
  int c[2]; pipe(c); close(c[1]); P("eof pipe","%ld %ld",R(splice(c[0],0,o,0,1,0)),R(splice(c[0],0,q[1],0,1,0))); close(c[0]);
  pipe(c); close(c[0]); write(p[1],"x",1); P("no reader","%ld %ld",R(splice(p[0],0,c[1],0,1,0)),R(splice(f,0,c[1],0,1,0))); read(p[0],b,1); close(c[1]);
  /* sockets */
  int sv[2]; socketpair(AF_UNIX,SOCK_STREAM,0,sv); write(p[1],"socket",6);
  P("pipe to pair","%ld",R(splice(p[0],0,sv[0],0,10,0))); P("pair to pipe","%ld",R(splice(sv[1],0,p[1],0,10,0)));
  memset(b,0,20); read(p[0],b,20); P("got","%s",b);
  P("empty pair, nonblock","%ld",R(splice(sv[1],0,p[1],0,10,SPLICE_F_NONBLOCK)));
  P("pair to file","%ld",R(splice(sv[1],0,o,0,1,0)));
  close(sv[0]); P("ended pair","%ld",R(splice(sv[1],0,p[1],0,10,0))); close(sv[1]);
  int l=socket(AF_INET,SOCK_STREAM,0); struct sockaddr_in a={.sin_family=AF_INET,.sin_addr.s_addr=htonl(INADDR_LOOPBACK)}; socklen_t al=sizeof a;
  bind(l,(void*)&a,sizeof a); listen(l,1); getsockname(l,(void*)&a,&al);
  int cs=socket(AF_INET,SOCK_STREAM,0); P("connect","%ld",R(connect(cs,(void*)&a,sizeof a))); int as=accept(l,0,0);
  write(p[1],"tcpbytes",8); P("pipe to tcp","%ld",R(splice(p[0],0,cs,0,8,0))); P("tcp to pipe","%ld",R(splice(as,0,p[1],0,100,0)));
  memset(b,0,20); read(p[0],b,20); P("got","%s",b);
  off=1; P("tcp with offset","%ld",R(splice(as,&off,p[1],0,1,0)));
  int un=socket(AF_INET,SOCK_STREAM,0); write(p[1],"z",1); r=R(splice(p[0],0,un,0,1,0)); P("unconnected","%s",r<0?"refused":"?"); r=read(p[0],b,1); P("byte kept","%ld",r);
  /* packets */
  int k[2]; P("O_DIRECT","%ld",R(pipe2(k,O_DIRECT|O_NONBLOCK))); 
  P("GETFL","%d %d",fcntl(k[0],F_GETFL)&O_DIRECT,fcntl(k[1],F_GETFL)&O_DIRECT);
  write(k[1],"abc",3); write(k[1],"defg",4); P("packet reads","%ld %ld %ld",R(read(k[0],b,2)),R(read(k[0],b,100)),R(read(k[0],b,100)));
  fcntl(k[1],F_SETFL,O_NONBLOCK); write(k[1],"ab",2); fcntl(k[1],F_SETFL,O_DIRECT|O_NONBLOCK); write(k[1],"cd",2); fcntl(k[1],F_SETFL,O_NONBLOCK); write(k[1],"ef",2);
  P("mixed","%ld %ld %ld",R(read(k[0],b,100)),R(read(k[0],b,100)),R(read(k[0],b,100)));
  fcntl(k[1],F_SETFL,O_DIRECT|O_NONBLOCK); P("9000 in packets","%ld",R(write(k[1],b,9000))); P("reads","%ld %ld %ld",R(read(k[0],b,9999)),R(read(k[0],b,9999)),R(read(k[0],b,9999)));
  write(k[1],"abcd",4); P("splice out of a packet","%ld",R(splice(k[0],0,q[1],0,1,0))); P("rest","%ld",R(read(k[0],b,99))); read(q[0],b,9);
  { int m=0; while (write(k[1],"x",1)==1) m++; P("one-byte packets","%s",m>=16?"some":"few"); }
  /* a blocking write is whole */
  pthread_t t,t2; pipe(c); gfd=c[1]; memset(big,'w',sizeof big); long tot=0,g; pthread_create(&t,0,writer,0);
  while ((g=read(c[0],b,sizeof b))>0) tot+=g; pthread_join(t,0); P("300000 byte write","%ld read %ld",wres,tot); close(c[0]);
  pipe(c); gfd=c[1]; pthread_create(&t,0,writer,0); usleep(100000); read(c[0],b,5000); usleep(50000); close(c[0]); pthread_join(t,0); P("reader leaves","%s",wres>=65536&&wres<=74000?"partial":"?");
  pipe(c); struct sigaction sa={.sa_handler=onusr}; sigaction(SIGUSR1,&sa,0); gfd=c[1]; pthread_create(&t,0,writer,0); usleep(100000); pthread_kill(t,SIGUSR1); usleep(100000); tot=0; while((g=read(c[0],b,sizeof b))>0) tot+=g; pthread_join(t,0); P("signal mid write","%ld %ld",wres,tot); close(c[0]);
  /* writev past the ring */
  pipe(c); fcntl(c[1],F_SETFL,O_NONBLOCK); struct iovec iv[2]={{big,40000},{big,40000}}; r=R(writev(c[1],iv,2)); P("nonblock writev","%s",r>0?"short":"?"); close(c[0]);close(c[1]);
  /* splice waits for input, and wakes */
  pipe(c); if(!fork()){usleep(100000);write(c[1],"late",4);_exit(0);} P("late input","%ld",R(splice(c[0],0,o,0,10,0))); wait(0); close(c[0]);close(c[1]);
  pipe(c); if(!fork()){usleep(100000);write(c[1],"late",4);_exit(0);} P("late pipe to pipe","%ld",R(splice(c[0],0,q[1],0,10,0))); wait(0); read(q[0],b,9); close(c[0]);close(c[1]);
  if(!fork()){usleep(100000);write(cs,"late",4);_exit(0);} P("late tcp","%ld",R(splice(as,0,p[1],0,10,0))); wait(0); read(p[0],b,9);
  pipe(c); write(c[1],"abc",3); pthread_create(&t2,0,reader1,&c[0]); pthread_join(t2,(void**)&r); P("reader after splices","%ld",r);
  pipe(c); pthread_create(&t,0,(void*(*)(void*))0==0?reader1:0,&c[0]); pthread_kill(t,SIGUSR1); write(c[1],"ab",2); pthread_join(t,(void**)&r); P("reader and signal","%ld",r);
  { struct sigaction s2={.sa_handler=onusr}; sigaction(SIGALRM,&s2,0); pipe(c); ualarm(100000,0); P("signal ends splice","%ld",R(splice(c[0],0,o,0,1,0))); write(c[1],"k",1); P("and gives it back","%ld",R(read(c[0],b,9))); }
  /* sendfile */
  off=3; P("sendfile offset","%ld off %ld",R(sendfile(q[1],f,&off,7)),(long)off); read(q[0],b,9);
  P("sendfile 0","%ld",R(sendfile(q[1],f,0,0)));
  P("sendfile bad offset","%ld",R(sendfile(q[1],f,(off_t*)8,0)));
  int ap=open("app",O_WRONLY|O_CREAT|O_APPEND,0644); lseek(f,0,0); P("sendfile append","%ld",R(sendfile(ap,f,0,10)));
  P("splice /proc in","%s",R(splice(open("/proc/self/stat",O_RDONLY),0,p[1],0,10,0))!=0?"ok":"?");
  /* epoll on read-only page and lent pipe */
  char *ro=mmap(0,4096,PROT_READ,MAP_PRIVATE|MAP_ANONYMOUS,-1,0); write(q[1],"abc",3); P("read to read-only","%ld",R(read(q[0],ro,3)));
  char *rw=mmap(0,4096,PROT_READ|PROT_WRITE,MAP_PRIVATE|MAP_ANONYMOUS,-1,0); write(q[1],"abc",3); P("read to fresh page","%ld",R(read(q[0],rw,3)));
  mkfifo("ff",0600); int ff=open("ff",O_RDWR); write(ff,"fifo",4); P("fifo to pipe","%ld",R(splice(ff,0,q[1],0,9,0))); P("file to fifo","%ld",R(splice(f,0,ff,0,5,0)));
  /* a whole file through a pipe */
  { lseek(f,0,0); int o2=open("copy",O_RDWR|O_CREAT|O_TRUNC,0644); int pp[2]; pipe(pp); long s=0; while((r=splice(f,0,pp[1],0,65536,0))>0){ while(r>0){ long w=splice(pp[0],0,o2,0,r,0); if(w<=0){P("copy","fail %ld",R(w));break;} r-=w; s+=w;} }
    static char x[20001],y[20001]; pread(f,x,20000,0); pread(o2,y,20000,0); P("copy through a pipe","%ld %s",s,memcmp(x,y,20000)?"differs":"same"); }
  return 0; }
