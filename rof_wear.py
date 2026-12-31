"""The clothes of the three heroes: which files belong to chosen items, and how to put them on a model.
rof_scene.py and rof_faa.py (--wear) and the viewer use it; it does nothing by itself."""
import collections, re
import rof_pack, rof_tables
from rof_tables import GARMENTS, HERO_MODELS, HEROES, OUTFITS, SHARED

MODELS, CLOTHES, LARGE = 52, 61, 100000                       # entries: the models of a hero are 52 + 3 * hero + outfit
GLASSES, HEADWEAR, BELT = 7, 8, 9                             # places in a choice
Dress = collections.namedtuple('Dress', 'hero outfit model textures things names')   # model and textures: file data; things: [(node, file data)]; names of the items


class WearError(ValueError): pass


def parse(text):
    """'500,512' -> [500, 512]"""
    if not re.fullmatch(r'\d{1,5}([,_]\d{1,5})*', text): raise WearError('clothes are item numbers from clothes.csv with commas between them, for example 545,635')
    return list(dict.fromkeys(int(x) for x in re.split('[,_]', text)))


def choose(clothes, ids):
    """{hero: (outfit, [10 numbers: four garments, then SHARED; 0 = none], [items])} of item numbers. clothes: from rof_tables.clothes.
    The garments decide the outfit. What is not chosen is the first one, glasses and headwear are left out."""
    known = {c[0]: c for c in clothes}; per = collections.defaultdict(list); out = {}
    for i in ids:
        if i not in known: raise WearError('item %d is not a piece of clothing with a file (see clothes.csv)' % i)
        per[known[i][2]].append(known[i])
    for hero, C in sorted(per.items()):
        kinds = {c[3] for c in C} - {None}
        if len(kinds) > 1: raise WearError('%s cannot wear items of two outfits: %s' % (HEROES[hero], ', '.join('%s (%s)' % (c[1], OUTFITS[c[3]]) for c in C if c[3] is not None)))
        outfit = kinds.pop() if kinds else 0; code = [1] * 10; code[GLASSES] = code[HEADWEAR] = 0; taken = {}
        for c in C:
            if c[3] is None:
                if outfit == 2: raise WearError('nothing can be worn with a costume: %s' % c[1])
                p = 4 + [k for k, _ in SHARED].index(c[4])
            else: p = 0 if outfit == 2 else GARMENTS[hero % 2, outfit].index(c[4])
            if p in taken: raise WearError('%s cannot wear two of a kind: %s and %s' % (HEROES[hero], taken[p], c[1]))
            taken[p] = c[1]; code[p] = c[5]
        out[hero] = outfit, code, C
    return out


def short(clothes, ids, heroes):
    """The item numbers for these heroes without what they wear anyway: the same clothes always give the same list"""
    out = []
    for hero, (outfit, code, C) in choose(clothes, ids).items():
        if hero not in heroes: continue
        more = [c for c in C if c[5] != 1 or c[4] in ('glasses', 'headwear')]
        if outfit and all(c[3] is None for c in more): more.append(next(c for c in clothes if c[2] == hero and c[3] == outfit and c[5] == 1))   # one garment tells the outfit
        out += [c[0] for c in more]
    return sorted(out)


def pieces(files, hero, outfit, code):
    """([number of a file with textures], [(node, number of a model file)]) in the entry with the clothes. files: from rof_tables.clothes_files"""
    def pick(k, n):
        have = files.get((hero, k), ()); return [have[n - 1 if 0 < n <= len(have) else 0]] if have else []     # the game does the same with a number that is too high
    if outfit == 2: return pick(0x5C, code[0]), []
    first = (0x2C, 0x44)[outfit]
    lists = [(first + 4 * i, code[i]) for i in range(4)] + [(first + 16, code[BELT]), (first + 20, 1), (0x1C, 1)] + [(k, code[4 + i]) for i, (_, k) in enumerate(SHARED[:3])]
    things = [(node, x) for node, k, p in (('REGION_03', 0x14, GLASSES), ('REGION_04', 0x18, HEADWEAR)) if code[p] for x in pick(k, code[p])]   # node names: 0x141a08788
    return [x for k, n in lists for x in pick(k, n)], things


def fetch(archive, ids, high=False):
    """{number of the hero's usual model: Dress} for item numbers, read from the archive. high: the high-resolution versions, which are in 0001.bin"""
    more = LARGE if high else 0
    T, M = rof_tables.load(archive, 'en'); files = rof_tables.clothes_files(rof_tables.clothes_lists(archive)[0]); chosen = choose(rof_tables.clothes(T, M, files), ids)
    plan = {h: pieces(files, h, o, code) for h, (o, code, _) in chosen.items()}; want = {x for t, things in plan.values() for x in (*t, *(p for _, p in things))}; got = {}
    def read(entry, wanted=None):
        for i, (_, e) in enumerate(rof_pack.parts(rof_pack.read_entry(archive, entry + more))):
            if wanted is not None and i not in wanted: continue
            def save(path, typ, head, x):
                if rof_pack.kind_of(typ, head) in ('model', 'texture'): got.setdefault((entry, i), bytes(rof_pack.Z.decompress(x) if x[:3] == b'SLZ' else x))
            rof_pack.search(e, None, '', [], save)
            if (entry, i) not in got: raise WearError('file %d of entry %d is not a model or a texture' % (i, entry))
            if wanted is None: break
    read(CLOTHES, want)
    for h, (o, _, _) in chosen.items(): read(MODELS + 3 * h + o)
    if any((CLOTHES, x) not in got for x in want): raise WearError('entry %d of this archive lacks some of the clothes' % CLOTHES)
    return {HERO_MODELS[h][0]: Dress(h, o, got[MODELS + 3 * h + o, 0], [got[CLOTHES, x] for x in plan[h][0]], [(node, got[CLOTHES, x]) for node, x in plan[h][1]], [c[1] for c in C])
            for h, (o, _, C) in chosen.items()}


def add_model(G, F, textures=(), things=(), costume=False, parent=None, known=None):
    """rof_faa.add_model with clothes. textures: Fsa files, things: [(node, Fsa)]. The nodes of the things come after those of the model."""
    import rof_faa
    first = len(G.j.get('materials', ())); body = rof_faa.add_model(G, F, textures, parent, known)
    if costume:                                               # all costumes share a mesh with antlers and fur; the textures are clear where a costume has none
        for m in G.j.get('materials', ())[first:]:
            if 'baseColorTexture' in m['pbrMetallicRoughness']: m.setdefault('alphaMode', 'MASK')
    for node, T in things:
        at = next((i for i, x in enumerate(body.nodes) if x['name'] == node), None)
        if at is not None: body.tris += rof_faa.add_model(G, T, parent=body.base + at, known=known).tris
    return body
