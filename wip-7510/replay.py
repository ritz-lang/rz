import json,glob,sys
P='/home/aaron/.claude/projects/-home-aaron-dev-ritz-lang-rz-task-7510/*/tool-results/mcp-adele-context-get_conversation_messages-*.txt'
ms={}
for p in glob.glob(P):
    d=json.load(open(p))
    if d['room_id']=='ritz-task-7496':
        for m in d['messages']: ms[m['id']]=m
f='/home/aaron/.cache/adele-tmp/ritz-task-7510/old/projects/lx/src/lxk.ritz'
s=open(f).read(); n=0
for k in sorted(ms):
    m=ms[k]; t=(m.get('metadata') or {}).get('tool') or {}; i=t.get('input') or {}
    if t.get('name')!='Edit' or not i.get('file_path','').endswith('lxk.ritz') or not '2026-12-28T09:06'<m['timestamp']<'2026-12-28T10:04': continue
    c=s.count(i['old_string']); print(m['timestamp'][11:19],'matches',c)
    if 'race' not in i['new_string'] and 'TRACE' not in i['new_string']:
        print('  skipped, in the commit:',i['new_string'][:60]); continue
    if c!=1: sys.exit('STOP: '+i['old_string'][:200])
    s=s.replace(i['old_string'],i['new_string']); n+=1
open(f,'w').write(s); print('applied',n)
