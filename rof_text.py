#!/usr/bin/env python3
"""Read the text of Resonance of Fate: dialogue, menus, item names and credits, in nine languages.

usage: rof_text.py FILE.bin...                 print every message: number, language, text
       rof_text.py FILE.bin... --csv OUT.csv   write them as a table (UTF-8) that a spreadsheet can open
       ... --lang en ja                        only these languages: ja en fr de es it ko zh-Hans zh-Hant
       ... --codes                             also show the control codes, e.g. {88:0b}
FILE.bin is an unpacked text file (starts with " dcm") that rof_pack.py --unpack --extract writes, mostly of type
10000000. Keep the file names: they tell the language. Needs numpy, and rof_fsa.py and rof_glyphs.txt next to it.

The files hold no character codes, only pictures of the letters. rof_glyphs.txt says which character each picture
shows; it was made by comparing them with a font and by eye, so a rare character can be wrong. Unknown ones: \ufffd
"""
import argparse, csv, hashlib, os, re, struct, sys
sys.dont_write_bytecode = True
import numpy as np
import rof_fsa

class TextError(Exception): pass

# Characters 1-400 are in the font all files share (entry 20). The others are in the file's own font.
SHARED = ("0123456789-.'ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyzÁáÉéÍíÓóÚúÜüÑñÀÂËÈÊÎÏÔÙÛÇàâëèêîïôùû"
          'çŒœäÄöÖßìòÌÒ°ª\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00ǽ\x00\x00\x00\x00\x00\x00\x00\x00をぁぃぅぇぉゃゅょっゎあいうえおかきくけこさしすせそたちつてとなにぬねのはひふへほまみむめもやゆよらりるれろわんがぎぐげござじずぜぞ'
          'だぢづでどばびぶべぼぱぴぷぺぽヲァィゥェォャュョッーアイウエオカキクケコサシスセソタチツテトナニヌネノハヒフヘホマミムメモヤユヨラリルレロワンヴガギグゲゴザジズゼゾダヂヅデドバビブベボパピプペポヵヶヮ'
          ' \u3000､、｡。･・?？¿!！¡)）>＞]］}｝｣」』$%&,:;=|(（<＜[［{｛｢「『#@"*+±/^_`～…♪★●♥―—人出入何行日男女手上下０１２３４５６７８９아이우에오카키쿠케코가기구게고사시')
ARGS = {0x83: 4, 0x84: 1, 0x86: 4, 0x88: 1, 0x8a: 8, 0x8e: 4, 0x94: 2, 0x95: 2, 0x97: 4, 0x99: 1, 0xa1: 1}   # bytes after a control code
NEWLINE, NEW_BOX = 0x80, 0x81                                     # the text goes on in the next line / in a new text box
LANGS = ('ja', 'en', 'fr', 'de', 'es', 'it', 'ko', 'zh-Hans', 'zh-Hant')

def load_glyphs(name=os.path.join(os.path.dirname(os.path.abspath(__file__)), 'rof_glyphs.txt')):
    with open(name, encoding='utf-8') as f: return {l[:16]: l.rstrip('\n')[17:] for l in f if l[:1] != '#'}

