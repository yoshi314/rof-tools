#!/usr/bin/env python3
"""Export the maps of Resonance of Fate as binary glTF, with their own animations.

usage: rof_map.py 0000.bin DIR [ID...] [--names models.csv] [--relief] [--shine] [--jobs N]
       rof_map.py 0000.bin --list [--names models.csv]

Writes DIR/map_ID_NAME.glb (Blender: File > Import > glTF). ID: hexadecimal, as --list shows it and as in the names of
scripts and cutscenes: 00000015, or short 15. Without ID all maps are written. Maps that are there already are skipped, so
the same command goes on after a stop.
--names: the models.csv of rof_tables.py, for the names of the places
--relief: also put in the relief maps (normal maps); --shine: the highlights and how much each surface reflects. The files get larger
--jobs: maps at the same time (default 4)
IDs from 00020000 on are parts of the map with the same last four digits. Needs numpy, and Pillow for textures.
"""
import argparse, concurrent.futures, multiprocessing, os, re, signal, struct, sys
sys.dont_write_bytecode = True
import rof_pack
from rof_faa import Faa, FaaError, write_glb
from rof_fsa import Fsa, FsaError, textures

ERRORS = (FsaError, FaaError, OSError, ValueError, KeyError, IndexError, struct.error)

def folder(path): return path.rpartition('/')[0]

def maps(archive):
    """{id: (entry job, path)} of all maps. The model of a story map has the id of the map + 0x10000 and lies in a folder with the map's id."""
    r = {}
    with multiprocessing.Pool(min(4, os.cpu_count() or 1), rof_pack.quiet) as pool: jobs = rof_pack.all_entries(archive, True)[0]; found = pool.map(rof_pack.search_entry, jobs, 4)
    for job, (_, files, _) in zip(jobs, found):
        for path, typ, head, _ in files:
            if rof_pack.kind_of(typ, head) != 'model' or not rof_pack.is_map('/' + path): continue
            own = int(path[-12:-4], 16); r.setdefault(own - 0x10000 if folder(path)[-22:][4:14] == '_40000000_' else own, (job, path))      # copies are alike
    return dict(sorted(r.items()))

def read(entry, save):
    _, file, off, size = entry
    for i, (_, e) in enumerate(rof_pack.parts(rof_pack.map_file(file)[off:off + size])): rof_pack.search(e, None, 'part%04d' % i if i else '', [], save)

def unpacked(e): return bytes(rof_pack.Z.decompress(e) if e[:3] == b'SLZ' else e)

def export(job):
    """kin: [(entry job, path)] of the map that a part belongs to, or of the parts: one can have the textures of another. Returns (id, line for the user, error)"""
    number, entry, path, kin, out, relief, shine = job
    try:
        mine = {}; also = []; anims = []
        def save(p, typ, head, e):
            kind = rof_pack.kind_of(typ, head)
            if p == path or kind in ('texture', 'image') or kind == 'model' and rof_pack.is_map('/' + p) or kind == 'animation' and (folder(p) == folder(path) or number >> 16 > 1):
                mine[p] = kind, unpacked(e)
        read(entry, save); more = {}
        for other in {x[0]: x for x, _ in kin if x != entry}.values():
            wanted = {p for x, p in kin if x == other}
            def fetch(p, typ, head, e):
                if p in wanted: more[other[0], p] = 'model', unpacked(e)
            read(other, fetch)
        F = Fsa(mine.pop(path)[1]); say = []
        for p, (kind, b) in [*mine.items(), *((p, v) for (_, p), v in more.items())]:
            try:
                if kind == 'animation': anims.append((p[-12:-4], Faa(b)))
                else: also.append(Fsa(b))
            except FsaError: pass
            except FaaError as x: say.append('animation %s cannot be read: %s' % (p[-12:-4], x))
        also = [x for x in also if textures(x)]
        with open(out + '.part', 'wb') as f: tris, missing, _, _ = write_glb(F, anims, f, also, relief=relief, shine=shine)
        os.replace(out + '.part', out)
        return number, '; '.join(['%s: %.1f MB, %d triangles, %d animations' % (os.path.basename(out), os.path.getsize(out) / 1e6, tris, len(anims))] + say + (['textures not found: ' + ', '.join(missing)] if missing else [])), None
    except ERRORS as x:
        if str(x).startswith('the model has no meshes'): return number, '%08x is empty, nothing written' % number, None
        return number, '', str(x) or type(x).__name__
    finally:
        if os.path.exists(out + '.part'): os.remove(out + '.part')

def main():
    p = argparse.ArgumentParser(usage=__doc__.split('usage: ')[1]); p.add_argument('archive'); p.add_argument('dir', nargs='?'); p.add_argument('ids', nargs='*'); p.add_argument('--list', action='store_true')
    p.add_argument('--names'); p.add_argument('--relief', action='store_true'); p.add_argument('--shine', action='store_true'); p.add_argument('--jobs', type=int, default=4); a = p.parse_args()
    if a.list == bool(a.dir): p.error('give a folder, or --list')
    if a.jobs < 1: p.error('--jobs needs a number from 1')
    bad = [x for x in a.ids if not re.fullmatch('[0-9a-fA-F]{1,8}', x)]
    if bad: p.error('not the hexadecimal id of a map: ' + ', '.join(bad))
    names = rof_pack.read_names(a.names) if a.names else {}; M = maps(a.archive); wanted = list(dict.fromkeys(int(x, 16) for x in a.ids)) or list(M)
    def name(i): return re.sub(r'^(part of )?map \d+(: )?', r'\1', names.get((int(M[i][1][-12:-4], 16), True), ''))
    unknown = ['%08x' % i for i in wanted if i not in M]
    if unknown: sys.exit('rof_map: no map ' + ', '.join(unknown))
    if a.list:
        for i in M: print('%08x  entry %-6d %s' % (i, M[i][0][0], name(i)))
        return 0
    os.makedirs(a.dir, exist_ok=True); jobs = []; there = 0; wrong = 0
    for i in wanted:
        out = os.path.join(a.dir, '_'.join(filter(None, ['map_%08x' % i, re.sub('[^A-Za-z0-9]+', '_', name(i)).strip('_')])) + '.glb')
        if os.path.exists(out): there += 1
        else: jobs.append((i, *M[i], [M[k] for k in M if k & 0xFFFF == i & 0xFFFF and k != i and {k >> 16, i >> 16} <= {0, 2, 3, 4, 5}], out, a.relief, a.shine))
    print('%d maps%s' % (len(wanted), ', %d of them are there already' % there if there else ''), flush=True)
    with concurrent.futures.ProcessPoolExecutor(a.jobs, initializer=rof_pack.quiet) as pool:
        work = [pool.submit(export, j) for j in jobs]
        try:
            for n, f in enumerate(concurrent.futures.as_completed(work), 1):
                i, say, error = f.result(); wrong += error is not None
                print('[%d/%d] %s' % (n, len(jobs), say if error is None else '%08x not written: %s' % (i, error)), flush=True)
        except KeyboardInterrupt:
            print('stopping when the maps in progress are complete', file=sys.stderr); signal.signal(signal.SIGINT, signal.SIG_IGN)
            pool.shutdown(cancel_futures=True); sys.exit('rof_map: stopped. The same command goes on from here')
    return int(wrong > 0)

if __name__ == '__main__':
    try: sys.exit(main())
    except KeyboardInterrupt: sys.exit('rof_map: stopped')
    except BrokenPipeError: sys.stderr.close()
    except (ValueError, OSError) as e: sys.exit('rof_map: %s' % e)
