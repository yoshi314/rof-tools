"""Sound effects, footsteps, background sound and music of Resonance of Fate cutscenes. Used by rof_scene.py; needs numpy.

The times, volumes, loops and the change of volume with distance come from the program. These things are assumptions:
the player's volume settings are left at 0 dB, every floor sounds like the program's default floor (number 4), and the
five speakers of the game are folded into two with the usual factor of 0.707 for the centre and the rear.
"""
import collections, math, struct
import numpy as np
import rof_audio
from rof_faa import MIRROR

PLAY, STOP, LEVEL, DIRECT, FOOT = 0x143, 0x144, 0x147, 0x133, 0x12D
PLAY_MUSIC, MUSIC_LEVEL, SOUND_OBJECT = 0x12C, 0x130, 0x140
# command -> arguments with the start frame and the length
SOUND_WHEN = {PLAY: (2, 1), STOP: (2, 1), LEVEL: (3, 2), DIRECT: (6, 7), FOOT: (3, 1), PLAY_MUSIC: (4, 5), MUSIC_LEVEL: (3, 2)}
SILENT = -96.                                                 # dB; from here down the game plays nothing
AMBIENCE = ('c', 58)                                          # the background sound of the map
MAP_MUSIC = 0x7FFFFFFF                                        # "the own track of the map"
NEAR, SPREAD, FAR = 10., 400., 3500.                          # up to NEAR a sound is all around, from SPREAD on it has a direction, at FAR it is silent
SPEAKERS = np.radians([-110, -30, 0, 30, 110])                # rear left, front left, centre, front right, rear right
SIDE = math.sqrt(.5); FOLD = np.array([(SIDE, 0), (1, 0), (SIDE, SIDE), (0, 1), (0, SIDE)])   # each speaker -> left, right
FEET = {0: 1, 1: 3, 4: 2, 5: 4}                               # number in the command -> kind of step in the shoe files
FLOOR = 4
SHOES = {7: 4, 10: 4}                                         # these shoes use the files of number 4
TABLES = 20                                                   # entry with the tables
SHOE_TABLE, AMBIENCE_TABLE, MUSIC_TABLE = ('0003_00020000_00000003/0013_00020000_0000000d.bin',
    '0003_00020000_00000003/0038_00020000_00000026.bin', '0000_00020000_00000000/0004_00020000_00000004.bin')

def steps_of_ten(first, entries): return {first + 10 * i: e for i, e in enumerate(entries)}
# number of a track -> entry in the archive; from tables in the program
MUSIC = {**steps_of_ten(1010, [6100, 6101, 6102, 6103, 2000, 2001, 2002, 2003, 2004, 6104, 6105, 6106, 2005, 2006, 2007, 2008]),
    **steps_of_ten(2010, range(2011, 2028)), 2180: 22, 2190: 2028, 2200: 2029, 2300: 2030, **steps_of_ten(10010, range(5018, 5036)),
    10190: 5000, 10200: 5001, 10210: 5002, 10220: 5003, 10240: 5004, 10250: 5005, 10251: 5006, 10300: 5007, 10301: 5008, 10350: 5017,
    20230: 5009, 20260: 5010, 20270: 5011, 20280: 5012, 20310: 5013, 20320: 5014, 20330: 5015, 20340: 5016, 20350: 5037, 20360: 5038,
    90010: 21, 90020: 2010, 90030: 5039, 90040: 2009, 90050: 5040, 90060: 5036}
def maybe_once(number): return 10000 < number <= 20340        # tracks that loop only if the command says so; the others always do
BACKGROUND = {n + i: e + i for n, e, count in ((30000, 6110, 4), (30004, 1000, 3), (30007, 1005, 6), (30013, 1012, 7), (30020, 1024, 3),
    (30024, 1027, 5), (30030, 1032, 1), (30031, 1035, 4), (30036, 1039, 6), (30042, 5100, 7), (30050, 5107, 4), (30055, 5111, 3), (30059, 5114, 4),
    (30064, 5119, 1), (30067, 5120, 2), (30070, 5122, 2), (30073, 5124, 2), (30075, 1022, 2), (30078, 1019, 3), (30084, 5118, 1),
    (30085, 1003, 2), (30090, 5126, 1), (30091, 1033, 2), (30093, 1011, 1), (30094, 5127, 1)) for i in range(count)}

Clip = collections.namedtuple('Clip', 'kind name start end sound loops level gain')
# start, end: frames. level: dB at every frame, or None. gain: left and right at every frame, or None for the file's own channels

