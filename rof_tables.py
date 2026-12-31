#!/usr/bin/env python3
"""Write the game's tables (items, recipes, enemies, characters and raw numbers) from entry 20 of 0000.bin as .csv files.

usage: rof_tables.py 0000.bin OUTDIR [--lang en]
"""
import argparse, csv, os, struct, sys
sys.dont_write_bytecode = True
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import rof_pack as P
import rof_text

ENTRY, NAMES = 20, 0xE
ITEM, DESCRIPTION, CHARACTER = 117, 2165, 95325   # item N has name N + 117 and description N + 2165, character N has name N + 95325
LANGS = 'ja', 'en', 'fr', 'de', 'es', 'it', 'ko', 'zh-Hans', 'zh-Hant'   # order of the files in the names package
TEXTS = (3, 12), (3, 54), (3, 58)                                  # chapter and level names, not tables
u16 = lambda r, q: struct.unpack_from('<H', r, q)[0]
u32 = lambda r, q: struct.unpack_from('<I', r, q)[0]
i32 = lambda r, q: struct.unpack_from('<i', r, q)[0]
f32 = lambda r, q: round(struct.unpack_from('<f', r, q)[0], 4)


def rows(d):
    """The rows of a table: u32 count, then equal rows and up to 15 zero bytes. None if the file is something else."""
    n = u32(d, 0) if len(d) >= 8 else 0
    if not 0 < n <= (len(d) - 4) // 4: return None
    s = (len(d) - 4) // n // 4 * 4; end = 4 + n * s
    if len(d) - end > 15 or any(d[end:]): return None
    return [d[4 + i * s:4 + i * s + s] for i in range(n)]


def unpack(b): return bytes(P.Z.decompress(b)) if b[:3] == b'SLZ' else bytes(b)


def load(archive, lang):
    e = next((e for e in P.all_entries(archive, True)[0] if e[0] == ENTRY), None)
    if not e: raise ValueError('entry 20 is not in this archive')
    b = unpack(next(iter(P.parts(P.map_file(e[1])[e[2]:e[2] + e[3]])))[1]); tables, text = {}, None
    for _, typ, pid, _, off, size in P.records(b):
        if b[off:off + 4] != b'P@CK' or typ not in (0x20000, 0x40000): continue
        pack = b[off:off + size]
        for i, t, _, _, o, s in P.records(pack):
            if typ == 0x20000: tables[pid, i] = unpack(pack[o:o + s])
            elif pid == NAMES and i == LANGS.index(lang): text = rof_text.Text(unpack(pack[o:o + s]))
    if not text: raise ValueError('the names are missing')
    return tables, {i: text.string(m).replace('\n', ' ') for i, m in text.messages}


def write(path, head, lines):
    with open(path, 'x', encoding='utf-8-sig', newline='') as f: w = csv.writer(f); w.writerow(head); w.writerows(lines)


def raw(path, R):
    """All columns of one table, 4 bytes each. A column is shown as decimals if all its values look like floats."""
    n = len(R[0]) // 4; cols = list(zip(*(struct.unpack('<%di' % n, r) for r in R))); fl = list(zip(*(struct.unpack('<%df' % n, r) for r in R)))
    ok = [any(c) and all(v == 0 or 1e-4 < abs(x) < 1e7 for v, x in zip(c, f)) for c, f in zip(cols, fl)]
    write(path, ['0x%02x' % (4 * i) for i in range(n)], zip(*([round(x, 5) for x in f] if o else c for c, f, o in zip(cols, fl, ok))))


KINDS = ['physical', 'fire', 'ice', 'electric', 'poison']
HITS = {0: 'scratch', 1: 'direct'}


def by(T, a, b): return {u32(r, 0): r for r in rows(T[a, b])}


