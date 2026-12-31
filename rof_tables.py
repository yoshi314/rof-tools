#!/usr/bin/env python3
"""Write the game's tables (items, recipes, enemies, battles, characters and raw numbers) from entry 20 of 0000.bin as .csv files,
and models.csv: which character, enemy, weapon or map each model file shows (rof_pack.py --names reads it).

usage: rof_tables.py 0000.bin OUTDIR [--lang en]
"""
import argparse, collections, csv, multiprocessing, os, struct, sys
sys.dont_write_bytecode = True
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import rof_pack as P
import rof_script
import rof_text

ENTRY, NAMES = 20, 0xE
ITEM, DESCRIPTION, CHARACTER, BONUS, PLACE, MISSION = 117, 2165, 95325, 107902, 5287, 107020   # item N has name N + 117 and description N + 2165, character N has name N + 95325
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


ARENA = 20230                                       # map
KINDS = ['physical', 'fire', 'ice', 'electric', 'poison']
STATUS = ['poison', 'burning', 'freezing', 'electrocution', 'stun', 'oil', 'slow (unused)', 'slow charging (unused)', 'unused', 'unused', 'stop (unused)',
          'fast charging (no item)', 'Sonic Chug', 'Anti-Damage', 'Anti-Heat', 'Anti-Ice', 'Anti-Bolt', 'Anti-Toxin']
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


HEROES = 'Zephyr', 'Leanne', 'Vashyron'
OUTFITS = 'jacket', 'T-shirt', 'costume'
HERO_MODELS = (504, 525, 510), (1008, 1031, 1033), (1507, 1524, 1509)                   # of each hero, for each outfit: archive entries 52 to 60
GARMENTS = {(0, 0): ('jacket', 'shirt', 'trousers', 'shoes'), (0, 1): ('T-shirt', 'gloves', 'trousers', 'shoes'),
            (1, 0): ('coat', 'ribbon', 'gloves', 'boots'), (1, 1): ('T-shirt', 'gloves', 'skirt', 'shoes')}
SHARED = ('hair', 0x20), ('right eye', 0x24), ('left eye', 0x28), ('glasses', 0x14), ('headwear', 0x18), ('belt', 0x3C)
UNUSED = 563                                                                            # an item whose name is `Delete`, in the language of the text
CLOTHES_LISTS = 20, ('0007_00020000_00000007.bin', '0032_00020000_0000001e.bin')         # entry and files: for entry 61 and for 100061


def clothes_files(b):
    """{(hero, list): [number of each file in the entry with the clothes]} from one of the CLOTHES_LISTS. A list is named by its place in the header:
    0x14 glasses, 0x18 headwear, 0x1C skin, 0x20 hair, 0x24 and 0x28 eyes, 0x2C to 0x40 jacket outfit, 0x44 to 0x58 T-shirt outfit, 0x5C costumes."""
    where = {}
    for h in range(3):
        for k in range(0x14, 0x64, 4):
            o = u32(b, 0x54 * h + k)
            if o: where[h, k] = [u32(b, o + 8 + 8 * i) for i in range(u32(b, o))]        # number of files, largest size, then place and size of each
    order = {o: i for i, o in enumerate(sorted(o for v in where.values() for o in v))}   # the lists have every file once, so the places give the numbers
    return {k: [order[o] for o in v] for k, v in where.items()}


def clothes(T, M, files):
    """[(item, name, hero, outfit or None for all, kind, number, [files in entry 61])] of the clothes that have a file. Unused items are left out."""
    kinds = by(T, 1, 4); out = []; unused = M.get(UNUSED + ITEM)
    for r in rows(T[1, 3]):
        c = kinds.get(u32(r, 0x1C)) if u32(r, 0x1C) else None; name = M.get(u32(r, 0) + ITEM, '')
        if c is None or name in ('', unused): continue
        outfit, place, _, hero = c[4:8]; n = c[8]                                         # only the lowest byte of the number counts (0x1413537c1)
        if outfit == 3: kind, k = SHARED[place]; lists = [k, 0x54] if k == 0x3C else [k]
        elif outfit == 2: kind = 'costume'; lists = [0x5C + 4 * place]
        else: kind = GARMENTS[hero % 2, outfit][place]; lists = [(0x2C, 0x44)[outfit] + 4 * place]
        found = [files[hero, k][n - 1] for k in lists if 0 < n <= len(files.get((hero, k), ()))]
        if found: out.append((u32(r, 0), name, hero, None if outfit == 3 else outfit, kind, n, found))   # without a file the game shows number 1
    return out


