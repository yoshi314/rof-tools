#!/usr/bin/env python3
"""List entries of the Resonance of Fate (PC) archive 0000.bin / 0001.bin. Read-only.

usage: rof_list.py [0000.bin] [--csv] [--probe] [--grep TEXT] [--limit N]
  --probe  also read the first bytes of each entry to show its type / SLZ header
"""
import argparse, array, collections, csv, os, struct, sys

M, SEED, NSEED = 0xFFFFFFFF, 0x13578642, 0xECA879BD
RECORDS, SECTOR, BUCKETS = 0x4FFF6, 0x800, 4967
INDEX_SIZE = RECORDS * 12


def words(b):
    a = array.array('I', b)
    if sys.byteorder == 'big':
        a.byteswap()
    return a


def decrypt_index(b):
    w, k = words(b), SEED
    for i in range(0, len(w), 3):
        k1 = (k ^ (k << 1)) & M
        k2 = k1 ^ NSEED
        w[i] ^= k; w[i + 1] ^= k1; w[i + 2] ^= k2
        t = (k2 ^ (k2 << 2) ^ SEED) & M
        k = (t ^ (t << 1)) & M
    return w


def decrypt_names(b):
    n = len(b) // 16 * 16          # the game leaves a trailing partial block alone
    w, k = words(b[:n]), SEED
    for i in range(0, len(w), 4):
        k1 = (k ^ (k << 1)) & M
        k2 = k1 ^ NSEED
        t = (k2 ^ (k2 << 2)) & M
        w[i] ^= k; w[i + 1] ^= k1; w[i + 2] ^= k2; w[i + 3] ^= t ^ SEED
        t ^= M
        k = (t ^ (t << 1)) & M
    if sys.byteorder == 'big':
        w.byteswap()
    return w.tobytes() + b[n:]


def name_hash(enc):
    h = 0x811C9DC5
    for c in enc:
        h = (h * 0x01000193 & M) ^ c
    return h % BUCKETS


def parse_names(t):
    """Walk every hash bucket's binary tree. Returns ({id: [names]}, problems)."""
    out, bad, seen = collections.defaultdict(list), collections.Counter(), set()
    base = struct.unpack_from('<q', t, 0)[0]
    for b in range(BUCKETS):
        stack = [struct.unpack_from('<i', t, 0xC + 4 * b)[0]]
        while stack:
            n = stack.pop()
            if n < 0:
                continue
            p = base + 24 * n
            if n in seen or p < 0 or p + 20 > len(t):
                bad['bad node'] += 1
                continue
            seen.add(n)
            rel, left, right, eid = struct.unpack_from('<qiii', t, p)
            stack += [left, right]
            s = p + rel
            e = t.find(b'\0', s) if 0 <= s < len(t) else -1
            if e < 0:
                bad['bad string'] += 1
                continue
            enc = t[s:e]
            if name_hash(enc) != b:
                bad['hash mismatch'] += 1
            out[eid].append(bytes(c ^ 0x37 for c in enc).decode('utf-8', 'backslashreplace'))
    return out, bad


def probe(f, off, size):
    f.seek(off)
    h = f.read(min(size, 0x30))
    if h[:3] in (b'SLZ', b'SLE') and len(h) >= 0x30:
        c, u = struct.unpack_from('<QQ', h, 8)
        return f'{h[:3].decode()} mode={h[3]} stored={c} unpacked={u}'
    return ''.join(chr(c) if 32 <= c < 127 else '.' for c in h[:8]) + ' ' + h[:8].hex()


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('archive', nargs='?', default='0000.bin')
    ap.add_argument('--csv', action='store_true')
    ap.add_argument('--probe', action='store_true')
    ap.add_argument('--grep', default='', help='only names containing this text')
    ap.add_argument('--limit', type=int, default=0)
    a = ap.parse_args()

    d = os.path.dirname(os.path.abspath(a.archive))
    files, sizes = {}, {}
    for i, p in enumerate((a.archive, os.path.join(d, '0001.bin'))):
        if os.path.exists(p):
            files[i] = open(p, 'rb')
            sizes[i] = os.path.getsize(p)
    if 0 not in files:
        sys.exit(f'{a.archive}: not found')
    raw = files[0].read(INDEX_SIZE)
    if len(raw) != INDEX_SIZE:
        sys.exit('file is smaller than the index')
    w = decrypt_index(raw)

    ents, oob, missing, mism = [], 0, 0, 0
    for i in range(1, RECORDS - 1):
        r0, size, r2 = w[3 * i:3 * i + 3]
        if not r2:
            continue
        fno, off, sect = r2 >> 28, (r2 & 0xFFFFFFF) * SECTOR, r0 & 0xFFFFFF
        mism += (size + SECTOR - 1) // SECTOR != sect
        if fno not in files:
            missing += 1
        elif off + size > sizes[fno]:
            oob += 1
        ents.append((i, fno, off, size, r0 >> 24))

    names, bad = {}, {}
    e1 = next((e for e in ents if e[0] == 1), None)
    if e1 and e1[1] in files:
        files[e1[1]].seek(e1[2])
        try:
            names, bad = parse_names(decrypt_names(files[e1[1]].read(e1[3])))
        except struct.error as x:
            bad = {'name table unreadable: %s' % x: 1}

    ids = {e[0] for e in ents}
    print(f'header record: {w[0]:08x} {w[1]:08x} {w[2]:08x}\n'
          f'entries: {len(ents)}  per file: {dict(collections.Counter(e[1] for e in ents))}\n'
          f'size/sector mismatches: {mism}  past end of file: {oob}  in a missing file: {missing}\n'
          f'names: {sum(map(len, names.values()))}  for {len(names)} ids, '
          f'{sum(i not in ids for i in names)} pointing at no entry  problems: {dict(bad)}',
          file=sys.stderr)

    out = csv.writer(sys.stdout)
    head = ['id', 'file', 'offset', 'size', 'flags', 'name'] + ['probe'] * a.probe
    out.writerow(head) if a.csv else print('%6s %4s %12s %11s %5s  %s' % tuple(head[:6]))
    n = 0
    for i, fno, off, size, fl in ents:
        nm = '|'.join(names.get(i, []))
        if a.grep.lower() not in nm.lower():
            continue
        pr = [probe(files[fno], off, size) if fno in files else 'missing file'] if a.probe else []
        if a.csv:
            out.writerow([i, fno, off, size, fl, nm] + pr)
        else:
            print('%6d %4d %#12x %11d  %#04x  %s' % (i, fno, off, size, fl, nm), *pr)
        n += 1
        if a.limit and n >= a.limit:
            break


if __name__ == '__main__':
    try:
        main()
    except BrokenPipeError:
        os.dup2(os.open(os.devnull, os.O_WRONLY), 1)
