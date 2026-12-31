#!/usr/bin/env python3
"""Read Resonance of Fate FAA animations and put them on a model.

usage: rof_faa.py FILE.faa...                 summary
       rof_faa.py FILE.faa... --tracks        list every track
       rof_faa.py FILE.faa... --model M.fsa --glb OUT.glb [--also F...] [--fps 60]
                                              write the model with its skeleton, skin, textures and
                                              one animation per FAA file as binary glTF (Blender: File >
                                              Import > glTF). F: other unpacked files to search for
                                              textures that M only refers to
                                              Blend shapes (faces, oil...) become shape keys, moved by the
                                              animation if it has tracks for them
       rof_faa.py --model M.fsa --glb OUT.glb the model and its shapes without an animation
       rof_faa.py [FILE.faa...] --wear ITEM,ITEM... [--high] --archive 0000.bin --glb OUT.glb
                                              a hero in these clothes instead of --model, read from the archive.
                                              ITEM: numbers from clothes.csv (rof_tables.py writes it).
                                              --high: in high resolution; needs 0001.bin beside the archive
       ... --voice V.bin... [--table ENTRY20.bin]
                                              also add an animation that speaks the voice file V (see
                                              rof_voice.py); the table adds the line's expression
       ... --relief                           also put in the relief maps (normal maps). The file gets larger
       ... --shine                            also put in the highlights and how much each surface reflects
FILE and M must be unpacked (rof_pack.py --unpack does that). Needs numpy; Pillow for textures.
"""
import argparse, collections, concurrent.futures, io, json, os, struct, sys
import numpy as np
import rof_fsa, rof_voice
from rof_fsa import Fsa, FsaError, chunks, materials, textures

class FaaError(Exception): pass

TARGET = {5: 'translation', 6: 'rotation', 7: 'scale'}        # others: material, camera... parameters
CURVE = {0: 'constant', 1: 'step', 2: 'linear', 3: 'hermite'}
# value format: (components, vectors per key); a Hermite key is value, tangent in, tangent out
FORMAT = {0: (1, 3), 1: (1, 1), 2: (1, 1), 5: (3, 3), 6: (3, 1), 7: (3, 1), 8: (4, 3), 9: (4, 1), 10: (4, 1), 12: (4, 1), 13: (4, 1)}
SCALE24 = (1e7, 1e6, 1e5, 1e4, 1e3, 1e2, 1e1, 1)
SCALE16 = (1e5, 1e4, 1e3, 1e2, 1e1, 1, .1, .01)
AXIS = {1: (5, 0), 2: (5, 1), 3: (5, 2), 10: (7, 0), 11: (7, 1), 12: (7, 2)}   # role: a single axis of a position or scale
WHAT = {2: 'signal', 5: 'morph weight', 7: 'constraint', 10: 'texture link'}     # track kinds other than 0
AFTER = {0: 'hold', 1: 'extend', 2: 'loop', 3: 'loop', 4: 'ping-pong'}           # outside the keys; 3 is "loop with offset",
                                                              # but the game's function that adds the offset is empty
EULER = 8                                                     # role: angles in radians, X then Y then Z

# ---- values --------------------------------------------------------------
def _spherical(a, p, q, sx, sy, sz):
    w = np.clip(1 - a * a, 0, 1); s = np.sqrt(1 - w * w)
    v = np.stack([np.sin(p) * np.cos(q) * np.where(sx, -1, 1) * s, np.cos(p) * np.where(sy, -1, 1) * s,
                  np.sin(p) * np.sin(q) * np.where(sz, -1, 1) * s, w], 1)
    return v / np.linalg.norm(v, axis=1)[:, None]

def quat64(raw):
    v = np.frombuffer(raw, '<u4').reshape(-1, 2); lo, hi = v[:, 0], v[:, 1]; k = np.pi / 2 / 16383
    return _spherical(((lo << 1 | hi >> 31) & 0x1FFFF) / 131071, (hi & 0x3FFF) * k, (hi >> 14 & 0x3FFF) * k,
                      hi >> 30 & 1, hi >> 29 & 1, hi >> 28 & 1)

def quat32(raw):
    v = np.frombuffer(raw, '<u4').astype(np.int64); m = v & 0x3FFFF
    d = np.sqrt(m.astype(float)).astype(np.int64)             # ring number, and position on the ring
    q = np.where(d > 0, (m - d * d) * (np.pi / 2) / (2 * np.maximum(d, 1)), 0)
    return _spherical((v >> 21) / 2047, d * (np.pi / 2 / 511), q, v >> 20 & 1, v >> 19 & 1, v >> 18 & 1)

def key_size(fmt, packing):
    if fmt not in FORMAT or packing > 4 or packing > 2 and fmt not in (12, 13): raise FaaError('unknown key format %d/%d' % (fmt, packing))
    return {3: 4, 4: 8}.get(packing) or FORMAT[fmt][0] * FORMAT[fmt][1] * (4, 3, 2)[packing]

def decode(fmt, packing, digits, raw):
    """-> array (keys, vectors per key, components)"""
    n, m = FORMAT[fmt]
    if packing == 4: return quat64(raw)[:, None]
    if packing == 3: return quat32(raw)[:, None]
    if packing and digits > 7: raise FaaError('unknown number scale')
    if packing == 0: a = np.frombuffer(raw, '<f4').astype(float)
    elif packing == 2: a = np.frombuffer(raw, '<i2') / SCALE16[digits]
    else:
        x = np.frombuffer(raw, 'u1').reshape(-1, 3).astype(np.int64); x = x[:, 0] << 16 | x[:, 1] << 8 | x[:, 2]
        a = np.where(x >> 23, x - (1 << 24), x) / SCALE24[digits]
    return a.reshape(-1, m, n)