def clothes_lists(archive):
    """The two CLOTHES_LISTS"""
    found = {}
    def save(path, typ, head, e):
        if path in CLOTHES_LISTS[1]: found[path] = unpack(e)
    for _, e in P.parts(P.read_entry(archive, CLOTHES_LISTS[0])): P.search(e, None, '', [], save)
    return [found[f] for f in CLOTHES_LISTS[1]]


def model_of(health, sets, r):
    """The model number of the body of a row of 3/21. The file has this number + 0x10000."""
    s = sets.get(u32(r, 0x10)); h = health.get(u32(s, 4)) if s else None; return u32(h, 4) if h else 0


CREATE, MODEL, WHO = 0x32, 1, 16                    # the script command that makes a model, and its arguments: model number, character


def created(job):
    """{(model number, character)} of every model that the scripts of one entry make, and {(file id, None)} of its maps"""
    found = set()
    def save(path, typ, head, e):
        if P.kind_of(typ, head) == 'model' and P.is_map(path): found.add((int(path[-12:-4], 16), None))
        if head[:4] != b'SNC-': return
        try: steps = rof_script.Script(unpack(e)).steps
        except rof_script.ScriptError: return
        for x in steps:
            if x.op == CREATE and len(x.args) > WHO and x.args[MODEL].kind in 'ne' and x.args[WHO].kind == 'n' and x.args[MODEL].value and x.args[WHO].value: found.add((int(x.args[MODEL].value), int(x.args[WHO].value)))
    try:
        for _, e in P.parts(P.map_file(job[1])[job[2]:job[2] + job[3]]): P.search(e, None, '', [], save)
    except (ValueError, struct.error): pass                        # damaged; rof_pack.py reports it
    return found


def models(T, M, archive):
    """[model number, name of the file's id, names, what it is]. Enemies and weapons come from the tables, people from the scripts."""
    health, sets, parts = by(T, 3, 26), by(T, 3, 24), by(T, 3, 31); whole, piece = collections.defaultdict(dict), collections.defaultdict(dict); maps, people = set(), set()
    def add(D, m, who):
        name = M.get(who + CHARACTER, '').removeprefix('! ')
        if m and name and name != 'Unused': D[m][name] = 1
    for r in rows(T[3, 21]):
        add(whole, model_of(health, sets, r), u32(r, 8))
        for q in range(0x48, 0x68, 4):
            p = parts.get(u32(r, q)); h = health.get(u32(p, 8)) if p else None
            if h: add(piece, u32(h, 4), u32(r, 8))
    with multiprocessing.Pool(min(4, os.cpu_count() or 1), P.quiet) as pool:
        for found in pool.imap(created, P.all_entries(archive, True)[0], 8):
            for m, who in found:
                if who is None: maps.add(m)
                else: people.add((m, who))
    for m, who in sorted(people): add(whole, m, who)
    guns, used, shapes, shots = by(T, 1, 11), by(T, 1, 9), by(T, 1, 1), by(T, 3, 35); things = {'weapon': collections.defaultdict(dict), 'item': collections.defaultdict(dict)}
    for r in rows(T[1, 3]):
        g, w = guns.get(u32(r, 0x10)), used.get(u32(r, 8)); name = M.get(u32(r, 0) + ITEM, '')
        s = shapes.get(u32(g, 8) if g else u32(w, 4) if w and w[0xC] != 1 else 0); h = shots.get(u32(s, 0x10)) if s else None
        if s and u32(s, 4) and name and '(d)' not in name: things['weapon' if g or h and i32(h, 8) > 0 else 'item'][u32(s, 4)][name] = 1     # (d) is for debugging
    place = {}
    for i in maps:
        name = M.get((i & 0xFFFF) + PLACE, '').removeprefix('! '); place[i] = '' if 'Hang' in name else name       # a note of the developers
    return [[i & 0xFFFF, '%08x' % i, place[i], 'map'] for i in sorted(maps)] + [[m, '%08x' % (m + 0x10000), ' / '.join(D[m]), what] for m in sorted(whole.keys() | piece.keys() | things['weapon'].keys() | things['item'].keys())
                    for D, what in ((whole, 'body'), (piece, 'part'), *((things[k], k) for k in things)) if m in D]


