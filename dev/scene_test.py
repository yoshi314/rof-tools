import os
R=os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
import sys,pickle,io,json,struct,math,hashlib,collections as C,multiprocessing as mp,time
sys.path.insert(0,R);sys.dont_write_bytecode=True
import numpy as np,rof_scene as S
from rof_script import Script
D={}
for e,i,p,b in pickle.load(open(R+'/dev/snc.pkl','rb')): D.setdefault(hashlib.md5(b).digest(),((e,i),bytes(b)))
D=list(D.values())
def parse(b):
    assert b[:4]==b'glTF' and struct.unpack_from('<I',b,8)[0]==len(b)
    n=struct.unpack_from('<I',b,12)[0];j=json.loads(b[20:20+n]);bn=b[28+n:]
    def acc(i):
        a=j['accessors'][i];v=j['bufferViews'][a['bufferView']];c={'SCALAR':1,'VEC3':3,'VEC4':4}[a['type']];t={5126:'<f4',5125:'<u4'}[a['componentType']]
        assert v['byteOffset']+v['byteLength']<=len(bn) and v['byteLength']==a['count']*c*4 and v['byteOffset']%4==0
        return np.frombuffer(bn,t,a['count']*c,v['byteOffset']).reshape(-1,c)
    return j,acc
def one(k):
    who,b=D[k];z=C.Counter();bad=[]
    try: L=S.scenes(Script(b))
    except Exception as x: return z,[(who,'load',repr(x))],0
    for n,s in enumerate(L,1):
        z['scenes']+=1
        try:
            o=io.BytesIO()
            try: info=S.write_glb(s,o,60.)
            except S.SceneError as x: z['refused: '+str(x)]+=1;continue
            z['glb']+=1;z['bytes']+=len(o.getvalue());z['notes']+=len(s.notes);j,acc=parse(o.getvalue())
            for A in j.get('animations',[]):
                for c in A['channels']:
                    q=A['samplers'][c['sampler']];t=acc(q['input'])[:,0];v=acc(q['output']);z['channels']+=1
                    assert len(t)==len(v) and (np.diff(t)>0).all() and t[0]>=0 and t[-1]<=s.length/60+.02 and np.isfinite(v).all(),'times'
                    if c['target']['path']=='rotation': assert abs(np.linalg.norm(v,axis=1)-1).max()<1e-5,'unit'
                    if len(v)>1 and c['target']['path']=='rotation': z['rotation sign flips']+=int(((v[1:]*v[:-1]).sum(1)<-.5).sum())
            for m in j.get('meshes',[]):
                pr=m['primitives'][0];assert acc(pr['indices']).max()<j['accessors'][pr['attributes']['POSITION']]['count']
            for c in j['cameras'] if 'cameras' in j else []: assert .01<c['perspective']['yfov']<3
            M=np.array([-1,1,1])
            for w in s.cameras()+s.objects():
                cam=w[0]=='c'
                if cam: P,R,vi,mo=s.camera(w);assert abs(np.einsum('nij,nik->njk',R,R)-np.eye(3)).max()<1e-6 and (np.linalg.det(R)>.99).all(),'basis'
                else: P,Q,kn=s.object(w);z['object, position '+('known' if kn else 'unknown')]+=1
                ac=[a for a in s.actions[w] if a.op in(S.PATH,S.CAMERA_PATH)]
                for a in ac:
                    x,y=[s.list(a.step,(23 if cam else 14)+h,True) for h in(0,1)];x,y=(x,y) if len(x) else (np.array([0,1.]),)*2
                    K=s.list(a.step,4);V=s.points(a.step,5)*M
                    if cam: T=s.points(a.step,8)*M
                    if list(x)!=[0,1] or list(y)!=[0,1]: K=K[-1:];V=V[-1:];T=T[-1:] if cam else 0; z['curved time']+=y[-1]==1; 
                    if y[-1]!=1: continue
                    for i,k in enumerate(K):
                        f=a.start+k
                        if f!=int(f) or f>=s.frames: z['key outside or between frames']+=1;continue
                        f=int(f);own=[b for b in ac if b.start<=f and b is not a and b.start>=a.start]
                        if own or (cam and any(b.op==S.MB_MOVE for b in s.actions[w])): z['key replaced by next path']+=1;continue
                        e=np.abs(P[f]-V[i]).max();z['key hit' if e<=1e-3*(1+abs(V[i]).max()*1e-2) else 'KEY MISSED']+=1
                        if e>1: bad.append((who,n,s.name(w),a.step.at,i,float(e)))
                        if cam:
                            d=T[i]-V[i]
                            if np.linalg.norm(d)>1e-3: z['looks at point' if (-R[f][:,2])@d/np.linalg.norm(d)>.99999 else 'LOOKS ELSEWHERE']+=1
        except Exception as x: bad.append((who,n,type(x).__name__+': '+str(x)[:100]))
    return z,bad,0
if __name__=='__main__':
    t=time.time();Z=C.Counter();B=[]
    with mp.Pool(5) as p:
        for z,b,_ in p.imap_unordered(one,range(len(D)),2): Z+=z;B+=b
    print('scripts',len(D),'%.0f s'%(time.time()-t));[print('  ',v,k) for k,v in sorted(Z.items())];print('BAD',len(B));[print('  ',b) for b in B[:12]]
