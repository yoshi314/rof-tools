import glob,json,struct,os,sys,collections as c
C=c.Counter()
for p in glob.glob(sys.argv[1]+'/*.glb'):
    with open(p,'rb') as f:
        h=f.read(20); n=struct.unpack_from('<I',h,12)[0]; j=json.loads(f.read(n)); b=struct.unpack('<I',f.read(8)[:4])[0]
    ok=h[:4]==b'glTF' and struct.unpack_from('<I',h,8)[0]==os.path.getsize(p)==28+n+b and all(v.get('byteOffset',0)+v['byteLength']<=b for v in j['bufferViews'])
    t=len(j.get('textures',[])); C['files']+=1; C['damaged']+=not ok; sh=0
    for m in j.get('materials',[]):
        e=m.get('extensions',{}).get('KHR_materials_specular'); C['materials']+=1; C['relief']+='normalTexture' in m; C['shine']+=bool(e); sh+=bool(e) or 'normalTexture' in m
        for x in (m.get('normalTexture'),e and e['specularColorTexture']): C['bad index']+=bool(x and x['index']>=t)
    C['files without either']+=not sh
print(dict(C))