def enemies(T, M):
    """Everything that can stand in a fight, with the health of its body and parts, before the factor of table 3/16."""
    sets, health, parts = by(T, 3, 24), by(T, 3, 26), by(T, 3, 31); E = []; hp = lambda n: i32(health[n], 0xC) if n in health else ''
    for r in rows(T[3, 21]):
        m = u32(r, 8)
        if not m: continue
        b = hp(u32(sets[u32(r, 0x10)], 4)) if u32(r, 0x10) in sets else ''
        p = [hp(u32(parts[u32(r, q)], 8)) if u32(r, q) in parts else '' for q in range(0x48, 0x68, 4)]
        a = sum(x for x in [b] + p if x != ''); s = sets.get(u32(r, 0x10))
        E.append([u32(r, 0), M.get(m + CHARACTER, ''), u32(r, 0x80) or '', m, model_of(health, sets, r) or '', max(1, int((a / 3) ** .5)), a, b, *p, *([round(f32(s, 0x40), 3), round(f32(s, 0x4C), 3), 'no' if s[0x2A] else 'yes'] if s else [''] * 3)])   # the program computes the level like this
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
                          i32(k, 4) if k else '', *([f32(e, q) for q in (8, 0xC, 0x10, 4)] if e else [''] * 4),
                          i32(s, 0x14), 'yes' if g[0x13] else '', f32(weapons[w], 0x28) or ''])
    return P, A


TIMES = ['5:30', '9:30', '16:30', '19:00']                                              # the four parts of a day begin at these times (0x1412d4390)