def euler_quat(v):
    c, s = np.cos(v[:, :3] / 2).T, np.sin(v[:, :3] / 2).T
    return np.stack([s[0] * c[1] * c[2] - c[0] * s[1] * s[2], c[0] * s[1] * c[2] + s[0] * c[1] * s[2],
                     c[0] * c[1] * s[2] - s[0] * s[1] * c[2], c[0] * c[1] * c[2] + s[0] * s[1] * s[2]], 1)

# ---- file ----------------------------------------------------------------
class Track:
    """target, curve, times (frames) and values (keys, vectors, components); values is None if not decoded."""
    def sample(self, t):
        T, V = self.times, self.values; t = np.asarray(t, float); extra = 0
        if len(T) > 1 and self.curve:
            start, end = self.range; n = end - start
            for mode, out in ((self.before, t < start), (self.after, t > end)):
                if not out.any() or not mode: continue
                if mode == 1:
                    if self.curve < 2 or self.fmt == 13: continue
                    e, i, k = (start, 0, 1) if t[out][0] < start else (end, len(T) - 1, 2)
                    j = i if i == 0 else i - 1; d = T[j + 1] - T[j]
                    slope = V[i, k] if self.curve == 3 else V[j + 1, 0] - V[j, 0]
                    if d > 0: extra = extra + np.where(out, (t - e) / d, 0)[:, None] * slope
                elif n > 0:
                    c = np.floor((t - start) / n); r = t - c * n
                    if mode == 4: r = np.where(c % 2 == 1, 2 * start + n - r, r)
                    t = np.where(out, r, t)
                elif n <= 0: t = np.where(out, start, t)
        if len(T) == 1 or self.curve == 0: v = np.repeat(V[:1, 0], len(t), 0)
        else:
            i = np.clip(np.searchsorted(T, t, 'right') - 1, 0, len(T) - 2); d = T[i + 1] - T[i]
            u = np.clip(np.where(d > 0, (t - T[i]) / np.where(d > 0, d, 1), 1), 0, 1)[:, None]; a, b = V[i, 0], V[i + 1, 0]
            if self.curve == 1: v = np.where(u >= 1, b, a)
            elif self.curve == 3:
                v = (2 * u**3 - 3 * u**2 + 1) * a + (3 * u**2 - 2 * u**3) * b + (u**3 - 2 * u**2 + u) * V[i, 2] + (u**3 - u**2) * V[i + 1, 1]
            elif self.fmt == 13:                              # rotations: shortest arc
                c = (a * b).sum(1)[:, None]; b = np.where(c < 0, -b, b); w = np.arccos(np.clip(np.abs(c), 0, 1)); s = np.sin(w)
                near = s < 1e-4; s = np.where(near, 1, s)
                v = np.where(near, a + (b - a) * u, (np.sin((1 - u) * w) * a + np.sin(u * w) * b) / s)
            else: v = a + (b - a) * u
            v = v + extra
        if self.target == 6 and self.role in (EULER, 9):
            if self.role == EULER: v = euler_quat(v)
            v = v / np.maximum(np.linalg.norm(v, axis=1), 1e-9)[:, None]
        return v

class Faa:
    def __init__(self, b):
        self.b = b
        try: self._read()
        except (struct.error, IndexError, UnicodeDecodeError): raise FaaError('the file is damaged or cut short')

    def _read(self):
        b = self.b; u16 = lambda o: struct.unpack_from('<H', b, o)[0]; u32 = lambda o: struct.unpack_from('<I', b, o)[0]
        if b[:4] != b' FAA': raise FaaError('not an FAA file')
        if u32(4) > len(b): raise FaaError('the file is damaged or cut short')
        h = 0x10 + u32(0x14); version, flags, count, nother, nkeyed, nconst, segments, _ = struct.unpack_from('<8H', b, h)
        if version != 0x32: raise FaaError('unknown FAA version %d' % version)
        if flags & 1: raise FaaError('this key layout (flag 1) is not supported')
        self.duration, = struct.unpack_from('<f', b, h + 16)
        self.nodes = []; keyed = []; const = []; o = u32(h + 0x20)     # [(name, kind, [Track])]
        for _ in range(count):
            kind, ntracks, size, head = b[o + 1], u16(o + 2), u32(o + 4), u32(o + 8); T = []; t = o + head
            for _ in range(ntracks):
                k = Track(); k.kind, k.packing, k.flags = b[t], b[t + 4], b[t + 5]; w = u16(t + 6)
                k.times = k.values = None; k.name = ''; k.before = k.after = 0; k.target = k.role = k.curve = k.fmt = k.digits = -1
                if w: k.target = u16(t + w); k.curve, k.fmt, k.role, k.digits = b[t + w + 4:t + w + 8]
                k.nkeys = 0
                if k.kind in (5, 10) or k.flags & 1 and w > 16: k.name = b[t + 12:t + w].split(b'\0')[0].decode('latin-1')
                if k.flags & 0x80: const.append(k)
                elif not k.flags & 0x40 and k.flags & 0x20: k.nkeys = u32(t + w + 0x14); keyed.append(k)
                if w and not k.flags & 0x80 and k.kind in (0, 2, 5):
                    k.before, k.after = b[t + w + 8:t + w + 10]; k.range = struct.unpack_from('<2f', b, t + w + 12)
                    if k.flags & 0x40: self._inline(k, t + w + 0x18, u32(t + w + 0x14), t + u16(t + 2))
                T.append(k); t += u16(t + 2)
            if t != o + size: raise FaaError('the file is damaged or cut short')
            self.nodes.append((b[o + 12:o + head].split(b'\0')[0].decode('latin-1'), kind, T)); o += size
        if len(keyed) != nkeyed or len(const) != nconst: raise FaaError('track counts do not match')
        where = [[] for _ in keyed]                                    # keys are stored in playback order
        for i in range(segments):
            p = o + 8 * i; s = p + u32(p); time, = struct.unpack_from('<f', b, p + 4)
            for j in range(u32(s)): k, q = struct.unpack_from('<2H', b, s + 4 + 4 * j); where[k].append((time, s + q))
        for k, w in zip(keyed, where):
            if len(w) != k.nkeys: raise FaaError('key counts do not match')
            if w: self._values(k, w)
        if const:
            p = h + 0x24; p = u32(p); p += u32(p)
            for i, k in enumerate(const):
                if not k.kind: self._values(k, [(0., p + 2 + u16(p + 2 + 2 * i))])

    def _inline(self, k, p, n, end):
        """Keys kept in the track itself: all times, then all values."""
        size = key_size(k.fmt, k.packing); q = p + 4 * n
        if not n or q + n * size > end or end > len(self.b): raise FaaError('the file is damaged or cut short')
        k.times = np.frombuffer(self.b, '<f4', n, p).astype(float); k.values = decode(k.fmt, k.packing, k.digits, self.b[q:q + n * size])

    def _values(self, k, where):
        n = key_size(k.fmt, k.packing)
        if max(o for _, o in where) + n > len(self.b): raise FaaError('the file is damaged or cut short')
        k.times = np.array([t for t, _ in where]); k.values = decode(k.fmt, k.packing, k.digits, b''.join(self.b[o:o + n] for _, o in where))

