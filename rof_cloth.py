#!/usr/bin/env python3
"""Cloth and hair physics of Resonance of Fate models: the bones that no animation moves, but the game's own simulation.

usage: rof_cloth.py MODEL.fsa...       list what is simulated in unpacked models (rof_pack.py --find model finds them)
rof_scene.py uses this file for its scenes. The solver is in C: rof_cloth.c, built by 'make cloth'
"""
import collections, ctypes, os, struct, sys
sys.dont_write_bytecode = True
import numpy as np

class ClothError(ValueError): pass

MANAGER = 0xC00; SHAPES = {0x1000: 0, 0x1100: 1, 0x1200: 2, 0x1300: 3}     # node types; box, ball, capsule, plane
WINDS = {0x4300: 0, 0x4400: 1, 0x4500: 2}                      # world (everywhere), ball, circle
KINDS = 'box', 'ball', 'capsule', 'plane'
SETTLE = 32                                                   # steps that the game computes at once when it starts again

# one manager: particles (node, mass, radius, pull, drag, drag2, stiffness, links, flags, primitive numbers),
# links (a, b, soft, collides, shift, softness, radius, friction, bounce, from, to, offset), numbers of the nodes of its shapes
Manager = collections.namedtuple('Manager', 'name particles links shapes prims gravity pull drag wind')
Bone = collections.namedtuple('Bone', 'node mass radius pull drag drag2 stiff links flags prims')
Link = collections.namedtuple('Link', 'a b soft collide shift k radius rub bounce start end offset')

def managers(F, nodes):
    """The managers in a model (an Fsa and its nodes), in the order of the file"""
    r = []; b = F.b
    for n in nodes:
        if n['flags'] & 0xFF00 != MANAGER: continue
        o = n['off']; u32 = lambda q: struct.unpack_from('<I', b, o + q)[0]; u16 = lambda q: struct.unpack_from('<H', b, o + q)[0]
        gravity, pull = struct.unpack_from('<2f', b, o + 0x130); (drag,), (wind,) = (struct.unpack_from('<f', b, o + q) for q in (0x144, 0x17C))
        try:
            P = []; at = u32(0x15C)
            for i in range(u16(0x13A)):
                q = u32(0x14C) + 48 * i; node, mass, radius, k, d1, d2, _, _, stiff = struct.unpack_from('<I8f', b, o + q); m = b[o + q + 0x28]
                P.append(Bone(node, mass, radius, k, d1, d2, min(1., stiff), u16(q + 0x24), u16(q + 0x26), tuple(b[o + at:o + at + m]))); at += m
            L = []
            for i in range(u16(0x148)):
                q = o + u32(0x150) + 80 * i; x, y, k, radius, rub, bounce, s, e = struct.unpack_from('<2I6f', b, q); soft, hit, shift, _ = b[q + 0x20:q + 0x24]
                L.append(Link(x, y, soft != 0, hit != 0, shift != 0, k, radius, rub, bounce, s, e, struct.unpack_from('<3f', b, q + 0x30)))
            ns, np_ = b[o + 0x14A], b[o + 0x14B]; N = struct.unpack_from('<%dI' % (ns + np_), b, o + u32(0x154)) if ns + np_ else ()
        except (struct.error, IndexError): raise ClothError('%s is damaged' % n['name'])
        if b[o + 0x16A]: raise ClothError('%s uses a solver that no known file uses' % n['name'])
        if any(max(l.a, l.b) >= len(P) for l in L) or any(max(p.prims, default=-1) >= np_ for p in P) or [l.a for l in L] != [i for i, p in enumerate(P) for _ in range(p.links)]: raise ClothError('%s is damaged' % n['name'])
        r.append(Manager(n['name'], P, L, N[:ns], N[ns:], gravity, pull, drag, wind))
    return r

class _Track(ctypes.Structure): _fields_ = [('v', ctypes.c_void_p), ('step', ctypes.c_long)]
_D = ctypes.c_double; _I = ctypes.c_int; _M = _D * 12
class _Particle(ctypes.Structure):
    _fields_ = [(x, _I) for x in 'parent root first links prims prim0 flags linked away pad'.split()] + [(x, _D) for x in 'mass radius pull drag drag2 stiff'.split()] + [
        ('pose', _Track), ('anchor', _I), ('pad2', _I), ('base', _Track), ('pos', _D * 3), ('old', _D * 3), ('vel', _D * 3), ('sum', _D * 3), ('rub', _D), ('damp', _D),
        ('t', _D * 3), ('q', _D * 4), ('aq', _D * 4), ('s', _D * 3), ('hit', _I), ('pad3', _I), ('w', _M)]