def battles(T, M):
    """Which group of enemies stands where and when (the choice at 0x1412cdda0 and 0x1412ce600), and the enemies of each group."""
    setups, groups, points, floors, fighters = (by(T, *k) for k in ((3, 29), (3, 28), (3, 25), (0, 0), (3, 21))); s16 = lambda b, q: struct.unpack_from('<h', b, q)[0]
    story, mission, members, B, F, seen, normal = {}, {}, {}, [], [], set(), set()
    for r in rows(T[3, 52]): story.setdefault(u32(r, 4), []).append((u32(r, 8), u32(r, 0xC)))
    for r in rows(T[4, 3]):
        if u32(r, 0): mission.setdefault(u32(r, 4), []).append(M.get(u32(r, 0) + MISSION, u32(r, 0)))
    for r in rows(T[3, 27]): members.setdefault(u32(r, 4), []).append(r)
    who = lambda r: M.get(u32(fighters[u32(r, 8)], 8) + CHARACTER, '') if u32(r, 8) in fighters else ''

    def add(where, when, time, variant, g):
        seen.add(g); G = groups.get(g); team = members.get(g, [])
        if not G: return
        chiefs = {u32(G, q) for q in range(4, 0x14, 4)} - {0}; count = collections.Counter(who(r) for r in team); gift = u16(G, 0x14)
        B.append([*where, *when, time, variant, g, G[0x1A], len(team), ', '.join('%d %s' % (n, x) for x, n in count.items()), ', '.join(who(r) for r in team if u32(r, 0) in chiefs),
                  M.get(gift + ITEM, gift) if gift else '', G[0x16] if gift else ''])

    for r in setups.values():
        i, m, f = u32(r, 0), u32(r, 4), floors.get(u32(r, 0x38)); where = [i, m, M.get(m + PLACE, ''), f[4] if f else '', *((r[0x3C], r[0x3D]) if f else ('', ''))]
        if i in mission: when = ['mission', '', '', ' / '.join(dict.fromkeys(map(str, mission[i])))]
        elif i in story: when = ['story', ' / '.join(str(a) for a, _ in story[i]), ' / '.join(str(b) for _, b in story[i]), '']
        else: when = ['other' if m in normal or m == ARENA or r[0x3E] else 'normal', '', '', '']; normal.add(m)   # the program takes the first one of a map
        slots = [[u32(r, 8 + 12 * t + 4 * k) for k in range(3)] for t in range(4)]; begin = [t for t in range(4) if slots[t] != slots[t - 1]]
        for n, t in enumerate(begin or [0]):
            time = '%s-%s' % (TIMES[t], TIMES[begin[(n + 1) % len(begin)]]) if begin else ''
            for k, g in enumerate(slots[t]):
                if g: add(where, when, time, k + 1, g)
    for r in rows(T[3, 2]):
        for k in range(3): add(['', ARENA, M.get(ARENA + PLACE, ''), '', '', ''], ['arena', u32(r, 0), '', ''], '', k + 1, u32(r, 0x10 + 4 * k))
    for r in rows(T[3, 4]): add(['', ARENA, M.get(ARENA + PLACE, ''), '', '', ''], ['arena, fight %d' % r[6], r[5], '', ''], '', '', u32(r, 8))
    for g in groups:
        if g not in seen and members.get(g): add([''] * 6, ['unknown', '', '', ''], '', '', g)
    for g, G in groups.items():
        for r in members.get(g, []):
            start = [('%d %d %d %d' % (*(s16(points[p], q) for q in (8, 10, 12)), s16(r, 0x24 + 2 * k)) if p in points else '') for k in range(6) for p in [u32(r, 0xC + 4 * k)]]
            F.append([g, u32(r, 8), who(r), 'yes' if u32(r, 0) in {u32(G, q) for q in range(4, 0x14, 4)} else '', r[0x32], r[0x33], *start])
    return B, F


