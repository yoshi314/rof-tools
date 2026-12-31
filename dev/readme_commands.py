# README commands at the same time; a command waits for every earlier command that names the same output path
import re,subprocess,os,shutil,threading,concurrent.futures as cf,time
import tempfile
P=os.path.dirname(os.path.dirname(os.path.abspath(__file__)))+'/';W=tempfile.mkdtemp(prefix='rof_readme_',dir=os.path.expanduser('~'))
for f in os.listdir(P):
    if not f.startswith('__') and f!='out': os.symlink(P+f,W+'/'+f)
s=open(P+'README.md').read();B=re.findall(r'```sh\n(.*?)```',s,re.S);C=[]
for c in [x for b in B for x in b.strip().splitlines()]:
    if 'rof_scene.py --all' in c or 'rof_view.py' in c or 'extract out/all --normal' in c or c.startswith('./extract_') or c.startswith('for e in'): print('skipped |',c); continue
    if c.startswith('for id'): c=c.replace("{ print $1 }' list.csv)","{ print $1 }' list.csv | sed -n '1p;40p;700p;2500p')")
    if c in C: continue
    C.append(c)
key=lambda c:{('/'.join(p.split('/')[:2])) for p in re.findall(r'out/[\w./$-]+',c)}|set(re.findall(r'(?<![\w/])[\w-]+\.csv',c))
def wild(c): return any('$' in k for k in key(c)) or re.search(r'\bout(\s|$)',c) or c.startswith(('for','make','pip','cd','mkdir'))
done=[threading.Event() for _ in C]
def run(i):
    for j in range(i):
        if wild(C[i]) or wild(C[j]) or key(C[i])&key(C[j]): done[j].wait()
    t=time.time(); r=subprocess.run(['zsh','-fc',C[i]],cwd=W,capture_output=True,text=True); done[i].set()
    return r.returncode,time.time()-t,(r.stdout+r.stderr).strip().splitlines()[-2:]
with cf.ThreadPoolExecutor(len(C)) as p:
    sem=None; R=list(p.map(run,range(len(C))))
for c,(e,t,o) in zip(C,R): print('exit',e,'| %5.1fs |'%t,c[:110]); [print('     ',x[:150]) for x in o if e or 'rof_tables' in c]
print('ok',sum(r[0]==0 for r in R),'of',len(R))
shutil.rmtree(W)