class _Link(ctypes.Structure): _fields_ = [(x, _I) for x in 'a b soft collide shift pad'.split()] + [(x, _D) for x in 'k radius rub bounce start end'.split()] + [('off', _D * 3), ('rest', _D)]
class _Shape(ctypes.Structure): _fields_ = [(x, _I) for x in 'kind owner anchor pad'.split()] + [('v', _D * 4), ('rub', _D), ('bounce', _D), ('place', _Track), ('w', _M)]
class _Manager(ctypes.Structure): _fields_ = [(x, _I) for x in 'first count links nlinks shapes nshapes prims nprims'.split()] + [(x, _D) for x in 'gravity pull drag wind'.split()] + [('seed', ctypes.c_uint), ('pad', _I)]
class _Wind(ctypes.Structure): _fields_ = [('kind', _I), ('pad', _I)] + [(x, _Track) for x in 'accel range size fade place'.split()]

_lib = None
def library():
    global _lib
    if _lib is None:
        name = 'librofcloth.dll' if os.name == 'nt' else 'librofcloth.so'; so = os.path.join(os.path.dirname(os.path.abspath(__file__)), name)
        if not os.path.exists(so): raise ClothError(name + ' is missing. Build it: make cloth, or see "Windows" in README.md (rof_scene.py --no-physics works without it)')
        try: l = ctypes.CDLL(so); l.cloth, l.cloth_sizes
        except (OSError, AttributeError) as e: raise ClothError('%s cannot be loaded, build it again on this computer: %s' % (name, e))
        l.cloth_sizes.restype = l.cloth.restype = ctypes.c_long
        if [l.cloth_sizes(i) for i in range(5)] != [ctypes.sizeof(x) for x in (_Particle, _Link, _Shape, _Manager, _Wind)]: raise ClothError(name + ' does not match rof_cloth.py, build it again')
        _lib = l
    return _lib

def bones(F, nodes):
    """Numbers of the simulated nodes"""
    return {p.node for m in managers(F, nodes) for p in m.particles}

