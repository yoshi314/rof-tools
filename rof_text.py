#!/usr/bin/env python3
"""Read the text of Resonance of Fate: dialogue, menus, item names and credits, in nine languages.

usage: rof_text.py FILE.bin...                 print every message: number, language, text
       rof_text.py FILE.bin... --csv OUT.csv   write them as a table (UTF-8) that a spreadsheet can open
       rof_text.py --archive 0000.bin --all DIR read all text of the game from the archive and write a table for each
                                               language: DIR/en.csv, ja.csv... (other.csv: language not clear)
       ... --lang en ja                        only these languages: ja en fr de es it ko zh-Hans zh-Hant
       ... --codes                             also show the control codes, e.g. {88:0b}
FILE.bin is an unpacked text file (starts with " dcm") that rof_pack.py --unpack --extract writes, mostly of type
10000000. Keep the file names: they tell the language. Needs numpy, and rof_fsa.py and rof_glyphs.txt next to it.

The files hold no character codes, only pictures of the letters. rof_glyphs.txt says which character each picture
shows; it was made by comparing them with a font and by eye, so a rare character can be wrong. Unknown ones: \ufffd
"""
import argparse, csv, hashlib, multiprocessing, os, re, struct, sys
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
    if not m:                                                         # where the ids are 0 to 8, they are the languages in order; for texts too short to judge
        k = re.match(r'\d+_00180000_0000000([0-8])\.', os.path.basename(name)); return whole or (LANGS[int(k[1])] if k else '')
    f = int(m[1], 16); part = f >> 20 & 15
    if part: return LANGS[part + 5] if part < 4 else ''
    slot = number % 8 - (0 if f >> 16 & 1 and number < 65536 else 1)   # low numbers in dialogue files start one slot earlier
    return LANGS[slot] if 0 <= slot < 6 else ''

def rows(name, t, langs, codes):
    """[(number, language, text)] of a Text without empty messages"""
    whole = guess(''.join(t.string(m) + ' ' for _, m in t.messages)); r = []
    for i, m in t.messages:
        s = t.string(m, codes); l = language(name, i, whole)
        if s.strip() and s.strip() != 'blank' and not (langs and l not in langs): r.append((i, l, s))
    return r

def read_entry(job):
    """The text files of an entry: [(name, sum of the contents, rows or None, error)]"""
    import rof_pack
    (entry, file, off, size), langs, codes = job; r = []
    def save(path, typ, head, e):
        if rof_pack.kind_of(typ, head) != 'text': return
        name = '%05d/%s' % (entry, path if path != '.bin' else '%05d.bin' % entry); b = bytes(rof_pack.Z.decompress(e) if e[:3] == b'SLZ' else e)
        try: r.append((name, hashlib.md5(b).digest(), rows(name, Text(b, load_glyphs()), langs, codes), None))
        except TextError as x: r.append((name, None, None, str(x)))
    try:
        for i, (_, e) in enumerate(rof_pack.parts(rof_pack.map_file(file)[off:off + size])): rof_pack.search(e, None, 'part%04d' % i if i else '', [], save)
    except (ValueError, struct.error) as x: r.append(('entry %d' % entry, None, None, str(x)))
    return r

def read_all(archive, folder, langs, codes):
    """--all. The high-resolution entries have the same text and are left out, and so are copies of a file."""
    import rof_pack
    names = {l: os.path.join(folder, l + '.csv') for l in (langs or (*LANGS, 'other'))}; os.makedirs(folder, exist_ok=True)
    for f in names.values():
        if os.path.exists(f): raise TextError('%s already exists' % f)
    out = {}; w = {}; seen = set(); count = dict.fromkeys(names, 0); bad = files = strange = 0
    try:
        for l, f in names.items(): out[l] = open(f + '.part', 'w', encoding='utf-8-sig', newline=''); w[l] = csv.writer(out[l]); w[l].writerow(['file', 'number', 'text'])
        with multiprocessing.Pool(min(6, max(1, (os.cpu_count() or 1) // 2)), rof_pack.quiet) as pool:
            for found in pool.imap(read_entry, [(j, langs, codes) for j in rof_pack.all_entries(archive, True)[0]], 4):
                for name, md5, lines, error in found:
                    if error: bad += 1; print('rof_text: %s: %s' % (name, error), file=sys.stderr); continue
                    if md5 in seen: continue
                    seen.add(md5); files += 1
                    for i, l, s in lines: w[l or 'other'].writerow([name, i, s]); count[l or 'other'] += 1; strange += s.count('\ufffd')
        for f in out.values(): f.close()
        for f in names.values(): os.replace(f + '.part', f)
    finally:
        for l, f in out.items():
            f.close()
            if os.path.exists(names[l] + '.part'): os.remove(names[l] + '.part')
    print('%d different text files, written to %s: %s%s' % (files, folder, ', '.join('%d %s' % (n, l) for l, n in count.items()), '; %d unknown characters' % strange if strange else ''))
    return bad > 0

def main():
    p = argparse.ArgumentParser(usage=__doc__.split('usage: ')[1]); p.add_argument('files', nargs='*'); p.add_argument('--archive'); p.add_argument('--all', metavar='DIR')
    p.add_argument('--csv', metavar='OUT'); p.add_argument('--lang', nargs='+', choices=LANGS, metavar='LANG'); p.add_argument('--codes', action='store_true')
    a = p.parse_args()
    if bool(a.archive) != bool(a.all): p.error('--archive and --all belong together')
    if bool(a.files) == bool(a.all): p.error('give text files, or --archive and --all')
    if a.all and a.csv: p.error('--csv is for single files; --all writes its own')
    if a.all: return read_all(a.archive, a.all, a.lang, a.codes)
    glyphs = load_glyphs(); bad = total = strange = 0
    out = open(a.csv, 'x', encoding='utf-8-sig', newline='') if a.csv else None; w = csv.writer(out) if out else None
    if w: w.writerow(['file', 'number', 'language', 'text'])
    for n in a.files:
        try:
            with open(n, 'rb') as f: t = Text(f.read(), glyphs)
        except (TextError, OSError) as e: bad += 1; print('rof_text: %s: %s' % (n, e) if isinstance(e, TextError) else 'rof_text: %s' % e, file=sys.stderr); continue
        for i, l, s in rows(n, t, a.lang, a.codes):
            total += 1; strange += s.count('\ufffd')
            if w: w.writerow([n, i, l, s])
            else: print('%d\t%s\t%s' % (i, l, s.replace('\n', ' / ')))
    if out: out.close()
    print('%d messages%s' % (total, ', %d unknown characters' % strange if strange else ''), file=sys.stderr)
    return bad > 0

if __name__ == '__main__':
    try: sys.exit(main())
    except BrokenPipeError: sys.exit(1)
    except KeyboardInterrupt: sys.exit('rof_text: stopped')
    except (OSError, TextError) as e: sys.exit('rof_text: %s' % e)
