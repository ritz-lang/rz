import re,sys,os
root=os.getcwd(); out=sys.argv[1]
s=open('projects/harland/tools/deckard_monorepo_session.py').read()
def sub(a,b):
    global s
    assert s.count(a)==1,(s.count(a),a); s=s.replace(a,b)
sub("sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))",f"sys.path.insert(0, {root+'/projects/harland/tools'!r})")
sub('site = f"http://{HOST}:{files_port}"','site = f"http://10.0.2.2:{files_port}"')
sub('for name in ("ca.pem", "want.sha256", "stat.sh"):','for name in ("want.sha256", "stat.sh"):')
sub('''        run("deckard config --file /tmp/gitconfig --set http.sslCAInfo /tmp/ca.pem; echo $?",
            "http.sslCAInfo set", ok)
''','')
sub('deckard clone https://{HOST}:{tls_port}/rz.git {GUEST_ROOT}','deckard clone {os.environ["LIVE_URL"]} {GUEST_ROOT}')
sub('        run("cd /; echo $?", "cd out of the clone", ok)','''        run(f"deckard -C {GUEST_ROOT} log --max-count=1", "the guest's HEAD is git's",
            lambda ls: any(x == "commit " + os.environ["LIVE_HEAD"] for x in ls))
        run("cd /; echo $?", "cd out of the clone", ok)''')
open(out+'/live_session.py','w').write(s)
b=open('projects/harland/tools/test_deckard_monorepo_boot.sh').read()
def bs(a,c):
    global b
    assert b.count(a)==1,(b.count(a),a); b=b.replace(a,c)
bs('SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"',f'SCRIPT_DIR="{root}/projects/harland/tools"\nLIVE_DIR="{out}"\n: "${{LIVE_URL:?}}"')
# system resolver: DHCP's, no fixture
i=b.index('fixture_start "$WORK/dns.log"'); j=b.index('python3 "$HARLAND_DIR/tools/mkinitramfs.py"'); b=b[:i]+b[j:]
bs('    --file "$WORK/resolve.toml:/etc/resolve.toml" \\\n','')
bs('''    monorepo_mirror "$WORK/served" "$ROOT_DIR" "$COMMIT" &&
    git clone -q --no-local "$WORK/served/rz.git" "$WORK/reference"''','    GIT_TERMINAL_PROMPT=0 git clone -q "$LIVE_URL" "$WORK/reference"')
i=b.index('echo "=== mirror:'); j=b.index('LIFETIME=$((')
b=b[:i]+'export LIVE_HEAD="$(git -C "$WORK/reference" rev-parse HEAD)"\necho "=== reference: git clone of $LIVE_URL at $LIVE_HEAD, $(date -u +%FT%TZ)"\n'+b[j:]
i=b.index('monorepo_serve "$WORK/served"'); j=b.index('exec {files_fd}<')
b=b[:i]+'TLS_PORT=443\n'+b[j:]
bs('"$SCRIPT_DIR/deckard_monorepo_session.py"','"$LIVE_DIR/live_session.py"')
i=b.index('grep -aqF "query git.corp.test'); j=b.index('if [ "$rc" -ne 0 ]'); b=b[:i]+b[j:]
b=b.replace('deckard clone https://git.corp.test:$TLS_PORT/rz.git /home/rz','deckard clone $LIVE_URL /home/rz')
b=re.sub(r'echo "PASS: /bin/deckard clones.*"','echo "PASS: guest clone of $LIVE_URL at $LIVE_HEAD: every path is git\'s"',b)
open(out+'/live_boot.sh','w').write(b)