def items(T, M):
    """Items with the values whose meaning is known, and the recipes. The links are those that the program follows."""
    parts, wear, recipe, guns, models, used = (by(T, 1, k) for k in (7, 2, 6, 11, 1, 9))
    stats, shots, guard, kinds = by(T, 3, 36), by(T, 3, 35), by(T, 3, 46), by(T, 3, 14); name = lambda i: M.get(i + ITEM, '')
    I, C = [], []
    for r in rows(T[1, 3]):
        i = u32(r, 0); s = [''] * 19; g = b = None; e = [''] * 3; bullet = False
        if u32(r, 0x14) in parts: g = stats.get(u32(parts[u32(r, 0x14)], 8))
        elif u32(r, 0x10) in guns:
            m = models.get(u32(guns[u32(r, 0x10)], 8))
            if m: g, b = stats.get(u32(m, 0xC)), shots.get(u32(m, 0x10))
        elif u32(r, 8) in used:
            w = used[u32(r, 8)]   # bullets have their own shot row, thrown items and medicine use a weapon row
            if w[0xC] == 1: b = shots.get(u32(w, 8)); bullet = True
            elif u32(w, 4) in models:
                m = models[u32(w, 4)]; b = shots.get(u32(m, 0x10)); q = stats.get(u32(m, 0xC))
                if q: s[1:3] = i32(q, 0x20), f32(q, 0x28)
        if g: s[:5] = i32(g, 0x18), i32(g, 0x20), f32(g, 0x28), i32(g, 0x1C), f32(g, 0x24)
        if b: s[5:9] = i32(b, 8), i32(b, 0xC), f32(b, 0x20), f32(b, 0x38)
        if b:
            k = kinds.get(u32(b, 4)); e = [KINDS[u32(k, 8)] if k else '', i32(k, 4) if k else '', '' if bullet else HITS.get(b[0x2C], b[0x2C])]   # with bullets the gun decides
        if u32(r, 0x18) in wear:
            w = wear[u32(r, 0x18)]; g = guard.get(u32(w, 4)); s[14:] = [f32(w, q) for q in range(0x10, 0x24, 4)]
            if g: s[9:14] = [f32(g, q) for q in range(8, 0x1C, 4)]
        if name(i): I.append([i, name(i), u32(r, 4), u16(r, 0x30), u16(r, 0x32), *s, *e, M.get(i + DESCRIPTION, '')])
        c = recipe.get(u32(r, 0x28)) if u32(r, 0x28) else None
        if c: C.append([i, name(i), u32(c, 4), u32(c, 0x2C), *(x for k in range(6) for x in ((name(u16(c, 8 + 2 * k)) or u16(c, 8 + 2 * k), u32(c, 0x14 + 4 * k)) if u16(c, 8 + 2 * k) else ('', '')))])
    return I, C


def enemies(T, M):
    """Everything that can stand in a fight, with the health of its body and parts, before the factor of table 3/16."""
    sets, health, parts = by(T, 3, 24), by(T, 3, 26), by(T, 3, 31); E = []; hp = lambda n: i32(health[n], 0xC) if n in health else ''
    for r in rows(T[3, 21]):
        m = u32(r, 8)
        if not m: continue
        b = hp(u32(sets[u32(r, 0x10)], 4)) if u32(r, 0x10) in sets else ''
        p = [hp(u32(parts[u32(r, q)], 8)) if u32(r, q) in parts else '' for q in range(0x48, 0x68, 4)]
        a = sum(x for x in [b] + p if x != '')
        E.append([u32(r, 0), M.get(m + CHARACTER, ''), u32(r, 0x80) or '', m, max(1, int((a / 3) ** .5)), a, b, *p])   # the program computes the level like this
    return E


def fights(T, M):
    """The body and every part of an enemy with resistances and drops, and the attacks of each."""
    fighters, sets, health, parts, guard, weapons, stats, shots, kinds, effects = (by(T, 3, k) for k in (21, 24, 26, 31, 46, 17, 36, 35, 14, 57)); P, A = [], []
    for r in fighters.values():
        name = M.get(u32(r, 8) + CHARACTER, ''); b = sets.get(u32(r, 0x10))
        if not u32(r, 8) or not b: continue
        places = [('body', u32(b, 4), [u32(b, q) for q in range(0x18, 0x28, 4)])]
        for k in range(8):
            p = parts.get(u32(r, 0x48 + 4 * k))
            if p: places.append(('part %d' % (k + 1), u32(p, 8), [u32(p, 0xC), u32(p, 0x10)]))
        for place, h, used in places:
            h = health.get(h)
            if h:
                g = guard.get(u32(h, 8)); d = []
                for k in (0, 1):
                    i = u16(h, 0x14 + 2 * k); d += [M.get(i + ITEM, i), h[0x18 + k]] if i else ['', '']
                P.append([u32(r, 0), name, place, i32(h, 0xC), *([i32(g, 4)] + [f32(g, q) for q in range(8, 0x1C, 4)] if g else [''] * 6), *d])
            for w in used:
                if w not in weapons: continue
                g, s = stats.get(u32(weapons[w], 0xC)), shots.get(u32(weapons[w], 0x10))
                if not g or not s: continue
                k = kinds.get(u32(s, 4)); e = effects.get(u32(s, 0x30))
                A.append([u32(r, 0), name, place, w, KINDS[u32(k, 8)] if k else '', HITS.get(s[0x2C], s[0x2C]), i32(s, 8), i32(s, 0xC), g[0x11], i32(g, 0x18), i32(g, 4), i32(g, 0x1C), i32(g, 0x20),
                          i32(k, 4) if k else '', *([f32(e, q) for q in (8, 0xC, 0x10, 4)] if e else [''] * 4)])
    return P, A


