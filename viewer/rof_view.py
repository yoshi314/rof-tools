#!/usr/bin/env python3
"""Look at extracted Resonance of Fate models, animations, sounds, pictures and cutscenes in a web browser.

usage: rof_view.py DIR... [--port 8000] [--names models.csv] [--archive 0000.bin] [--scenes DIR] [--blender PROGRAM]

DIR is a folder that rof_pack.py --extract wrote, or a folder that holds several of them. It must contain files.csv.
Open the address that is printed in a browser; stop the viewer with Ctrl+C. Only this computer can reach it.
Files are converted when you click them. Only cutscenes are written to disk, because they take up to a minute or more: they go to the folder
--scenes (viewer/scenes if you leave it out). A folder that rof_scene.py --all wrote can be used too. Cutscenes are read from the archive,
which is looked for next to the scripts if --archive does not tell where it is. The names come from files.csv; --names reads them from the
models.csv of rof_tables.py instead. "Save as .blend" needs Blender; --blender tells where it is if it is not found. Needs numpy, and Pillow for textures.
"""
import argparse, collections, concurrent.futures, csv, functools, http.server, io, json, os, re, shutil, signal, struct, subprocess, sys, tempfile, threading, time, wave, zipfile
sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
import numpy as np
import rof_audio, rof_blend, rof_faa, rof_fsa, rof_pack, rof_scene, rof_script, rof_tables, rof_text, rof_voice, rof_wear

ID = re.compile(r'_([0-9a-f]{4})([0-9a-f]{4})\.bin$')
FOLDER = re.compile(r'\d+_[0-9a-f]{8}_([0-9a-f]{4})([0-9a-f]{4})$')
MIME = {'.html': 'text/html; charset=utf-8', '.js': 'text/javascript; charset=utf-8', '.css': 'text/css; charset=utf-8'}
KINDS = ('model', 'sound', 'voice', 'picture')                         # a picture is a file with textures, or a PNG
LANGS = rof_text.LANGS
LARGE = 100000                                                          # added to the entry number for the high-resolution version
COSTUMES = 61                                                           # entry with the textures of the heroes' clothes; 100061 in high resolution
DIFFER = .25                                                            # share of bone offsets that may differ. Measured: up to .19 for the right model, .62 and more for others
HEROES = (range(500, 600), range(1000, 1100), range(1500, 1600))        # numbers of the heroes' models and movements
ERRORS = (rof_faa.FaaError, rof_fsa.FsaError, rof_audio.AudioError, OSError, struct.error, ValueError, IndexError, KeyError, rof_scene.SceneError, rof_script.ScriptError, rof_voice.VoiceError)
PART = re.compile(r'(?:^|/)part(\d+)(?:\.bin|/)')
ITEMS = re.compile(r'\d{1,5}(_\d{1,5}){0,39}')                         # the same for cutscenes: item numbers
WEAR = re.compile(r'(?:\d\d){10}')                                      # chosen clothes, two digits each: four garments of the outfit, then rof_tables.SHARED


class Item:
    """One thing in the list. The archive holds many files several times: paths and entries have all the copies."""
    def __init__(self, kind, number, size, name):
        self.kind, self.number, self.size, self.name = kind, number, size, name
        self.paths, self.entries, self.language = [], set(), ''


def listings(folders):
    for d in folders:
        found = [d] if os.path.isfile(os.path.join(d, 'files.csv')) else [e.path for e in sorted(os.scandir(d), key=lambda e: e.name) if e.is_dir() and os.path.isfile(os.path.join(e.path, 'files.csv'))]
        if not found:
            raise SystemExit(f'rof_view: no files.csv in {d}. Extract the files with rof_pack.py --extract first')
        yield from found


