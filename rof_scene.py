#!/usr/bin/env python3
"""Export Resonance of Fate cutscenes as binary glTF: cameras, paths, and the moving models.

usage: rof_scene.py SCRIPT...                    list the scenes in the scripts
       rof_scene.py SCRIPT --scene N             list the cameras and objects of scene number N
       rof_scene.py SCRIPT --scene N --glb OUT.glb --models 0000.bin [--speech en|ja|none] [--map ID|none] [--hour 12]
                                                     [--no-effects] [--no-music] [--no-physics] [--tracks] [--subtitles LANG...|none]
                                                     [--wear ITEM,ITEM... [--high]] [--use ID=MODEL.fsa]... [--fps 60]
                                                     [--relief] [--shine]
                                                 write the scene with its models and animations, which are read from the
                                                 archive (Blender: File > Import > glTF). Without --models: paths only.
                                                 Speech moves the mouths (default: en). OUT.wav gets all sound: speech, effects,
                                                 footsteps, the background sound of the map, and music. --no-effects: no effects, footsteps
                                                 and background; --no-music: no music; --tracks: OUT_speech.wav, OUT_effects.wav and
                                                 OUT_music.wav instead of one file
                                                 Cloth and hair move by the game's own physics and wind; --no-physics leaves them stiff
                                                 --subtitles: OUT.srt gets the subtitles in this language (default: en); with several
                                                 languages, OUT.en.srt and so on. Languages: ja en fr de es it ko zh-Hans zh-Hant
                                                 --map: the map around the scene. Its id is taken from the name of the script file;
                                                 none leaves it out. --hour: time of day, which moves some lights of the map
                                                 and chooses its day or night music
                                                 --wear: the clothes of the heroes, as item numbers from clothes.csv (rof_tables.py writes it).
                                                 The numbers tell which hero wears them and in which outfit. --high: these heroes in high
                                                 resolution; needs 0001.bin beside 0000.bin. Everything else stays in normal resolution
                                                 --relief: also put in the relief maps (normal maps); --shine: the highlights and how
                                                 much each surface reflects. The files get larger
                                                 --use: take this unpacked model file for the model with this id
       rof_scene.py SCRIPT... --all DIR --models 0000.bin [the options above] [--jobs N]
       rof_scene.py --all DIR --models 0000.bin  write every scene of these scripts, or without SCRIPT of the whole archive, to DIR as
                                                 ID_sceneNN.glb, .wav and .srt (ID: of the script). Scenes that are there already are
                                                 skipped, so the same command goes on after a stop. --jobs: scenes at the same time
SCRIPT is an unpacked SNC file (rof_pack.py --find script finds them, --unpack unpacks them). Every camera of the scene
becomes a glTF camera, and "camera on screen" always follows the one that the game shows. Lights, sounds and models that were not
found are arrows that point along their own z axis; the lines are the paths. Needs numpy, and Pillow for textures.
"""
import argparse, collections, concurrent.futures, errno, io, itertools, math, multiprocessing, os, re, shutil, signal, struct, sys, tempfile
sys.dont_write_bytecode = True
import numpy as np
import rof_audio, rof_cloth, rof_mix, rof_text, rof_voice, rof_wear
from rof_script import Script, ScriptError, COMMANDS
from rof_faa import Faa, FaaError, Glb, MIRROR, _rotations, _trs, add_model, local_matrices, usable
from rof_fsa import Fsa, FsaError, materials, textures
from rof_tables import OUTFITS
from rof_wear import add_model as dress

class SceneError(Exception): pass

SELECT, BEGIN, END, CREATE = 0x0D, 0x0E, 0x10, 0x32
LENS, MB_MOVE, MB_VIEW, MB_ROLL, ZOOM, SWITCH, ROLL, VIEW, CAMERA_PATH = 0x46, 0x4D, 0x4E, 0x4F, 0x57, 0x58, 0x59, 0x5A, 0x61
POSITION, POSTURE, ANIMATION, PATH, LINK, SHOW, DYNAMICS = 0x71, 0x72, 0x73, 0x75, 0x78, 0x7C, 0x81
GUST = {0x186: 0, 0x187: 1}                                    # wind_accel, wind_range
TUNE = {17: 0, 18: 1, 19: 0, 20: 1, 21: 2, 22: 0, 23: 1, 24: 2, 25: 3}      # the tracks of a wind in animations
SPEECH = 0xD0
MAP_ANIMATION, MAP_EXTRA, MAP = 0xA3, 0xA5, ('c', 51)
FACES = 20, '0003_00020000_00000003/0062_00020000_0000003e.bin'       # entry and file with the expression of every voice line
# command -> arguments with the start frame and the length (None: the last key frame)
WHEN = {LENS: (2, 1), MB_MOVE: (30, 32), MB_VIEW: (5, 7), MB_ROLL: (5, 7), ZOOM: (6, 4), SWITCH: (2, 1), ROLL: (6, 4), VIEW: (6, 4),
        CAMERA_PATH: (26, None), POSTURE: (14, 8), ANIMATION: (10, 6), PATH: (17, None), LINK: (6, 5), SHOW: (2, 3), DYNAMICS: (7, 5),
        MAP_ANIMATION: (6, 4), MAP_EXTRA: (6, 4)}
COSTUMES = 61                                                 # entry with the textures of their clothes
CAMERAS = {53: 'camera A (c53)', 54: 'camera B (c54)', 55: 'camera C (c55)'}
CREATORS = {0x9E: 'light', 0x9F: 'map part', 0xA0: 'wind', 0x140: 'sound', 0x1BA: 'light', 0x1BE: 'wind'}
FILM = 18.                                                    # half the film width, mm: the game computes with 36 mm film
START_VIEW = 2 * math.degrees(math.atan(FILM / 50))           # a new camera has a 50 mm lens
# shortest and longest focal length of every lens, from the program's table; the game keeps the angle inside this range
LENSES = [(1, 600), (14, 14), (20, 20)] + [(n, n) for n in (24, 24, 28, 28, 35, 35, 50, 50, 50, 85, 85, 100, 135, 200, 300, 300, 400,
    400, 400, 500, 600, 50, 100, 180)] + [(16, 35), (17, 40), (20, 35), (24, 70), (24, 85), (24, 105), (28, 90), (28, 105), (28, 105),
    (28, 135), (28, 200), (70, 200), (70, 200), (70, 200), (70, 200), (28, 300), (55, 200),
    (70, 300), (70, 300), (100, 300), (100, 400), (28, 300), (14, 1200), (8, 2400)]
GROUND = 99999                                                # heights from here on mean "on the ground"
Action = collections.namedtuple('Action', 'op start length step')

# ---- curves, computed as the game does -------------------------------------
def spline(x, y, s):
    """Natural cubic spline through the points; the game uses it for the progress of an action."""
    n = len(x) - 1; s = np.clip(s, 0, 1)
    if n < 1: return np.ones_like(s)
    h = np.diff(x); d = np.divide(np.diff(y), h, out=np.zeros(n), where=h != 0); z = np.zeros(n + 1)
    if n > 1:
        A = np.zeros((n - 1, n - 1)); i = np.arange(n - 1); A[i, i] = 2 * (h[:-1] + h[1:]); A[i[1:], i[:-1]] = A[i[:-1], i[1:]] = h[1:-1]
        z[1:-1] = np.linalg.lstsq(A, np.diff(d), rcond=None)[0]
    i = np.clip(np.searchsorted(x, s, 'left') - 1, 0, n - 1); w = np.where(h[i] == 0, .001, h[i]); t = s - np.asarray(x)[i]
    return np.asarray(y)[i] + t * ((y[i + 1] - y[i]) / w - w * (2 * z[i] + z[i + 1]) + t * (3 * z[i] + t * (z[i + 1] - z[i]) / w))

def hermite(a, b, out, into, u):
    return a * (2 * u + 1) * (u - 1) ** 2 + b * (3 - 2 * u) * u * u + out * u * (u - 1) ** 2 + into * u * u * (u - 1)

def on_path(keys, points, into, out, smooth, t):
    """Points (keys, 3) at the times t. Slopes count per segment, not per frame."""
    i = np.searchsorted(keys, t, 'right'); a = np.clip(i - 1, 0, len(keys) - 1); b = np.clip(i, 0, len(keys) - 1)
    w = keys[b] - keys[a]; u = np.divide(t - keys[a], w, out=np.zeros(len(t)), where=w > 0)[:, None]
    return hermite(points[a], points[b], out[a], into[b], u) if smooth else points[a] * (1 - u) + points[b] * u

def on_keys(value, into, out, keys, kind, t):
    """One number with its own key frames. kind of a key: 0 holds the value, 1 straight line, 2 smooth."""
    i = np.searchsorted(keys, t, 'right'); a = np.clip(i - 1, 0, len(keys) - 1); b = np.clip(i, 0, len(keys) - 1)
    w = keys[b] - keys[a]; u = np.divide(t - keys[a], w, out=np.zeros(len(t)), where=w > 0); line = value[a] * (1 - u) + value[b] * u
    return np.where(kind[a] == 0, value[a], np.where(kind[a] == 1, line, hermite(value[a], value[b], out[a], into[b], u)))