def main():
    p = argparse.ArgumentParser(usage=__doc__.split('usage: ')[1]); p.add_argument('archive'); p.add_argument('out'); p.add_argument('--lang', choices=LANGS, default='en')
    a = p.parse_args(); T, M = load(a.archive, a.lang); I, C = items(T, M); E = enemies(T, M); P, A = fights(T, M); H = [(i, M[i + CHARACTER]) for i in by(T, 3, 13) if i + CHARACTER in M]; d = os.path.join(a.out, 'raw'); os.makedirs(d)
    write(os.path.join(a.out, 'items.csv'), ['id', 'name', 'price', 'most you can carry', 'weight', 'bullets', 'charge speed', 'charge acceleration', 'time between shots', 'spread', 'damage', 'random extra damage', 'knockback', 'HP break',
          'physical damage x', 'fire damage x', 'ice damage x', 'electric damage x', 'poison damage x', 'experience x', 'item drops x', 'smackdown x', 'knockback x', 'bonus shot x', 'kind', 'for soft targets', 'hit', 'description'], I)
    write(os.path.join(a.out, 'recipes.csv'), ['id', 'name', 'makes', 'cost'] + [x for k in range(1, 7) for x in ('ingredient %d' % k, 'number %d' % k)], C)
    write(os.path.join(a.out, 'enemies.csv'), ['number', 'name', 'number in the enemy record', 'model', 'level', 'all health', 'body'] + ['part %d' % k for k in range(1, 9)], E)
    write(os.path.join(a.out, 'characters.csv'), ['model', 'name'], H)
    write(os.path.join(a.out, 'weapon_levels.csv'), ['level', 'experience', 'handgun HP break x', 'machine gun damage x', 'third factor'], [[u32(r, 0), u32(r, 4), *(round(f32(r, q), 3) for q in (8, 0xC, 0x10))] for r in by(T, 3, 51).values()])
    write(os.path.join(a.out, 'enemy_parts.csv'), ['number', 'name', 'place', 'health', 'hardness'] + [k + ' damage x' for k in KINDS] + ['drop 1', 'chance 1 %', 'drop 2', 'chance 2 %'], P)
    write(os.path.join(a.out, 'enemy_attacks.csv'), ['number', 'name', 'place', 'weapon', 'kind', 'hit', 'damage', 'random extra damage', 'hit chance %', 'bullets', 'range', 'time between shots', 'charge speed',
                                                     'for soft targets', 'burn', 'freeze', 'electrocute', 'poison'], A)
    n = 0; other = []
    for (k, i), b in sorted(T.items()):
        R = rows(b) if (k, i) not in TEXTS else None
        if R: raw(os.path.join(d, '%d_%02d.csv' % (k, i)), R); n += 1
        else: other.append('%d_%02d' % (k, i))
    print('%d items, %d recipes, %d enemies (%d places, %d attacks), %d characters and %d tables written to %s%s' % (len(I), len(C), len(E), len(P), len(A), len(H), n, a.out, '; not a table: ' + ' '.join(other) if other else ''))


if __name__ == '__main__':
    try: main()
    except (OSError, ValueError, KeyError, struct.error, rof_text.TextError) as e: sys.exit('rof_tables: %s' % e)
