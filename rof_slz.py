#!/usr/bin/env python3
"""Decompress tri-Ace SLZ data (modes 0-3) as used by Resonance of Fate (PC).

usage: rof_slz.py INPUT.slz OUTPUT      (OUTPUT must not exist yet)
Pure Python; uses librofslz.so (Windows: librofslz.dll) when present (see rof_slz.c), which is far faster.
"""
import ctypes, os, struct, sys


class SlzError(ValueError):
    pass


_lib = None
_so = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'librofslz.dll' if os.name == 'nt' else 'librofslz.so')
if os.path.exists(_so):
    try:
        _lib = ctypes.CDLL(_so).slz_block
    except (OSError, AttributeError):                   # built for another system: go on without it
        pass
if _lib:
    _lib.restype = ctypes.c_long
    _lib.argtypes = [ctypes.c_int, ctypes.c_void_p, ctypes.c_size_t, ctypes.c_void_p,
                     ctypes.c_size_t, ctypes.c_size_t, ctypes.POINTER(ctypes.c_size_t)]


def _copy(out, dist, n):
    if not 0 < dist <= len(out):
        raise SlzError('match points before the start of the output')
    chunk = bytes(out[-dist:][:n])
    if len(chunk) < n:
        chunk = (chunk * (n // dist + 1))[:n]
    out += chunk


def _block_py(mode, b, out, end):
    """Append one decoded block to out; return the number of input bytes used."""
    p = fl = bits = 0
    try:
        if mode == 3:                                   # 16-bit words
            while True:
                if not bits:
                    fl, bits = b[p] | b[p + 1] << 8, 16
                    p += 2
                lo, hi = b[p], b[p + 1]
                p += 2
                if fl & 1:
                    out.append(lo); out.append(hi)
                else:
                    dist = lo | (hi & 15) << 8
                    if not dist:                        # end marker
                        break
                    _copy(out, dist * 2, ((hi >> 4) + 2) * 2)
                fl >>= 1
                bits -= 1
        else:                                           # modes 1 and 2: bytes
            while mode == 1 or len(out) < end:
                if not bits:
                    fl, bits = b[p], 8
                    p += 1
                if fl & 1:
                    out.append(b[p])
                    p += 1
                else:
                    lo, hi = b[p], b[p + 1]
                    p += 2
                    dist, n = lo | (hi & 15) << 8, hi >> 4
                    if mode == 2 and n == 15:           # run of one byte value
                        if dist < 0x100:
                            out += b[p:p + 1] * (dist + 0x13)
                            p += 1
                        else:
                            out += bytes([lo]) * ((dist >> 8) + 3)
                    elif mode == 1 and not dist:        # end marker
                        break
                    else:
                        _copy(out, dist, n + 3)
                fl >>= 1
                bits -= 1
    except IndexError:
        raise SlzError('compressed data ends too early') from None
    return p


def header(b):
    """Return (mode, stored, unpacked, data offset, block size)."""
    if b[:3] == b'SLE':
        raise SlzError('SLE (encrypted) data is not supported')
    if b[:3] != b'SLZ' or len(b) < 0x30:
        raise SlzError('not SLZ data')
    if b[4] or b[6:8] != b'\x26\0':
        raise SlzError('unsupported SLZ header')
    if struct.unpack_from('<Q', b, 0x28)[0]:
        raise SlzError('chained SLZ chunks are not supported')
    stored, unpacked = struct.unpack_from('<QQ', b, 8)
    return b[3], stored, unpacked, struct.unpack_from('<I', b, 0x1C)[0], b[0x21] << 10


def decompress(b, force_python=False, stats=None):
    mode, stored, total, off, bs = header(b)
    if mode > 3:
        raise SlzError(f'SLZ mode {mode} is not supported')
    d = bytes(b[off:off + stored])
    if len(d) != stored:
        raise SlzError('file is shorter than its header says')
    if mode == 0 or (not bs and stored == total):
        if stored != total:
            raise SlzError('stored data has the wrong size')
        return d
    native = _lib if not force_python else None
    if native:
        buf = ctypes.create_string_buffer(max(total, 1))
        src = ctypes.create_string_buffer(d, len(d) or 1)
        got = ctypes.c_size_t()
    else:
        out = bytearray()
    p = pos = 0
    while pos < total:
        want = min(bs, total - pos) if bs else total
        if bs:
            if p + 2 > stored:
                raise SlzError('block table runs past the end')
            n = d[p] | d[p + 1] << 8
            n = n or want
            p += 2
        else:
            n = stored
        if p + n > stored:
            raise SlzError('block runs past the end')
        end = pos + want
        if n == want:                                   # block kept uncompressed
            used, now = n, end
            if native:
                ctypes.memmove(ctypes.addressof(buf) + pos, d[p:p + n], n)
            else:
                out += d[p:p + n]
        elif native:
            used = native(mode, ctypes.addressof(src) + p, n, buf, pos, end, ctypes.byref(got))
            if used < 0:
                raise SlzError(f'corrupt block at output offset {pos:#x} (code {used})')
            now = got.value
        else:
            used = _block_py(mode, d[p:p + n], out, end)
            now = len(out)
        if now != end:
            raise SlzError(f'block ended at {now:#x}, expected {end:#x}')
        if stats is not None:
            stats[('raw' if n == want else 'packed', 'unused input', n - used)] += 1
        p += n
        pos = end
    if stats is not None:
        stats[('file', 'trailing bytes', stored - p)] += 1
    return buf.raw[:total] if native else bytes(out)


if __name__ == '__main__':
    if len(sys.argv) != 3:
        sys.exit(__doc__)
    try:
        with open(sys.argv[1], 'rb') as f:
            data = decompress(f.read())
        with open(sys.argv[2], 'xb') as f:
            f.write(data)
    except (OSError, SlzError) as x:
        sys.exit(f'error: {x}')
    print(len(data), 'bytes')
