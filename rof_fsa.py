#!/usr/bin/env python3
"""Read Resonance of Fate (PC) FSA files: 3D models made of tagged chunks.

usage: rof_fsa.py FILE.fsa              summary: meshes and buffers
       rof_fsa.py FILE.fsa --tree       list the chunk tree
       rof_fsa.py FILE.fsa --textures DIR           write every texture as DDS (and PNG with Pillow)
       rof_fsa.py FILE.fsa --obj OUT.obj [--also F] write the meshes as Wavefront OBJ, with an .mtl
                                                    file and its textures; F: other unpacked files
                                                    to search for textures that FILE only refers to

FILE must be an unpacked FSA, or FIA for textures (rof_pack.py --unpack does that).
Node transforms are applied; skinning is not, so skinned models come out in their rest pose.
"""
import argparse, collections, io, os, re, struct, sys
import numpy as np

class FsaError(ValueError): pass

TAG = re.compile(rb'[ -~]{4}')
Chunk = collections.namedtuple('Chunk', 'off tag size next')     # tag in reading order
Addr = collections.namedtuple('Addr', 'guid codec src size out')

def chunk_at(b, o, end):
    if o + 16 > end or not TAG.fullmatch(b[o:o + 4]): return None
    size, zero, nxt = struct.unpack_from('<3I', b, o + 4)
    if zero or size < 16 or o + size > end or (nxt and (nxt < size or o + nxt > end)): return None
    return Chunk(o, b[o:o + 4][::-1].decode(), size, nxt)

def chunks(b, o, end):
    """The chunk at o and its following siblings."""
    while o < end:
        c = chunk_at(b, o, end)
        if not c: return
        yield c
        if not c.next: return
        o += c.next

# Offset of the first child inside chunks that have fields of their own.
FIRST_CHILD = {'ao__': 0xC0, 'mbdy': 0x20, 'tree': 0x150}

def walk(b, o, end, depth=0):
    for c in chunks(b, o, end):
        yield depth, c
        if c.tag != 'aRF ':
            yield from walk(b, c.off + FIRST_CHILD.get(c.tag, 16), c.off + c.size, depth + 1)