# ---- glTF ----------------------------------------------------------------
MIRROR = np.diag([-1., 1, 1, 1])                                       # left-handed game axes -> right-handed glTF
def _trs(M):
    """Matrices (n, 4, 4) without shear -> translations, quaternions xyzw, scales."""
    T = M[:, :3, 3]; A = M[:, :3, :3]; S = np.linalg.norm(A, axis=1); S[np.linalg.det(A) < 0, 0] *= -1
    Q = A / np.where(np.abs(S) > 1e-12, S, 1)[:, None]; bad = np.abs(S).min(1) <= 1e-12; Q[bad] = np.eye(3)
    m = lambda i, j: Q[:, i, j]; z = [m(0, 0), m(1, 1), m(2, 2)]
    q = np.stack([1 + z[0] - z[1] - z[2], 1 - z[0] + z[1] - z[2], 1 - z[0] - z[1] + z[2], 1 + z[0] + z[1] + z[2]], 1)
    k = q.argmax(1); a, b, c = m(2, 1) - m(1, 2), m(0, 2) - m(2, 0), m(1, 0) - m(0, 1); d, e, f = m(1, 0) + m(0, 1), m(0, 2) + m(2, 0), m(2, 1) + m(1, 2)
    cand = np.stack([np.stack([q[:, 0], d, e, a], 1), np.stack([d, q[:, 1], f, b], 1), np.stack([e, f, q[:, 2], c], 1), np.stack([a, b, c, q[:, 3]], 1)], 1)
    r = cand[np.arange(len(k)), k]; r = r / np.linalg.norm(r, axis=1)[:, None]
    r[1:] *= np.cumprod(np.where((r[1:] * r[:-1]).sum(1) < 0, -1., 1.))[:, None]      # no jumps between q and -q
    return T, r, S

def _rotations(q):
    x, y, z, w = q.T; R = np.tile(np.eye(4), (len(q), 1, 1))
    R[:, 0, 0] = 1 - 2 * (y * y + z * z); R[:, 0, 1] = 2 * (x * y - z * w); R[:, 0, 2] = 2 * (x * z + y * w)
    R[:, 1, 0] = 2 * (x * y + z * w); R[:, 1, 1] = 1 - 2 * (x * x + z * z); R[:, 1, 2] = 2 * (y * z - x * w)
    R[:, 2, 0] = 2 * (x * z - y * w); R[:, 2, 1] = 2 * (y * z + x * w); R[:, 2, 2] = 1 - 2 * (x * x + y * y)
    return R

def local_matrices(F, node, tracks, t):
    """The node's local matrix at each time; what no track animates keeps the model's rest value."""
    f = lambda o, n: np.array(struct.unpack_from('<%df' % n, F.b, node['off'] + o), float)
    v = {5: np.tile(f(0x60, 3), (len(t), 1)), 6: np.tile(f(0x70, 4), (len(t), 1)), 7: np.tile(f(0x80, 3), (len(t), 1))}
    for k in tracks:
        if k.role in AXIS: a, i = AXIS[k.role]; v[a][:, i] = k.sample(t)[:, 0]
        else: v[k.target] = k.sample(t)[:, :4 if k.target == 6 else 3]
    def move(x): M = np.tile(np.eye(4), (len(t), 1, 1)); M[:, :3, 3] = x; return M
    R = _rotations(v[6]); S = np.tile(np.eye(4), (len(t), 1, 1))
    if node['flags'] & 0xFF00 == 0x200 and node['flags'] & 2: R = _rotations(f(0x160, 4)[None]) @ R
    for i in range(3): S[:, i, i] = v[7][:, i]
    rp, rs, sp, ss = f(0xA0, 3), f(0xB0, 3), f(0xC0, 3), f(0xD0, 3)
    return move(v[5]) @ move(rp + rs) @ R @ move(-rp) @ move(sp + ss) @ S @ move(-sp)

def usable(track):
    if track.values is None or track.kind or track.flags & 1: return False
    if track.role in AXIS: return AXIS[track.role][0] == track.target
    return (track.target, track.role) in ((5, 4), (6, EULER), (6, 9), (7, 13))