class Library:
    def __init__(self, folders, names=None):
        self.all_names = names or {}                                   # (file id, is it a map) -> name
        self.items, self.sets = [], collections.defaultdict(list)       # sets: (entry, number) -> [animation]
        self.motions = []                                              # [(path, motion, number, size)]
        self.clothes = collections.defaultdict(list)                   # entry -> [texture file]
        self.script_entries = {}                                       # script id -> archive entry
        self.lines, self.reading = None, threading.Lock()              # subtitles of the scenes, once they were asked for
        self.cast = {}                                                 # (script id, number of the scene) -> heroes in it
        self.garments = {}                                             # (entry, number of the file in it) -> file with clothes or glasses
        self.sprites = {}                                              # folder -> file that tells where small pictures lie
        self.scripts = {}                                              # id -> file
        known, seen, lines = {}, set(), collections.Counter()
        for d in listings(folders):
            real = os.path.realpath(d)
            with open(os.path.join(d, 'files.csv'), newline='', encoding='utf-8') as f:
                for x in csv.DictReader(f):
                    p, kind = x['file'], x['kind']
                    if kind not in (*KINDS, 'animation', 'texture', 'image', 'sprites', 'script'):
                        continue
                    path = os.path.join(d, *p.split('/'))
                    if (real, p) in seen:                              # the same folder given twice
                        continue
                    seen.add((real, p))
                    top = p.split('/')[0].removesuffix('.bin')
                    entry = int(top) if top.isdigit() else int(b) if (b := os.path.basename(os.path.abspath(d))).isdigit() else 0
                    if kind == 'script':
                        if (i := rof_scene.script_id(p)) is not None:
                            self.scripts.setdefault(i, path)
                            self.script_entries.setdefault(i, entry)
                        continue
                    if kind in ('texture', 'model') and entry % LARGE == COSTUMES:
                        self.garments[entry, int(q[1]) if (q := PART.search(p)) else 0] = path
                        if kind == 'texture':
                            self.clothes[entry].append(path)
                    if kind == 'sprites':
                        self.sprites[os.path.dirname(path)] = path
                        continue
                    if kind in ('texture', 'image'):
                        q = re.match(r'part(\d{4})\.bin$|(\d{4})_', os.path.basename(p))
                        q = int(q[1] or q[2]) if q else 0
                        folder = re.match(r'(?:.*/)?(\d{4})_[0-9a-f_]+/[^/]*$', p)     # a package in the entry
                        n = f'{int(folder[1])}.{q}' if folder else str(q)
                        title = f"{'Clothes of the heroes' if entry % LARGE == COSTUMES else f'Entry {entry}'}, picture {n}"
                        i = Item('picture', entry * 10000 + q, int(x['size']), title)
                        i.paths.append(path)
                        i.entries.add(entry)
                        self.items.append(i)
                        continue
                    m = ID.search(p)
                    if kind == 'animation':
                        if m:
                            self.sets[entry, int(m[2], 16)].append(len(self.motions))
                            self.motions.append((path, int(m[1], 16), int(m[2], 16), int(x['size'])))
                        continue
                    name = rof_pack.name_of(os.path.abspath(path).replace(os.sep, '/'), kind, names) if names is not None else x.get('name') or ''
                    if m and kind == 'model':
                        number = int(m[2], 16)
                        if entry % LARGE in range(52, 61):                # the heroes in their second outfit and in a costume have no name
                            name = name or next((f'{h} ({o})' for h, x3 in zip(rof_tables.HEROES, rof_tables.HERO_MODELS) for o, x2 in zip(rof_tables.OUTFITS, x3) if x2 == number), '')
                        key = kind, m[0], int(x['size']), rof_pack.is_map('/' + p)
                    else:                                              # sounds: the whole id, or the entry if there is none
                        number = int(m[1] + m[2], 16) if m else entry
                        key = kind, m[0] if m else p, int(x['size']), entry
                        if kind == 'voice' and m:
                            lines[entry, number] += 1                  # a line of a cutscene is there twice
                            language = language_of(entry, lines[entry, number])
                            key = kind, number, int(x['size']), language, entry >= LARGE
                    if key not in known:
                        known[key] = Item(kind, number, int(x['size']), name)
                        self.items.append(known[key])
                        if kind == 'voice' and m:
                            known[key].language = language
                    known[key].paths.append(path)
                    known[key].entries.add(entry)
                    known[key].name = known[key].name or name
        self.people = {(e, i.number) for i in self.items if i.kind == 'model' for e in i.entries}     # a set with the number of a model in its entry is for that model
        self.scenes, self.speakers, self.names, self.scenes_read = [], {}, {}, threading.Event()
        self.items.sort(key=lambda i: (KINDS.index(i.kind), not i.name, '' if i.kind == 'picture' else i.name.lower(), i.number, min(i.entries), i.size))
        self.painters = threading.Semaphore(4)
        self.lock = threading.RLock()                                  # one conversion at a time

    def listing(self):
        return [[i.kind, i.number, i.name, i.size, sorted(i.entries)[:20], len(i.paths)] for i in self.items]

    # ---- cutscenes ----
    def read_scenes(self):
        """Fill self.scenes with (script id, number of the scene, title, seconds, who is in it, file of the script, its archive entry or 0), and self.speakers with
        {number of a voice: (model of the speaker or None, scene)}. Takes a few seconds."""
        try:
            maps, who, out = {}, {}, []
            for i in self.items:
                if i.kind == 'model' and rof_pack.is_map('/' + '/'.join(i.paths[0].replace(os.sep, '/').split('/')[-2:])):
                    maps.setdefault(i.number, i.name)
                elif i.kind == 'model' and i.name:
                    who.setdefault(i.number, i.name.split(' / ')[0])
            self.names = who
            for script, path in sorted(self.scripts.items()):
                try:
                    found = rof_scene.scenes(read(path, rof_script.Script))
                except ERRORS:
                    continue
                for n, s in enumerate(found, 1):
                    models = [int(x[6:], 16) for w in s.objects() if (x := s.names.get(w, '')).startswith('model ')]
                    people = dict.fromkeys(who[m & 0xFFFF] for m in models if m >> 16 == 0 and m in who)
                    self.cast[script, n] = {h for h, m in enumerate(rof_tables.HERO_MODELS) if m[0] in models}
                    out.append((script, n, maps.get(script) or 'map %d' % script, s.length / 60, ', '.join(people), path, self.script_entries[script]))
                    for x in s.lines:
                        name = s.names.get((x.args[1].kind, x.args[1].value), '')
                        self.speakers.setdefault(x.args[3].value & 0xFFFFFFFF, (int(name[6:], 16) if name.startswith('model ') else None, f'{out[-1][2]} · scene {n}'))
            self.scenes = out
        finally:
            self.scenes_read.set()

    def subtitles(self, archive):
        """{place of a scene: [(language, seconds, text)]} in all languages. Takes a few seconds the first time."""
        with self.reading:
            if self.lines is None:
                if not os.path.isfile(archive):
                    raise ValueError(f'the archive {archive} is not there. Start the viewer with --archive')
                place, scripts = {s[:2]: n for n, s in enumerate(self.scenes)}, sorted({s[0] for s in self.scenes})
                ids = {i: {i + rof_scene.text_file(l) for l in LANGS} for i in scripts}
                try:
                    texts = rof_pack.fetch(archive, (), (), texts=set().union(*ids.values())) if ids else {}
                except SystemExit as x:                                # it is not an archive, or a part of it is missing
                    raise ValueError(str(x))
                jobs = []
                for i in scripts:
                    with open(self.scripts[i], 'rb') as f:
                        jobs.append((i, f.read(), {('text', k): texts['text', k] for k in ids[i] if ('text', k) in texts}))
                out = collections.defaultdict(list)
                with concurrent.futures.ProcessPoolExecutor(max(1, min(4, (os.cpu_count() or 1) // 2)), initializer=rof_pack.quiet) as pool:
                    for i, lines in zip(scripts, pool.map(rof_scene.script_subtitles, jobs)):
                        for n, *line in lines:
                            out[place[i, n]].append(line)
                self.lines = dict(out)
            return self.lines

    # ---- voices ----
    @functools.cached_property
    def faces(self):
        """{number of a model: its place in the list}, without maps and high-resolution versions; the most detailed one if there are several"""
        out = {}
        for n, i in enumerate(self.items):
            if i.kind == 'model' and min(i.entries) < LARGE and not rof_pack.is_map(i.paths[0].replace(os.sep, '/')):
                if i.number not in out or i.size > self.items[out[i.number]].size:
                    out[i.number] = n
        return out

    def voices(self):
        """{voices: [place in the list, speaker, scene, language, place of the speaker's model or -1], faces: [place, name] of all speakers}"""
        out, faces = [], {}
        for n, i in enumerate(self.items):
            if i.kind != 'voice':
                continue
            who, scene = self.speakers.get(i.number, (None, '')) if i.language else (None, '')     # no language: the file has no id
            if who is None and i.language and not scene and i.number & 0xFFFF >= 500:  # outside cutscenes the lower half is the speaker's model
                who = i.number & 0xFFFF
            face = self.faces.get(who, -1)
            name = '' if who is None else self.names.get(who) or self.all_names.get((who + 0x10000, False), '').split(' / ')[0] or 'Person %d' % who
            if face >= 0:
                faces[face] = name
            out.append((n, name, scene, i.language, face))
        return {'voices': out, 'faces': sorted(faces.items(), key=lambda x: x[1])}

    @functools.lru_cache(1)
    def expressions(self, archive):
        """The table that tells the expression of each line, or None"""
        found, (entry, file) = [], rof_scene.FACES
        def save(path, typ, head, e):
            if path == file:
                found.append(bytes(rof_pack.Z.decompress(e) if e[:3] == b'SLZ' else e))
        if os.path.isfile(archive):
            try:
                for _, e in rof_pack.parts(rof_pack.read_entry(archive, entry)):
                    rof_pack.search(e, None, '', [], save)
            except (*ERRORS, SystemExit):
                pass
        return found[0] if found else None

    def voice(self, n, m, archive):
        """The movement of the mouth and the expression of a line, for a model; like animation()"""
        F, body, nodes, _, _ = self.model(m)
        line = self.items[n]
        V = rof_voice.read(line.paths[0], self.expressions(archive), line.number)
        G = rof_faa.Glb()
        G.j['nodes'] = nodes
        rof_faa.add_animations(G, F, body, [], voices=[('voice', V)])
        G.j['nodes'] = []
        s = io.BytesIO()
        G.save(s)
        return s.getvalue()

    # ---- clothes ----
    @functools.lru_cache(1)
    def wardrobe(self, archive):
        """({(hero, list): files}, clothes) of rof_tables.py"""
        if not os.path.isfile(archive):
            raise ValueError(f'The clothes need the archive {archive}, which is not there. Start the viewer with --archive')
        T, M = rof_tables.load(archive, 'en')
        files = rof_tables.clothes_files(rof_tables.clothes_lists(archive)[0])
        return files, rof_tables.clothes(T, M, files)

    def outfits(self, archive):
        """[{name, outfits: [{name, models: [place in the list or -1, the same in high resolution], slots: [[kind, position in the code, may be left out, [[number, name, item]]]]}]}]"""
        items, out = self.wardrobe(archive)[1], []
        for hero, models in enumerate(rof_tables.HERO_MODELS):
            sets = []
            for outfit, number in enumerate(models):
                places = [next((n for n, i in enumerate(self.items) if i.kind == 'model' and i.number == number and any(e in range(52 + large, 61 + large) for e in i.entries)), -1) for large in (0, LARGE)]
                own = ['costume'] if outfit == 2 else rof_tables.GARMENTS[hero % 2, outfit]
                slots = [(k, p, outfit) for p, k in enumerate(own)] + [(k, p + 4, None) for p, (k, _) in enumerate(rof_tables.SHARED) if outfit < 2]
                slots = [[k, p, k in ('glasses', 'headwear'), [[x[5], x[1], x[0]] for x in items if x[2] == hero and x[3] == o and x[4] == k]] for k, p, o in slots]
                sets.append({'name': rof_tables.OUTFITS[outfit], 'models': places, 'slots': [x for x in slots if x[3]]})
            out.append({'name': rof_tables.HEROES[hero], 'outfits': sets})
        return out

    def worn(self, item, wear, archive):
        """([file with textures], [(node, model file)]) of the clothes in a code like 0102..., see WEAR"""
        hero, outfit = next(((h, o) for h, m in enumerate(rof_tables.HERO_MODELS) for o, n in enumerate(m) if n == item.number), (None, None))
        if hero is None:
            raise ValueError('this model cannot change clothes')
        entry = COSTUMES + (LARGE if min(item.entries) >= LARGE else 0)
        parts, things = rof_wear.pieces(self.wardrobe(archive)[0], hero, outfit, [int(wear[i:i + 2]) for i in range(0, 20, 2)])
        if any((entry, p) not in self.garments for p in (*parts, *(p for _, p in things))):
            raise ValueError(f'The clothes are not in these folders. Extract entry {entry}, then start the viewer again')
        return [self.garments[entry, p] for p in parts], [(node, self.garments[entry, p]) for node, p in things]

    def can_be_high(self, n, archive):
        """Whether scene n has a hero and the high-resolution versions are there"""
        return bool(self.cast.get(self.scenes[n][:2])) and all(map(os.path.isfile, (archive, os.path.join(os.path.dirname(os.path.abspath(archive)), '0001.bin'))))

    def scene_clothes(self, n, wear, high, archive):
        """The name for scene n with the clothes 500_612...: wear_... or, with the heroes in high resolution, high_... and the items that count:
        only for the heroes in this scene, and not what they wear anyway. '' for the normal scene"""
        heroes, high = self.cast.get(self.scenes[n][:2], ()), high and self.can_be_high(n, archive)
        if not heroes or not (wear or high):
            return ''
        clothes = self.wardrobe(archive)[1]
        items = rof_wear.short(clothes, rof_wear.parse(wear), heroes) if wear else []
        if high:                                                       # the others need an item too: the first jacket
            dressed = {c[2] for c in clothes if c[0] in items}
            items = sorted(items + [next(c[0] for c in clothes if c[2:4] == (h, 0) and c[5] == 1) for h in heroes - dressed])
        return '_'.join(['high' if high else 'wear', *map(str, items)]) if items else ''

    # ---- models ----
    def build(self, n, wear='', archive=''):
        """(Glb, Fsa, Body) of a model. with relief maps and shine. wear: chosen clothes, see WEAR"""
        item = self.items[n]
        F = read(item.paths[0], rof_fsa.Fsa)
        G = rof_faa.Glb()
        G.threads = 8
        G.relief = G.shine = True
        clothes, things = self.worn(item, wear, archive) if wear else ([], [])
        body = rof_wear.add_model(G, F, self.textures_for(F, item, clothes), [(node, read(p, rof_fsa.Fsa)) for node, p in things], any(item.number == m[2] for m in rof_tables.HERO_MODELS))
        return G, F, body

    @functools.lru_cache(4)
    def model(self, n, wear='', archive=''):
        """(Fsa, Body, glTF nodes, the .glb, textures that were not found)"""
        G, F, body = self.build(n, wear, archive)
        s = io.BytesIO()
        G.save(s)
        return F, body, G.j['nodes'], s.getvalue(), [x for x in body.missing if '@' not in x]

    def save(self, n, m=None, wear='', archive=''):
        """The .glb to keep, with animation m"""
        G, F, body = self.build(n, wear, archive)
        if m is not None:
            rof_faa.add_animations(G, F, body, [(os.path.splitext(os.path.basename(self.motions[m][0]))[0], self.animation_file(m))])
        s = io.BytesIO()
        G.save(s)
        return s.getvalue()

    @functools.lru_cache(2)
    def clothes_with(self, entry):
        """{texture id: file}. Clothes come in several colours with the same ids; the first is taken."""
        found = {}
        for p in sorted(self.clothes[entry], key=lambda p: (os.path.basename(p).startswith('part'), p)):
            try:
                for k in rof_fsa.textures(read(p, rof_fsa.Fsa)):
                    found.setdefault(k, p)
            except ERRORS:
                pass
        return found

    def textures_for(self, F, item, clothes=()):
        """Files near the model, or with the heroes' clothes, that hold the textures it lacks"""
        path = item.paths[0]
        have = set(rof_fsa.textures(F))
        want = {k for keys in rof_fsa.materials(F).values() for k in keys if k and k not in have and '@' not in rof_fsa.texture_name(k)}
        found, folder = [read(p, rof_fsa.Fsa) for p in clothes], os.path.dirname(path)
        for x in found:
            want -= set(rof_fsa.textures(x))
        for d in (folder, os.path.dirname(folder)):
            for p in sorted(rof_pack.files_in(d))[:400] if want and any(os.path.abspath(d).startswith(t + os.sep) for t in self.roots) else ():
                if want and p != path and rof_pack.identify(p)[0] in ('model', 'texture'):
                    try:
                        other = read(p, rof_fsa.Fsa)
                        if want & set(rof_fsa.textures(other)):
                            found.append(other)
                            want -= set(rof_fsa.textures(other))
                    except ERRORS:
                        pass
        for entry in (COSTUMES + LARGE, COSTUMES) if min(item.entries) >= LARGE else (COSTUMES,):
            if want and self.clothes[entry]:
                known = self.clothes_with(entry)
                found += [read(p, rof_fsa.Fsa) for p in sorted({known[k] for k in want if k in known})]
                want -= set(known)
        return found

    @functools.lru_cache(64)
    def animations(self, n):
        """[(motion list number, set, motion, own, entry)] of the animations that belong to a model, or fit its bones"""
        item, F = self.items[n], self.model(n)[0]
        bones = {}
        for x in F.nodes():
            bones.setdefault(x['name'], (x['flags'] & 0xFFFF == 0x202 and x['parent'] is not None, np.array(struct.unpack_from('<3f', F.b, x['off'] + 0x60))))
        folders = {os.path.dirname(p) for p in item.paths}
        hero = next((r for r in HEROES if item.number in r), ())
        first = next((m[0] for m in rof_tables.HERO_MODELS if item.number in m[1:]), None)     # a hero's movements are filed under the first model
        out, seen, fit, plan, near = [], set(), {}, [], collections.defaultdict(list)     # fit: set number -> does it fit this model
        for (entry, number), motions in sorted(self.sets.items()):
            named = [m for m in motions if (f := FOLDER.search(os.path.dirname(self.motions[m][0]))) and f[1] in ('ffff', 'fffe')]
            own = [m for m in motions if os.path.dirname(self.motions[m][0]) in folders or m in named and number == item.number]
            rest = [m for m in motions if m not in own and (m not in named or number == first)] if (entry in item.entries or number in hero) and (entry, number) not in self.people else []
            near[number] += rest
            plan.append((entry, number, own, rest))
        for entry, number, own, rest in plan:
            if rest and number not in fit:
                fit[number] = self.fits(bones, near[number])
            for m in own + (rest if fit.get(number) else []):
                key = motion, _, _ = self.motions[m][1:]
                if key not in seen:
                    seen.add(key)
                    out.append((m, number, motion, m in own, entry))
        return sorted(out, key=lambda x: (not x[3], x[1], x[2], x[4]))

    def fits(self, bones, motions):
        """Whether an animation was made for these bones: the offsets from bone to bone agree"""
        # Some files of a set are for other bones or move too few: six of different sizes are tried, the small ones first
        some = sorted({self.motions[m][1:]: m for m in motions}.values(), key=lambda m: self.motions[m][3])
        for m in sorted({some[i * (len(some) - 1) // 5] for i in range(6)}, key=lambda m: self.motions[m][3]):
            moved, hit, off = self.compare(bones, m)
            if off is not None and hit >= .3 * moved and off <= DIFFER:
                return True
        return False

    def compare(self, bones, m):
        """(bones that move, those that the model has, share of offsets that differ or None if there are too few)"""
        try:
            A = self.animation_file(m)
        except ERRORS:
            return 0, 0, None
        moved = hit = 0
        off = []
        for name, _, tracks in A.nodes:
            T = [t for t in tracks if rof_faa.usable(t)]
            if not T:
                continue
            moved += 1
            if name in bones:
                hit += 1
                fixed, rest = bones[name]
                p = next((t for t in T if t.target == 5 and t.role == 4), None)
                if fixed and p:
                    off.append(np.abs(p.sample([0.])[0, :3] - rest).max() > .1 + .02 * np.abs(rest).max())
        return moved, hit, float(np.mean(off)) if len(off) > 4 else None

    @functools.lru_cache(256)
    def animation_file(self, m):
        return read(self.motions[m][0], rof_faa.Faa)

    def animation(self, n, m):
        """The movement alone, as .glb without meshes, and whether it is for other bones. Its node numbers are those of the model's .glb."""
        F, body, nodes, _, _ = self.model(n)
        G = rof_faa.Glb()
        G.j['nodes'] = nodes
        info = rof_faa.add_animations(G, F, body, [('%d' % m, self.animation_file(m))])
        if not G.j.get('animations'):
            raise ValueError('this animation does not move the model')
        G.j['nodes'] = []
        s = io.BytesIO()
        G.save(s)
        return s.getvalue(), info[0][5]

    # ---- pictures ----
    @functools.lru_cache(6)
    def textures(self, n, wear='', archive=''):
        """[Texture] of a file with textures, or of a model; [] for a PNG"""
        item = self.items[n]
        with open(item.paths[0], 'rb') as f:
            data = f.read()
        if data[:4] == b'\x89PNG':
            return []
        F = rof_fsa.Fsa(data)
        out = rof_fsa.textures(F)
        if item.kind == 'model':                                       # also those from other files, such as clothes
            used = {k for keys in rof_fsa.materials(F).values() for k in keys if k}
            clothes, things = self.worn(item, wear, archive) if wear else ([], [])
            for other in self.textures_for(F, item, clothes):
                for k, t in rof_fsa.textures(other).items():
                    if k in used:
                        out.setdefault(k, t)
            for _, p in things:
                for k, t in rof_fsa.textures(read(p, rof_fsa.Fsa)).items():
                    out.setdefault(k, t)
        return sorted(out.values(), key=lambda t: t.is_normal)

    def pictures(self, n, wear='', archive=''):
        """{pictures: [name, width, height, is it a normal map], sprites: [left, top, right, bottom] in the first one, from 0 to 1}"""
        path, boxes = self.items[n].paths[0], []
        T = self.textures(n, wear, archive)
        if not T and self.items[n].kind == 'picture':
            from PIL import Image
            with Image.open(path) as im:
                return {'file': path, 'pictures': [['PNG', *im.size, False]], 'sprites': []}
        s = self.sprites.get(os.path.dirname(path))
        if s and self.items[n].kind == 'picture':
            b = read(s, bytes)
            count, w, h = struct.unpack_from('<I2f', b, 20)
            i = T[0].images[0]
            # the page belongs to the first texture of the folder, and has its proportions
            first = min(p for x in self.items if x.kind == 'picture' for p in x.paths if os.path.dirname(p) == os.path.dirname(path))
            if path == first and abs(i.width / i.height - w / h) < .01:
                boxes = [struct.unpack_from('<4f', b, 32 + 28 * k) for k in range(count)]
        return {'file': path, 'pictures': [[t.name, t.images[0].width, t.images[0].height, bool(t.is_normal)] for t in T], 'sprites': boxes}

    def picture(self, n, k, wear='', archive=''):
        T = self.textures(n, wear, archive)
        if not T and k == 0:
            return read(self.items[n].paths[0], bytes)
        return png(T[k].png())

    def cut(self, n):
        """The single pictures of a page, cut out one by one"""
        boxes = self.pictures(n)['sprites']
        im = self.textures(n)[0].png() if boxes else None
        for left, top, right, bottom in boxes:
            x, y = min(max(round(left * im.width), 0), im.width - 1), min(max(round(top * im.height), 0), im.height - 1)
            yield im, (x, y, min(max(round(right * im.width), x + 1), im.width), min(max(round(bottom * im.height), y + 1), im.height))

    def icon(self, n, k):
        for i, (im, box) in enumerate(self.cut(n)):
            if i == k:
                return png(im.crop(box))
        return None

    def icons(self, n):
        """All single pictures of a page in a .zip"""
        f, count = io.BytesIO(), 0
        with zipfile.ZipFile(f, 'w') as z:                             # a PNG does not get smaller
            for count, (im, box) in enumerate(self.cut(n), 1):
                z.writestr(f'icon_{count - 1:03d}.png', png(im.crop(box)))
        return f.getvalue() if count else None

    @functools.lru_cache(2000)
    def thumb(self, n):
        from PIL import Image
        T = self.textures(n)
        if T:
            t = T[0]
            small = [i for i in t.images if i.face == t.images[0].face and max(i.width, i.height) >= 96]
            im = rof_fsa.Texture(t.F, t.key, small[-1:]).png() if small else t.png()
        else:
            im = Image.open(self.items[n].paths[0])
        im = im.convert('RGBA')
        im.thumbnail((96, 96))
        return png(im)

    # ---- sounds ----
    def sound(self, n, pair):
        s = read(self.items[n].paths[0], rof_audio.Sound)
        v = s.pcm()
        if s.channels == 4:                                            # two stereo recordings, not one with four speakers
            v = v[:, 2 * pair:2 * pair + 2]
        f = io.BytesIO()
        with wave.open(f, 'wb') as w:
            w.setnchannels(v.shape[1])
            w.setsampwidth(2)
            w.setframerate(s.rate)
            w.writeframes(np.ascontiguousarray(v, '<i2').tobytes())
        return f.getvalue(), s.channels


class Blender:
    """Makes .blend files with Blender, which runs in the background without a window"""
    def __init__(self, program):
        self.program, self.turn = program, threading.Semaphore(2)

    def convert(self, data):
        with self.turn, tempfile.TemporaryDirectory(prefix='rof_blend_') as d:
            source, target = os.path.join(d, 'model.glb'), os.path.join(d, 'model.blend')
            with open(source, 'wb') as f:
                f.write(data)
            try:
                r = subprocess.run([self.program, '--background', '--factory-startup', '--python-exit-code', '1', '--python', rof_blend.__file__, '--', source, target],
                                   stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=600)
            except subprocess.TimeoutExpired:
                raise ValueError('Blender did not finish within 10 minutes')
            if r.returncode or not os.path.isfile(target):
                why = [x for x in r.stdout.decode('utf-8', 'replace').split('\n') if 'Error' in x]
                raise ValueError('Blender could not make the file' + (': ' + why[-1].strip() if why else ''))
            with open(target, 'rb') as f:
                return f.read()


class Studio:
    """Converts cutscenes with rof_scene.py, each in a process of its own, and keeps them in a folder"""
    def __init__(self, library, archive, folder):
        self.library, self.archive, self.folder = library, archive, os.path.abspath(folder)
        self.lock, self.turn = threading.Lock(), threading.Semaphore(2)     # a scene can need 2 GB of memory
        self.jobs, self.running, self.closed = {}, set(), False        # jobs: (scene, Japanese, clothes) -> {start, error}

    def base(self, n, japanese, wear):
        """The files of a scene without their extension. rof_scene.py --all uses the same names. wear: from Library.scene_clothes.
        The folders for clothes end in _shine, because older ones hold scenes without relief and shine"""
        script, number = self.library.scenes[n][:2]
        return os.path.join(self.folder, *(['ja'] if japanese else []), *([wear + '_shine'] if wear else []), '%08x_scene%02d' % (script, number))

    def files(self, n, japanese, wear=''):
        """[.glb, .wav, subtitles in each language], None for those that do not exist"""
        b = self.base(n, japanese, wear)
        srt = [b + '.%s.srt' % l for l in LANGS]
        if not any(map(os.path.isfile, srt)):
            srt = [b + '.srt' if l == 'en' else '' for l in LANGS]     # written with one language only
        return [f if os.path.isfile(f) else None for f in (b + '.glb', b + '.wav', *srt)]

    def status(self, n, japanese, wear=''):
        """Start the conversion if it is needed, and tell how far it is"""
        key, f = (n, japanese, wear), self.files(n, japanese, wear)
        with self.lock:
            job = self.jobs.get(key)
            if job and job['error']:
                del self.jobs[key]                                     # the next click tries again
                raise ValueError(job['error'])
            if f[0] and not job:
                return {'ready': True, 'sound': bool(f[1]), 'languages': [l for l, x in zip(LANGS, f[2:]) if x]}
            if not job:
                if not os.path.isfile(self.archive):
                    raise ValueError(f'the archive {self.archive} is not there. Start the viewer with --archive')
                job = self.jobs[key] = {'start': None, 'error': ''}
                threading.Thread(target=self.work, args=(*key, job), daemon=True).start()
            return {'ready': False, 'seconds': None if job['start'] is None else round(time.monotonic() - job['start'])}

    def work(self, n, japanese, wear, job):
        tmp = child = None
        try:
            with self.turn:
                b = self.base(n, japanese, wear)
                os.makedirs(os.path.dirname(b), exist_ok=True)
                tmp = tempfile.mkdtemp(prefix='unfinished_', dir=os.path.dirname(b))
                script, number = self.library.scenes[n][:2]
                with self.lock:
                    if self.closed:
                        return
                    job['start'] = time.monotonic()
                    child = subprocess.Popen([sys.executable, rof_scene.__file__, self.library.scripts[script], '--scene', str(number), '--glb', os.path.join(tmp, os.path.basename(b) + '.glb'),
                                              '--models', self.archive, '--relief', '--shine', '--speech', 'ja' if japanese else 'en', '--subtitles', *LANGS, *(['--wear', wear.partition('_')[2]] if wear else []), *(['--high'] if wear.startswith('high') else [])],
                                             stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, start_new_session=True)
                    self.running.add(child)
                text = child.communicate()[0].decode('utf-8', 'replace').strip()
                if child.returncode:
                    raise ValueError(text.split('\n')[-1] or 'rof_scene.py was stopped')
                for f in sorted(os.listdir(tmp), key=lambda f: f.endswith('.glb')):    # the .glb last: it shows that the scene is complete
                    os.replace(os.path.join(tmp, f), os.path.join(os.path.dirname(b), f))
            with self.lock:
                del self.jobs[n, japanese, wear]
        except (OSError, ValueError) as x:
            job['error'] = str(x)
        finally:
            self.running.discard(child)
            if tmp:
                shutil.rmtree(tmp, ignore_errors=True)

    def close(self):
        with self.lock:
            self.closed = True
            for c in list(self.running):
                if os.name == 'nt':                                    # Windows has no process groups like these: /T also ends its children
                    subprocess.run(['taskkill', '/T', '/F', '/PID', str(c.pid)], capture_output=True)
                    continue
                try:
                    os.killpg(c.pid, signal.SIGTERM)
                except ProcessLookupError:
                    pass
        for _ in range(50):                                            # the threads remove their unfinished folders
            if not self.running:
                break
            time.sleep(.1)


def language_of(entry, copy):
    """Language of a voice line. In cutscenes Japanese comes first, then English; the other lines have entries of their own.
    Worked out by comparing the mouth shapes, which hardly overlap between the languages, not by listening."""
    entry %= LARGE
    if 27000 <= entry < 31000:
        return 'Japanese' if entry < 29000 else 'English'
    return 'English' if copy % 2 == 0 else 'Japanese'


def png(im):
    f = io.BytesIO()
    im.save(f, 'PNG', compress_level=1)
    return f.getvalue()


def read(path, kind):
    with open(path, 'rb') as f:
        return kind(f.read())


class Handler(http.server.BaseHTTPRequestHandler):
    protocol_version = 'HTTP/1.1'

    def do_GET(self):
        host = self.headers.get('Host', '').rsplit(':', 1)[0]
        if host not in ('127.0.0.1', 'localhost'):                     # other web sites must not read the files through the browser
            return self.answer(403, 'text/plain', b'Use http://127.0.0.1')
        if self.headers.get('Sec-Fetch-Site') == 'cross-site' and self.path.startswith('/api/'):
            return self.answer(403, 'text/plain', b'only for the viewer itself')
        path = self.path.split('?')[0]
        try:
            if path.startswith('/api/'):
                wear = re.search(r'[?&]wear=(\w*)', self.path)
                return self.api(path[5:].split('/'), wear[1] if wear else '', bool(re.search(r'[?&]high=1(&|$)', self.path)))
            if path == '/':
                path = '/index.html'
            if path not in STATIC:
                return self.answer(404, 'text/plain', b'not found')
            with open(STATIC[path], 'rb') as f:
                self.answer(200, MIME[os.path.splitext(path)[1]], f.read())
        except (BrokenPipeError, ConnectionResetError):
            self.close_connection = True                               # the browser went on to something else
        except ERRORS as x:
            self.answer(500, 'application/json', json.dumps({'error': str(x) or type(x).__name__}).encode())

    def api(self, part, wear, high=False):
        L = self.server.library
        what, *numbers = part
        shape = {'list': 0, 'outfits': 0, 'model': 1, 'info': 1, 'animations': 1, 'animation': 2, 'sound': 2, 'voices': 0, 'voice': 2, 'pictures': 1, 'picture': 2, 'thumb': 1, 'icon': 2, 'icons': 1, 'scenes': 0, 'subtitles': 0, 'scene': 2, 'film': 3, 'save': 2 if len(numbers) == 2 else 1, 'blend': 2 if len(numbers) == 2 else 1}.get(what)     # save: with or without an animation
        if shape != len(numbers) or not all(re.fullmatch(r'\d{1,9}', x) for x in numbers):
            return self.answer(404, 'text/plain', b'not found')
        if wear and not (what in ('model', 'info', 'pictures', 'picture', 'save', 'blend') and WEAR.fullmatch(wear) or what in ('scene', 'film') and ITEMS.fullmatch(wear)):
            return self.answer(404, 'text/plain', b'not found')
        numbers = [int(x) for x in numbers]
        more = (wear, self.server.studio.archive) if wear else ()
        if what in ('scenes', 'subtitles', 'scene', 'film'):
            return self.scene(wear, high, what, *numbers)
        fits = {'sound': ('sound', 'voice'), 'pictures': ('picture', 'model'), 'picture': ('picture', 'model'), 'thumb': ('picture',), 'icon': ('picture',), 'icons': ('picture',), 'voice': ('voice',)}.get(what, ('model',))
        if numbers and not (numbers[0] < len(L.items) and L.items[numbers[0]].kind in fits):
            return self.answer(404, 'text/plain', b'not found')
        if what == 'voice' and not (numbers[1] < len(L.items) and L.items[numbers[1]].kind == 'model'):
            return self.answer(404, 'text/plain', b'not found')
        if what in ('animation', 'save', 'blend') and len(numbers) > 1 and numbers[1] >= len(L.motions) or what == 'sound' and numbers[1] > 1:
            return self.answer(404, 'text/plain', b'not found')
        if what == 'list':
            return self.answer(200, 'application/json', json.dumps(L.listing(), separators=(',', ':')).encode())
        if what == 'voices':
            L.scenes_read.wait()
            return self.answer(200, 'application/json', json.dumps(L.voices()).encode())
        if what in ('pictures', 'picture', 'thumb', 'icon', 'icons'):
            with L.painters:
                data = getattr(L, what)(*numbers, *more)
            if what == 'pictures':
                return self.answer(200, 'application/json', json.dumps(data).encode())
            if data is None:
                return self.answer(404, 'text/plain', b'not found')
            return self.answer(200, 'application/zip' if what == 'icons' else 'image/png', data, {'Cache-Control': 'private, max-age=3600'})     # the page adds the time of its start to the address
        if what == 'blend' and not self.server.blender.program:
            raise ValueError('Blender was not found. Start the viewer with --blender and the path of the program')
        with L.lock:
            if what == 'outfits':
                kind, data = 'application/json', json.dumps(L.outfits(self.server.studio.archive)).encode()
            elif what == 'model':
                kind, data = 'model/gltf-binary', L.model(*numbers, *more)[3]
            elif what in ('save', 'blend'):
                kind, data = 'model/gltf-binary', L.save(numbers[0], *(numbers[1:] or [None]), *more)
            elif what == 'info':
                kind, data = 'application/json', json.dumps({'file': L.items[numbers[0]].paths[0], 'blender': bool(self.server.blender.program), 'missing': L.model(*numbers, *more)[4], 'clothes': any(L.clothes.values()), 'triangles': L.model(*numbers, *more)[1].tris}).encode()
            elif what == 'animations':
                kind, data = 'application/json', json.dumps(L.animations(*numbers)).encode()
            elif what == 'voice':
                kind, data = 'model/gltf-binary', L.voice(*numbers, self.server.studio.archive)
            elif what == 'animation':
                data, other = L.animation(*numbers)
                return self.answer(200, 'model/gltf-binary', data, {'X-Other-Bones': str(int(other))})
            else:
                data, channels = L.sound(*numbers)
                return self.answer(200, 'audio/wav', data, {'X-Channels': str(channels)})
        if what == 'blend':                                            # not inside the lock: the viewer can go on meanwhile
            kind, data = 'application/octet-stream', self.server.blender.convert(data)
        self.answer(200, kind, data)

    def scene(self, wear, high, what, n=0, japanese=0, file=0):
        L, studio = self.server.library, self.server.studio
        L.scenes_read.wait()
        if what == 'scenes':
            return self.answer(200, 'application/json', json.dumps({'scenes': L.scenes, 'scripts': len(L.scripts)}).encode())
        if what == 'subtitles':
            return self.answer(200, 'application/json', json.dumps(list(L.subtitles(studio.archive).items()), ensure_ascii=False).encode())
        if n >= len(L.scenes) or japanese > 1 or file > 1 + len(LANGS):
            return self.answer(404, 'text/plain', b'not found')
        wear = L.scene_clothes(n, wear, high, studio.archive)
        if what == 'scene':
            return self.answer(200, 'application/json', json.dumps({**studio.status(n, japanese, wear), 'dressed': wear.partition('_')[0], 'high': L.can_be_high(n, studio.archive)}).encode())
        path = studio.files(n, japanese, wear)[file]
        if not path:
            return self.answer(404, 'text/plain', b'not found')
        with open(path, 'rb') as f:                                    # .glb: file 0, .wav: 1, then the subtitles in the order of LANGS
            self.answer(200, ('model/gltf-binary', 'audio/wav', 'text/plain; charset=utf-8')[min(file, 2)], None, {'Content-Length': str(os.fstat(f.fileno()).st_size)})
            shutil.copyfileobj(f, self.wfile, 1 << 20)

    def answer(self, code, kind, data, more={}):
        self.send_response(code)
        for k, v in {'Content-Type': kind, 'Content-Length': str(len(data or b'')), 'Cache-Control': 'no-store', 'X-Content-Type-Options': 'nosniff', **more}.items():
            self.send_header(k, v)
        self.end_headers()
        if data:
            self.wfile.write(data)

    def log_message(self, *a):
        pass


STATIC = {'/' + os.path.relpath(os.path.join(d, f), HERE).replace(os.sep, '/'): os.path.join(d, f)
          for d, _, files in os.walk(HERE) for f in files if os.path.splitext(f)[1] in MIME}


def main():
    p = argparse.ArgumentParser(usage=__doc__.split('usage: ')[1])
    p.add_argument('folders', nargs='+')
    p.add_argument('--port', type=int, default=8000)
    p.add_argument('--names')
    p.add_argument('--archive', default=os.path.join(os.path.dirname(HERE), '0000.bin'))
    p.add_argument('--scenes', default=os.path.join(HERE, 'scenes'))
    p.add_argument('--blender', metavar='PROGRAM')
    a = p.parse_args()
    if a.blender and not shutil.which(a.blender):
        p.error(f'{a.blender} is not a program')
    for d in a.folders:
        if not os.path.isdir(d):
            p.error(f'{d} is not a folder')
    L = Library(a.folders, rof_pack.read_names(a.names) if a.names else None)
    L.roots = [os.path.abspath(d) for d in a.folders]
    if not L.items and not L.scripts:
        raise SystemExit('rof_view: there are no models, sounds, pictures or scripts in these folders')
    try:
        s = http.server.ThreadingHTTPServer(('127.0.0.1', a.port), Handler)
    except OSError as x:
        raise SystemExit(f'rof_view: port {a.port}: {x.strerror}. Choose another one with --port')
    s.library, s.daemon_threads = L, True
    s.blender = Blender(a.blender or rof_blend.find())
    s.studio = Studio(L, a.archive, a.scenes)
    threading.Thread(target=L.read_scenes, daemon=True).start()
    signal.signal(signal.SIGTERM, signal.default_int_handler)
    count = collections.Counter(i.kind for i in L.items)
    print(', '.join(f'{count[k]} {k}s' for k in KINDS) + f', {len(L.scripts)} scripts and {len(L.motions)} animations.\nOpen http://127.0.0.1:{s.server_port} in a browser. Stop with Ctrl+C.', flush=True)
    try:
        s.serve_forever()
    except KeyboardInterrupt:
        print()
    finally:
        s.studio.close()


if __name__ == '__main__':
    main()