def alpha(b, w, h):
    """The 4-bit alpha of a BC2 texture."""
    q = np.frombuffer(b, 'u1', w * h).reshape(h // 4, w // 4, 16)[:, :, :8]
    return np.stack([q & 15, q >> 4], 3).reshape(h // 4, w // 4, 4, 4).transpose(0, 2, 1, 3).reshape(h, w)

def pictures(b):
    """The pictures of a file's own font, as small arrays with values 0-15."""
    head = struct.unpack_from('<20I', b); n = head[9]
    if not n: return []
    T = rof_fsa.textures(rof_fsa.Fsa(b[head[8]:])); im = T[max(T)].images[0]      # the second texture is the plain one, the first the outline
    a = alpha(T[max(T)].pixels(im), im.width, im.height); r = []
    g = np.frombuffer(b, np.dtype([('size', '<i4', 2), ('page', '<u4'), ('uv', '<f4', 4)]), n, head[6])
    for u0, v0, u1, v1 in g['uv'].tolist():
        c, l = int(u0), int(v0); H, W = a.shape                                   # whole part: cell number; rest: position
        r.append(a[round((v0 - l) * H):round((v1 - l) * H), round((u0 - c) * W):round((u1 - c) * W)])
    return r

def key(p): return hashlib.md5(p.tobytes() + str(p.shape).encode()).hexdigest()[:16]

def parse(b, o, end):
    """One message -> list of character numbers and (control code, its bytes)."""
    r = []
    while True:
        if o >= end: raise TextError('a message does not end')
        c = b[o]
        if not c: return r
        if c < 128: r.append(c); o += 1; continue
        if o + 1 >= end: raise TextError('a message does not end')
        if b[o + 1] == 128: n = ARGS.get(c, 0); r.append((c, b[o + 2:o + 2 + n])); o += 2 + n
        else: r.append(c & 127 | b[o + 1] << 7); o += 2

class Text:
    def __init__(self, b, glyphs=None):
        if b[:4] != b' dcm': raise TextError('not a text file')
        try:
            h = struct.unpack_from('<20I', b); count, first = h[17], h[16]; self.unknown = 0
            local = [(glyphs or load_glyphs()).get(key(p), '\ufffd') for p in pictures(b)]
            table = np.frombuffer(b, '<u4', 2 * count, h[4]).reshape(-1, 2).tolist() if count else []
        except (struct.error, ValueError, IndexError, rof_fsa.FsaError): raise TextError('the file is damaged or cut short')
        self.chars = ([''] + list(SHARED) if first > 1 else [''])[:first] + local
        end = h[6] or h[1]; self.messages = [(i, parse(b, h[5] + o, min(end, len(b)))) for i, o in table]

    def string(self, m, codes=False):
        r = []
        for v in m:
            if type(v) is int: r.append(self.chars[v] if v < len(self.chars) else '\ufffd')
            elif v[0] == NEWLINE: r.append('\n')
            elif codes: r.append('{%02x%s}' % (v[0], ':' + v[1].hex() if v[1] else ''))
            elif v[0] == NEW_BOX: r.append('\n')
        return ''.join(r) if codes else ''.join(r).rstrip('\n')

WORDS = {'en': 'the you of and to is this with for be', 'fr': 'le les des vous est une du et dans pour', 'de': 'der die das und ist ihr nicht ein mit zu',
         'es': 'el los las una que del es por con para', 'it': 'il di che un per della non sono con una'}

def guess(text):
    """The language of a longer text, judged by its letters and most common words; '' if unclear."""
    n = lambda lo, hi: sum(lo <= c <= hi for c in text)
    kana, hangul, han = n('\u3041', '\u30fa'), n('\uac00', '\ud7a3'), n('\u4e00', '\u9fff')
    if max(kana, hangul, han) > len(text) / 50 or not text.isascii() and max(kana, hangul, han) > 20:
        if hangul >= max(kana, han): return 'ko'
        if kana * 8 > han: return 'ja'
        def only(x, y): return sum(bool(c.encode(x, 'ignore')) and not c.encode(y, 'ignore') for c in set(text) if c >= '\u4e00')
        return 'zh-Hans' if only('gb2312', 'big5') > only('big5', 'gb2312') else 'zh-Hant'
    words = re.findall(r"[^\W\d_]+", text.lower()); score = sorted((sum(w in v.split() for w in words), k) for k, v in WORDS.items())
    return score[-1][1] if score[-1][0] > max(4, 1.2 * score[-2][0]) else ''

def language(name, number, whole):
    """Files of type 10000000 keep 8 slots per line; the slot tells the language. Other files have one language each."""
    m = re.match(r'\d+_10000000_([0-9a-f]{8})\.', os.path.basename(name))
    if not m: return whole
    f = int(m[1], 16); part = f >> 20 & 15
    if part: return LANGS[part + 5] if part < 4 else ''
    slot = number % 8 - (0 if f >> 16 & 1 and number < 65536 else 1)   # low numbers in dialogue files start one slot earlier
    return LANGS[slot] if 0 <= slot < 6 else ''

def main():
    p = argparse.ArgumentParser(usage=__doc__.split('usage: ')[1]); p.add_argument('files', nargs='+')
    p.add_argument('--csv', metavar='OUT'); p.add_argument('--lang', nargs='+', choices=LANGS, metavar='LANG'); p.add_argument('--codes', action='store_true')
    a = p.parse_args(); glyphs = load_glyphs(); bad = total = strange = 0
    out = open(a.csv, 'x', encoding='utf-8-sig', newline='') if a.csv else None; w = csv.writer(out) if out else None
    if w: w.writerow(['file', 'number', 'language', 'text'])
    for n in a.files:
        try:
            with open(n, 'rb') as f: t = Text(f.read(), glyphs)
        except (TextError, OSError) as e: bad += 1; print('rof_text: %s: %s' % (n, e) if isinstance(e, TextError) else 'rof_text: %s' % e, file=sys.stderr); continue
        whole = guess(''.join(t.string(m) + ' ' for _, m in t.messages))
        for i, m in t.messages:
            s = t.string(m, a.codes); l = language(n, i, whole)
            if not s.strip() or s.strip() == 'blank' or a.lang and l not in a.lang: continue
            total += 1; strange += s.count('\ufffd')
            if w: w.writerow([n, i, l, s])
            else: print('%d\t%s\t%s' % (i, l, s.replace('\n', ' / ')))
    if out: out.close()
    print('%d messages%s' % (total, ', %d unknown characters' % strange if strange else ''), file=sys.stderr)
    return bad > 0

if __name__ == '__main__':
    try: sys.exit(main())
    except BrokenPipeError: sys.exit(1)
    except OSError as e: sys.exit('rof_text: %s' % e)