def gain(db): return np.where(np.asarray(db) <= SILENT, 0, 10 ** (np.asarray(db, float) * .05))

def around(eye, R, p):
    """(left, right) for a sound at p, heard at eye. R: the camera's right, up and back in its columns."""
    d = p - eye; far = np.linalg.norm(d, axis=1); d = d / np.maximum(far, 1e-6)[:, None]
    turn = np.arctan2(np.einsum('ni,ni->n', d, R[:, :, 0]), -np.einsum('ni,ni->n', d, R[:, :, 2]))
    ring = np.r_[SPEAKERS[-1] - 2 * np.pi, SPEAKERS, SPEAKERS[0] + 2 * np.pi]; fold = FOLD[[4, 0, 1, 2, 3, 4, 0]]
    aimed = np.stack([np.interp(turn, ring, fold[:, i]) for i in (0, 1)], 1); k = np.clip((far - NEAR) / (SPREAD - NEAR), 0, 1)[:, None]
    return (aimed * k + FOLD.mean(0) * (1 - k)) * np.clip(1 - far / FAR, 0, 1)[:, None] ** 2

def tables(archive):
    """{path: data} of the tables for shoes, background sounds and music."""
    import rof_pack
    r = {}
    def save(path, typ, head, e):
        if path in (SHOE_TABLE, AMBIENCE_TABLE, MUSIC_TABLE): r[path] = bytes(rof_pack.Z.decompress(e) if e[:3] == b'SLZ' else e)
    for _, e in rof_pack.parts(rof_pack.read_entry(archive, TABLES)): rof_pack.search(e, None, '', [], save)
    return r

def rows(b, size): return {struct.unpack_from('<I', b, 4 + i * size)[0]: b[4 + i * size:4 + i * size + size] for i in range(struct.unpack_from('<I', b)[0])} if b else {}