def slerp(a, b, s):
    a = a / np.linalg.norm(a); b = b / np.linalg.norm(b); c = a @ b
    if c < 0: b, c = -b, -c
    if c > .9999: q = a + s[:, None] * (b - a)
    else: w = math.acos(c); q = (np.sin((1 - s) * w)[:, None] * a + np.sin(s * w)[:, None] * b) / math.sin(w)
    return q / np.linalg.norm(q, axis=1)[:, None]

# ---- scenes ----------------------------------------------------------------
class Track:
    """One value of a camera or object at every frame. A frame without an action keeps the value before it."""
    def __init__(self, frames, start): self.v = np.tile(np.array(start, float), (frames, 1)); self.set = np.zeros(frames, bool)
    def before(self, f):
        w = np.flatnonzero(self.set[:f]); return self.v[w[-1]] if len(w) else self.v[0]
    def write(self, f, v): self.v[f] = v; self.set[f] = True
    def all(self):
        i = np.maximum.accumulate(np.where(self.set, np.arange(len(self.v)), -1)); first = self.set.argmax()
        return self.v[np.where(i < 0, first, i)] if self.set.any() else self.v
    def moves(self): v = self.all(); return bool((np.abs(v - v[0]) > 1e-4).any())

class Scene:
    """What one scene_begin ... scene_end does with its cameras and objects."""
    def __init__(self, script, first, last, made):
        self.f = script; s = script.steps; self.id = s[first].args[0].value; self.length = self.number(s[first].args[1]); self.at = s[first].at
        if not 0 <= self.length < 1e6: raise SceneError('scene at step %d: impossible length' % self.at)
        self.frames = int(math.ceil(self.length)) + 1; self.actions = collections.OrderedDict(); self.notes = []
        self.names, self.place = made; self.actors = {}; self.extra = []; self.dressed = {}; self.known = {}; self.busy = set()
        self.said = [x for x in s[first + 1:last] if x.op == SPEECH]; self.lines = [x for x in self.said if x.args[3].value]; self.subtitles = {}; self.speech = {}; self.sound = []; self.turn = {}; self.nodes = {}
        self.noises = []; self.clips = []; who = None; self.gusts = {}; self.blow = ()
        for x in s[first + 1:last]:
            if x.op == SELECT: who = (x.args[0].kind, x.args[0].value)
            if x.op in GUST and who: self.gusts.setdefault(who, []).append(Action(x.op, self.number(x.args[6]), self.number(x.args[4]), x))
            if x.op in rof_mix.SOUND_WHEN: self.noises.append((who, x))
            if x.op not in WHEN or who is None: continue
            a, n = WHEN[x.op]; n = self.list(x, 4)[-1] if n is None else self.number(x.args[n])
            self.actions.setdefault(who, []).append(Action(x.op, self.number(x.args[a]), n, x))
        for v in self.actions.values(): v.sort(key=lambda a: a.start)
        self.built = {(x.args[0].kind, x.args[0].value): x for x in s if x.op == 0x1BE}

    action = staticmethod(Action)
    def number(self, a):
        if a.kind not in 'ne': raise SceneError('scene at step %d uses a variable, which only has a value in the running game' % self.at)
        return a.value
    def list(self, step, i, empty=False):
        v = np.array([self.number(a) for a in self.f.lists[step.args[i].value]], float)
        if not len(v) and not empty: raise SceneError('step %d: an empty list of keys' % step.at)
        return v
    def points(self, step, i):
        v = [self.list(step, k) for k in (i, i + 1, i + 2)]
        if len({len(x) for x in v}) > 1: raise SceneError('step %d: lists of different lengths' % step.at)
        return np.stack(v, 1)

    def cameras(self): return [w for w in self.actions if w[0] == 'c' and w[1] in CAMERAS and any(a.op in (CAMERA_PATH, MB_MOVE) for a in self.actions.get(w, ()))]
    def objects(self): return [w for w in self.actions if w[0] != 'c' and any(a.op in (PATH, POSTURE, ANIMATION, LINK) for a in self.actions.get(w, ()))]
    def name(self, w): return 'map' if w == MAP else CAMERAS.get(w[1], 'c%d' % w[1]) if w[0] == 'c' else ('%s%d %s' % (*w, self.names.get(w, ''))).strip()

    def when(self, a):
        """Frames in which an action runs, and how far it is (0 to 1) in each. The last frame gives the final value."""
        f = np.arange(max(0, math.ceil(a.start)), min(self.frames - 1, math.ceil(a.start + a.length)) + 1)
        return f, (np.minimum((f - a.start) / a.length, 1) if a.length > 0 else np.ones(len(f)))
    def progress(self, a, i, s):
        x, y = self.list(a.step, i, True), self.list(a.step, i + 1, True)
        if len(x) != len(y) or (np.diff(x) < 0).any(): raise SceneError('step %d: unusable time curve' % a.step.at)
        return spline(x, y, s) if len(x) else s               # no curve: even speed
    def path(self, a, first, curve, s):
        """first: number of the argument with x; slopes in and out follow the points."""
        k = self.list(a.step, 4); p, i, o = first
        P = [self.points(a.step, n) for n in (p, i, o)]
        if any(len(x) != len(k) for x in P): raise SceneError('step %d: lists of different lengths' % a.step.at)
        return on_path(k, *P, a.step.args[2].value == 1, np.clip(self.progress(a, curve, s), 0, 1) * k[-1])
    def curves(self, a, i, t): return on_keys(*(self.list(a.step, i + k) for k in range(5)), np.minimum(t, a.length))
    def between(self, a, track, f, s, current, scale=lambda x: x):
        v = [self.number(x) for x in a.step.args[:2]]; c = self.progress(a, 2, s)
        return ((1 - c) * (track.before(f[0])[0] if v[0] < current else v[0]) + c * v[1])[:, None]

    def camera(self, w):
        """(positions, 3x3 rotations for glTF, horizontal angle of view in degrees, mode) at every frame"""
        n = self.frames; eye, at = Track(n, (0, 0, 0)), Track(n, (0, 0, 1)); view = Track(n, [START_VIEW]); zoom = Track(n, [1]); roll = Track(n, [0])
        lens = Track(n, [0]); mode = Track(n, [0])
        for a in self.actions.get(w, ()):
            f, s = self.when(a)
            if a.op == SWITCH and len(f): mode.write(f, a.step.args[0].value)
        mode = mode.all()[:, 0]
        for a in self.actions.get(w, ()):
            f, s = self.when(a)
            if not len(f): continue
            if a.op in (MB_MOVE, MB_VIEW, MB_ROLL):           # belong to one mode of the camera
                f = f[mode[f] == a.step.args[31 if a.op == MB_MOVE else 6].value]
                if not len(f): continue
                t = f - a.start
            if a.op == CAMERA_PATH: eye.write(f, self.path(a, (5, 11, 14), 23, s)); at.write(f, self.path(a, (8, 17, 20), 23, s))
            elif a.op == MB_MOVE: v = np.stack([self.curves(a, 5 * i, t) for i in range(6)], 1); eye.write(f, v[:, :3]); at.write(f, v[:, 3:])
            elif a.op == VIEW: view.write(f, self.between(a, view, f, s, 0))
            elif a.op == MB_VIEW:                             # the game turns the angles into focal lengths and mixes those
                v, i, o, k, kind = (self.list(a.step, j) for j in range(5))
                v = FILM / np.tan(np.radians(v) / 2); view.write(f, 2 * np.degrees(np.arctan(FILM / on_keys(v, i, o, k, kind, np.minimum(t, a.length))))[:, None])
            elif a.op == ZOOM: zoom.write(f, self.between(a, zoom, f, s, 1e-9))
            elif a.op == ROLL: roll.write(f, self.between(a, roll, f, s, -360))
            elif a.op == MB_ROLL: roll.write(f, self.curves(a, 0, t)[:, None])
            elif a.op == LENS: lens.write(f, a.step.args[0].value)
        span = np.array([LENSES[int(i)] if 0 <= i < len(LENSES) else LENSES[0] for i in lens.all()[:, 0]], float)
        focal = np.clip(FILM / np.tan(np.radians(np.clip(view.all()[:, 0], .1, 179)) / 2) * zoom.all()[:, 0], span[:, 0], span[:, 1])
        p, q = eye.all() @ MIRROR[:3, :3], at.all() @ MIRROR[:3, :3]
        unit = lambda v, other: np.where((l := np.linalg.norm(v, axis=1)[:, None]) > 1e-6, v / np.maximum(l, 1e-6), other)
        ahead = unit(q - p, (0, 0, 1.)); right = unit(np.cross(ahead, (0, 1., 0)), (1., 0, 0)); up = np.cross(right, ahead)
        r = np.radians(roll.all()); right, up = right * np.cos(r) + up * np.sin(r), up * np.cos(r) - right * np.sin(r)
        return p, np.stack([right, up, -ahead], 2), 2 * np.degrees(np.arctan(FILM / focal)), mode

    def shown(self, cams):
        """The number of the camera on screen at every frame."""
        t = Track(self.frames, [53 if ('c', 53) in cams else cams[0][1]])
        for a, w in sorted(((a, w) for w in cams for a in self.actions.get(w, ()) if a.op == SWITCH or a.op == SHOW and a.step.args[0].value), key=lambda x: x[0].start):
            f, _ = self.when(a)
            if len(f): t.write(slice(f[0], None), w[1])
        return t.v[:, 0].astype(int)                          # before the first switch: the start value

    def link(self, w):
        """[(first frame, frame after the last, step)]: from when to when the object is attached to something"""
        A = [a for a in self.actions.get(w, ()) if a.op == LINK]; f = [min(max(0, math.ceil(a.start)), self.frames) for a in A] + [self.frames]
        return [(i, j, a.step) for a, i, j in zip(A, f, f[1:]) if i < j and a.step.args[0].kind in 'hc']
    def world(self, w, bone=None):
        """(positions, 3x3 rotations) of an object, a camera or a bone at every frame, in the game's axes"""
        if (w, bone) in self.known: return self.known[w, bone]
        if (w, bone) in self.busy: self.notes.append('%s is attached to itself in a circle' % self.name(w)); return np.zeros((self.frames, 3)), np.tile(np.eye(3), (self.frames, 1, 1))
        self.busy.add((w, bone))
        if bone is not None:
            p, R = self.world(w); M = self.actors[w].chain(bone) if w in self.actors else None
            if M is None and w in self.actors and bone != 'ROOT': self.notes.append('%s has no bone %s' % (self.name(w), bone))
            if M is not None: p = p + np.einsum('nij,nj->ni', R, M[:, :3, 3]); R = R @ (M[:, :3, :3] / np.maximum(np.linalg.norm(M[:, :3, :3], axis=1), 1e-9)[:, None])
        elif w == MAP and w in self.actors: p, R = np.zeros((self.frames, 3)), np.tile(np.eye(3), (self.frames, 1, 1))
        elif w[0] == 'c':
            if w[1] not in CAMERAS or w not in self.actions: p, R = np.zeros((self.frames, 3)), np.tile(np.eye(3), (self.frames, 1, 1)); self.notes.append('something is attached to c%d, which has no path' % w[1])
            else: p, R, _, _ = self.camera(w); p = p @ MIRROR[:3, :3]; R = MIRROR[:3, :3] @ R * (1, 1, -1)
        else:
            if w in self.nodes: M = self.actors[MAP].chain(self.nodes[w]); p = M[:, :3, 3].copy(); R = M[:, :3, :3] / np.maximum(np.linalg.norm(M[:, :3, :3], axis=1), 1e-9)[:, None]
            else: p, q, _ = self.object(w); p = p @ MIRROR[:3, :3]; R = _rotations(q * (1, -1, -1, 1))[:, :3, :3]
            if len(p) < self.frames: p, R = np.repeat(p, self.frames, 0), np.repeat(R, self.frames, 0)
            for i, j, x in self.link(w):
                v = [self.number(a) for a in x.args[2:16]]; P, B = self.world((x.args[0].kind, x.args[0].value), self.f.string(x.args[1].value) if x.args[1].kind == '$' else None)
                if v[0]: p[i:j] = P[i:j] + (B[i:j] @ np.array(v[7:10], float) if v[5] else 0)
                if v[1]: q = np.array(v[10:14], float); R[i:j] = B[i:j] @ (_rotations(q[None] / np.linalg.norm(q))[0, :3, :3] if v[6] and q.any() else np.eye(3))
        self.busy.discard((w, bone)); self.known[w, bone] = p, R; return p, R
    def visible(self, w):
        t = Track(self.frames, [1])
        for a in self.actions.get(w, ()):
            f, _ = self.when(a)
            if a.op == SHOW and len(f): t.v[f[0]:] = a.step.args[0].value != 0
        return t.v[:, 0]

    def object(self, w):
        """(positions, quaternions) at every frame, both for glTF, and whether the position is known. Links are left out."""
        n = self.frames; pos = Track(n, self.place.get(w, (0, 0, 0))); rot = Track(n, self.turn.get(w, (0, 0, 0, 1))); known = w in self.place
        if w in self.turn: pos.set[0] = rot.set[0] = True     # part of the map: it stands somewhere before it moves
        for a in self.actions.get(w, ()):
            f, s = self.when(a)
            if not len(f): continue
            if a.op == PATH:
                known = True; p = self.path(a, (5, 8, 11), 14, s); pos.write(f, p)
                if a.step.args[19].value:                     # turn the object where it goes
                    d = np.diff(p, axis=0)[:, [0, 2]]; go = np.linalg.norm(d, axis=1) > 1e-6; y = np.arctan2(d[go, 0], d[go, 1]) / 2
                    rot.write(f[1:][go], np.stack([0 * y, np.sin(y), 0 * y, np.cos(y)], 1))
            elif a.op == POSTURE:
                q = np.array([[self.number(x) for x in a.step.args[i:i + 4]] for i in (0, 4)], float)
                if not q[0].any(): q[0] = rot.before(f[0])    # from the present rotation
                if not q[1].any(): self.notes.append('%s: step %d turns to an empty rotation, left out' % (self.name(w), a.step.at)); continue
                rot.write(f, slerp(*q, self.progress(a, 11, s)))
        q = rot.all() * (1, -1, -1, 1); flip = np.cumprod(np.where((q[1:] * q[:-1]).sum(1) < 0, -1, 1)); q[1:] *= flip[:, None]
        return pos.all() @ MIRROR[:3, :3], q, known