class Glb:
    threads = 4                                               # for the textures
    relief = shine = False                                    # also put the normal maps in; the highlights and how much a surface reflects
    def __init__(self):
        self.j = dict(asset=dict(version='2.0', generator='rof_faa.py'), scene=0, scenes=[dict(nodes=[])], nodes=[], meshes=[],
                      buffers=[{}], bufferViews=[], accessors=[]); self.bin = bytearray()
    def view(self, raw, target=None):
        self.bin += b'\0' * (-len(self.bin) % 4); v = dict(buffer=0, byteOffset=len(self.bin), byteLength=len(raw))
        if target: v['target'] = target
        self.bin += raw; self.j['bufferViews'].append(v); return len(self.j['bufferViews']) - 1
    def array(self, a, kind, dtype='<f4', target=None, bounds=False, normalized=False):
        a = np.ascontiguousarray(a, dtype); code = {'<f4': 5126, '<u4': 5125, '<u2': 5123, 'u1': 5121}[dtype]
        x = dict(bufferView=self.view(a.tobytes(), target), componentType=code, count=len(a), type=kind)
        if bounds: x['min'] = np.atleast_1d(a.min(0)).tolist(); x['max'] = np.atleast_1d(a.max(0)).tolist()
        self.j['accessors'].append(x); return len(self.j['accessors']) - 1
    def save(self, f):
        self.bin += b'\0' * (-len(self.bin) % 4); self.j['buffers'][0]['byteLength'] = len(self.bin)
        if not self.bin: raise FsaError('the model has no meshes and the animations do not move it')
        js = json.dumps({k: v for k, v in self.j.items() if v != []}, separators=(',', ':')).encode(); js += b' ' * (-len(js) % 4)
        f.write(struct.pack('<4sII', b'glTF', 2, 28 + len(js) + len(self.bin)) + struct.pack('<I4s', len(js), b'JSON') + js)
        f.write(struct.pack('<I4s', len(self.bin), b'BIN\0')); f.write(self.bin)

# Water without a texture of its own: in the game it mirrors the surroundings. The opacity is the game's, the brightness and smoothness are chosen.
WATER = dict(baseColorFactor=[.4, .4, .4, .85], metallicFactor=1, roughnessFactor=.05)

# The film on eyes and lips: nearly black, with a sharp highlight. The colour and opacity are the game's; the smoothness is chosen for a highlight of about the same strength.
SHINE = dict(metallicFactor=0, roughnessFactor=.24)