class Mixer:
    """Collects what a scene plays. needs() tells which files it wants, then clips() places them."""
    def __init__(self, S, archive, number=None, hour=12., effects=True, music=True, voices=True):
        self.S = S; self.voices = voices; self.archive = archive; self.say = []; self.effects = effects; self.tab = tables(archive) if effects or music else {}; self.todo = []
        self.made = {(x.args[0].kind, x.args[0].value): x for x in S.f.steps if x.op == SOUND_OBJECT}
        self.body = {}
        for x in S.f.steps:
            if x.op == 0x32 and x.args[16].kind in 'ne': self.body.setdefault((x.args[0].kind, x.args[0].value), int(x.args[16].value))
        row = rows(self.tab.get(AMBIENCE_TABLE), 12).get(number); self.ambience = struct.unpack_from('<H', row, 10)[0] if row and effects else 0
        row = rows(self.tab.get(MUSIC_TABLE), 76).get(number); self.map_music = struct.unpack_from('<2I', row, 68)[not 5.5 <= hour < 16.5] if row else 0
        self.shoes = {i: r[5] for i, r in rows(self.tab.get(SHOE_TABLE), 36).items()}
        for who, x in S.noises:
            if not (music if x.op in (PLAY_MUSIC, MUSIC_LEVEL) else effects): continue
            a, n = SOUND_WHEN[x.op]
            try: v = [S.number(a) if a.kind != '$' else a for a in x.args[:9 if x.op == DIRECT else 5]]; self.todo.append((S.number(x.args[a]), S.number(x.args[n]), who, x, v))
            except Exception as e: self.say.append('the sound command at step %d is left out: %s' % (x.at, e))
        self.todo.sort(key=lambda t: t[0])

    def shoe(self, who): c = self.shoes.get(self.body.get(who), 0); return SHOES.get(c, c)
    def objects(self):
        """The sound objects that play in this scene."""
        used = {who for _, _, who, x, _ in self.todo if x.op == PLAY}
        return [w for w, x in self.made.items() if self.effects and x.args[1].kind in 'ne' and (w in used or x.args[11].kind in 'ne' and x.args[11].value)]
    def needs(self):
        """(ids of sounds, shoes) to fetch from the archive"""
        ids = {int(v[0]) & 0xFFFFFFFF for _, _, _, x, v in self.todo if x.op == DIRECT} | {int(self.made[w].args[1].value) & 0xFFFFFFFF for w in self.objects()} | {self.ambience}
        return {i for i in ids if i and i not in BACKGROUND}, {self.shoe(who) for _, _, who, x, v in self.todo if x.op == FOOT and v[0] in FEET} - {0}

    def load(self, files, key, name):
        if key not in self.cache:
            self.cache[key] = None
            try:
                if key[0] == 'entry': data = self.rof_pack.read_entry(self.archive, key[1])
                else: data = files.get(key)
                if data is None: self.say.append('no file for %s' % name)
                else: self.cache[key] = rof_audio.Sound(bytes(data)); self.cache[key].voice = data[:4] == b'\x86\0\0\0'
            except (rof_audio.AudioError, SystemExit) as e: self.say.append('%s cannot be read: %s' % (name, e))
        return self.cache[key]
    def sound(self, files, i):
        i = int(i) & 0xFFFFFFFF; return self.load(files, ('entry', BACKGROUND[i]) if i in BACKGROUND else ('sound', i), 'sound %08x' % i)

    def levels(self, who, op, start, music=()):
        """Volume in dB at every frame. music: [(frame, volume)] of new tracks"""
        S = self.S; v = np.full(S.frames, float(start)); again = [(f, None, None, None, l) for f, l in music]
        for f, n, w, x, a in sorted(again + [t for t in self.todo if t[3].op == op and t[2] == who], key=lambda t: t[0]):
            i = min(max(0, math.ceil(f)), S.frames - 1)
            if x is None: v[i:] = a; continue
            f, s = S.when(S.action(op, f, n, x))
            if not len(f): v[i:] = a[1]; continue                  # over before the first frame
            now = v[max(f[0] - 1, 0)]; first = now if a[0] < SILENT or int(a[4]) & 1 else a[0]
            c = s if int(a[4]) & 1 else S.progress(S.action(op, 0, n, x), 5, s); v[f] = first + (a[1] - first) * c; v[f[-1]:] = v[f[-1]]
        return v

    def clips(self, files):
        import rof_pack
        S = self.S; self.rof_pack = rof_pack; self.cache = {}; out = []; end = S.frames; cams = S.cameras()
        if cams:
            C = {w[1]: S.camera(w) for w in cams}; on = S.shown(cams); on = np.where(np.isin(on, list(C)), on, cams[0][1]); f = np.arange(S.frames)
            eye = np.stack([C[c][0][i] for i, c in zip(f, on)]); view = np.stack([C[c][1][i] for i, c in zip(f, on)])
        def heard(p):
            if not cams: return np.tile(FOLD[2], (S.frames, 1))
            return around(eye, view, p @ MIRROR[:3, :3])
        # single sounds
        for f, n, who, x, v in self.todo:
            if x.op != DIRECT or v[4] <= SILENT: continue
            s = self.sound(files, v[0])
            if s is None or s.voice and not self.voices: continue
            place = None
            if v[5] == 1:
                p = np.tile(np.array(v[1:4], float), (S.frames, 1))
                if who and S.names.get(who, '').startswith('model '):
                    bone = S.f.string(v[8].value) if not isinstance(v[8], (int, float)) else ''
                    P, R = S.world(who, bone or None); p = P + np.einsum('nij,nj->ni', R, p)
                place = heard(p)
            out.append(Clip('voice' if s.voice else 'effects', 'sound %08x' % (int(v[0]) & 0xFFFFFFFF), f, end, s, True, np.full(S.frames, float(v[4])), place))
        # footsteps
        loud = {}
        for f, n, who, x, v in self.todo:
            if x.op != FOOT: continue
            if v[4] >= SILENT: loud[who] = float(v[4])
            if v[0] not in FEET or loud.get(who, 0.) <= SILENT or not self.shoe(who): continue
            s = self.load(files, ('step', self.shoe(who), FEET[v[0]], FLOOR), 'step %d of shoes %d' % (FEET[v[0]], self.shoe(who)))
            if s is not None: out.append(Clip('steps', 'step %d of shoes %d' % (FEET[v[0]], self.shoe(who)), f, end, s, False, np.full(S.frames, loud.get(who, 0.)), heard(S.world(who)[0])))
        # objects that make a sound
        for w in self.objects():
            m = self.made[w]; v = [a.value if a.kind in 'ne' else 0 for a in m.args]; s = self.sound(files, v[1])
            if s is None: continue
            now = [0, end, 0] if v[11] else None; L = []; place = None      # start, end, frames of fading out
            for f, n, who, x, a in self.todo:
                if who != w: continue
                if x.op == PLAY:
                    busy = now and f < now[1] and (s.loop or f < now[0] + s.samples / s.rate * 60)
                    if busy and not a[0]: continue
                    if now: now[1] = min(now[1], f); L.append(now)
                    now = [f, end, 0]
                elif x.op == STOP and now: now[1:] = [f + max(0, a[0]), max(0, a[0])]; L.append(now); now = None
            if now: L.append(now)
            if v[10] == 1 and L: place = heard(S.world(w)[0])
            for a, b, fade in L: out.append(Clip('effects', 'sound %08x' % (int(v[1]) & 0xFFFFFFFF), a, b, s, True, self.fade(self.levels(w, LEVEL, v[5]), b, fade), place))
        # the background sound of the map
        if self.ambience:
            s = self.sound(files, self.ambience); stop = [(f + max(0, a[0]), max(0, a[0])) for f, _, who, x, a in self.todo if who == AMBIENCE and x.op == STOP][:1]
            b, fade = stop[0] if stop else (end, 0)
            if s is not None: out.append(Clip('background', 'background %d' % self.ambience, 0, b, s, True, self.fade(self.levels(AMBIENCE, LEVEL, 0), b, fade), None))
        return out + self.music(files, end)

    @staticmethod
    def fade(v, end, frames):
        """Fade out over the frames before the end"""
        if frames > 0: v = v + np.minimum(0, SILENT * (1 - (end - np.arange(len(v))) / frames))
        return v
    def music(self, files, end):
        runs = []; now = None; volume = []; unknown = 0
        for f, n, who, x, a in self.todo:
            if x.op != PLAY_MUSIC: continue
            number = int(a[0])
            if number == MAP_MUSIC: number = self.map_music; unknown += not number
            if number > 0:
                if now and now[2] == number: continue
                if number not in MUSIC: self.say.append('no music with the number %d' % number); continue
                if now: now[1] = f; runs.append(now)
                now = [f, end, number, max(0, a[1]), 0, bool(a[3]) or not maybe_once(number)]; volume.append((f, float(a[2])))
            elif now: fade = a[1] if a[1] >= 0 else 100; now[1] = f + fade; now[4] = fade; runs.append(now); now = None
        if unknown: self.say.append('the script asks for the own music of the map, which is not known')
        if now: runs.append(now)
        out = []
        for a, b, number, rise, fall, loops in runs:
            s = self.load(files, ('entry', MUSIC[number]), 'music %d' % number)
            if s is None: continue
            v = self.levels(('c', 50), MUSIC_LEVEL, 0, volume); v = self.fade(v, b, fall)
            if rise: v = v + np.clip(SILENT * (1 - (np.arange(len(v)) - a) / rise), SILENT, 0)
            out.append(Clip('music', 'music %d' % number, a, b, s, loops, v, None))
        return out