def created(script):
    """({object: name}, {object: start position}). Scripts make every object once, often in a part that comes after the scene."""
    names = {}; place = {}; who = None; number = lambda a: a.value if a.kind in 'ne' else 0
    for x in script.steps:
        if x.op == SELECT: who = (x.args[0].kind, x.args[0].value)
        elif x.op in CREATORS or x.op == CREATE:
            h = (x.args[0].kind, x.args[0].value); t = x.args[1]; p = [number(a) for a in x.args[3:6] if x.op == CREATE] or [number(a) for a in x.args[2:5] if x.op == 0x140]
            names[h] = CREATORS.get(x.op, 'model') + ' ' + (script.string(t.value) if t.kind == '$' else '%08x' % (int(t.value) & 0xFFFFFFFF) if t.value else '')
            if p and (any(p) or x.op == CREATE): place.setdefault(h, p)
        elif x.op == POSITION and who and all(a.kind in 'ne' for a in x.args[:3]):
            p = [number(a) for a in x.args[:3]]
            if p[1] >= GROUND: p[1] = place.get(who, (0, 0, 0))[1]
            place[who] = p
    return names, place

def still(track):
    """Whether an animation track always has the same value"""
    V = track.values; return len(V) == 1 or track.curve == 0 or bool((V[:, 0] == V[0, 0]).all()) and (track.curve != 3 or not V[:, 1:].any())

SIGNALS = 'TrAsignal_DYNCO', 'TrAsignal_DYNIV'               # start the physics again; the model was put somewhere else