# ---- buffers -------------------------------------------------------------
def decode_index(src, out_size):
    """Codec 10: each index is stored as its distance below a running maximum;
    a triangle whose first index is below its second stands for two triangles."""
    n = out_size // 2
    if len(src) & 1: raise FsaError('odd index data size')
    s = struct.unpack('<%dH' % (len(src) // 2), src)
    if not s: raise FsaError('empty index data')
    m, s = s[0], s[1:]
    out = []; i = 0; N = len(s)
    if m == 0xFFFF:
        vals = s
    else:
        vals = []; hi = m - 1
        for code in s:
            v = (hi - code) & 0xFFFF
            vals.append(v)
            if hi <= v + m: hi = (v + m) & 0xFFFF
    while len(out) < n:
        if i + 3 > N: raise FsaError('index data ends early')
        a, x, c = vals[i:i + 3]; i += 3
        if a >= x: out += (a, x, c)
        else:
            if i >= N: raise FsaError('index data ends early')
            out += (a, x, c, a, vals[i], x); i += 1
    return np.array(out[:n], '<u2'), len(s) - i, len(out) - n

def decode_index_delta(src, out_size):
    """Codec 16: runs of signed deltas, 3, 4 then 5 bits wide, then one plain value."""
    n = out_size // 2; end = len(src) * 8; pad = bytes(src) + bytes(8)
    if len(src) < 6: raise FsaError('index data ends early')
    def get(k):
        nonlocal pos
        if pos + k > end: raise FsaError('index data ends early')
        v = int.from_bytes(pad[pos >> 3:(pos >> 3) + 8], 'little') >> (pos & 7) & (1 << k) - 1
        pos += k
        return v
    pos = 0; count = get(32); v = get(16); out = [v]; width = 3
    if count > n: raise FsaError('index count too large')
    while len(out) < count:
        run = get(16); half = 1 << width - 1
        if len(out) + run > n: raise FsaError('index run too long')
        for _ in range(run):
            v = v + (get(width) ^ half) - half & 0xFFFF
            out.append(v)
        if width < 5: width += 1
        else:
            if len(out) < count: v = get(16); out.append(v)
            width = 3
    return np.array(out, '<u2'), end - pos, count

SWZ_COUNT = (4,) * 11 + (1, 2, 3)
ELEM = (1, 2, 4, 1, 2, 2, 2, 4, 1, 2, 4, 1, 1, 2, 2, 2, 2, 4, 4, 2, 4) + (0,) * 8 + (4,)
Attr = collections.namedtuple('Attr', 'kind swizzle fmt comps count size')   # comps: (mode, bits, lo, hi)

def vertex_header(src):
    """Codec 22 header -> (vertex count, [Attr], data words, data offset)."""
    nh, nd = struct.unpack_from('<2I', src)
    if 8 + 4 * (nh + nd) > len(src): raise FsaError('vertex data ends early')
    bits = int.from_bytes(src[8:8 + 4 * nh], 'little'); pos = 0
    def get(k):
        nonlocal pos
        v = bits >> pos & (1 << k) - 1; pos += k
        return v
    f32 = lambda: struct.unpack('<f', struct.pack('<I', get(32)))[0]
    count = get(20); attrs = []
    for _ in range(get(5)):
        kind, swz, fmt = get(3), get(4), get(5); comps = []
        for _ in range(get(2) + 1):
            mode = get(4)
            comps.append((mode, get(5) + 1, f32(), f32()) if mode else (0, 0, 0, 0))
        if swz >= len(SWZ_COUNT) or fmt > 29: raise FsaError('unknown attribute layout')
        n = SWZ_COUNT[swz]
        attrs.append(Attr(kind, swz, fmt, comps, n, 4 if 21 <= fmt <= 28 else ELEM[fmt] * n))
    if pos > 32 * nh or 32 * nh - pos >= 32: raise FsaError('vertex header size mismatch')
    return count, attrs, nd, 8 + 4 * nh

def _norm(v):
    with np.errstate(all='ignore'):   # degenerate vectors become 0
        r = v / np.sqrt((v * v).sum(1, keepdims=True))
    return np.where(np.isfinite(r), r, 0).astype(np.float32)

def _transform(kind, v, normal):
    """Kinds 4/5: octahedral unit vector. 6/7: tangent stored as an angle around the last one."""
    if kind < 4: return v, normal
    r = np.ones_like(v)
    if kind in (4, 5):
        s = np.sign(v[:, :2]); a = np.abs(v[:, :2]); z = 1 - a[:, 0] - a[:, 1]
        xy = np.where((z < 0)[:, None], (1 - a[:, ::-1]) * s, v[:, :2])
        normal = r[:, :3] = _norm(np.column_stack((xy, z)))
        if kind == 5: r[:, 3] = v[:, 2]
        return r, normal
    n = np.clip(normal, -1, 1); axis = np.zeros_like(n); f = v[:, 2] > 0.5
    axis[f, 1] = 1; axis[~f, 0] = 1
    t1 = _norm(np.cross(n, axis)); t2 = _norm(np.cross(t1, n))
    sin = np.sqrt(np.clip(1 - v[:, 0] ** 2, 0, 1))
    r[:, :3] = _norm(t2 * v[:, :1] + t1 * (v[:, 1] * sin)[:, None])
    if kind == 7: r[:, 3] = v[:, 2]
    return r, normal

def _swizzle(s, v):
    v = v.copy()
    if s == 1: v[:, 3] = 0
    elif s == 2: v[:, 3] = 1
    elif s == 3: v[:, 3] = 1 - (v[:, 1] + v[:, 2] + v[:, 0])
    elif s == 4: v[:, 2:] = v[:, :2]
    elif s == 5: v[:, 2:] = 0
    elif s == 6: v[:, 2] = 0; v[:, 3] = 1
    elif s == 7: v[:, 2:] = 1
    elif s == 8: v[:] = v[:, :1]
    elif s == 9: v[:, 1:] = 0
    elif s == 10: v[:, 1:] = 1
    return v

# format: (dtype, scale, bias, low, high)
INT_FMT = {0: ('u1', 1, 0, 0, 255), 1: ('<u2', 1, 0, 0, 65535), 3: ('u1', 255, 0, 0, 255),
           4: ('<u2', 65535, 0, 0, 65535), 5: ('<u2', 16383, 0, 0, 65535), 6: ('<u2', 8191, 0, 0, 65535),
           8: ('i1', 1, 0, -128, 127), 9: ('<i2', 1, 0, -32768, 32767),
           11: ('i1', 127.5, -.5, -128, 127), 12: ('i1', 127.5, -.5, -128, 127),
           13: ('<i2', 32767.5, -.5, -32768, 32767), 14: ('<i2', 32767.5, -.5, -32768, 32767),
           15: ('<i2', 8191.875, -.5, -32768, 32767), 16: ('<i2', 4095.9375, -.5, -32768, 32767)}

def _pack(fmt, v):
    if fmt in INT_FMT:
        t, k, bias, lo, hi = INT_FMT[fmt]
        return np.rint(np.clip(v * np.float32(k) + np.float32(bias), lo, hi)).astype(t)
    if fmt == 19: return v.astype('<f2')
    if fmt in (20, 29): return v.astype('<f4')
    raise FsaError('vertex format %d is not supported' % fmt)

def decode_vertex(src, out_size=None):
    """Codec 22 -> (vertex count, attrs, [float array per attribute], raw bytes, unused bits)."""
    count, attrs, nd, start = vertex_header(src)
    stride = sum(a.size for a in attrs)
    if out_size is not None and count * stride != out_size: raise FsaError('vertex size mismatch')
    width = {1: None, 2: 16, 3: 32}
    vbits = sum((width[m] or k) if m in width else 0 for a in attrs for m, k, _, _ in a.comps)
    if vbits * count > nd * 32: raise FsaError('vertex data ends early')
    data = np.concatenate((np.frombuffer(src, '<u4', nd, start), np.zeros(2, '<u4'))).astype(np.uint64)
    base = np.arange(count, dtype=np.int64) * vbits; bit = 0
    normal = np.zeros((count, 3), np.float32); vals = []; parts = []
    for a in attrs:
        v = np.zeros((count, 4), np.float32)
        for i, (mode, k, lo, hi) in enumerate(a.comps):
            if mode not in width: continue
            k = width[mode] or k
            p = base + bit; bit += k; w = p >> 5
            raw = (data[w] | data[w + 1] << np.uint64(32)) >> (p & 31).astype(np.uint64)
            raw = (raw & np.uint64((1 << k) - 1))
            if mode == 1:
                scale = np.float32(1) / np.float32((1 << k) - 1)
                with np.errstate(all='ignore'):   # a few files store an empty range (max < min)
                    v[:, i] = (np.float32(hi) - np.float32(lo)) * scale * raw.astype(np.float32) + np.float32(lo)
            elif mode == 2: v[:, i] = raw.astype('<u2').view('<f2')
            else: v[:, i] = raw.astype('<u4').view('<f4')
        v, normal = _transform(a.kind, v, normal)
        v = _swizzle(a.swizzle, v)[:, :a.count]
        vals.append(v)
        parts.append(np.ascontiguousarray(_pack(a.fmt, v)).view('u1').reshape(count, -1))
    raw = np.concatenate(parts, 1).tobytes() if parts else b''
    return count, attrs, vals, raw, nd * 32 - vbits * count

F4, F3, F2, H4, H2, N4, N2, B4 = ('<f4', 4), ('<f4', 3), ('<f4', 2), ('<f2', 4), ('<f2', 2), ('<u2', 4), ('<u2', 2), ('u1', 4)

def layout(mask, extra):
    """Vertex layout from the two format words of a mesh -> [(name, dtype, count)]."""
    def pick(v, table):
        if v not in table: raise FsaError('unknown vertex format 0x%x 0x%x' % (mask, extra))
        return table[v]
    r = [('position',) + pick(mask & 15, {1: F3, 4: F4, 8: H4})]
    if mask & 0xF0: r.append(('normal',) + pick(mask >> 4 & 15, {6: F3}))
    if mask >> 28 & 1: r.append(('bytes0',) + B4)
    if extra & 0xF: pick(-1, {})
    if extra & 0xF0: r.append(('bytes1',) + pick(extra >> 4 & 15, {1: B4}))
    uv = {1: F2, 2: F4, 3: N2, 4: N4, 12: H2}
    if mask >> 8 & 15: r.append(('uv0',) + pick(mask >> 8 & 15, uv))
    if mask >> 12 & 15: r.append(('uv1',) + pick(mask >> 12 & 15, uv))
    if mask >> 24 & 15: r.append(('tangent',) + pick(mask >> 24 & 15, {1: F4, 2: H4}))
    if mask >> 30 & 1:
        r.append(('weights',) + pick(extra >> 8 & 15, {1: N4, 5: F4})); r.append(('bones',) + B4)
    if mask & 0xA0FF0000 or extra >> 12: pick(-1, {})
    return r

def _rotation(q):
    x, y, z, w = q; R = np.eye(4)
    R[:3, :3] = [[1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w)],
                 [2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w)],
                 [2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)]]
    return R

