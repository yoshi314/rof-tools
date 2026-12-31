#!/usr/bin/env python3
"""Read Resonance of Fate FCA collision files: the invisible spheres, boxes and capsules the game tests for contact.

usage: rof_fca.py FILE.fca...                              list the shapes
       rof_fca.py FILE.fca --model M.fsa --obj OUT.obj     write them as meshes, placed on the model
The shapes are attached to nodes of a model. That model is normally the FSA file in the same folder. Load OUT.obj together
with the model's own .obj (rof_fsa.py --obj) to see both. OUT must not exist yet. Files must be unpacked
(rof_pack.py --unpack does that). Needs numpy for --model.
"""
import argparse, collections, math, os, struct, sys

class FcaError(Exception): pass

SHAPE = {0: 'sphere', 1: 'box', 2: 'capsule'}
# name, node: the model node it moves with; category: 16 bits, a query only sees shapes that share a bit with its mask;
# centre: in the node's own axes; reach: radius of a sphere around it; size: sphere (radius,), box (half x, y, z),
# capsule (length between the two end centres, radius), lying along the node's x axis
Shape = collections.namedtuple('Shape', 'name node kind category centre reach size')

def _names(b, o, n):
    r = []
    for i in range(n):
        q = o + struct.unpack_from('<I', b, o + 4 * i)[0]; r.append(b[q:b.index(b'\0', q)].decode('latin-1'))
    return r

class Fca:
    """shapes: [Shape]; groups: [(node name, category, [group numbers], [numbers in leaves])]; leaves: [(node name, category)]"""
    def __init__(self, b):
        try: self._read(b)
        except (struct.error, IndexError, ValueError): raise FcaError('the file is damaged or cut short')

    def _read(self, b):
        if b[:4] != b' FCA': raise FcaError('not a collision file')
        if struct.unpack_from('<I', b, 4)[0] > len(b): raise FcaError('the file is damaged or cut short')
        h = 0x10
        if b[h:h + 4] == b' FRa': h += struct.unpack_from('<I', b, h + 4)[0]
        version, ngroups, nleaves, nshapes = struct.unpack_from('<4H', b, h)
        if version != 8: raise FcaError('unknown FCA version %d' % version)
        groups, leaves, table, n1, n2, n3 = struct.unpack_from('<6I', b, h + 8)
        gn, ln, sn = _names(b, n1, ngroups), _names(b, n2, nleaves), _names(b, n3, nshapes)
        self.groups = []; self.leaves = []; found = {}
        for i in range(ngroups):
            r = struct.unpack_from('<8H', b, groups + 32 * i + 16); kids = [k for k in r[3:] if k != 0xFFFF]
            self.groups.append((gn[r[1]], r[2], [k for k in kids if k < 0x8000], [k & 0x7FFF for k in kids if k >= 0x8000]))
        for i in range(nleaves):
            _, name, category, first, count = struct.unpack_from('<5H', b, leaves + 32 * i + 16)
            self.leaves.append((ln[name], category))
            for k in range(first, first + count):
                o, = struct.unpack_from('<I', b, table + 4 * k); kind, _, _, _, cat = struct.unpack_from('<5H', b, o)
                if kind not in SHAPE: raise FcaError('unknown shape %d' % kind)
                x, y, z, reach = struct.unpack_from('<4f', b, o + 16)
                size = (reach,) if kind == 0 else struct.unpack_from('<3f' if kind == 1 else '<2f', b, o + 32)
                found[k] = Shape(sn[k], ln[name], SHAPE[kind], cat, (x, y, z), reach, size)
        if sorted(found) != list(range(nshapes)): raise FcaError('some shapes belong to no node')
        self.shapes = [found[k] for k in range(nshapes)]

def mesh(s, around=16, rings=4):
    """-> points in the node's axes, faces (counted from 0)"""
    if s.kind == 'box':
        p = [tuple(c + h * d for c, h, d in zip(s.centre, s.size, (x, y, z))) for x in (-1, 1) for y in (-1, 1) for z in (-1, 1)]
        return p, [(0, 1, 3, 2), (4, 6, 7, 5), (0, 4, 5, 1), (2, 3, 7, 6), (0, 2, 6, 4), (1, 5, 7, 3)]
    length, radius = (0, s.size[0]) if s.kind == 'sphere' else s.size; cx, cy, cz = s.centre; p = []
    for end in (-1, 1):                                            # two half spheres; the sides join them
        for i in range(rings + 1):
            a = math.pi / 2 * (i / rings if end > 0 else i / rings - 1)
            for k in range(around):
                t = 2 * math.pi * k / around
                p.append((cx + end * length / 2 + radius * math.sin(a), cy + radius * math.cos(a) * math.cos(t), cz + radius * math.cos(a) * math.sin(t)))
    f = [(r * around + k, r * around + (k + 1) % around, (r + 1) * around + (k + 1) % around, (r + 1) * around + k)
         for r in range(2 * rings + 1) for k in range(around) if length or r != rings]
    return p, f

def write_obj(f, model, out):
    """-> (shapes written, names of nodes the model does not have)"""
    import numpy as np
    world = {}
    for n in model.nodes(): world.setdefault(n['name'], n['world'])
    base = 1; done = 0; missing = []
    for s in f.shapes:
        if s.node not in world: missing.append(s.node); continue
        p, faces = mesh(s); p = np.c_[np.array(p), np.ones(len(p))] @ world[s.node].T
        out.write('o %s_%s_%04x\n' % (s.node.replace(' ', '_'), s.name.replace(' ', '_'), s.category))
        for v in p: out.write('v %.6g %.6g %.6g\n' % tuple(v[:3]))
        for q in faces: out.write('f %s\n' % ' '.join(str(base + i) for i in q))
        base += len(p); done += 1
    return done, sorted(set(missing))

def main():
    p = argparse.ArgumentParser(usage=__doc__.split('usage: ')[1]); p.add_argument('files', nargs='+')
    p.add_argument('--model'); p.add_argument('--obj'); a = p.parse_args()
    if bool(a.model) != bool(a.obj): p.error('--model and --obj go together')
    if a.obj and len(a.files) > 1: p.error('--obj takes one collision file')
    for name in a.files:
        with open(name, 'rb') as h: f = Fca(h.read())
        print('%s: %d shapes on %d nodes' % (name, len(f.shapes), len(f.leaves)))
        if a.obj:
            import rof_fsa
            try:
                with open(a.model, 'rb') as h: model = rof_fsa.Fsa(h.read())
            except rof_fsa.FsaError as e: raise FcaError('%s: %s' % (a.model, e))
            if not {s.node for s in f.shapes} & {n['name'] for n in model.nodes()}: raise FcaError('the model has none of the nodes; try another model')
            with open(a.obj, 'x') as h: done, missing = write_obj(f, model, h)
            print('%s: %d shapes' % (a.obj, done))
            if missing: print('left out, the model does not have these nodes: ' + ' '.join(missing))
            continue
        for s in f.shapes:
            size = {'sphere': 'radius %.6g', 'box': 'size %.6g x %.6g x %.6g', 'capsule': 'length %.6g radius %.6g'}[s.kind] % \
                   (tuple(2 * v for v in s.size) if s.kind == 'box' else s.size)
            print('  %-24s %-20s %-8s category %04x  centre %.6g %.6g %.6g  %s' % (s.node, s.name, s.kind, s.category, *(v + 0. for v in s.centre), size))

if __name__ == '__main__':
    sys.dont_write_bytecode = True
    try: main()
    except (FcaError, OSError) as e: sys.exit('rof_fca: %s' % e)
    except BrokenPipeError: sys.stderr.close()
