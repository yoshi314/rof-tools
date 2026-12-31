#!/usr/bin/env python3
"""Read Resonance of Fate voice files: which mouth shape is shown when, and the face that goes with the line.

usage: rof_voice.py VOICE.bin... [--table ENTRY20.bin]
VOICE.bin is an unpacked voice record (type 00600000 that starts with byte 86, from rof_pack.py --unpack --extract).
ENTRY20.bin is the file 0003_00020000_00000003/0062_00020000_0000003e.bin that rof_pack.py --unpack --extract makes
from archive entry 20; it says which expression a line has. The line's
number is taken from the file name rof_pack.py gives (NNNN_00600000_NUMBER.bin).
rof_faa.py --voice puts the same movement on a model.

Times are in 1/60 s. Mouth codes: low 12 bits = pose (POSES), bits 12-14 = weaker by n/8, bit 15 = the "big" shapes.
"""
import argparse, os, re, struct, sys
sys.dont_write_bytecode = True
import numpy as np

class VoiceError(Exception): pass

MOUTH = 'a i u e o n'.split()
SMALL, BIG = (4, 5, 6, 7, 8, 9), (14, 15, 16, 17, 18, 19)         # numbers of the shapes in a model
PAUSE, CLOSED = 81, 126                                           # poses
EXPRESSION = {1: ('anger', 24), 2: ('pain', 25), 3: ('joy', 26)}  # value in the table: (meaning, shape number)
# the game's table: strength of a,i,u,e,o,n in thousandths, one group per pose; the "big" shapes use the same but for BIG_POSES
POSES = """
- 500 1000 ,500 ,1000 ,,500 ,,1000 ,,,500 ,,,1000 ,,,,500 ,,,,1000 700 800 ,700 ,800 ,,300 ,,500 ,,100,300 ,,100,500
,,,,500 ,,,,800 600 500 ,1000 200,1000 ,200,700 ,100,900 ,100,,800 ,100,,900 ,,,,800 ,,,,700 700 680 ,800 ,820
,100,150 ,100,300 ,100,500 ,,100,600 ,,100,700 ,,,,800 ,,,,900 900 ,800 ,,800 ,120,,820 ,,,,900 800 750 700 ,800,100
,850,100 ,850,150 ,,950 ,100,950 ,150,950 ,,,850 ,,,900 ,100,,900 ,,,,900 ,,50,,900 ,,100,,900 860 ,820 ,100,910
,,,920 ,,,,960 1000,100 900,50 ,,960 ,,960,10 ,,,,960 ,100,,,960 920,110 ,940 ,,920 ,,,910 ,,,,980 980 980 ,,,,1000
,,,,,1000 ,,880 700 ,,100,300 - 1000 900,,,100 900,,100 1000,,,,200 850,,275,,150 800,,,,,600 800,500 ,,,,,1000
,100,,,,1000 150,400,,,,1000 250,600,,,,1000 ,,,1000 555,,500,120 320,120,,700 ,350,,,,1000 ,,275,800 ,,250,700 ,400
,1000 ,,,,400,1000 500,,250 ,400,,600,,1000 ,130,,,,1000 ,,,,,1000 ,,,,,400 ,,200,,1000 ,,,,1000 ,,260,,,1000
100,400,350,250,,1000 250,100,,,,100 250,100,,,,100 120,,,,,500 200,,,,,1000 ,,600 ,,1000 ,250,,,,1000 ,,475,,,1000
,135,200 ,230,,,,600 ,230,200,,,600 -
"""
BIG_POSES = {93: (0, 0, 0, 0, 0, 500), 102: (0, 10, 250, 700, 0, 0), 105: (0, 750, 0, 0, 400, 1000), 114: (0, 300, 450, 250, 0, 320), 115: (0, 380, 0, 0, 0, 100), 116: (0, 380, 0, 0, 0, 100)}

def _poses():
    s = np.zeros((127, 6))
    for i, w in enumerate(POSES.split()):
        for j, x in enumerate(w.split(',')): s[i, j] = int(x) / 1000 if x not in ('', '-') else 0
    b = s.copy()
    for i, w in BIG_POSES.items(): b[i] = np.array(w) / 1000
    return s, b
POSE, POSE_BIG = _poses()

def _towards(now, goal, up, high, step=1., slow=False):
    """One step of the game's blending: slow down, faster up, at a fixed speed while far away. slow: in a pause between words."""
    if slow: return now + min(1., step / (19.5 + 72.5 * (1 - abs(goal - now)))) * (goal - now)
    if now > goal: return now + min(1., step * .11765) * (goal - now)
    if goal - now > .61: return min(goal, now + step * high)
    return now + min(1., step * up) * (goal - now)