def simulate(F, nodes, local, place, frames, mode=None, warm=None, winds=()):
    """Run the physics over a whole scene, one step per frame. local(node): its animated matrices (frames, 4, 4) or (1, 4, 4);
    place: the matrices of the model in the world, likewise. mode per frame, added up: 1 start again, with warm steps; 2 stand still;
    4 the object was put somewhere else: the bones go with it, and get no speed from that.
    winds: [(kind, acceleration, random part, size, fading, matrices of its place in the world)], numbers or one value per frame.
    Returns {number of the node: local matrices (frames, 4, 4)}."""
    from rof_faa import _rotations, _trs
    lib = library(); Ms = managers(F, nodes); by = {n['index']: n for n in nodes}; number = {}; keep = []; roots = {}
    for k, m in enumerate(Ms):
        for p in m.particles:
            if p.node not in by: raise ClothError('%s names a bone that is not there' % m.name)
            if p.node in number: raise ClothError('%s and another manager move the same bone' % m.name)
            number[p.node] = len(number)
            if p.flags & 0x100: roots[p.node] = k
    if not number: return {}
    place = np.asarray(place, float).reshape(-1, 4, 4); known = {}
    def track(v, width):
        v = np.ascontiguousarray(v, float).reshape(-1, width)
        if len(v) not in (1, frames): raise ClothError('wrong number of frames')
        if len(v) > 1 and (v == v[0]).all(): v = v[:1].copy()
        keep.append(v); return _Track(v.ctypes.data, int(len(v) > 1))
    def above(i):
        """(particle, matrices): where node i is, relative to the nearest simulated bone from it upwards, or to the world"""
        if i is None: return -1, place
        if i in number: return number[i], np.eye(4)[None]
        if i not in known: a, M = above(by[i]['parent']); known[i] = a, M @ local(by[i])
        return known[i]
    P = (_Particle * len(number))(); L = []; lists = []; own = []; S = []; seen = {}; other = []; Q = (_Manager * len(Ms))(); T = {}
    def shape(i):
        if i in seen: return seen[i]
        n = by.get(i); kind = SHAPES.get(n['flags'] & 0xFF00) if n else None
        if kind is None:                                      # the game passes over what is not a shape
            other.append(n['flags'] & 0xFFFF if n else None); s = _Shape(); s.kind = s.owner = s.anchor = -1; s.place = track(np.eye(4)[None, :3], 12); S.append(s); seen[i] = len(S) - 1; return seen[i]
        v = struct.unpack_from('<8f', F.b, n['off'] + 0x120); s = _Shape(); s.kind = kind; s.owner = -1; j = i
        s.v[:] = (v[0], v[1], v[2], 0) if kind == 0 else (v[0], v[1], 0, 0) if kind == 2 else (v[0], 0, 0, 0)
        s.rub, s.bounce = v[4:6] if kind == 0 else v[1:3] if kind == 1 else v[2:4] if kind == 2 else v[:2]
        while j is not None:                                  # it belongs to the manager whose chain it hangs on
            if j in roots: s.owner = roots[j]; break
            j = by[j]['parent']
        s.anchor, M = above(i); s.place = track(M[:, :3], 12); S.append(s); seen[i] = len(S) - 1; return seen[i]
    def held(m):
        """The particles that links join to a fixed one. In three known models a bone has no links by mistake and would fall for ever."""
        ok = {i for i, x in enumerate(m.particles) if x.flags & 1}; more = True
        while more: more = [l for l in m.links if (l.a in ok) != (l.b in ok)]; ok.update(i for l in more for i in (l.a, l.b))
        return ok
    base = 0
    for k, m in enumerate(Ms):
        firm = held(m)
        q = Q[k]; q.first = base; q.count = len(m.particles); q.links = len(L); q.nlinks = len(m.links); q.gravity, q.pull, q.drag, q.wind = m.gravity, m.pull, m.drag, m.wind
        q.seed = 0xF8DDE6BE                                   # as in the game when a model is loaded; how long before the scene that was is not known
        q.shapes = len(lists); q.nshapes = len(m.shapes); lists += [shape(i) for i in m.shapes]; q.prims = len(lists); q.nprims = len(m.prims); lists += [shape(i) for i in m.prims]
        at = len(L)
        for i, x in enumerate(m.particles):
            p = P[base + i]; n = by[x.node]; up = n['parent']; t, r, s = _trs(np.asarray(local(n), float).reshape(-1, 4, 4))
            if len(t) not in (1, frames): raise ClothError('wrong number of frames')
            T[x.node] = s; p.pose = track(np.concatenate([t, r, s], 1), 10); p.mass, p.radius, p.pull, p.drag, p.drag2, p.stiff = x[1:7]; p.flags = x.flags | (i not in firm)
            inside = up in number and base <= number[up] < base + i; p.root = int(bool(x.flags & 0x100) or not inside); p.parent = -1 if p.root else number[up]
            if p.root: p.anchor, M = above(up); p.base = track(M[:, :3], 12)
            p.first = at; p.links = x.links; at += x.links; p.prims = len(x.prims); p.prim0 = len(own); own += x.prims
            p.away = int(not p.root and float((np.asarray(n['local'])[:3, 3] ** 2).sum()) > 1e-6)
        for x in m.links:
            l = _Link(); a, b = m.particles[x.a].node, m.particles[x.b].node; l.a, l.b = base + x.a, base + x.b; l.soft, l.collide, l.shift = map(int, x[2:5]); l.k, l.radius, l.rub, l.bounce, l.start, l.end = x[5:11]
            l.off[:] = x.offset; l.rest = float(np.linalg.norm(by[a]['world'][:3, 3] - by[b]['world'][:3, 3])); L.append(l)
            if not P[l.b].root and P[l.b].parent == l.a: P[l.b].linked = 1
        base += len(m.particles)
    out = np.empty((frames, len(number), 7), np.float32); ints = lambda v: (ctypes.c_int * max(1, len(v)))(*v)
    mode = np.zeros(frames, np.int32) if mode is None else np.ascontiguousarray(mode, np.int32); warm = np.full(frames, SETTLE, np.int32) if warm is None else np.ascontiguousarray(warm, np.int32)
    if len(mode) != frames or len(warm) != frames: raise ClothError('wrong number of frames')
    ptr = lambda a: ctypes.c_void_p(a.ctypes.data); z = ctypes.c_long; G = (_Wind * max(1, len(winds)))()
    for g, w in zip(G, winds):
        g.kind = w[0]; g.accel, g.range, g.size, g.fade = (track(x, 1) for x in w[1:5]); g.place = track(np.asarray(w[5], float).reshape(-1, 4, 4)[:, :3], 12)
    lib.cloth(z(frames), z(len(number)), P, z(len(Ms)), Q, (_Link * max(1, len(L)))(*L), ints(lists), ints(own), z(len(S)), (_Shape * max(1, len(S)))(*S), z(len(winds)), G, ptr(mode), ptr(warm), ptr(out))
    if not np.isfinite(out).all(): raise ClothError('the simulation did not stay finite')
    r = {}
    for node, i in number.items():
        M = _rotations(out[:, i, 3:].astype(float)); M[:, :3, :3] *= T[node][:, None]; M[:, :3, 3] = out[:, i, :3]; r[node] = M
    return r

def main():
    from rof_fsa import Fsa, FsaError
    if len(sys.argv) < 2 or sys.argv[1].startswith('-'): print(__doc__); return
    for name in sys.argv[1:]:
        with open(name, 'rb') as h: b = h.read()
        try: F = Fsa(b); N = F.nodes(); Ms = managers(F, N)
        except (FsaError, ClothError) as e: raise ClothError('%s: %s' % (name, e))
        by = {n['index']: n for n in N}; print('%s: %d simulated bones in %d groups' % (name, sum(len(m.particles) for m in Ms), len(Ms)))
        for m in Ms:
            print('  %-24s %3d bones, %3d links, %d solid shapes, %d limits; gravity %g, pull %g' % (m.name, len(m.particles), len(m.links), len(m.shapes), len(m.prims), m.gravity, m.pull))
            print('      chains from: ' + ', '.join(by[p.node]['name'] for p in m.particles if p.flags & 0x100))

if __name__ == '__main__':
    try: main()
    except (ClothError, OSError) as e: sys.exit('rof_cloth: %s' % e)
    except BrokenPipeError: sys.stderr.close()