def main():
    p = argparse.ArgumentParser(usage=__doc__.split('usage: ')[1]); p.add_argument('archive'); p.add_argument('out'); p.add_argument('--lang', choices=LANGS, default='en')
    a = p.parse_args(); T, M = load(a.archive, a.lang); I, C = items(T, M); E = enemies(T, M); N = models(T, M, a.archive); P, A = fights(T, M); B, F = battles(T, M); H = [(i, M[i + CHARACTER]) for i in by(T, 3, 13) if i + CHARACTER in M]; d = os.path.join(a.out, 'raw'); os.makedirs(d)
    write(os.path.join(a.out, 'items.csv'), ['id', 'name', 'price', 'most you can carry', 'weight', 'bullets', 'charge speed', 'charge acceleration', 'time between shots', 'spread', 'damage', 'random extra damage', 'knockdown %', 'HP break',
          'physical damage x', 'fire damage x', 'ice damage x', 'electric damage x', 'poison damage x', 'experience x', 'item drops x', 'smackdown x', 'knockback x', 'bonus shot x', 'kind', 'for soft targets', 'hit', 'description'], I)
    write(os.path.join(a.out, 'clothes.csv'), ['item', 'name', 'character', 'outfit', 'kind', 'number', 'file in entry 61'],
          [[i, n, HEROES[h], 'any' if o is None else OUTFITS[o], k, x, ' '.join('part%04d' % p if p else '00061' for p in f)] for i, n, h, o, k, x, f in clothes(T, M, clothes_files(clothes_lists(a.archive)[0]))])
    write(os.path.join(a.out, 'recipes.csv'), ['id', 'name', 'makes', 'cost'] + [x for k in range(1, 7) for x in ('ingredient %d' % k, 'number %d' % k)], C)
    write(os.path.join(a.out, 'enemies.csv'), ['number', 'name', 'number in the enemy record', 'character', 'model', 'level', 'all health', 'body'] + ['part %d' % k for k in range(1, 9)] + ['knockdown x', 'full scratch x', 'stun by a hit on the body'], E)
    write(os.path.join(a.out, 'characters.csv'), ['character', 'name'], H)
    write(os.path.join(a.out, 'models.csv'), ['model', 'id', 'name', 'what'], N)
    bonus = lambda i: M.get(i + BONUS, i) if i else ''
    write(os.path.join(a.out, 'charge_levels.csv'), ['level', 'experience for this weapon level', 'handgun HP break x', 'machine gun damage x', 'thrown item knockdown x']
          + ['%s %s' % (h, w) for h in ('Zephyr', 'Leanne', 'Vashyron') for w in ('handgun', 'machine gun', 'thrown item')],
          [[u32(r, 0), u32(r, 4), *(round(f32(r, q), 3) for q in (8, 0xC, 0x10)), *(bonus(u32(r, q)) for q in range(0x14, 0x38, 4))] for r in by(T, 3, 51).values()])
    write(os.path.join(a.out, 'status_effects.csv'), ['number', 'name', 'seconds', 'damage each second, % of full health', 'kind', 'hit', 'speed x', 'charge speed x'] + ['takes %s damage x' % k for k in KINDS],
          [[i, STATUS[i] if i < len(STATUS) else '', u32(r, 0xC) / 60, r[0x10], *([KINDS[u32(k[u32(r, 4)], 8)], HITS[int(r[0x11] > 0)]] if r[0x10] else ['', '']), *(round(f32(r, q), 3) for q in (0x14, 0x18)), *(round(f32(g[u32(r, 8)], q), 3) for q in range(8, 0x1C, 4))]
           for k, g in [(by(T, 3, 14), by(T, 3, 46))] for i, r in enumerate(by(T, 3, 0).values())])
    write(os.path.join(a.out, 'enemy_parts.csv'), ['number', 'name', 'place', 'health', 'hardness'] + [k + ' damage x' for k in KINDS] + ['drop', 'chance %', 'rare drop', 'rare chance %'], P)
    write(os.path.join(a.out, 'enemy_attacks.csv'), ['number', 'name', 'place', 'weapon', 'kind', 'hit', 'damage', 'random extra damage', 'hit chance %', 'bullets', 'range', 'time between shots', 'charge speed',
                                                     'for soft targets', 'burn', 'freeze', 'electrocute', 'poison', 'area radius', 'spares no friends', 'weak choice beyond range x'], A)
    write(os.path.join(a.out, 'battles.csv'), ['battle', 'map', 'place', 'level', 'hex x', 'hex y', 'when', 'from', 'until', 'mission', 'time', 'variant', 'group', 'active enemies at most', 'enemies', 'enemy list', 'leaders',
                                               'reward', 'reward chance %'], B)
    write(os.path.join(a.out, 'battle_enemies.csv'), ['group', 'number', 'name', 'leader', 'chance to be there %', 'chance to come back %'] + ['start %d: x y z angle' % k for k in range(1, 7)], F)
    n = 0; other = []
    for (k, i), b in sorted(T.items()):
        R = rows(b) if (k, i) not in TEXTS else None
        if R: raw(os.path.join(d, '%d_%02d.csv' % (k, i)), R); n += 1
        else: other.append('%d_%02d' % (k, i))
    print('%d items, %d recipes, %d enemies (%d places, %d attacks), %d battles, %d characters, %d models with a name, %d maps and %d tables written to %s%s' % (len(I), len(C), len(E), len(P), len(A), len(B), len(H), len({r[1] for r in N if r[3] != 'map'}), sum(r[3] == 'map' for r in N), n, a.out, '; not a table: ' + ' '.join(other) if other else ''))


if __name__ == '__main__':
    try: main()
    except (OSError, ValueError, KeyError, struct.error, rof_text.TextError) as e: sys.exit('rof_tables: %s' % e)