class Actor:
    """A model and the animations that it plays in a scene."""
    def __init__(self, scene, F, plays):
        """plays: [(action, Faa)] in order. The first also gives the pose before it starts; the last frame stays until the next begins."""
        self.F = F; self.nodes = F.nodes(); self.n = scene.frames; self.parts = []; self.chains = {}; self.fixed = {}; self.loose = (); self.cloth = None; self.cuts = {}; self.tuned = {}; self.held = []
        first = [0] + [min(max(0, math.ceil(a.start)), self.n) for a, _ in plays[1:]] + [self.n]
        for (a, A), i, j in zip(plays, first, first[1:]):
            if i >= j: continue
            x = [scene.number(v) for v in a.step.args[:5]]; end = A.duration; start = end if x[1] < 0 else min(x[1], end); stop = end if x[2] < 0 else min(x[2], end)
            t = np.clip(np.arange(i, j) - a.start, 0, max(a.length, 0)) * max(x[4], 0); span = stop - start
            if span > 0: m = np.fmod(t, span); t = np.where((m == 0) & (t > 0), span, m)       # the game repeats the range
            else: t = 0 * t
            self.play(A, i, j, start + t)
            if a.step.args[14].value: self.held.append((i, j))     # the script moves the model, not the animation
    def play(self, A, i, j, t):
        """The frames i to j - 1 show the animation at the times t. What is added later wins."""
        t, back = np.unique(t, return_inverse=True); K = {}
        for nm, _, T in A.nodes: K.setdefault(nm, []).extend(k for k in T if usable(k))
        for name, _, T in A.nodes:
            for k in T:
                if k.kind == 0 and k.target in TUNE and k.values is not None:
                    self.tuned.setdefault((name, TUNE[k.target]), np.full(self.n, np.nan))[i:j] = np.asarray(k.sample(t), float).reshape(len(t), -1)[back, 0]
        for name, _, T in A.nodes:                            # a signal is given when it rises above all it was since the animation began
            for k in T if name in SIGNALS else ():
                if k.kind != 2 or k.values is None: continue
                v = np.round(np.asarray(k.sample(t), float).reshape(len(t), -1)[:, 0])[back]; top = np.maximum.accumulate(np.concatenate([[0], v]))
                self.cuts.setdefault(name, set()).update((i + np.flatnonzero(np.diff(top) > 0)).tolist())
        self.parts.append((i, j, t, back, K, {(nm, k.name): k for nm, _, T in A.nodes for k in T if k.kind == 5 and k.values is not None}))
    def moves(self, node): return node['index'] in self.loose or node['name'] in self.fixed or any(p[4].get(node['name']) for p in self.parts)
    def physics(self, scene, w):
        """From now on the cloth and hair of the object w follow the game's physics. They are computed when first needed."""
        self.loose = rof_cloth.bones(self.F, self.nodes); self.scene = scene; self.who = w
    def simulate(self):
        S = self.scene; self.loose, loose = (), self.loose    # what this needs itself comes from the animation
        mode = np.zeros(S.frames, int); warm = np.full(S.frames, rof_cloth.SETTLE)
        still = np.zeros(S.frames, bool); carry = np.zeros(S.frames, bool); start = {}
        for a in S.actions.get(self.who, ()):
            i = max(0, math.ceil(a.start)); end = a.start + a.length; f = np.arange(S.frames)
            if i >= S.frames or a.start + a.length < 0: continue
            if a.op == DYNAMICS:
                v = [S.number(x) for x in a.step.args[:5]]; still[i:] = v[4] != 0
                if v[0] > 0 and v[1] > 0 or v[2] >= 0: start[i] = max(1, int(v[2]))
                if v[3]: carry |= (f >= a.start) & (f < end)
            elif a.op == POSTURE:                             # its first and last frames, usually 4 of each
                v = [S.number(x) for x in a.step.args[9:11]]; carry |= (f >= a.start) & (f <= max(end, i)) & ((v[0] > 0) & (f <= a.start + v[0]) | (v[1] > 0) & (f >= end - v[1]))
            elif a.op in (PATH, ANIMATION): carry[i] = True
        again, move = (sorted(self.cuts.get(x, ())) for x in SIGNALS); carry[move] = True      # an animation has signals of its own for its cuts
        for i in again: start[i] = max(start.get(i, 0), rof_cloth.SETTLE)
        joints = [n for n in self.nodes if n['flags'] & 0xFF00 == 0x200]; hips = next((n for n in joints if n['name'] == 'Hips'), joints[0] if joints else None)
        if hips and self.parts:                               # the game also takes more than 10 cm in a frame for a cut
            v = self.local(hips)[:, :3, 3]; carry[1:] |= len(v) > 1 and np.linalg.norm(np.diff(v, axis=0), axis=1) > 10
        again = None
        for i in range(S.frames):
            if i in start: again = start[i]
            if carry[i]: mode[i] = 4
            if still[i]: mode[i] = 2
            elif again is not None: mode[i], warm[i], again = mode[i] | 1, max(again, 0 if i else rof_cloth.SETTLE), None      # what stands still starts again afterwards
        p, R = S.world(self.who); M = np.tile(np.eye(4), (S.frames, 1, 1)); M[:, :3, :3] = R; M[:, :3, 3] = p
        self.cloth = rof_cloth.simulate(self.F, self.nodes, self.local, M, S.frames, mode, warm, S.blow); self.loose = loose; self.chains = {}
    def local(self, node):
        """The node's matrix relative to its parent at every frame, in the game's axes"""
        if node['index'] in self.loose:
            if self.cloth is None: self.simulate()
            return self.cloth[node['index']]
        if node['name'] in self.fixed: return self.fixed[node['name']]
        M = np.tile(np.asarray(node['local'], float), (self.n, 1, 1))
        for i, j, t, back, K, _ in self.parts:
            T = K.get(node['name'])
            if T: M[i:j] = local_matrices(self.F, node, T, t[:1]) if all(map(still, T)) else local_matrices(self.F, node, T, t)[back]
        if node['name'] == 'Hips':
            for i, j in self.held: M[i:j, 0, 3] = M[i:j, 2, 3] = 0             # the height stays
        return M
    def chain(self, name):
        """The place of a bone in the model at every frame, or None"""
        if name in self.chains: return self.chains[name]
        i = next((i for i, n in enumerate(self.nodes) if n['name'] == name), None)
        if i is None: return None
        M = np.eye(4)[None]
        while i is not None: M = self.local(self.nodes[i]) @ M; i = self.nodes[i]['parent']
        self.chains[name] = M; return M
    def weights(self, shapes):
        v = np.tile(np.array([x[2] for x in shapes], float), (self.n, 1)); hit = False
        for i, j, t, back, _, W in self.parts:
            for k, x in enumerate(shapes):
                if x[:2] in W: v[i:j, k] = W[x[:2]].sample(t)[back, 0]; hit = True
        return v if hit else None

def winds(S, built):
    """built: {object: step that makes a wind without a map}. What moves cloth and hair in the scene, for rof_cloth: the winds of the map and of the other models, and those that the script makes"""
    blow = []; n = S.frames; names = {w: x.partition(' ') for w, x in S.names.items() if x.startswith('wind')}
    def script(w, v):
        """The strength that the script gives to the wind w, over the values v"""
        g = sorted(S.gusts.get(w, ()), key=lambda a: a.start)
        for a in g:
            i = max(0, math.ceil(a.start)); j = min(n, max(i, math.floor(a.start + a.length)) + 1); k = GUST[a.op]
            if i >= n: continue
            f = np.arange(i, j); c = S.progress(a, 2, np.clip((f - a.start) / a.length, 0, 1) if a.length > 0 else np.ones(len(f))); x, y = (S.number(q) for q in a.step.args[:2])
            v[k][i:j] = (1 - c) * (v[k][max(0, i - 1)] if x < 0 else x) + c * y        # below 0: from the present value
            if not kept[k]: v[k][j:] = v[k][j - 1]
    for w0, A in S.actors.items():
        for x in A.nodes:
            kind = rof_cloth.WINDS.get(x['flags'] & 0xFF00)
            if kind is None: continue
            v = [np.full(n, float(q)) for q in struct.unpack_from('<4f', A.F.b, x['off'] + 0x120)]; kept = [(x['name'], k) in A.tuned for k in range(4)]
            for k in range(4):
                if kind < 2 and k == 3 or kind == 0 and k == 2: v[k][:] = 0
                elif kept[k]: t = A.tuned[x['name'], k]; v[k] = np.where(np.isnan(t), v[k], t)
            for w, (_, _, nm) in names.items():
                if w0 == MAP and nm == x['name']: script(w, v)
            M = A.chain(x['name']); p, R = S.world(w0)
            if w0 != MAP: B = np.tile(np.eye(4), (n, 1, 1)); B[:, :3, :3] = R; B[:, :3, 3] = p; M = B @ M
            blow.append((kind, *v, M))
    for w, (_, _, nm) in names.items():
        if w not in built or w not in S.gusts and w not in S.actions: continue
        a = [S.number(q) if q.kind in 'ne' else 0 for q in built[w].args]; v = [np.full(n, float(a[k])) for k in (8, 10, 9, 11)]; kept = [False] * 4; script(w, v); p, R = S.world(w); M = np.tile(np.eye(4), (n, 1, 1)); M[:, :3, :3] = R; M[:, :3, 3] = p
        blow.append((int(a[1]), *v, M))
    return blow

class Held:
    """One value per frame in the form of an animation track"""
    def __init__(self, target, role, v): self.target = target; self.role = role; self.v = v
    def sample(self, t): return self.v[np.asarray(t, int)]