def two(pcm):
    """1, 2, 4 (front, rear) or 6 channels (5.1) -> 2, as float"""
    n = pcm.shape[1]; p = pcm.astype(np.float32)
    if n == 1: return p * np.float32(SIDE) * np.ones((1, 2), np.float32)
    if n == 4: return p[:, :2] + np.float32(SIDE) * p[:, 2:]
    if n == 6: return p[:, :2] + np.float32(SIDE) * (p[:, 2:3] + p[:, 4:])
    return p[:, :2]

def render(clip, bus, rate, fps):
    """Add one clip to the bus [samples, 2]."""
    s = clip.sound; first = round(clip.start / fps * rate); a = max(0, first); b = min(len(bus), round(clip.end / fps * rate))
    if b <= a: return
    p = s.play(a - first, math.ceil((b - a) * s.rate / rate), clip.loops)
    if not len(p): return
    if s.rate != rate:
        t = np.arange(int(len(p) * rate / s.rate)) * s.rate / rate; p = np.stack([np.interp(t, np.arange(len(p)), p[:, i]) for i in range(p.shape[1])], 1)
    p = p[:b - a]; t = (a + np.arange(len(p))) * (fps / rate); f = np.arange(len(clip.level)); g = np.interp(t, f, gain(clip.level)).astype(np.float32)
    if clip.gain is None: p = two(p) * g[:, None]
    else: m = p.mean(1, dtype=np.float32) * g; p = np.stack([m * np.interp(t, f, clip.gain[:, i]).astype(np.float32) for i in (0, 1)], 1)
    bus[a:a + len(p)] += p
