import os
R=os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
import sys,pickle,collections as C,struct,random,re
sys.path.insert(0,R);sys.dont_write_bytecode=True
import rof_script as S
o=pickle.load(open(R+'/dev/snc.pkl','rb'));K,_=pickle.load(open(R+'/dev/kinds.pkl','rb'));c=C.Counter();seen={};left=C.Counter()
K['audio']=K['sound']|K['voice']
for e,i,p,b in o:
    if b in seen: c['copy']+=1;continue
    seen[b]=1
    try: f=S.Script(b);t=f.lines()
    except Exception as x: c['ERR '+repr(x)]+=1;continue
    c['ok']+=1;c['steps']+=len(f.steps);c['lines']+=sum(a is not None for a,_ in t)
    for a,l in t:
        if l.startswith(('push','operator')): left[l.split()[0]]+=1
        if 'cmd_' in l: c['unnamed']+=1
        elif '?(' in l: c['guessed']+=1
    for k,n in f.files(): c[k,'known' if n in K[k] else 'not in archive']+=1
    r=random.Random(1)
    for n in [r.randrange(len(b)) for _ in range(4)]:
        h=struct.unpack_from('<12I',b);need=4*max(h[4]+h[5],h[6]+h[7],h[8]+h[9])
        try: S.Script(b[:n]);c['cut accepted',n>=need]+=1
        except S.ScriptError: c['cut refused',n>=need]+=1
print(c);print(left)