def _rows(a, f, dtype=np.uint8):
    """f of the picture a, a few rows at a time: large arrays of numbers would be slow"""
    n = max(1, (1 << 16) // a.shape[1]); r = None
    for i in range(0, len(a), n):
        x = f(a[i:i + n])
        if r is None: r = np.empty((len(a),) + x.shape[1:], dtype)
        r[i:i + n] = x
    return r

def _upright(v):
    """Normals with the blue that some formats do not store"""
    v = v[..., :2].astype(np.float32) / 127.5 - 1; l = np.sqrt((v * v).sum(-1, keepdims=True)); v = v / np.maximum(l, 1)
    return np.rint((np.concatenate([v, np.sqrt(np.maximum(1 - (v * v).sum(-1, keepdims=True), 0))], -1) + 1) * 127.5)

def _materials(G, F, also):
    """{material offset: glTF index}. Colour and normal map are chosen as in rof_fsa.write_mtl: a guess."""
    known = {}; images = {}; out = {}; missing = set()
    for f in (F, *also):
        for k, t in textures(f).items(): known.setdefault(k, t)
    look = rof_fsa.surfaces(F); shine = rof_fsa.shines(F); ripples = {k for _, k in F.ripples()}
    def png(job):
        k, light = job; im = known[k].png()
        if im is None: return None
        if known[k].is_normal:                                 # red is right and green is up, as in glTF; some formats have no blue
            from PIL import Image
            im = Image.fromarray(_rows(np.asarray(im.convert('RGB')), _upright), 'RGB')
        if light:                                              # light that is added: glTF only has transparency, so dark becomes clear
            from PIL import Image
            a = np.asarray(im.convert('RGBA'), np.float32); v = a[..., :3].max(-1, keepdims=True)
            im = Image.fromarray(np.concatenate([a[..., :3] * 255 / np.maximum(v, 1), v * a[..., 3:] / 255], -1).round().clip(0, 255).astype(np.uint8), 'RGBA')
        s = io.BytesIO(); im.save(s, 'PNG', compress_level=1 if im.width * im.height > 1 << 21 else 6); return s.getvalue()
    used = {}; bumps = {}
    for off, keys in materials(F).items():                     # the first colour texture of every material
        k = next((k for k in keys if k and k in known and known[k].faces == 1 and not known[k].is_normal), None)
        if not k: continue
        used[k, look[off][0] == 1] = 1
        if G.relief: bumps[off] = next((k for k in keys if k and k in known and known[k].faces == 1 and known[k].is_normal), None)
        if bumps.get(off): used[bumps[off], False] = 1
    with concurrent.futures.ThreadPoolExecutor(min(G.threads, os.cpu_count() or 1)) as pool: ready = dict(zip(used, pool.map(png, used)))
    def tint(job):
        """Texture for a highlight: (square root of its strongest reflection, PNG, name), or None. See polish."""
        from PIL import Image
        keys, factors = job; parts = []; size = None; name = ''
        for x in factors:
            if not isinstance(x, int): parts.append(np.array(x, np.float32)); continue
            t = known.get(keys[x]) if x < len(keys) else None; im = t.png() if t and t.faces == 1 and not t.is_normal else None
            if im is None: return None
            name = name or t.name; size = size or im.size; parts.append(np.asarray(im.convert('RGB').resize(size)))
        def reflect(*rows):
            colour = np.ones((1, 1, 3), np.float32)
            for x in rows: colour = colour * (x.astype(np.float32) / 255 if x.ndim == 3 else x)
            colour = np.clip(colour, 0, 1); return .03 + .47 * colour.max(-1, keepdims=True) * colour
        def stored(colour):                                    # the texture of glTF is sRGB
            v = np.clip(colour / top, 0, 1); return np.rint(np.where(v <= .0031308, v * 12.92, 1.055 * np.maximum(v, 1e-9) ** (1 / 2.4) - .055) * 255)
        image = [x for x in parts if x.ndim == 3]; even = len(image) == 1 and all(x.min() == x.max() for x in parts if x.ndim == 1)
        if even:                                               # one texture and no colours: the result depends on a value and the largest of its pixel, so a table will do
            c = np.arange(256)[None, :, None]; m = np.arange(256)[:, None, None]; pairs = np.concatenate([np.minimum(c, m), np.minimum(c, m), m + 0 * c], -1).astype(np.uint8)
            table = reflect(*(pairs if x.ndim == 3 else x for x in parts)); most = _rows(image[0], lambda r: np.maximum(np.maximum(r[..., 0], r[..., 1]), r[..., 2]))
            top = float(np.percentile(table[:, 0, 2][most], 99.5)); final = stored(table)[..., 0].astype(np.uint8).ravel(); s = io.BytesIO()
            Image.fromarray(_rows(np.dstack([image[0], most]), lambda r: final[r[..., 3:].astype(np.int32) * 256 + r[..., :3]]), 'RGB').save(s, 'PNG', compress_level=1 if size[0] * size[1] > 1 << 21 else 6); return top ** .5, s.getvalue(), name
        where = np.arange(size[1])[:, None].repeat(size[0], 1); rows = lambda r: [x[r[0, 0]:r[-1, 0] + 1] if x.ndim == 3 else x for x in parts]
        top = float(np.percentile(_rows(where, lambda r: reflect(*rows(r)).max(-1), np.float32), 99.5)); s = io.BytesIO()
        Image.fromarray(_rows(where, lambda r: stored(reflect(*rows(r)))), 'RGB').save(s, 'PNG', compress_level=1 if size[0] * size[1] > 1 << 21 else 6); return top ** .5, s.getvalue(), name
    def mixed(keys, factors): return tuple(keys[x] if isinstance(x, int) and x < len(keys) else x for x in factors)
    glosses = {k: v for k, v in rof_fsa.gloss(F).items() if look[k][0] != 1} if G.shine else {}; shiny = {}; lists = materials(F)
    jobs = {mixed(lists[k], x): (lists[k], x) for k, (x, _) in glosses.items() if any(isinstance(y, int) for y in x)}      # the others are the same everywhere
    with concurrent.futures.ThreadPoolExecutor(min(G.threads, os.cpu_count() or 1)) as pool: tints = dict(zip(jobs, pool.map(tint, jobs.values())))
    def polish(m, keys, factors, power):
        """The highlight of rof_fsa.gloss. Where it is, its colour and its sharpness come from the game. The strength is a choice: black
        reflects 3 % like cloth or skin, white 50 % like metal. glTF counts the reflection from the refractive index, so the index
        stands for the strongest place of the texture. The roughness follows from the exponent of the Blinn formula."""
        m['pbrMetallicRoughness']['roughnessFactor'] = round((2 / (power + 2)) ** .25, 4); key = mixed(keys, factors)
        if not tints.get(key): return
        root, data, name = tints[key]
        if key not in shiny:
            v = G.view(data); G.j.setdefault('images', []).append(dict(bufferView=v, mimeType='image/png', name=name + '_shine'))
            G.j.setdefault('textures', []).append(dict(source=len(G.j['images']) - 1)); shiny[key] = len(G.j['textures']) - 1
        m['extensions'] = dict(KHR_materials_ior=dict(ior=round((1 + root) / (1 - root), 4)), KHR_materials_specular=dict(specularColorTexture=dict(index=shiny[key])))
        G.j['extensionsUsed'] = sorted({*G.j.get('extensionsUsed', ()), 'KHR_materials_ior', 'KHR_materials_specular'})
    def image(*job):
        k = job
        if k not in images:
            data = ready[k] if k in ready else png(k); images[k] = None
            if data is not None:
                v = G.view(data)
                G.j.setdefault('images', []).append(dict(bufferView=v, mimeType='image/png', name=known[k[0]].name + ('_light' if k[1] else '')))
                G.j.setdefault('textures', []).append(dict(source=len(G.j['images']) - 1)); images[k] = len(G.j['textures']) - 1
        return images[k]
    for off, keys in materials(F).items():
        m = dict(name='m%x' % off, pbrMetallicRoughness=dict(metallicFactor=0, roughnessFactor=.8), doubleSided=look[off][1] > 0); blend, _, holes, colour = look[off]
        for k in keys:
            t = known.get(k)
            if not k: continue
            if t is None: missing.add(rof_fsa.texture_name(k)); continue
            if t.faces > 1 or t.is_normal or 'baseColorTexture' in m['pbrMetallicRoughness']: continue
            i = image(k, blend == 1)
            if i is not None: m['pbrMetallicRoughness']['baseColorTexture'] = dict(index=i)
        i = image(bumps[off], False) if bumps.get(off) else None
        if i is not None: m['normalTexture'] = dict(index=i)
        if off in glosses: polish(m, keys, *glosses[off])
        if blend: m['alphaMode'] = 'BLEND'
        elif holes: m['alphaMode'] = 'MASK'
        if 'baseColorTexture' not in m['pbrMetallicRoughness']: m['pbrMetallicRoughness']['baseColorFactor'] = [min(max(c, 0), 1) for c in colour]
        if blend and 'baseColorTexture' not in m['pbrMetallicRoughness'] and any('@' in rof_fsa.texture_name(k) for k in keys if k and k not in known):
            m['pbrMetallicRoughness']['baseColorFactor'] = [1, 1, 1, 0]      # a shine that the game draws while it runs
            if 0 < shine.get(off, 0) < 1 and all(k == rof_fsa.SURROUNDINGS or k in known and known[k].is_normal for k in keys if k):
                m['pbrMetallicRoughness'] = dict(SHINE, baseColorFactor=[.05, .05, .05, round(shine[off], 4)])
            if blend == 2 and ripples.intersection(keys) and all('@' in rof_fsa.texture_name(k) for k in keys if k): m['pbrMetallicRoughness'] = dict(WATER)
        G.j.setdefault('materials', []).append(m); out[off] = len(G.j['materials']) - 1
    return out, sorted(missing)

def _palettes(F, ao):
    """{mesh offset: [node index per vertex bone number]}"""
    b = F.b; table = (); r = {}
    for c in chunks(b, ao.off + 0xC0, ao.off + ao.size):
        if c.tag == 'bnpl': table = struct.unpack_from('<%dH' % ((c.size - 16) // 2), b, c.off + 16)
        elif c.tag == 'mb__':
            for m in chunks(b, c.off + 16, c.off + c.size):
                if m.tag != 'mbdy' or not b[m.off + 25]: continue
                for k in chunks(b, m.off + 0x20, m.off + m.size):
                    if k.tag == 'bnpi': r[m.off] = [table[i] for i in struct.unpack_from('<%dH' % b[m.off + 25], b, k.off + 16)]
    return r

class Body:
    """A model inside a Glb. base: number of its first glTF node; morphed: [(glTF node, shapes)]"""
    def __init__(self, nodes, base): self.nodes = nodes; self.base = base; self.morphed = []; self.roots = []; self.tris = 0; self.missing = []; self.shapes = []

def add_model(G, F, also=(), parent=None, known=None):
    """Put the model into G, below the glTF node parent. known: a dictionary that lets later copies of F share its meshes."""
    J = G.j; nodes = F.nodes()
    if not nodes: raise FsaError('the model has no nodes')
    base = len(J['nodes']); B = Body(nodes, base); again = (known or {}).get(id(F)); made = []
    mats, missing = ({}, []) if again else _materials(G, F, also); B.missing = missing; where = collections.defaultdict(list)
    hidden = F.hidden(); unseen = collections.defaultdict(list)
    index = {n['index']: i for i, n in enumerate(nodes)}
    def put(d, L):
        T, Q, S = _trs((MIRROR @ L @ MIRROR)[None]); d.update(translation=T[0].tolist(), rotation=Q[0].tolist(), scale=S[0].tolist())
    for i, n in enumerate(nodes):
        d = dict(name=n['name']); put(d, n['local']); J['nodes'].append(d)
        if n['geometry']: (unseen if n['index'] in hidden else where)[n['geometry']].append(i)
        if n['parent'] is None: B.roots.append(base + i); (J['scenes'][0]['nodes'] if parent is None else J['nodes'][parent].setdefault('children', [])).append(base + i)
        else: J['nodes'][base + n['parent']].setdefault('children', []).append(base + i)
    tris = 0; skins = {}; shapes = collections.defaultdict(list); morphed = B.morphed
    for D in F.morphs():
        if D['node'] in index: shapes[nodes[index[D['node']]]['geometry']] += [(D['name'], *x) for x in D['shapes']]
    for ao, names, meshes in F.objects():
        if ao.off in unseen and ao.off not in where: continue
        pal = _palettes(F, ao); groups = {False: [], True: []}
        joints = sorted({index[j] for p in pal.values() for j in p})
        S = shapes.get(ao.off, [])
        for number, m in enumerate([] if again else meshes):
            v = F.vertices(m); tri = F.triangles(m)
            if not len(tri) or 'position' not in v: continue
            A3 = N3 = np.eye(3); skinned = m['off'] in pal and 'weights' in v; P = v['position'][:, :3].astype(float); n = v['normal'][:, :3].astype(float) if 'normal' in v else None
            if skinned and where[ao.off]:                              # skinned vertices are relative to their mesh node
                W = nodes[where[ao.off][0]]['world']; P = P @ W[:3, :3].T + W[:3, 3]
                A3 = W[:3, :3].T; N3 = np.linalg.pinv(W[:3, :3])
                if n is not None: n = n @ N3
                if np.linalg.det(W[:3, :3]) < 0: tri = tri[:, ::-1]
            P = P * [-1, 1, 1]; a = dict(POSITION=G.array(P, 'VEC3', target=34962, bounds=True))
            if n is not None:
                n = n * [-1, 1, 1]; l = np.linalg.norm(n, axis=1)[:, None]
                a['NORMAL'] = G.array(np.where(l > 1e-6, n / np.maximum(l, 1e-6), [0, 1, 0]), 'VEC3', target=34962)
            if 'uv0' in v: a['TEXCOORD_0'] = G.array(v['uv0'][:, :2], 'VEC2', target=34962)
            if skinned:
                lut = np.array([joints.index(index[j]) for j in pal[m['off']]]); w = v['weights'].astype(float); w = np.maximum(w, 0)
                bi = v['bones'].astype(int); bi = np.where(w > 0, bi, 0)
                if bi.max() >= len(lut): raise FsaError('bone number outside the palette')
                s = w.sum(1)[:, None]; w = np.where(s > 0, w / np.where(s > 0, s, 1), [1, 0, 0, 0])
                a['JOINTS_0'] = G.array(np.where(w > 0, lut[bi], 0), 'VEC4', '<u2', 34962); a['WEIGHTS_0'] = G.array(w, 'VEC4', target=34962)
            # the game's triangles are clockwise in left-handed axes: after mirroring they are right for glTF
            p = dict(attributes=a, indices=G.array(tri.reshape(-1), 'SCALAR', '<u4', 34963)); tris += len(tri)
            if m['material'] in mats: p['material'] = mats[m['material']]
            for _, _, _, buffers, _ in S:
                o = F.offsets(m, buffers[number]) if number < len(buffers) else None
                d, dn = (o[0], o[1]) if o else (np.zeros((len(P), 3)),) * 2
                g = dict(POSITION=G.array(d @ A3 * [-1, 1, 1], 'VEC3', target=34962, bounds=True))
                if n is not None: g['NORMAL'] = G.array(dn @ N3 * [-1, 1, 1] / np.maximum(l, 1e-6), 'VEC3', target=34962)
                p.setdefault('targets', []).append(g)
            groups[skinned].append(p)
        for skinned, prims in groups.items():
            if again: k = again[0][len(made)]; made.append(k)
            elif prims: J['meshes'].append(dict(name=(names or ['mesh'])[0], primitives=prims)); k = len(J['meshes']) - 1; made.append(k)
            else: made.append(None); continue
            if k is None: continue
            first = len(J['nodes'])
            if S and not again: J['meshes'][k].update(weights=[x[2] for x in S], extras=dict(targetNames=[x[1] for x in S]))
            if skinned:
                key = tuple(joints)
                if key not in skins:
                    ib = [MIRROR @ np.array(struct.unpack_from('<16f', F.b, nodes[j]['off'] + 0x120), float).reshape(4, 4) @ MIRROR for j in joints]
                    for M in ib: M[3] = [0, 0, 0, 1]
                    J.setdefault('skins', []).append(dict(joints=[base + j for j in joints], inverseBindMatrices=G.array(np.array(ib).transpose(0, 2, 1).reshape(-1, 16), 'MAT4')))
                    skins[key] = len(J['skins']) - 1
                J['nodes'].append(dict(name=(names or ['mesh'])[0], mesh=k, skin=skins[key])); J['scenes'][0]['nodes'].append(len(J['nodes']) - 1)
            for i in ([] if skinned else where[ao.off]):
                J['nodes'].append(dict(name=nodes[i]['name'] + '_mesh', mesh=k)); J['nodes'][base + i].setdefault('children', []).append(len(J['nodes']) - 1)
            if S: morphed += [(i, S) for i in range(first, len(J['nodes']))]
    if known is not None and not again: known[id(F)] = made, tris
    B.tris = tris; B.shapes = [x[1] for v in shapes.values() for x in v]; return B

def write_glb(F, anims, out, also=(), fps=60., voices=(), put=None, relief=False, shine=False):
    """anims: [(name, Faa)]; put: used instead of add_model; relief: with normal maps; shine: with highlights. Returns statistics."""
    G = Glb(); G.relief = relief; G.shine = shine; body = (put or add_model)(G, F, also); info = add_animations(G, F, body, anims, fps, voices)
    G.save(out)
    return body.tris, body.missing, info, body.shapes

def add_animations(G, F, body, anims, fps=60., voices=()):
    """Add animations for a model whose glTF nodes are the first ones in G. Returns statistics."""
    J = G.j; nodes = body.nodes; morphed = body.morphed
    byname = collections.defaultdict(list); info = []
    for i, n in enumerate(nodes): byname[n['name']].append(i)
    for name, A in anims:
        t = np.arange(0, max(0, int(np.ceil(A.duration - 1e-3))) + 1, dtype=float); time = None; ch = []; sm = []; used = unknown = 0; off = []
        for nm, kind, T in A.nodes:
            K = [k for k in T if usable(k)]
            if not K: continue
            if nm not in byname: unknown += 1; continue
            used += 1
            for i in byname[nm]:
                for k in K:                                            # same skeleton? compare the bone offsets
                    if k.target == 5 and k.role == 4 and nodes[i]['flags'] & 0xFFFF == 0x202 and nodes[i]['parent']:
                        rest = np.array(struct.unpack_from('<3f', F.b, nodes[i]['off'] + 0x60)); off.append(np.abs(k.sample([0.])[0, :3] - rest).max() > .1 + .02 * np.abs(rest).max())
                M = MIRROR @ local_matrices(F, nodes[i], K, t) @ MIRROR; X = dict(zip(('translation', 'rotation', 'scale'), _trs(M)))
                for path, v in X.items():
                    rest = np.array(J['nodes'][i][path]); d = v - rest if path != 'rotation' else 1 - np.abs(v @ rest)
                    if np.abs(d).max() < 1e-7: continue
                    if np.abs(v - v[0]).max() < 1e-7: tt, v = 0, v[:1]       # constant: one key
                    else: tt = 1
                    if time is None: time = [G.array([0.], 'SCALAR', bounds=True), G.array(t / fps, 'SCALAR', bounds=True)]
                    sm.append(dict(input=time[tt], output=G.array(v, 'VEC4' if path == 'rotation' else 'VEC3'), interpolation='LINEAR'))
                    ch.append(dict(sampler=len(sm) - 1, target=dict(node=i, path=path)))
        W = {(nm, k.name): k for nm, _, T in A.nodes for k in T if k.kind == 5 and k.values is not None}; done = set()
        for i, S in morphed:
            if not any(x[:2] in W for x in S): continue
            v = np.tile(np.array([x[2] for x in S], float), (len(t), 1))
            for j, x in enumerate(S):
                if x[:2] in W: v[:, j] = W[x[:2]].sample(t)[:, 0]; done.add(x[:2])
            if time is None: time = [G.array([0.], 'SCALAR', bounds=True), G.array(t / fps, 'SCALAR', bounds=True)]
            tt = int(np.abs(v - v[0]).max() > 1e-7)
            sm.append(dict(input=time[tt], output=G.array((v if tt else v[:1]).reshape(-1), 'SCALAR'), interpolation='LINEAR'))
            ch.append(dict(sampler=len(sm) - 1, target=dict(node=i, path='weights')))
        if ch: J.setdefault('animations', []).append(dict(name=name, channels=ch, samplers=sm))
        info.append((name, len(t), used, unknown, len(ch), len(off) > 4 and np.mean(off) > .25, len(done), len(W) - len(done)))
    for name, V in voices:                                             # speech: always 60 steps per second
        W = V.weights(); n = len(next(iter(W.values()))); ch = []; sm = []; time = None; done = set()
        for i, S in morphed:
            last = {x[4]: j for j, x in enumerate(S) if x[0] == 'blend'}   # a number used twice: the game takes the last one
            hit = [k for k in W if k in last]
            if not hit: continue
            v = np.tile(np.array([x[2] for x in S], float), (n, 1)); done |= set(hit)
            for k in hit: v[:, last[k]] = W[k]
            if time is None: time = G.array(np.arange(n) / 60, 'SCALAR', bounds=True)
            sm.append(dict(input=time, output=G.array(v.reshape(-1), 'SCALAR'), interpolation='LINEAR')); ch.append(dict(sampler=len(sm) - 1, target=dict(node=i, path='weights')))
        if not ch: raise FaaError('the model has no mouth shapes for a voice')
        J.setdefault('animations', []).append(dict(name=name, channels=ch, samplers=sm))
        lost = [k for k in W if k not in done and np.abs(W[k]).max() > 0]
        info.append((name, n, 0, 0, len(ch), False, len(done), len(lost)))
    return info

def main():
    p = argparse.ArgumentParser(usage=__doc__.split('usage: ')[1])
    p.add_argument('files', nargs='*'); p.add_argument('--tracks', action='store_true')
    p.add_argument('--model'); p.add_argument('--glb'); p.add_argument('--also', nargs='+', default=[]); p.add_argument('--fps', type=float, default=60.)
    p.add_argument('--relief', action='store_true'); p.add_argument('--shine', action='store_true')
    p.add_argument('--voice', nargs='+', default=[]); p.add_argument('--table')
    p.add_argument('--wear', metavar='ITEMS'); p.add_argument('--archive'); p.add_argument('--high', action='store_true')
    a = p.parse_args()
    if a.model and a.wear: p.error('--model or --wear, not both: --wear chooses the model')
    if a.high and not a.wear: p.error('--high needs --wear')
    if bool(a.wear) != bool(a.archive): p.error('--wear and --archive go together')
    if bool(a.model or a.wear) != bool(a.glb): p.error('--model or --wear, and --glb go together')
    if not a.files and not a.glb: p.error('no files given')
    if (a.relief or a.shine) and not a.glb: p.error('--relief and --shine need --glb')
    if a.voice and not a.glb: p.error('--voice needs --glb')
    if a.table and not a.voice: p.error('--table needs --voice')
    if not a.fps > 0: p.error('--fps must be above 0')
    def read(n, kind):
        with open(n, 'rb') as f: d = f.read()
        try: return kind(d)
        except (FaaError, FsaError) as e: raise FaaError('%s: %s' % (n, e))
    A = [(os.path.splitext(os.path.basename(n))[0], read(n, Faa)) for n in a.files]
    if a.glb:
        if os.path.exists(a.glb): raise FaaError('%s already exists' % a.glb)
        also = [read(n, Fsa) for n in a.also]; put = None
        if a.wear:
            import functools, rof_wear
            worn = list(rof_wear.fetch(a.archive, rof_wear.parse(a.wear), a.high).values())
            if len(worn) != 1: raise FaaError('--wear needs the clothes of one hero, these are for %d' % len(worn))
            d = worn[0]; F = Fsa(d.model); also = [Fsa(b) for b in d.textures] + also; put = functools.partial(rof_wear.add_model, things=[(n, Fsa(b)) for n, b in d.things], costume=d.outfit == 2)
            print('%s in the %s outfit: %s' % (rof_wear.HEROES[d.hero], rof_wear.OUTFITS[d.outfit], ', '.join(d.names)))
        else: F = read(a.model, Fsa)
        table = None
        if a.table:
            with open(a.table, 'rb') as f: table = f.read()
        voices = [(os.path.splitext(os.path.basename(n))[0], rof_voice.read(n, table)) for n in a.voice]
        s = io.BytesIO(); tris, missing, info, shapes = write_glb(F, A, s, also, a.fps, voices, put, a.relief, a.shine)
        with open(a.glb, 'xb') as f: f.write(s.getvalue())             # never overwrites
        print('%s: %d triangles' % (a.glb, tris))
        if shapes: print('  %d shapes: %s' % (len(shapes), ', '.join(shapes)))
        for name, n, used, unknown, ch, other, morphs, lost in info:
            print('  %s: %d frames, %d nodes animated, %d animated nodes are not in the model%s' % (name, n, used, unknown, '' if ch else ' (no movement)'))
            if morphs or lost: print('    %d shapes animated%s' % (morphs, ', %d are not in the model' % lost if lost else ''))
            if other: print('    warning: the bone offsets differ from the model, this animation is probably for another character')
        if missing: print('textures not in these files: ' + ', '.join(missing))
        return
    for name, f in A:
        T = [k for _, _, ts in f.nodes for k in ts]; C = collections.Counter(TARGET[k.target] if usable(k) else WHAT.get(k.kind, 'other') for k in T)
        print('%s: %g frames, %d nodes, %d tracks (%s)' % (name, f.duration, len(f.nodes), len(T), ', '.join('%d %s' % (v, k) for k, v in C.most_common())))
        if a.tracks:
            for nm, kind, ts in f.nodes:
                print(nm)
                for k in ts:
                    what = WHAT.get(k.kind) or (TARGET[k.target] + ('' if k.role not in AXIS else ' ' + 'xyz'[AXIS[k.role][1]]) if usable(k) else 'parameter %d' % k.target)
                    if k.name: what += ' ' + k.name
                    if k.values is None: print('    %-14s (no keys)' % what); continue
                    v = ' '.join('%.4g' % x for x in k.values[0, 0]); e = '' if len(k.times) < 2 else ' ... ' + ' '.join('%.4g' % x for x in k.values[-1, 0])
                    print('    %-14s %-8s %5d keys  %s%s%s' % (what, CURVE.get(k.curve, k.curve), len(k.times), 'euler ' if k.role == EULER else '', v, e) + ('  (after: %s)' % AFTER.get(k.after, k.after) if k.after else ''))

if __name__ == '__main__':
    try: main()
    except (FaaError, FsaError, rof_voice.VoiceError, OSError, ValueError) as e: sys.exit('rof_faa: %s' % e)
    except BrokenPipeError: sys.stderr.close()