class Voice:
    def __init__(self, b, name=''):
        self.lines = []; o = 0
        while o + 20 <= len(b):                                   # chunks: tag, size
            tag, size = struct.unpack_from('<2I', b, o)
            if tag == 0x86: break
            if tag != 0x41414320 or size < 16: o = len(b); break
            o += size + -size % 16
        if o + 20 > len(b): raise VoiceError('there is no mouth movement in this file')
        n, = struct.unpack_from('<I', b, o + 16)
        if 20 + 6 * n > size or o + size > len(b): raise VoiceError('the file is damaged or cut short')
        self.lines = [struct.unpack_from('<3H', b, o + 20 + 6 * i) for i in range(n)]     # start, end, code
        if any((c & 0xFFF) >= len(POSE) for _, _, c in self.lines): raise VoiceError('unknown mouth pose')
        m = re.match(r'\d+_00600000_([0-9a-f]{8})', os.path.basename(name)); self.number = int(m[1], 16) if m else None
        self.duration = max((e for _, e, _ in self.lines), default=0); self.expression = (0, 0.)

    def code(self, t, before=0, after=0):
        """(mouth code, whether the mouth blends slowly). The game looks 3 units ahead. before, after: how long the same
        person is silent before and after this line. In a pause of up to 70 units the mouth keeps the shape of an n."""
        t = int(t + 3); hit = 0
        for s, e, c in self.lines:
            if s > t: break
            if e > t: hit = c; break
        if hit not in (0, CLOSED): return hit, False
        start, end = -max(before, 0), self.duration + max(after, 0)       # of the pause
        words = [x for x in self.lines if x[2] not in (0, CLOSED)]
        start = max([e for _, e, _ in words if e <= t], default=start); end = min([s for s, _, _ in words if s > t], default=end)
        closed = any(c == CLOSED and s < end and e > start and not s <= t < e for s, e, c in self.lines)
        return (PAUSE, False) if end - start <= 70 else (hit, end - start <= 260 and not closed)

    def weights(self, tail=60):
        """{shape number: strength every 1/60 s}, blended as the game does it."""
        return speak([(0, self, 0, 0)], self.duration + tail)

def speak(lines, n):
    """{shape number: strength in each of n units} of one person. lines: [(start, Voice, silence before, silence after)]. A line
    rules the mouth until the next one starts."""
    lines = sorted(lines, key=lambda x: x[0]); numbers = SMALL + BIG[:6]; now = [0.] * len(numbers); r = np.zeros((n, len(numbers))); k = -1; none = [0.] * 6; goals = {}
    faces = {EXPRESSION[v.expression[0]][1]: np.zeros(n) for _, v, _, _ in lines if v.expression[0]}
    for t in range(n):
        while k + 1 < len(lines) and lines[k + 1][0] <= t: k += 1
        if k < 0: continue
        start, V, before, after = lines[k]; c, slow = V.code(t - start, before, after); big = c >> 15
        if c not in goals:
            pose = ((POSE_BIG if big else POSE)[c & 0xFFF] * (8 - (c >> 12 & 7)) / 8).tolist(); goals[c] = none + pose if big else pose + none
        now = [_towards(a, g, .38462 if big else 1 / 3, .26 if big else .21, 1., slow) if a != g else a for a, g in zip(now, goals[c])]; r[t] = now
        for number, v in faces.items():
            goal = V.expression[1] if t - start < V.duration and V.expression[0] and EXPRESSION[V.expression[0]][1] == number else 0.
            v[t] = _towards(v[t - 1] if t else 0., goal, .3125, .19)
    return {**{k: r[:, i] for i, k in enumerate(numbers)}, **faces}

def expression(table, number):
    """(kind, strength) of a voice line from archive entry 20; None if the line is not in it."""
    key = struct.pack('<I', number); o = table.find(key)
    while o >= 0:
        for k in range(o // 68 + 1):                              # walk back to the first row: the count is just before it
            s = o - 68 * k
            if s < 4 or k and not struct.unpack_from('<I', table, s)[0]: break
            n, = struct.unpack_from('<I', table, s - 4)
            if k < n and 100 < n < 100000 and s + 68 * n <= len(table):
                rows = np.frombuffer(table, np.dtype([('id', '<u4'), ('x', 'V8'), ('eye', '<f4'), ('w', '<f4'), ('kind', 'u1'), ('y', 'V47')]), n, s)
                with np.errstate(invalid='ignore'):
                    if (rows['kind'] <= 3).all() and ((rows['w'] >= 0) & (rows['w'] <= 1)).all() and len(set(rows['id'].tolist())) == n:
                        return int(rows['kind'][k]), float(rows['w'][k])
        o = table.find(key, o + 1)
    return None

def read(name, table=None, number=None):
    with open(name, 'rb') as f: b = f.read()
    try: v = Voice(b, name)
    except VoiceError as e: raise VoiceError('%s: %s' % (name, e))
    if number is not None: v.number = number
    v.known = expression(table, v.number) if table and v.number is not None else None
    if v.known: v.expression = v.known
    return v

def main():
    p = argparse.ArgumentParser(usage=__doc__.split('usage: ')[1]); p.add_argument('files', nargs='+'); p.add_argument('--table')
    a = p.parse_args(); table = None
    if a.table:
        with open(a.table, 'rb') as f: table = f.read()
    for n in a.files:
        v = read(n, table); kind, w = v.expression
        what = '' if table is None else ', not in the table' if not v.known else ', no expression' if not kind else ', expression %s %.2f' % (EXPRESSION[kind][0], w)
        print('%s: %.2f s, %d mouth poses%s' % (n, v.duration / 60, len(v.lines), what))
        for s, e, c in v.lines:
            pose = (POSE_BIG if c >> 15 else POSE)[c & 0xFFF] * (8 - (c >> 12 & 7)) / 8
            print('  %7.3f - %7.3f  %s' % (s / 60, e / 60, ' '.join('%s%s %.2f' % ('big ' if c >> 15 else '', k, x) for k, x in zip(MOUTH, pose) if x) or 'closed'))

if __name__ == '__main__':
    try: main()
    except (VoiceError, OSError) as e: sys.exit('rof_voice: %s' % e)
    except BrokenPipeError: sys.stderr.close()