def add_map(S, files, number, hour):
    """Put the map into the scene: its own animations, and the parts and lights that the script moves."""
    mine = {k[2:]: v for k, v in files.items() if k[:2] == ('map', number)}; model = [v for k, v in mine.items() if k[0] == 'model']; n = S.frames
    if not model: return ['no map %08x' % number]
    try: F = Fsa(model[0]); M = Actor(S, F, [])
    except FsaError as e: return ['the map cannot be read: %s' % e]
    if not M.nodes: return ['the map is empty']
    say = []; by = {}
    for x in M.nodes: by.setdefault(x['name'], x)
    def animation(i):
        if ('animation', i) not in mine: return None
        try: return Faa(mine['animation', i])
        except FaaError as e: say.append('animation %08x of the map cannot be read: %s' % (i, e))
    A = animation(0x20000 + number)                           # lights: 2400 frames are the 24 hours of the game's clock
    if A: M.play(A, 0, n, np.full(n, min(hour * 100, A.duration)))
    orders = [a for w in S.actions for a in S.actions[w] if a.op in (MAP_ANIMATION, MAP_EXTRA) and w == MAP]; orders.sort(key=lambda a: a.start)
    def times(a, end, f):
        """The time in the animation at the frames f of a command"""
        v = [S.number(x) for x in a.step.args[:4]]; start = end if v[0] < 0 else min(v[0], end); stop = end if v[1] < 0 else min(v[1], end)
        t = np.clip(f - a.start, 0, max(a.length, 0)) * (v[2] if v[2] > 0 else 1); span = abs(stop - start)
        t = np.minimum(t, span) if v[3] else np.fmod(t, span) if span > 0 else 0 * t
        return start + t * (1 if stop >= start else -1)
    for i in (0x30000 + number, 0x10000 + number):            # these run by themselves, again and again
        A = animation(i)
        if not A: continue
        t = np.zeros(n); now = 0.; own = {}
        for a in orders if i >> 16 == 1 else ():
            if a.op == MAP_ANIMATION: f = np.arange(max(0, math.ceil(a.start)), min(n, math.ceil(a.start + a.length))); own.update(zip(f.tolist(), times(a, A.duration, f)))
        for f in range(n): now = own.get(f, now); t[f] = now; now = now + 1 if now + 1 <= A.duration else 0.
        M.play(A, 0, n, t)
    extra = [a for a in orders if a.op == MAP_EXTRA and a.step.args[8].value]
    for a, b in zip(extra, extra[1:] + [None]):
        i, j = max(0, math.ceil(a.start)), n if b is None else min(n, math.ceil(b.start)); A = animation(a.step.args[8].value & 0xFFFFFFFF)
        if A and i < j: M.play(A, i, j, times(a, A.duration, np.arange(i, j)))
        elif not A: say.append('no animation %08x of the map' % (a.step.args[8].value & 0xFFFFFFFF))
    S.actors[MAP] = M
    for w, nm in S.names.items():
        kind, _, nm = nm.partition(' ')
        if nm.startswith('part '): kind, nm = 'map part', nm[5:]
        if w not in S.actions or kind not in ('map part', 'light', 'wind') or nm not in by: continue
        x = by[nm]; S.nodes[w] = nm; S.place[w] = np.array(struct.unpack_from('<3f', F.b, x['off'] + 0x60)); S.turn[w] = np.array(struct.unpack_from('<4f', F.b, x['off'] + 0x70))
        moves = [a.op for a in S.actions[w]]
        if PATH in moves or POSTURE in moves:                 # the script moves the node relative to its parent
            p, q, _ = S.object(w); K = [Held(6, 9, q * (1, -1, -1, 1))] + ([Held(5, 4, p @ MIRROR[:3, :3])] if PATH in moves else [])
            M.fixed[nm] = local_matrices(F, x, K, np.arange(n))
    M.chains.clear()
    for w, nm in S.nodes.items():
        if S.link(w):                                         # attached to something: its place in the world is given
            p, R = S.world(w); x = by[nm]; W = np.tile(np.eye(4), (n, 1, 1)); W[:, :3, 3] = p; W[:, :3, :3] = R * np.linalg.norm(x['world'][:3, :3], axis=0)
            if x['parent'] is not None: W = np.linalg.inv(M.chain(M.nodes[x['parent']]['name'])) @ W
            M.fixed[nm] = W; M.chains.clear()
    return say

def add_actors(S, archive, use, language='en', number=None, hour=12., home=None, effects=True, music=True, script=None, subtitles=(), physics=True, wear={}):
    """Give the scene its models, its speech, its map (number) and its sound. home: the map whose background sound and music are used.
    script: the id of the script, which its texts have too. subtitles: their languages. use: {model id: file data}; wear: from rof_wear.fetch. Returns lines for the user."""
    import rof_pack
    ids = {w: int(S.names[w][6:], 16) for w in S.objects() if S.names.get(w, '').startswith('model ')}
    plays = {w: [(a, a.step.args[12].value & 0xFFFFFFFF) for a in S.actions[w] if a.op == ANIMATION] for w in ids}; say = []
    for w in ids:                                             # a bone of an object without actions of its own
        for x in S.link(w):
            t = (x[2].args[0].kind, x[2].args[0].value)
            if t not in ids and S.names.get(t, '').startswith('model '): S.notes.append('%s is attached to %s, which does nothing in this scene' % (S.name(w), S.name(t)))
    mixer = rof_mix.Mixer(S, archive, number if home is None else home, hour, effects, music, language != 'none'); sounds, shoes = mixer.needs()
    files = rof_pack.fetch(archive, set(ids.values()) - set(use) - set(wear), {k for v in plays.values() for _, k in v},
        {x.args[3].value & 0xFFFFFFFF for x in S.lines} if language != 'none' else (), () if number is None else (number,), sounds, shoes, language != 'ja', {script + text_file(l) for l in subtitles} if S.said and script is not None else ())
    if number is not None: say += add_map(S, files, number, hour)
    parsed = {}
    def parse(key, kind, data):
        if key not in parsed:
            try: parsed[key] = kind(data)
            except (FsaError, FaaError) as e: parsed[key] = None; say.append('%s %08x cannot be read: %s' % (*key, e))
        return parsed[key]
    for w, m in ids.items():
        data = use.get(m) or (wear[m].model if m in wear else files.get(('model', m)))
        if data is None: say.append('%s: no model with this id' % S.name(w)); continue
        F = parse(('model', m), Fsa, data)
        if F is None: continue
        if m in wear and m not in use and id(F) not in S.dressed:
            d = wear[m]; S.dressed[id(F)] = dict(textures=[Fsa(b) for b in d.textures], things=[(n, Fsa(b)) for n, b in d.things], costume=d.outfit == 2)
            say.append('%s in the %s outfit: %s' % (S.name(w), OUTFITS[d.outfit], ', '.join(d.names)))
        L = []
        for a, k in plays[w]:
            if ('animation', k) not in files: say.append('%s: no animation %08x' % (S.name(w), k)); continue
            A = parse(('animation', k), Faa, files['animation', k])
            if A is not None: L.append((a, A))
        S.actors[w] = Actor(S, F, L)
    if physics:                                               # the winds first: they do not hang on cloth
        notes = len(S.notes); S.blow = winds(S, S.built); S.known.clear(); del S.notes[notes:]
        for w, A in S.actors.items(): A.chains.clear(); A.physics(S, w)
    need = {}
    for A in {id(A.F): A for A in S.actors.values()}.values():
        have = dict(textures(A.F))
        for f in S.dressed.get(id(A.F), {}).get('textures', ()): have.update(textures(f))
        for keys in materials(A.F).values(): need.update((k, 1) for k in keys if k and k not in have)
    S.extra = costumes(archive, set(need)) if need else []
    if language != 'none' and S.lines: say += add_speech(S, archive, files, language)
    if S.said and subtitles: say += add_subtitles(S, files, script, subtitles, language != 'ja')
    S.clips = mixer.clips(files); return say + mixer.say

def add_speech(S, archive, files, language):
    """Fill S.speech ({object: [(start frame, Voice, silence before, silence after)]}) and S.sound ([(start frame, samples, rate)])."""
    import rof_pack
    say = []; table = []; second = int(language == 'en'); unseen = 0
    def save(path, typ, head, e):
        if path == FACES[1]: table.append(bytes(rof_pack.Z.decompress(e) if e[:3] == b'SLZ' else e))
    for _, e in rof_pack.parts(rof_pack.read_entry(archive, FACES[0])): rof_pack.search(e, None, '', [], save)
    if not table: say.append('the table of expressions is missing')
    for x in S.lines:
        v = [S.number(a) for a in x.args[8:25]]; k = x.args[3].value & 0xFFFFFFFF; who = (x.args[1].kind, x.args[1].value)
        # the second language can have a delay of its own; below 0 there is no sound
        delay = v[16] if second and v[16] >= -1 else v[4]; data = files.get(('voice', k, second))
        if delay < 0: continue
        if data is None and ('voice', k, 0) in files: data = files['voice', k, 0]; say.append('voice %08x exists in one language only' % k)
        if data is None: say.append('no voice %08x' % k); continue
        try: V = rof_voice.Voice(data); s = rof_audio.Sound(data); pcm = s.pcm()
        except (rof_voice.VoiceError, rof_audio.AudioError) as e: say.append('voice %08x cannot be read: %s' % (k, e)); continue
        V.expression = (rof_voice.expression(table[0], k) if table else None) or (0, 0.); start = v[2] + delay; S.sound.append((start, pcm, s.rate))
        if who in S.actors: S.speech.setdefault(who, []).append((start, V, v[10 + second], v[12 + second]))
        else: unseen += 1
    if unseen: say.append('%d of %d spoken lines have no speaker in the script: sound only' % (unseen, len(S.lines)))
    return say

def text_file(language):
    """What to add to the id of a script for the id of its text in this language. Six languages share one file."""
    return max(0, rof_text.LANGS.index(language) - 5) << 20

def add_subtitles(S, files, script, languages, english, read=None):
    """Fill S.subtitles ({language: [(start frame, end frame, text)]}). english: the voices are English, which moves some subtitles.
    read: a dictionary that lets the other scenes of a script share its texts."""
    if script is None: return ['no subtitles: the name of the script file does not tell its id']
    say = []; read = {} if read is None else read; glyphs = None
    for l in languages:
        i = script + text_file(l)
        if i not in read:
            read[i] = None; glyphs = glyphs or rof_text.load_glyphs()
            try: read[i] = rof_text.Text(files['text', i], glyphs) if ('text', i) in files else None
            except rof_text.TextError as e: say.append('text %08x cannot be read: %s' % (i, e)); continue
            if read[i] is None: say.append('no text %08x' % i)
        if read[i] is None: continue
        T = read[i]; known = dict(T.messages); out = []; lost = 0
        for x in S.said:
            v = {k: S.number(x.args[k]) for k in (8, 10, 11, 22, 23)}; length, delay = v[8], v[11]
            if english: length = v[22] if v[22] > 0 else length; delay = v[23] if v[23] >= -1 else min(delay, 0)
            if not 0 <= delay < length: continue              # a line without subtitle
            m = S.f.lists[x.args[0].value][rof_text.LANGS.index(l) % 6].value
            if m not in known: lost += 1; continue
            text = '\n'.join(t.strip() for t in T.string(known[m]).split('\n') if t.strip())
            if text: out.append((v[10] + delay, v[10] + length, text))
        if lost: say.append('%s: %d subtitles are not in the text file' % (l, lost))
        bad = sum(t.count('\ufffd') for _, _, t in out)
        if bad: say.append('%s: %d unknown characters in the subtitles' % (l, bad))
        S.subtitles[l] = sorted(out, key=lambda t: t[:2])
    return say

