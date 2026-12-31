import os,json,struct,sys,io,glob,hashlib
sys.path.insert(0,sys.argv[1] if len(sys.argv)>1 else os.path.dirname(os.path.dirname(os.path.abspath(__file__)))); import rof_faa as a,rof_fsa as f
R=os.path.dirname(os.path.dirname(os.path.abspath(__file__)))+'/out/all/'
for p in ('00052/0000_00240000_000101f8.bin','09001/part0028/0000_00240000_000113b5.bin','10436/0001_40000000_00000092/0000_00240000_00010092.bin'):
    try: d=open(R+p,'rb').read()
    except OSError: p=glob.glob(R+p.split('/')[0]+'/*/*_00240000_*.bin')[0]; d=open(p if p[0]=='/' else R+p,'rb').read()
    F=f.Fsa(d); s=io.BytesIO(); a.write_glb(F,[],s); print(hashlib.md5(s.getvalue()).hexdigest(),len(s.getvalue()))