# ---- file ----------------------------------------------------------------
class Fsa:
    def __init__(self, b):
        self.b = b
        self.top = list(chunks(b, 0, len(b)))
        if not self.top or self.top[0].tag not in ('ASF ', 'AIF '): raise FsaError('not an FSA or FIA file')
        if self.top[-1].next and self.top[-1].off + self.top[-1].next < len(b) or self.top[-1].off + self.top[-1].next > len(b):
            raise FsaError('the file is damaged or cut short')
        self.addr = {}; base = {}
        for t in self.top:
            if t.tag != 'AMF ': continue
            kids = list(chunks(b, t.off + 16, t.off + t.size))
            for c in kids:
                if c.tag == 'buff':
                    base[abs(struct.unpack_from('<h', b, c.off + 0x2C)[0])] = c.off + struct.unpack_from('<Q', b, c.off + 0x18)[0]
            for c in kids:
                if c.tag == 'addr':
                    size, off = struct.unpack_from('<2Q', b, c.off + 0x20)
                    codec = abs(struct.unpack_from('<h', b, c.off + 0x3C)[0])
                    out, = struct.unpack_from('<Q', b, c.off + 0x48)
                    if codec not in base or base[codec] + off + size > len(b): raise FsaError('buffer outside the file')
                    self.addr[b[c.off + 16:c.off + 32]] = Addr(b[c.off + 16:c.off + 32], codec, base[codec] + off, size, out)

    def data(self, a): return self.b[a.src:a.src + a.size]

    def indices(self, m):
        a = self.addr[m['ib']]; d = self.data(a)
        if a.codec < 7: r = np.frombuffer(d, '<u2')
        elif a.codec <= 12: r = decode_index(d, a.out)[0]
        elif a.codec <= 18: r = decode_index_delta(d, a.out)[0]
        else: raise FsaError('index buffer has codec %d' % a.codec)
        if len(r) < m['indices']: raise FsaError('too few indices')
        return r[:m['indices']]

    def triangles(self, m):
        i = self.indices(m).astype(int)
        if not m['strip']: return i[:len(i) // 3 * 3].reshape(-1, 3)
        if len(i) < 3: return np.zeros((0, 3), int)
        t = np.stack([i[:-2], i[1:-1], i[2:]], 1); t[1::2] = t[1::2][:, [1, 0, 2]]
        return t[(t[:, 0] != t[:, 1]) & (t[:, 1] != t[:, 2]) & (t[:, 0] != t[:, 2])]   # joins between strips

    def vertices(self, m):
        """{attribute name: float array}, normalised integers scaled to 0..1."""
        lay = layout(m['mask'], m['x14']); a = self.addr[m['vb'][0]]; raw = self.data(a)
        if a.codec >= 19: raw = decode_vertex(raw, a.out)[3]
        elif a.codec >= 7: raise FsaError('vertex buffer has codec %d' % a.codec)
        t = np.dtype([(n, d, c) for n, d, c in lay])
        if t.itemsize != m['stride'] or len(raw) < t.itemsize * m['verts']: raise FsaError('vertex size mismatch')
        v = np.frombuffer(raw, t, m['verts'])
        return {n: v[n] / np.float32(65535) if d == '<u2' else v[n] for n, d, _ in lay}

    def objects(self):
        """Each ao__ chunk -> (chunk, names, meshes); a mesh is a dict."""
        b = self.b
        for _, ao in walk(b, self.top[0].off + 16, self.top[0].off + self.top[0].size):
            if ao.tag != 'ao__': continue
            names = []; meshes = []; bones = []; links = {}
            for c in chunks(b, ao.off + 0xC0, ao.off + ao.size):
                if c.tag == 'nm__':
                    n, = struct.unpack_from('<I', b, c.off + 16); o = c.off + 32
                    for q in struct.unpack_from('<%dH' % n, b, o):
                        names.append(b[c.off + q:b.index(0, c.off + q)].decode('latin-1'))
                elif c.tag == 'bnpl': bones = c
                elif c.tag == 'mb__':
                    for m in chunks(b, c.off + 16, c.off + c.size):
                        if m.tag != 'mbdy': continue
                        nv, ni = struct.unpack_from('<2I', b, m.off + 16)
                        d = dict(off=m.off, verts=nv, indices=ni, strip=b[m.off + 24] == 5, bones=b[m.off + 25], ib=None, vb=[])
                        for k in chunks(b, m.off + 0x20, m.off + m.size):
                            if k.tag == 'idxl': d['ib'] = b[k.off + 0x20:k.off + 0x30]
                            elif k.tag == 'vlas':
                                d['mask'], d['x14'], d['stride'] = struct.unpack_from('<3I', b, k.off + 16)
                                d['vb'].append(b[k.off + 0x20:k.off + 0x30])
                        meshes.append(d)
                elif c.tag == 'mess':
                    rel, mat = struct.unpack_from('<iI', b, c.off + 16); links.setdefault(c.off + rel, mat)
            for m in meshes: m['material'] = links.get(m['off'])
            yield ao, names, meshes

    def morphs(self):
        """Blend shapes: dicts with the deformer's name, its node and [(shape name, default weight, [buffer per mesh], number the game knows it by)]."""
        b = self.b; t = self.top[0]; r = []; names = [n['name'] for n in self.nodes()]
        for c in chunks(b, t.off + 16, t.off + t.size):
            if c.tag != 'modf': continue
            count, _, rel = struct.unpack_from('<3I', b, c.off + 16); o = c.off + 32 + rel
            for _ in range(count):
                size, = struct.unpack_from('<I', b, o + 4); kind, node = struct.unpack_from('<2I', b, o + 0x30)
                if kind == 1:
                    _, nshapes, nmesh = struct.unpack_from('<3I', b, o + 0x40)
                    q = o + 0x50 + 16 * nshapes; g = q + 16 * nmesh
                    if g + 32 * nshapes * nmesh > o + size or o + size > c.off + c.size: raise FsaError('blend shapes are damaged')
                    shapes = []
                    for i in range(nshapes):
                        n, w, number = struct.unpack_from('<IfI', b, o + 0x50 + 16 * i)
                        shapes.append((names[n] if n < len(names) else 'shape%d' % n, w,
                                       [b[g + 32 * (i * nmesh + m) + 16:g + 32 * (i * nmesh + m) + 32] for m in range(nmesh)], number))
                    r.append(dict(name=b[o + 16:o + 48].split(b'\0')[0].decode('latin-1'), node=node, shapes=shapes))
                o += size
        return r

    def ripples(self):
        """The water ripples (meshWave) that the game draws into a texture: [(node number, texture id)]."""
        b = self.b; t = self.top[0]; r = []
        for c in chunks(b, t.off + 16, t.off + t.size):
            if c.tag != 'modf': continue
            count, _, rel = struct.unpack_from('<3I', b, c.off + 16); o = c.off + 32 + rel
            for _ in range(count):
                size, = struct.unpack_from('<I', b, o + 4); kind, node = struct.unpack_from('<2I', b, o + 0x30)
                if kind == 2:
                    bits, number = struct.unpack_from('<2H', b, o + 0x54)
                    if bits & 1: r.append((node, 0x676C407400000000 | number << 7))
                o += size
        return r

    def hidden(self):
        """The numbers of the nodes whose mesh the game never shows, because it only makes such a texture."""
        return {node for node, _ in self.ripples()}

    def offsets(self, m, guid):
        """One shape on one mesh -> what weight 1 adds to (position, normal, tangent) of every vertex."""
        if guid not in self.addr: return None
        d = self.data(self.addr[guid])
        if len(d) != 20 * m['verts']: raise FsaError('a blend shape does not fit its mesh')
        d = np.frombuffer(d, np.dtype([('p', '<f2', 4), ('n', '<u4'), ('z', '<u4'), ('t', '<u4')]))
        def packed(v):
            r = np.stack([v >> k & 1023 for k in (0, 10, 20)], 1).astype(np.float32)
            return np.where(r > 511, r - 1024, r) / np.float32(511)
        return d['p'][:, :3].astype(np.float32), packed(d['n']), packed(d['t'])

    def nodes(self):
        """The node hierarchy: dicts with name, parent, geometry offset and matrices."""
        b = self.b; t = self.top[0]; kids = {c.tag: c for c in chunks(b, t.off + 16, t.off + t.size)}
        if 'tree' not in kids: return []
        names = []
        if 'objn' in kids:
            o = kids['objn'].off
            for i in range(struct.unpack_from('<I', b, o + 16)[0]):
                q = o + struct.unpack_from('<I', b, o + 32 + 8 * i)[0]
                names.append(b[q:b.index(0, q)].decode('latin-1'))
        r = []; tree = kids['tree']
        for c in chunks(b, tree.off + 0x150, tree.off + tree.size):
            if c.tag != 'attr': continue
            idx, geo, _, parent = struct.unpack_from('<4I', b, c.off + 16)
            flags, = struct.unpack_from('<I', b, c.off + 0x28)
            f = lambda o, n: np.array(struct.unpack_from('<%df' % n, b, c.off + o), float)
            T, S = np.eye(4), np.eye(4); R = _rotation(f(0x70, 4))
            if flags & 0xFF00 == 0x200 and flags & 2: R = _rotation(f(0x160, 4)) @ R   # joint orientation
            T[:3, 3] = f(0x60, 3); S[:3, :3] = np.diag(f(0x80, 3))
            def about(M, pivot, shift):
                P, Q = np.eye(4), np.eye(4)
                P[:3, 3] = f(pivot, 3) + f(shift, 3); Q[:3, 3] = -f(pivot, 3)
                return P @ M @ Q
            local = T @ about(R, 0xA0, 0xB0) @ about(S, 0xC0, 0xD0)
            root = idx == 0 or parent == idx or parent >= len(r)
            r.append(dict(index=idx, name=names[idx] if idx < len(names) else 'node%d' % idx, parent=None if root else parent,
                          geometry=geo, local=local, world=local if root else r[parent]['world'] @ local,
                          off=c.off, size=c.size, flags=flags))
        return r

def write_obj(F, out, mtllib=None):
    nodes = {}; hidden = F.hidden()
    for n in F.nodes():
        if n['geometry']: nodes.setdefault(n['geometry'], []).append(n)
    base = 1; total = 0
    out.write('# Resonance of Fate FSA\n')
    if mtllib: out.write('mtllib %s\n' % mtllib)
    for ao, names, meshes in F.objects():
        for node in nodes.get(ao.off, [None]):
            if node and node['index'] in hidden: continue
            W = node['world'] if node else np.eye(4); label = node['name'] if node else (names or ['object'])[0]
            det = np.linalg.det(W[:3, :3]); N = np.linalg.inv(W[:3, :3]).T if abs(det) > 1e-12 else np.eye(3)
            for k, m in enumerate(meshes):
                v = F.vertices(m); idx = F.triangles(m) + base
                if det < 0: idx = idx[:, ::-1]
                P = v['position'][:, :3].astype(float) @ W[:3, :3].T + W[:3, 3]
                n = v['normal'].astype(float) @ N.T if 'normal' in v else np.zeros_like(P)
                n /= np.maximum(np.linalg.norm(n, axis=1, keepdims=True), 1e-12)
                P[:, 0] *= -1; n[:, 0] *= -1   # the game's axes are left-handed, OBJ's are right-handed
                uv = v['uv0'][:, :2].astype(float) if 'uv0' in v else np.zeros((len(P), 2))
                out.write('o %s_%d\n' % (re.sub(r'\s', '_', label), k))
                out.write(''.join('v %.6g %.6g %.6g\n' % tuple(q) for q in P.tolist()))
                out.write(''.join('vt %.6g %.6g\n' % (q[0], 1 - q[1]) for q in uv.tolist()))
                out.write(''.join('vn %.5g %.5g %.5g\n' % tuple(q) for q in n.tolist()))
                if mtllib and m['material'] is not None: out.write('usemtl m%x\n' % m['material'])
                out.write(''.join('f %d/%d/%d %d/%d/%d %d/%d/%d\n' % (a, a, a, x, x, x, c, c, c) for a, x, c in idx.tolist()))
                base += len(P); total += len(idx)
    return base - 1, total

def write_mtl(F, out, folder, also=()):
    """The first plain image becomes the colour map and the first normal map the bump map: a guess
    from the images, the material's own shader program is not decoded. Other textures are listed."""
    known = {}
    for f in (F, *also):
        for k, t in textures(f).items(): known.setdefault(k, t)
    missing = set(); saved = {}
    for off, keys in materials(F).items():
        out.write('newmtl m%x\nKd 1 1 1\n' % off); slots = {}
        for k in keys:
            t = known.get(k)
            if not k: continue
            if t is None: missing.add(texture_name(k)); out.write('# not found: %s\n' % texture_name(k)); continue
            if k not in saved: saved[k] = save_texture(t, folder, dds=False)
            slot = None if t.faces > 1 else 'map_Bump' if t.is_normal else 'map_Kd'
            if slot and slot not in slots: slots[slot] = 1; out.write('%s %s\n' % (slot, saved[k]))
            else: out.write('# also uses %s\n' % saved[k])
    return len(saved), sorted(missing)

# ---- textures ------------------------------------------------------------
# game format code: (name in the game, DXGI format)
FORMATS = {0x03: ('R5G6B5', 85), 0x06: ('A4R4G4B4', 115), 0x08: ('A8R8G8B8', 28), 0x0D: ('RGBA16F', 10), 0x10: ('BC1', 71), 0x12: ('BC2', 74),
           0x14: ('BC3', 77), 0x15: ('BC5', 83), 0x18: ('BC4', 80), 0x2D: ('BC6H', 95), 0x2E: ('BC7', 98)}
SRGB = {0x08: 29, 0x10: 72, 0x12: 75, 0x14: 78, 0x2E: 99}      # the same formats, but the graphics card makes the colours linear (darker)
LINEAR = [round(255 * (x / 12.92 if x <= .04045 else ((x + .055) / 1.055) ** 2.4)) for x in (i / 255 for i in range(256))]
Image = collections.namedtuple('Image', 'mip face fmt flags width height guid')

class Texture:
    def __init__(self, F, key, images):
        self.F, self.key = F, key
        self.images = sorted(images, key=lambda i: (i.face, i.mip))     # DDS order
        i = self.images[0]
        self.fmt, self.flags, self.width, self.height = i.fmt, i.flags, i.width, i.height
        self.faces = len({i.face for i in images}); self.mips = len(images) // self.faces
        self.name = texture_name(key)
    # Judged from what the images look like, not from code:
    is_normal = property(lambda s: s.flags & 0x400 != 0 and s.flags & 0xFF != 0)

    # The game's loader (0x1403b379b) does this for 1 to 3 in the lowest three bits of the second byte:
    is_srgb = property(lambda s: 1 <= (s.flags >> 8 & 7) <= 3 and s.fmt in SRGB)

    def pixels(self, i): return self.F.data(self.F.addr[i.guid])

    def dds(self, plain=False):
        """The file as DDS. plain: do not mark sRGB colours (they are stored the same way)."""
        cube = self.faces == 6
        if self.fmt not in FORMATS: raise FsaError('image format 0x%x is not supported' % self.fmt)
        head = struct.pack('<4s7I44x', b'DDS ', 124, 0x21007, self.height, self.width, 0, 1, self.mips)
        head += struct.pack('<2I4s5I', 32, 4, b'DX10', 0, 0, 0, 0, 0)
        head += struct.pack('<5I', 0x401008 if self.mips > 1 or cube else 0x1000, 0xFE00 if cube else 0, 0, 0, 0)
        head += struct.pack('<5I', SRGB[self.fmt] if self.is_srgb and not plain else FORMATS[self.fmt][1], 3, 4 if cube else 0, 1, 0)
        return head + b''.join(self.pixels(i) for i in self.images)

    def png(self):
        """The largest image (first face) as a Pillow image, or None without Pillow. The colours are those that the game's shaders get."""
        im = self.stored()
        if im is None or not self.is_srgb: return im
        if im.mode not in ('RGB', 'RGBA'): im = im.convert('RGBA')
        return im.point(LINEAR * 3 + list(range(256)) * (im.mode == 'RGBA'))

    def stored(self):
        try: from PIL import Image as Pil
        except ImportError: return None
        i = self.images[0]; raw = self.pixels(i); size = (i.width, i.height)
        if self.fmt == 0x08: return Pil.frombytes('RGBA', size, raw)   # bytes are R, G, B, A
        if self.fmt == 0x03: return Pil.frombytes('RGB', size, raw, 'raw', 'BGR;16')
        if self.fmt == 0x06:
            v = np.frombuffer(raw, '<u2'); a = np.stack([v >> 8 & 15, v >> 4 & 15, v & 15, v >> 12], 1).astype('u1') * 17
            return Pil.frombytes('RGBA', size, a.tobytes())
        if self.fmt == 0x0D:                                          # half floats; PNG cannot hold values above 1
            v = np.nan_to_num(np.frombuffer(raw, '<f2').astype('f4')); return Pil.frombytes('RGBA', size, (np.clip(v, 0, 1) * 255 + .5).astype('u1').tobytes())
        flat = Texture(self.F, self.key, [i._replace(face=0)])
        im = Pil.open(io.BytesIO(flat.dds(plain=True))); im.load()
        return im

def texture_name(key):
    return re.sub('[^A-Za-z0-9@]', '_', (key >> 32).to_bytes(4, 'big').decode('latin-1')) + '_%08x' % (key & 0xFFFFFF80)

def textures(F):
    """{texture id: Texture} for every imgX in the file (one imgX is one mip level of one face)."""
    b = F.b; r = {}
    for t in F.top:
        for _, c in walk(b, t.off + 16, t.off + t.size):
            if c.tag != 'imgX': continue
            key, fmt, flags, w, h = struct.unpack_from('<Q8xIIHH', b, c.off + 16)
            guid = b[c.off + 0x40:c.off + 0x50]
            if guid not in F.addr: raise FsaError('image without data')
            r.setdefault(key & ~0x7F, []).append(Image(key >> 3 & 15, key & 7, fmt & 0x3FF, flags >> 8, w, h, guid))
    return {k: Texture(F, k, v) for k, v in r.items()}

def materials(F):
    """{offset inside ml__: [texture ids]}, the offset is what a mesh's mess record holds."""
    b = F.b; r = {}
    for ml in chunks(b, F.top[0].off + 16, F.top[0].off + F.top[0].size):
        if ml.tag != 'ml__': continue
        for m in chunks(b, ml.off + 16, ml.off + ml.size):
            if m.tag != 'mats': continue
            n = b[m.off + 0x18]; table = m.off + struct.unpack_from('<I', b, m.off + 0x2C)[0]
            if n and table + 32 * n > ml.off + ml.size: raise FsaError('material outside its chunk')
            r[m.off - ml.off] = [struct.unpack_from('<Q', b, table + 32 * i)[0] & ~0x7F for i in range(n)]
    return r

def surfaces(F):
    """{offset inside ml__: (blend 0 solid / 1 added light / 2 transparent, sides 0 front / 1 both / 2 back, True if holes are cut by alpha, colour)}"""
    b = F.b; r = {}
    for ml in chunks(b, F.top[0].off + 16, F.top[0].off + F.top[0].size):
        if ml.tag != 'ml__': continue
        for m in chunks(b, ml.off + 16, ml.off + ml.size):
            if m.tag == 'mats': r[m.off - ml.off] = (b[m.off + 0x14], b[m.off + 0x15], bool(b[m.off + 0x3C] & 1), struct.unpack_from('<4f', b, m.off + 0x50))
    return r

SURROUNDINGS = 0x676C407400000080                             # the picture of the surroundings that the game makes while it runs

def shines(F):
    """{offset inside ml__: opacity} of the clear films with a highlight, such as on eyes and lips: transparent, with the
    surroundings as a texture, and lit by one light instruction (0x27) whose colour is a constant. Its 4th number is the opacity."""
    b = F.b; r = {}; look = surfaces(F); keys = materials(F)
    for ml in chunks(b, F.top[0].off + 16, F.top[0].off + F.top[0].size):
        if ml.tag != 'ml__': continue
        end = ml.off + ml.size
        for off, k in keys.items():
            if look[off][0] != 2 or SURROUNDINGS not in k: continue
            m = ml.off + off; table = struct.unpack_from('<I', b, m + 0x20)[0]; p = m + 0xC0; loaded = {}; lit = []
            while p + 12 <= min(m + table, end):
                size, op = struct.unpack_from('<HH', b, p)
                if op == 0x8C or size < 12: break             # 0x8C, the result, is the last one
                if op == 2: loaded[b[p + 9]] = b[p + 8]       # register = constant
                elif op == 0x27: lit.append(loaded.get(b[p + 10]))
                elif b[p + size - 1] & 0x80: loaded.pop(b[p + size - 1], None)
                p += size
            if len(lit) != 1 or lit[0] is None: continue
            for e in range(m + table, min(m + table + 320, end - 8), 8):
                if not b[e] or b[e + 3] != 4: break
                if b[e] == 5 and b[e + 2] == lit[0]:
                    at = e + struct.unpack_from('<I', b, e + 4)[0]
                    if at + 16 <= end: r[off] = struct.unpack_from('<f', b, at + 12)[0]
                    break
    return r

def gloss(F):
    """{offset inside ml__: (colour, shininess)} of the materials with a highlight, from their shader program.
    colour: factors to multiply, each a place in the material's list of textures or 3 numbers. shininess: the exponent of the Blinn
    formula. Programs that do something else with the highlight are left out. How strong it is altogether is not known: the program
    also has a reflectance and one more colour (constant 2) whose use was not found out."""
    b = F.b; r = {}
    for ml in chunks(b, F.top[0].off + 16, F.top[0].off + F.top[0].size):
        if ml.tag != 'ml__': continue
        mats = [m.off for m in chunks(b, ml.off + 16, ml.off + ml.size) if m.tag == 'mats']
        for m, end in zip(mats, mats[1:] + [ml.off + ml.size]):
            table = m + struct.unpack_from('<I', b, m + 0x20)[0]; const = {}; q = table; first = end
            while q + 8 <= first and b[q]:                     # constants: type, 0, number, 4 (other values: not constant), offset
                at = q + struct.unpack_from('<I', b, q + 4)[0]
                if q < at < first: first = at
                if b[q + 3] == 4 and at + 16 <= end: const[b[q], b[q + 2]] = struct.unpack_from('<4f', b, at)
                q += 8
            reg = {}; p = m + 0xC0                            # register -> factors of its colour; missing: unknown
            while p + 12 <= min(table, end):
                size, op = struct.unpack_from('<HH', b, p); a = b[p + 8:p + size]
                if size < 12 or op == 0x8C: break
                if op == 0x4E: reg[a[9]] = [a[6]]             # a texture
                elif op in (2, 3):
                    c = const.get((5 if op == 2 else 6, a[0])); reg[a[1]] = [c[:3]] if c else None
                elif op == 0x87: reg[a[0]] = []               # the colour of the vertex, taken as white
                elif op == 0x8A:                              # multiply up to four
                    x = [reg.get(a[i]) for i in (0, 1, 3, 4) if a[i]]; reg[a[7]] = None if None in x else sum(x, [])
                elif op in (0x27, 0x34) and len(a) >= 18:     # the light: Blinn, or Kajiya-Kay for hair
                    colour = reg.get(a[12]); power = const.get((19, 0))
                    if colour is not None and power and power[3] > 0: r[m - ml.off] = colour + [power[:3]], power[3]
                    break
                elif a[-1] & 0x80: reg.pop(a[-1], None)
                p += size
    return r

def save_texture(t, folder, dds=True):
    """Write a texture; returns the name to refer to. Existing files are kept."""
    im = t.png(); name = t.name + ('.dds' if im is None else '.png')
    def new(path): return None if os.path.exists(path) else open(path, 'xb')
    if dds or im is None:
        f = new(os.path.join(folder, t.name + '.dds'))
        if f:
            with f: f.write(t.dds())
    if im is not None:
        f = new(os.path.join(folder, name))
        if f:
            with f: im.save(f, 'PNG')
    return name

def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument('file'); p.add_argument('--tree', action='store_true'); p.add_argument('--obj', metavar='OUT')
    p.add_argument('--textures', metavar='DIR'); p.add_argument('--also', metavar='F', nargs='+', default=[])
    a = p.parse_args()
    with open(a.file, 'rb') as f: b = f.read()
    F = Fsa(b)
    if a.tree:
        for t in F.top:
            print('%08x %s %d' % (t.off, t.tag, t.size))
            for d, c in walk(b, t.off + 16, t.off + t.size): print('%08x %s%s %d' % (c.off, '  ' * (d + 1), c.tag, c.size))
        return
    if a.obj:
        also = []
        for n in a.also:
            with open(n, 'rb') as f: also.append(Fsa(f.read()))
        mtl = os.path.splitext(a.obj)[0] + '.mtl'
        if os.path.exists(mtl): raise FsaError('%s already exists' % mtl)
        with open(a.obj, 'x') as f: nv, nf = write_obj(F, f, os.path.basename(mtl))   # never overwrites
        with open(mtl, 'x') as f: n, missing = write_mtl(F, f, os.path.dirname(a.obj) or '.', also)
        print('%s: %d vertices, %d triangles, %d textures' % (a.obj, nv, nf, n))
        if missing: print('not in these files: ' + ', '.join(missing))
        return
    if a.textures:
        os.makedirs(a.textures, exist_ok=True); T = textures(F)
        for t in T.values(): print('%s %s %dx%d mips=%d%s flags=%x' % (save_texture(t, a.textures), FORMATS[t.fmt][0], t.width, t.height, t.mips, ' cube' if t.faces == 6 else '', t.flags))
        print('%d textures' % len(T)); return
    nodes = F.nodes(); where = collections.defaultdict(list)
    for n in nodes:
        if n['geometry']: where[n['geometry']].append(n['name'])
    print('%d nodes, %d data buffers, %d textures' % (len(nodes), len(F.addr), len(textures(F))))
    for ao, names, meshes in F.objects():
        print('%08x %s' % (ao.off, ', '.join(where[ao.off]) or '(no node)'))
        for m in meshes:
            print('    %6d vertices %6d triangles %3d bones  %s' % (m['verts'], len(F.triangles(m)), m['bones'], ' '.join(n for n, _, _ in layout(m['mask'], m['x14']))))

if __name__ == '__main__':
    try: main()
    except (FsaError, OSError, struct.error) as e: sys.exit('rof_fsa: %s' % e)
    except BrokenPipeError: sys.stderr.close()