def script_subtitles(job):
    """All subtitles of a script: [(number of the scene, language, start in seconds, text)]. job: (id, data of the script, its texts for add_subtitles)"""
    script, b, files = job; out = []; read = {}
    for n, S in enumerate(scenes(Script(b)), 1):
        add_subtitles(S, files, script, rof_text.LANGS, True, read)
        out += [(n, l, round(a / 60, 2), t) for l, L in S.subtitles.items() for a, _, t in L]
    return out

def write_srt(lines, out, fps):
    def clock(t): ms = max(0, round(t / fps * 1000)); return '%02d:%02d:%02d,%03d' % (ms // 3600000, ms // 60000 % 60, ms // 1000 % 60, ms % 1000)
    with open(out, 'x', encoding='utf-8', newline='\n') as f:
        for i, (a, b, t) in enumerate(lines, 1): f.write('%d\n%s --> %s\n%s\n\n' % (i, clock(a), clock(b), t))

def write_wav(S, out, fps, tracks=False):
    """The sound of the scene, 16 bit stereo, as long as the scene or its last spoken line. tracks: one file each for speech, effects
    and music, at the same volume as in the mix. Returns [(file, seconds)] and by how many dB everything was turned down to fit."""
    rate = 48000; at = [round(t / fps * rate) for t, _, _ in S.sound]
    if any(r != rate for _, _, r in S.sound): raise SceneError('voices with an unknown sample rate')
    n = max([round((S.frames - 1) / fps * rate)] + [i + len(p) for i, (_, p, _) in zip(at, S.sound)])
    group = dict(voice='speech', music='music'); kinds = {group.get(c.kind, 'effects') for c in S.clips}
    bus = {k: np.zeros((n, 2), np.float32) for k, used in (('speech', S.sound or 'speech' in kinds), ('effects', 'effects' in kinds), ('music', 'music' in kinds)) if used}
    for i, (_, p, _) in zip(at, S.sound): bus['speech'][max(i, 0):max(i, 0) + len(p)] += rof_mix.two(p.mean(1, keepdims=True))
    for c in S.clips: rof_mix.render(c, bus[group.get(c.kind, 'effects')], rate, fps)
    mix = sum(bus.values()); peak = max(float(np.abs(v).max(initial=0)) for v in [mix, *(bus.values() if tracks else ())]); down = min(1, 32767 / peak) if peak else 1
    base = os.path.splitext(out)[0]; made = []
    for name, v in [('%s_%s.wav' % (base, k), v) for k, v in bus.items()] if tracks else [(out, mix)]:
        rof_audio.save(name, np.rint(v * down).astype('<i2'), rate); made.append((name, n / rate))
    return made, -20 * math.log10(down)

def costumes(archive, keys):
    """Texture files from the entry with the heroes' clothes that hold these keys. Clothes come in several colours; the first is taken."""
    import rof_pack
    found = []; left = set(keys)
    def save(path, typ, head, e):
        if left and rof_pack.kind_of(typ, head) == 'texture':
            F = Fsa(bytes(rof_pack.Z.decompress(e) if e[:3] == b'SLZ' else e)); hit = left & set(textures(F))
            if hit: found.append(F); left.difference_update(hit)
    try:
        for _, e in rof_pack.parts(rof_pack.read_entry(archive, COSTUMES)):
            if not left: break
            rof_pack.search(e, None, '', [], save)
    except (ValueError, FsaError) as e: print('  entry %d cannot be read: %s' % (COSTUMES, e), file=sys.stderr)
    return found

def scenes(script):
    r = []; first = None; made = created(script)
    for i, s in enumerate(script.steps):
        if s.op == BEGIN: first = i
        elif s.op == END and first is not None: r.append(Scene(script, first, i, made)); first = None
    return r

# ---- output ----------------------------------------------------------------
def thin(v):
    """Numbers of the samples to keep: all but those inside a stretch where nothing moves."""
    v = v.reshape(len(v), -1); same = (np.abs(np.diff(v, axis=0)) <= 1e-6 * (1 + np.abs(v[1:]))).all(1); keep = np.ones(len(v), bool)
    keep[1:-1] = ~(same[:-1] & same[1:]); return np.arange(1) if same.all() else np.flatnonzero(keep)

def reduce(v, tolerance):
    """Numbers of the samples to keep so that straight lines between them stay within the tolerance."""
    n = len(v); k = np.unique(np.r_[np.arange(0, n, 32), n - 1]); x = np.arange(n)
    if (np.abs(v - v[0]) <= tolerance / 10).all(): return k[:1]
    while True:
        i = np.searchsorted(k, x, 'right') - 1; i = np.minimum(i, len(k) - 2); u = ((x - k[i]) / (k[i + 1] - k[i]))[:, None]
        bad = np.unique(i[(np.abs(v[k[i]] * (1 - u) + v[k[i + 1]] * u - v) > tolerance).any(1)]); bad = bad[k[bad + 1] - k[bad] > 1]
        if not len(bad): return k
        k = np.unique(np.r_[k, (k[bad] + k[bad + 1]) // 2])

def yfov(degrees): return 2 * math.atan(math.tan(math.radians(degrees) / 2) * 9 / 16)

def write_glb(S, out, fps=60., relief=False, shine=False):
    """relief: with normal maps; shine: with highlights. Returns [(name, frames with keys)] and the names of missing textures."""
    G = Glb(); G.relief = relief; G.shine = shine; J = G.j; J['asset']['generator'] = 'rof_scene.py'; J['cameras'] = []; anim = dict(name='scene %d' % S.id, samplers=[], channels=[]); info = []; clock = {}
    J['materials'] = [dict(name=n, pbrMetallicRoughness=dict(baseColorFactor=c, metallicFactor=0), doubleSided=True) for n, c in (('object', [.9, .5, .1, 1]), ('path', [.1, .6, .9, 1]))]
    def mesh(name, points, index, mode, material):
        J['meshes'].append(dict(name=name, primitives=[dict(attributes=dict(POSITION=G.array(points, 'VEC3', target=34962, bounds=True)),
            indices=G.array(index, 'SCALAR', '<u4', 34963), mode=mode, material=material)])); return len(J['meshes']) - 1
    def node(d): J['nodes'].append(d); J['scenes'][0]['nodes'].append(len(J['nodes']) - 1); return len(J['nodes']) - 1
    def animate(i, path, v, k=None, step=False):
        k = thin(v) if k is None else k
        if len(k) < 2: return 0
        if k.tobytes() not in clock: clock[k.tobytes()] = G.array(k / fps, 'SCALAR', bounds=True)
        anim['samplers'].append(dict(input=clock[k.tobytes()], output=G.array(v[k].reshape(-1) if path == 'weights' else v[k], dict(rotation='VEC4', weights='SCALAR').get(path, 'VEC3')), interpolation='STEP' if step else 'LINEAR'))
        anim['channels'].append(dict(sampler=len(anim['samplers']) - 1, target=dict(node=i, path=path))); return len(k)
    def moving(name, p, q, **more):
        i = node(dict(name=name, translation=p[0].tolist(), rotation=q[0].tolist(), **more)); return max(animate(i, 'translation', p), animate(i, 'rotation', q))
    def line(name, p, breaks):
        """The path, without the jumps between two actions"""
        go = np.linalg.norm(np.diff(p, axis=0), axis=1) > 1e-4; go[[b - 1 for b in breaks if 0 < b <= len(go)]] = False; a = np.flatnonzero(go)
        if len(a): node(dict(name=name + ' path', mesh=mesh(name + ' path', p, np.stack([a, a + 1], 1).ravel(), 1, 1)))
    def camera(name, p, R, view):
        M = np.tile(np.eye(4), (len(p), 1, 1)); M[:, :3, :3] = R; k = thin(view)
        J['cameras'].append(dict(name=name, type='perspective', perspective=dict(aspectRatio=16 / 9, yfov=yfov(view[0]), znear=1, zfar=100000)))
        extra = dict(view_frames=k.tolist(), view_degrees=[round(float(x), 4) for x in view[k]])
        info.append((name, moving(name, p, _trs(M)[1], camera=len(J['cameras']) - 1, extras=extra)))
    cams = S.cameras(); starts = lambda w: [math.ceil(a.start) for a in S.actions[w] if a.op in (PATH, CAMERA_PATH, MB_MOVE)]
    if cams:
        C = {w[1]: S.camera(w) for w in cams}; on = S.shown(cams); on = np.where(np.isin(on, list(C)), on, cams[0][1])
        camera('camera on screen', *(sum(np.where((on == c).reshape((-1,) + (1,) * (C[c][i].ndim - 1)), C[c][i], 0) for c in C) for i in range(3)))
        for w in cams: camera(S.name(w), *C[w[1]][:3]); line(S.name(w), C[w[1]][0], starts(w))
    def act(i, w, see={}):
        """The model of an object below its node, with all its movement. see: {node name: 1 or 0 per frame}"""
        A = S.actors[w]; d = S.dressed.get(id(A.F)); moved = 0
        B = dress(G, A.F, d['textures'] + S.extra, d['things'], d['costume'], i, copies) if d else add_model(G, A.F, S.extra, i, copies)
        for j, n in enumerate(A.nodes):
            hide = see.get(n['name'])
            if hide is not None and hide.min() == 1: hide = None
            if not A.moves(n) and hide is None: continue
            L = A.local(n); L = L[:1] if (L == L[0]).all() else L
            for path, v in zip(('translation', 'rotation', 'scale'), _trs(MIRROR @ L @ MIRROR)):
                k = reduce(v, dict(translation=.01, rotation=2e-4, scale=1e-4)[path]); step = False
                if path == 'scale' and hide is not None:      # hidden is size 0; without other changes of size there are no steps between
                    step = len(k) < 2; v = v * hide[:, None]; k = np.flatnonzero(np.r_[True, np.diff(hide) != 0]) if step else np.arange(len(v))
                J['nodes'][B.base + j][path] = v[0].tolist(); moved |= animate(B.base + j, path, v, k, step) > 0
        W = rof_voice.speak(S.speech[w], S.frames) if w in S.speech else {}; hit = False
        for j, shapes in B.morphed:
            v = A.weights(shapes); last = {x[4]: c for c, x in enumerate(shapes) if x[0] == 'blend' and x[4] in W}   # a number used twice: the last one
            if last and v is None: v = np.tile(np.array([x[2] for x in shapes], float), (S.frames, 1))
            for number, c in last.items(): v[:, c] = W[number]; hit = True
            if v is not None:
                J['nodes'][j]['weights'] = v[0].tolist(); moved |= animate(j, 'weights', v, reduce(v, .002)) > 0
        if W and not hit: S.notes.append('%s speaks but its model has no mouth shapes' % S.name(w))
        lost.update(B.missing); return moved
    arrow = None; copies = {}; lost = set()
    solid = set()                                             # nodes of the map that have a shape or carry one
    if MAP in S.actors:
        A = S.actors[MAP]; i = node(dict(name='map'))
        for x in A.nodes:
            if x['geometry']:
                while x is not None: solid.add(x['name']); x = A.nodes[x['parent']] if x['parent'] is not None else None
        see = {x['name']: np.zeros(S.frames) for x in A.nodes if x['name'].startswith('MAPEXIT')}   # signs for the player, which the game itself turns on
        see.update({nm: S.visible(w) for w, nm in S.nodes.items() if nm in solid}); info.append(('map', int(act(i, MAP, see))))
        if MAP in S.actions and S.visible(MAP).min() < 1:
            v = np.repeat(S.visible(MAP)[:, None], 3, 1); J['nodes'][i]['scale'] = v[0].tolist(); animate(i, 'scale', v, np.flatnonzero(np.r_[True, np.diff(v[:, 0]) != 0]), True)
    for w in S.objects():
        if S.nodes.get(w) in solid: info.append((S.name(w), S.frames)); line(S.name(w), S.world(w)[0] @ MIRROR[:3, :3], starts(w)); continue
        known = S.object(w)[2] or bool(S.link(w)); p, R = S.world(w); M = np.tile(np.eye(4), (len(p), 1, 1)); M[:, :3, 3] = p; M[:, :3, :3] = R; p, q, _ = _trs(MIRROR @ M @ MIRROR); more = {}
        if w not in S.actors:
            if arrow is None:
                arrow = mesh('object', np.array([(0, 0, 30), (6, 0, 0), (0, 6, 0), (-6, 0, 0), (0, -6, 0), (0, 0, -6)], float), [0, 1, 2, 0, 2, 3, 0, 3, 4, 0, 4, 1, 5, 2, 1, 5, 3, 2, 5, 4, 3, 5, 1, 4], 4, 0)
            more = dict(mesh=arrow)
        i = len(J['nodes']); k = moving(S.name(w), p, q, extras=dict(position_known=known), **more); see = np.repeat(S.visible(w)[:, None], 3, 1)
        if see.min() < 1:
            J['nodes'][i]['scale'] = see[0].tolist(); change = np.flatnonzero(np.r_[True, np.diff(see[:, 0]) != 0]); k = max(k, animate(i, 'scale', see, change, True))
        if w in S.actors:
            try: k = max(k, act(i, w))
            except FsaError as e: raise SceneError('%s: %s' % (S.name(w), e))
        info.append((S.name(w), k)); line(S.name(w), p, starts(w))
    if not info: raise SceneError('this scene has no camera or object paths')
    if anim['channels']: J['animations'] = [anim]
    G.save(out); return info, sorted(lost)

ERRORS = (SceneError, rof_wear.WearError, ScriptError, rof_cloth.ClothError, rof_voice.VoiceError, rof_audio.AudioError, FaaError, FsaError)
def script_id(name):
    here = re.fullmatch(r'\d{4}_80000000_([0-9a-f]{8})\.bin', os.path.basename(name)); return int(here[1], 16) if here else None

def export(S, glb, home, a, use, langs):
    """Write one scene with its sound and subtitles. home: the id of the script; a: the options. Returns lines for the user."""
    r = []
    if os.path.exists(glb): raise SceneError('%s already exists' % glb)
    wav = os.path.splitext(glb)[0] + '.wav'
    for f in [wav[:-4] + '_%s.wav' % k for k in ('speech', 'effects', 'music')] if a.tracks else [wav] if a.models else []:
        if os.path.exists(f): raise SceneError('%s already exists' % f)
    srt = {l: wav[:-4] + ('.%s.srt' % l if len(langs) > 1 else '.srt') for l in langs}
    for f in srt.values() if a.models and S.said else []:
        if os.path.exists(f): raise SceneError('%s already exists' % f)
    number = None if a.map == 'none' else int(a.map, 16) if a.map else home
    if number is None and a.map is None and a.models: r.append('  the name of the script does not tell its map; --map ID adds it')
    say = add_actors(S, a.models, use, a.speech, number, a.hour, home if a.map in (None, 'none') else number, not a.no_effects, not a.no_music, home, langs, not a.no_physics, a.worn) if a.models else []
    for x in say: r.append('  ' + x)
    s = io.BytesIO(); info, lost = write_glb(S, s, a.fps, a.relief, a.shine)
    with open(glb, 'xb') as f: f.write(s.getvalue())         # never overwrites
    r.append('%s: %d frames, %.1f s' % (glb, S.frames, S.length / a.fps)); r.append('  %d cameras and objects, %d of them move' % (len(info), sum(k > 0 for _, k in info)))
    if S.sound or S.clips:
        made, down = write_wav(S, wav, a.fps, a.tracks); many = collections.Counter(c.kind for c in S.clips)
        for f, t in made: r.append('  %s: %.1f s of sound' % (f, t))
        r.append('  ' + ', '.join(['%d spoken lines' % (len(S.sound) + many['voice']), '%d effects' % many['effects'], '%d footsteps' % many['steps']] + list(dict.fromkeys(c.name for c in S.clips if c.kind in ('background', 'music')))))
        if down > .05: r.append('  the sound was turned down by %.1f dB, because it was too loud for a .wav' % down)
    for l, t in S.subtitles.items():
        if t: write_srt(t, srt[l], a.fps); r.append('  %s: %d subtitles' % (srt[l], len(t)))
        else: r.append('  no subtitles in this language: ' + l)
    if lost: r.append('  textures not in the models: ' + ', '.join(lost))
    return r + ['  ' + n for n in dict.fromkeys(S.notes)]

def all_scripts(archive):
    """[(id, data)] of the scripts in the archive"""
    import rof_pack
    r = {}
    with multiprocessing.Pool(min(4, os.cpu_count() or 1), rof_pack.quiet) as pool: found = pool.map(rof_pack.search_entry, rof_pack.all_entries(archive, True)[0], 4)
    for entry, files, _ in found:
        want = {p for p, typ, head, _ in files if rof_pack.kind_of(typ, head) == 'script'}
        def save(path, typ, head, e):
            i = script_id(path.split('/')[-1])
            if path in want and i is not None: r.setdefault(i, bytes(rof_pack.Z.decompress(e) if e[:3] == b'SLZ' else e))
        if want:
            for i, (_, e) in enumerate(rof_pack.parts(rof_pack.read_entry(archive, entry))): rof_pack.search(e, None, 'part%04d' % i if i else '', [], save)
    return sorted(r.items())

def export_job(job):
    """One scene of --all. The files get their place when all are complete, the .glb last. Returns (name, lines, error, stop)."""
    name, home, b, n, a, use, langs = job; work = None
    try:
        work = tempfile.mkdtemp(prefix='unfinished_', dir=a.all); say = export(scenes(Script(b))[n], os.path.join(work, name + '.glb'), home, a, use, langs)
        made = sorted(os.listdir(work), key=lambda f: f.endswith('.glb'))
        for f in made:
            if os.path.exists(os.path.join(a.all, f)): raise SceneError('%s already exists' % os.path.join(a.all, f))
        for f in made: os.rename(os.path.join(work, f), os.path.join(a.all, f))
        return name, [x.replace(work, a.all) for x in say], None, False
    except OSError as e: return name, [], str(e).replace(work or '\0', a.all), e.errno in (errno.ENOSPC, errno.EDQUOT)
    except (Exception, SystemExit) as e: return name, [], (str(e) if isinstance(e, (*ERRORS, SystemExit)) else '%s: %s' % (type(e).__name__, e)).replace(work or '\0', a.all), False
    finally:
        if work: shutil.rmtree(work, ignore_errors=True)

def export_all(a, use, langs):
    """--all. Returns 1 if something could not be written, else 0."""
    scripts = []; jobs = []; there = 0; wrong = []
    if a.files:
        for f in a.files:
            with open(f, 'rb') as h: scripts.append((script_id(f), '%08x' % script_id(f) if script_id(f) is not None else os.path.splitext(os.path.basename(f))[0], h.read()))
        names = collections.Counter(n for _, n, _ in scripts); twice = [n for n, k in names.items() if k > 1]
        if twice: raise SceneError('two of the scripts would write the same files: ' + ', '.join(twice))
    else: scripts = [(i, '%08x' % i, b) for i, b in all_scripts(a.models)]
    os.makedirs(a.all, exist_ok=True)
    for home, script, b in scripts:
        try: L = scenes(Script(b))
        except (ScriptError, SceneError) as e: wrong.append((script, str(e))); continue
        for n in range(len(L)):
            name = '%s_scene%02d' % (script, n + 1)
            if os.path.exists(os.path.join(a.all, name + '.glb')): there += 1
            else: jobs.append((name, home, b, n, a, use, langs))
    print('%d scenes in %d script%s%s' % (len(jobs) + there, len(scripts), 's' * (len(scripts) != 1), ', %d of them are there already' % there if there else ''), flush=True); done = 0; stop = None
    # not multiprocessing.Pool: its workers may not start processes of their own, which reading the archive does
    import rof_pack
    def ask(*_):                                              # Ctrl-C: the scenes in progress are completed
        nonlocal stop
        if stop is None: stop = 'Ctrl-C'; print('stopping when the scenes in progress are complete', file=sys.stderr, flush=True)
    before = signal.signal(signal.SIGINT, ask)
    try:
        with concurrent.futures.ProcessPoolExecutor(a.jobs, initializer=rof_pack.quiet) as pool:
            left = set(); wait = iter(jobs)
            while True:
                if not stop: left |= {pool.submit(export_job, j) for j in itertools.islice(wait, a.jobs - len(left))}   # no queue, so that a stop is quick
                if not left: break
                ready, left = concurrent.futures.wait(left, 1, concurrent.futures.FIRST_COMPLETED)
                for f in ready:
                    name, say, error, full = f.result(); done += 1
                    print('[%d/%d] %s' % (done, len(jobs), '\n'.join([name] + say) if error is None else '%s failed: %s' % (name, error)), flush=True)
                    if error is not None: wrong.append((name, error))
                    if full: stop = error
    except concurrent.futures.process.BrokenProcessPool: stop = 'a process was ended from outside, perhaps because the memory was full (--jobs with a smaller number needs less)'
    finally: signal.signal(signal.SIGINT, before)
    if stop and done < len(jobs): raise SceneError('stopped: %s. The same command goes on from here' % stop)
    print('%d scenes written to %s' % (len(jobs) - sum(n in {j[0] for j in jobs} for n, _ in wrong), a.all))
    if wrong: print('not written:'); print('\n'.join('  %s: %s' % w for w in wrong))
    return int(bool(wrong))

def main():
    p = argparse.ArgumentParser(usage=__doc__.split('usage: ')[1]); p.add_argument('files', nargs='*')
    p.add_argument('--scene', type=int); p.add_argument('--all', metavar='DIR'); p.add_argument('--jobs', type=int); p.add_argument('--glb'); p.add_argument('--models', metavar='ARCHIVE'); p.add_argument('--speech', choices=('en', 'ja', 'none'), default='en'); p.add_argument('--map', metavar='ID'); p.add_argument('--hour', type=float, default=12.); p.add_argument('--relief', action='store_true'); p.add_argument('--shine', action='store_true'); p.add_argument('--no-effects', action='store_true'); p.add_argument('--no-music', action='store_true'); p.add_argument('--tracks', action='store_true'); p.add_argument('--no-physics', action='store_true'); p.add_argument('--subtitles', nargs='+', metavar='LANG', choices=rof_text.LANGS + ('none',)); p.add_argument('--wear', metavar='ITEMS'); p.add_argument('--high', action='store_true'); p.add_argument('--use', metavar='ID=FILE', action='append', default=[]); p.add_argument('--fps', type=float, default=60.); a = p.parse_args()
    if not a.files and not (a.all and a.models): p.error('SCRIPT is missing' + (': only --all with --models works without it' if a.all else ''))
    if a.all and (a.glb or a.scene is not None): p.error('--all writes every scene: leave out --scene and --glb')
    if a.jobs is not None and (a.jobs < 1 or not a.all): p.error('--jobs needs --all and a number from 1')
    a.jobs = a.jobs or max(1, min(6, (os.cpu_count() or 1) // 2))
    if a.glb and a.scene is None: p.error('--glb needs --scene')
    if (a.models or a.use) and not a.glb and not a.all: p.error('--models needs --glb or --all')
    if (a.use or a.wear) and not a.models: p.error('--use and --wear need --models')
    use = {}
    for x in a.use:
        i, _, f = x.partition('=')
        try: i = int(i, 16)
        except ValueError: f = ''
        if not f: p.error('--use needs ID=FILE, for example 000001f8=model.bin')
        with open(f, 'rb') as h: use[i] = h.read()
    if a.scene is not None and len(a.files) > 1: p.error('--scene works on one script')
    if not 0 <= a.hour <= 24: p.error('--hour must be 0 to 24')
    if (a.map or a.hour != 12) and not a.models: p.error('--map and --hour need --models')
    if (a.no_effects or a.no_music or a.tracks or a.subtitles or a.no_physics) and not a.models: p.error('--no-effects, --no-music, --no-physics, --tracks and --subtitles need --models')
    if (a.relief or a.shine) and not a.models: p.error('--relief and --shine need --models')
    if a.subtitles and 'none' in a.subtitles and len(a.subtitles) > 1: p.error('--subtitles: none or languages, not both')
    langs = [] if a.subtitles == ['none'] else list(dict.fromkeys(a.subtitles or ['en']))
    if a.map is not None and a.map != 'none' and not re.fullmatch('[0-9a-fA-F]{1,8}', a.map): p.error('--map needs the hexadecimal id of a map, or none')
    if not 0 < a.fps < float('inf'): p.error('--fps must be above 0')
    if a.high and not a.wear: p.error('--high needs --wear')
    a.worn = rof_wear.fetch(a.models, rof_wear.parse(a.wear), a.high) if a.wear else {}
    if set(a.worn) & set(use): p.error('--use and --wear are for the same hero')
    if a.all: return export_all(a, use, langs)
    for name in a.files:
        with open(name, 'rb') as h: b = h.read()
        try: L = scenes(Script(b))
        except (ScriptError, SceneError) as e: raise SceneError('%s: %s' % (name, e))
        if a.scene is None:
            print('%s: %d scene%s' % (name, len(L), 's' * (len(L) != 1)))
            for i, s in enumerate(L, 1): print('  %2d  id %-5d %6g frames %7.1f s  %d cameras, %d objects' % (i, s.id, s.length, s.length / a.fps, len(s.cameras()), len(s.objects())))
            continue
        if not 1 <= a.scene <= len(L): raise SceneError('%s has %d scenes' % (name, len(L)))
        S = L[a.scene - 1]
        if a.glb:
            for x in export(S, a.glb, script_id(name), a, use, langs): print(x)
        else:
            print('scene %d: id %d, %g frames, %.1f s' % (a.scene, S.id, S.length, S.length / a.fps))
            for w in S.cameras(): print('  %-34s %d paths' % (S.name(w), sum(x.op in (CAMERA_PATH, MB_MOVE) for x in S.actions[w])))
            for w in S.objects():
                A = S.actions[w]; more = ['%d paths' % sum(x.op == PATH for x in A)] + (['position not in the script'] if not S.object(w)[2] else [])
                more += ['fixed to %s, bone %s' % (S.f.show(x.step.args[0]), S.f.show(x.step.args[1])) for x in A if x.op == LINK]
                more += ['animation %08x from frame %g' % (x.step.args[12].value & 0xFFFFFFFF, x.start) for x in A if x.op == ANIMATION]
                print('  %-34s %s' % (S.name(w), '; '.join(more)))
            for x in S.lines:
                who = (x.args[1].kind, x.args[1].value); print('  voice %08x from frame %s: %s' % (x.args[3].value & 0xFFFFFFFF, S.f.show(x.args[10]), S.name(who) if who[0] == 'h' else 'speaker not in the script'))
            for n in dict.fromkeys(S.notes): print('  ' + n)

if __name__ == '__main__':
    try: sys.exit(main())
    except KeyboardInterrupt: sys.exit('rof_scene: stopped')
    except (*ERRORS, OSError) as e: sys.exit('rof_scene: %s' % e)
    except BrokenPipeError: sys.stderr.close()
