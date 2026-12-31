#!/usr/bin/env python3
"""List, or split out, the contents of P@CK packages in the Resonance of Fate (PC) archive.

usage: rof_pack.py ARCHIVE --extract DIR [--type KIND...] [--normal-only] [--entries FIRST-LAST]
                                              unpack all files, or all files of these kinds
       rof_pack.py ARCHIVE ENTRY_ID [--unpack] [--extract DIR]
       rof_pack.py --file PACKAGE   [--unpack] [--extract DIR]
       rof_pack.py ARCHIVE --find KIND...     search the whole archive for files of these kinds
       rof_pack.py --identify PATH...         tell the kind of files that are already extracted, and which script reads them
       rof_pack.py --types                    explain the kinds of files
       ... --names models.csv                 with --extract, --find or --identify: also show what a model shows
Without ENTRY_ID, --extract always unpacks and writes DIR/ENTRY_ID/... for each entry. Files that are already there are kept, so
you can stop it and run it again to continue. --normal-only leaves out the high-resolution versions in 0001.bin.
--entries 52-61 extracts only the entries with these numbers.
With --unpack, SLZ data is decompressed and packages found inside it are opened too.
Without it, compressed records are written as stored (.slz). An entry that is one single file instead of a
package (some sounds) is written as DIR/ENTRY_ID.bin. Many entries have several parts, one after the other: the first is
written to DIR, the others to DIR/part0001, DIR/part0002... The archive is never modified.

--extract also writes DIR/files.csv: path, kind, size, scripts and name of every extracted file in DIR, those of earlier runs too.
The name (character, enemy, weapon or map) is only known for models, and needs --names with the models.csv that rof_tables.py writes.
Without --names, the names of an older files.csv are kept.
--identify prints the same for files and folders. Both go by the first bytes, then by the type number in the name.

KIND is a name from --types (model, text, ...), a tag (FSA), a type number (00240000), or all. Each line of the result
gives the entry, the kind, the size, and the name the file gets with: rof_pack.py ARCHIVE ENTRY --unpack --extract DIR
"""
import argparse, collections, csv, functools, mmap, multiprocessing, os, re, signal, struct, sys, time
sys.dont_write_bytecode = True
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import rof_list as R
import rof_slz as Z


# name, first four bytes (None: goes by the type number), usual type numbers, what it is, script that reads it
KINDS = [
    ('model', b' FSA', '00240000', '3D model with its textures', 'rof_fsa.py, rof_faa.py'),
    ('animation', b' FAA', '00280000', 'movement for a model', 'rof_faa.py'),
    ('texture', b' FIA', '001c0000', 'textures without a model', 'rof_fsa.py'),
    ('voice', b'\x86\0\0\0', '00600000', 'speech with mouth movement', 'rof_voice.py, rof_audio.py'),
    ('sound', b' CAA', '00600000, 00000001...', 'sound effect or music', 'rof_audio.py'),
    ('text', b' dcm', '10000000, 00180000', 'dialogue, menus, names, with a font', 'rof_text.py'),
    ('collision', b' FCA', '002c0000', 'invisible collision shapes', 'rof_fca.py'),
    ('physics', None, '00380000', 'solid bodies and joints (ragdoll)', 'rof_physics.py'),
    ('image', b'\x89PNG', '00020000', 'ordinary PNG picture', 'any image viewer'),
    ('data', None, '00020000', 'tables of numbers, various layouts', 'rof_tables.py (only entry 20)'),
    ('script', b'SNC-', '80000000', 'program that runs an event, cutscene or map', 'rof_script.py, rof_scene.py'),
    ('sprites', b' DTA', '00200000', 'where each small picture lies in a texture', ''),
    ('flare', b'FLHC', '00340000', 'lens flare of a map', ''),
    ('shade', None, '00400000', 'dark edges drawn over the screen', ''),
    ('shaders', None, '', 'graphics card programs and their cache', ''),
    ('placeholder', b'Dumm', '', 'empty entry', ''),
    ('other', None, '', 'anything else', ''),
]
TAGS = {k[1]: k[0] for k in KINDS if k[1]}
TAGS.update({b'21hA': 'shaders', b'OSPA': 'shaders', b'\0\0\0\6': 'shaders'})  # single files, entries 2, 6 and 3


def kind_of(typ, head):
    """Name of a file's kind. The first bytes decide; the type number (None for a single file) only if they are unknown."""
    return TAGS.get(bytes(head[:4])) or {0x380000: 'physics', 0x20000: 'data', 0x400000: 'shade'}.get(typ, 'other')


def show_types():
    print('%-12s %-13s %-23s %-36s %s' % ('KIND', 'FIRST BYTES', 'USUAL TYPE NUMBER', 'WHAT IT IS', 'READ IT WITH'))
    for name, tag, typ, what, tool in KINDS:
        t = '' if tag is None else tag.decode().strip() if tag.strip().isalnum() or tag == b'SNC-' else tag.hex(' ')
        print('%-12s %-13s %-23s %-36s %s' % (name, t or '(varies)', typ or '-', what, tool or '-'))


def records(b):
    """Yield (index, type, id, flags, offset, size) for one package."""
    if b[:4] != b'P@CK':
        raise ValueError('not a P@CK package')
    ver, n = struct.unpack_from('<HH', b, 4)
    if ver != 3:
        raise ValueError(f'unsupported version {ver}')
    if n == 0:
        return
    if 8 + 16 * (n + 1) > len(b):
        raise ValueError('record table runs past the end')
    rec = [struct.unpack_from('<4I', b, 8 + 16 * i) for i in range(n + 1)]
    for i in range(n):
        off, typ, eid, flags = rec[i]
        end = rec[i + 1][0]
        if not off <= end <= len(b):
            raise ValueError(f'record {i} has a bad offset')
        yield i, typ, eid, flags, off, end - off


def parts(b):
    """Yield (offset, data) for every part of an entry. A part starts at a multiple of 2048 bytes; the space between two
    parts may hold leftovers, so the next start is searched for."""
    yield 0, b
    p = 0
    while True:
        h = b[p:p + 0x30]
        try:
            if h[:3] == b'SLZ':
                _, stored, _, off, _ = Z.header(h)
                p += off + stored
            elif h[:4] == b'P@CK':
                n = struct.unpack_from('<H', h, 6)[0]
                p += max(struct.unpack_from('<I', b, p + 8 + 16 * n)[0], 24 + 16 * n)
            else:
                return
        except (ValueError, struct.error):
            return                                                # damaged; reading this part reports it
        p += -p % R.SECTOR
        while p < len(b) and not (b[p:p + 6] == b'P@CK\3\0' or b[p:p + 3] == b'SLZ' and b[p + 3] < 4 and b[p + 4] == 0 and b[p + 6:p + 8] == b'\x26\0'):
            p += R.SECTOR
        if p >= len(b):
            return
        yield p, b[p:]


def slz_size(e):
    return struct.unpack_from('<Q', e, 0x10)[0] if e[:3] in (b'SLZ', b'SLE') else None


def peek(e):
    """The start of a file; of a compressed one only the first block is unpacked."""
    if e[:3] != b'SLZ':
        return bytes(e[:16])
    mode, stored, total, off, bs = Z.header(e)
    if mode == 0:
        return bytes(e[off:off + 16])
    if bs and total > bs:
        n = struct.unpack_from('<H', e, off)[0] or bs
        e = bytes(e[:8]) + struct.pack('<QQ', n + 2, bs) + bytes(e[0x18:off + 2 + n])
    return Z.decompress(e)[:16]


def label(typ, e):
    try:
        head = peek(e)
    except (ValueError, struct.error):
        return 'other'
    return 'package' if head[:4] == b'P@CK' else kind_of(typ, head)


def search(b, typ, path, found, save=None):
    """Collect (path, type, first bytes, unpacked size) of every file in b. save is called with the first three and the data."""
    head = peek(b)
    if head[:4] != b'P@CK':
        if save:
            save(path + '.bin', typ, head, b)
        found.append((path + '.bin', typ, head, slz_size(b) or len(b)))
        return
    if b[:3] == b'SLZ':
        b = memoryview(Z.decompress(b))
    for i, t, eid, _, off, size in records(b):
        search(b[off:off + size], t, '%s/%04d_%08x_%08x' % (path, i, t, eid) if path else '%04d_%08x_%08x' % (i, t, eid), found, save)


def map_file(path):
    with open(path, 'rb') as f:
        return memoryview(mmap.mmap(f.fileno(), 0, access=mmap.ACCESS_READ))


def search_entry(job):
    eid, path, off, size = job
    found = []
    try:
        for i, (_, e) in enumerate(parts(map_file(path)[off:off + size])):
            search(e, None, 'part%04d' % i if i else '', found)
    except (ValueError, struct.error) as x:
        return eid, found, str(x)
    return eid, found, ''


def locate(job):
    """Find files by id in one entry: [((kind, id), entry job, path)]. A model's file has its id + 0x10000. A voice line is there
    twice, first in Japanese, then in English: its keys are ('voice', id, 0 or 1).
    The files of a map have the keys ('map', id of the map, kind, own id), footsteps ('step', shoes, kind of step, floor)."""
    entry, models, animations, voices, maps, sounds, shoes, english, texts = job
    found, copies, steps = [], collections.Counter(), False
    for path, typ, head, _ in search_entry(entry)[1]:
        kind = kind_of(typ, head)
        name = path[:-4].split('/')[-1]
        own = int(name[-8:], 16) if len(name) == 22 else -1
        if kind == 'model' and own - 0x10000 in models:
            found.append((('model', own - 0x10000), entry, path))
        if kind == 'animation' and own in animations:
            found.append((('animation', own), entry, path))
        above = path.split('/')[-2:-1]
        if above and above[0][4:14] == '_40000000_' and int(above[0][14:], 16) in maps and kind in ('model', 'animation'):
            found.append((('map', int(above[0][14:], 16), kind, own), entry, path))
        if kind == 'voice' and (own in voices or own in sounds):
            found.append((('voice', own, copies[own]), entry, path))
            if own in sounds and copies[own] == int(english):
                found.append((('sound', own), entry, path))
            copies[own] += 1
        if kind == 'text' and own in texts and name[5:13] == '10000000':
            found.append((('text', own), entry, path))
        if kind == 'sound' and own in sounds and name[5:13] == '00600000':
            found.append((('sound', own), entry, path))
        if kind == 'sound' and own in shoes and name[5:13] in ('00000001', '00000002'):
            steps = True
    if steps:                                                 # the number of the floor is not in the path
        for i, (_, e) in enumerate(parts(map_file(entry[1])[entry[2]:entry[2] + entry[3]])):
            for path, typ, own, floor in footsteps(e, 'part%04d' % i if i else ''):
                if own in shoes: found.append((('step', own, typ, floor), entry, path))
    return found

def footsteps(b, path):
    """Yield (path, kind of step, shoes, floor) of the sounds of steps in b."""
    if b[:3] == b'SLZ': b = memoryview(Z.decompress(b))
    if b[:4] != b'P@CK': return
    for i, t, own, flags, off, size in records(b):
        name = '%s%04d_%08x_%08x' % (path and path + '/', i, t, own); e = b[off:off + size]
        if t in (1, 2) and peek(e)[:4] == b' CAA': yield name + '.bin', t, own, flags
        elif peek(e)[:4] == b'P@CK': yield from footsteps(e, name)


def fetch(archive, models, animations, voices=(), maps=(), sounds=(), shoes=(), english=True, texts=()):
    """{(kind, id): data} of these models, animations, voice lines, maps, sounds, footsteps and texts, from anywhere in the archive.
    A sound can be a voice line too; english: take the second of its two languages.
    Copies are alike, so the first will do."""
    where, home = {}, {}
    wanted = {('model', m) for m in models} | {('animation', a) for a in animations} | {('voice', v, i) for v in voices for i in (0, 1)} | {('map', m) for m in maps} | {('sound', i) for i in sounds} | {('step', c, k, 4) for c in shoes for k in (1, 2)} | {('text', i) for i in texts}
    with multiprocessing.Pool(min(4, os.cpu_count() or 1), quiet) as pool:
        for found in pool.imap(locate, [(j, set(models), set(animations), set(voices), set(maps), set(sounds), set(shoes), english, set(texts)) for j in all_entries(archive, True)[0]], 4):
            for key, entry, path in found:
                if key[0] == 'map':
                    if home.setdefault(key[:2], entry) == entry:   # all files of a map from the same entry
                        where.setdefault(key, (entry, path))
                elif key in wanted:                                # an entry can hold more copies
                    where.setdefault(key, (entry, path))
            if len(home) + sum(k[0] != 'map' for k in where) == len(wanted):
                break
    data, entries = {}, collections.defaultdict(dict)
    for key, (entry, path) in where.items():
        entries[entry].setdefault(path, []).append(key)
    for (_, file, off, size), paths in entries.items():
        def save(path, typ, head, e):
            if path in paths:
                b = bytes(Z.decompress(e) if e[:3] == b'SLZ' else e)
                data.update((key, b) for key in paths[path])
        for i, (_, e) in enumerate(parts(map_file(file)[off:off + size])):
            if any(p.startswith('part%04d' % i) if i else not p.startswith('part') for p in paths):
                search(e, None, 'part%04d' % i if i else '', [], save)
    return data


def matcher(wanted):
    """Turn KIND words into a test for (type, first bytes)."""
    names = [k[0] for k in KINDS]
    for w in wanted:
        if w not in names and w != 'all' and not (len(w) == 8 and all(c in '0123456789abcdefABCDEF' for c in w)) and len(w) > 4:
            sys.exit(f'error: unknown kind {w}; choose from: {" ".join(names)} all')
    want = {w for w in wanted if w in names or w == 'all'}
    numbers = {int(w, 16) for w in wanted if len(w) == 8 and w not in names}
    tags = {w for w in wanted if len(w) <= 4 and w not in names}
    return lambda typ, head: bool(want & {kind_of(typ, head), 'all'} or typ in numbers or head[:4].decode('latin-1').strip() in tags)


@functools.lru_cache(2)
def _index(path, size, changed):
    with open(path, 'rb') as f:
        return R.decrypt_index(f.read(R.INDEX_SIZE))


def index(archive):
    """The decrypted index. Decrypting takes a third of a second, so it is kept."""
    s = os.stat(archive)
    return _index(os.path.abspath(archive), s.st_size, s.st_mtime_ns)


def all_entries(archive, normal_only=False, only=None):
    """[(entry, file, offset, size)] of every entry that can be read, and {file name: entries that cannot}. only: a range of entries"""
    w = index(archive)
    d = os.path.dirname(os.path.abspath(archive))
    jobs, skipped = [], collections.Counter()
    for eid in range(1, R.RECORDS - 1):
        size, loc = w[3 * eid + 1], w[3 * eid + 2]
        if not loc or not size or normal_only and loc >> 28 or only and eid not in only:
            continue
        p = os.path.join(d, '%04d.bin' % (loc >> 28)) if loc >> 28 else archive
        off = (loc & 0xFFFFFFF) * R.SECTOR
        if not os.path.exists(p) or off + size > os.path.getsize(p):
            skipped[os.path.basename(p)] += 1
        else:
            jobs.append((eid, p, off, size))
    return jobs, skipped


def extract_entry(job):
    """Write the wanted files of one entry. Returns (entry, {kind: [files, bytes]}, files already there, placeholders, errors)."""
    (eid, path, off, size), out, wanted = job
    match = matcher(wanted or ['all'])
    done, errors, kept, empty = {}, [], 0, 0

    def save(name, typ, head, e):
        nonlocal kept, empty
        if not match(typ, head):
            return
        kind = kind_of(typ, head)
        if kind == 'placeholder' and not wanted:
            empty += 1
            return
        name = os.path.join(out, '%05d' % eid, name if name != '.bin' else '%05d.bin' % eid)
        length = slz_size(e) or len(e)
        if os.path.lexists(name):
            if os.path.isfile(name) and os.path.getsize(name) == length:
                kept += 1
            else:
                errors.append(f'{name} exists with another size and was kept')
            return
        if e[:3] == b'SLZ':
            e = Z.decompress(e)
        os.makedirs(os.path.dirname(name), exist_ok=True)
        try:
            with open(name + '.tmp', 'wb') as f:                  # a stopped run leaves no half files under the real name
                f.write(e)
            os.rename(name + '.tmp', name)
        except OSError:                                           # for example a full disk
            if os.path.exists(name + '.tmp'):
                os.remove(name + '.tmp')
            raise
        n = done.setdefault(kind, [0, 0])
        n[0] += 1
        n[1] += len(e)

    try:
        for i, (_, e) in enumerate(parts(map_file(path)[off:off + size])):
            search(e, None, 'part%04d' % i if i else '', [], save)
    except (ValueError, struct.error) as x:
        errors.append(str(x))
    return eid, done, kept, empty, errors


def amount(size):
    return f'{size / 1e9:.1f} GB' if size >= 1e9 else f'{size / 1e6:.1f} MB'


def entry_range(text):
    first, _, last = text.partition('-')
    if not (first.isdecimal() and (last or first).isdecimal() and int(first) <= int(last or first)):
        raise argparse.ArgumentTypeError(f'{text} is not a range of entries such as 52-61')
    return range(int(first), int(last or first) + 1)


def quiet():
    signal.signal(signal.SIGINT, signal.SIG_IGN)                  # Ctrl+C is handled by the main process


def extract_all(archive, out, wanted, normal_only, names=None, only=None):
    matcher(wanted)                                               # reports a wrong kind before the work starts
    jobs, skipped = all_entries(archive, normal_only, only)
    if only and not jobs and not skipped:
        sys.exit('error: there are no such entries')
    count, size, kept, empty, bad, shown = collections.Counter(), 0, 0, 0, 0, time.time()
    stopped = ''
    with multiprocessing.Pool(min(4, os.cpu_count() or 1), quiet) as pool:
        try:
            for n, (eid, done, k, m, errors) in enumerate(pool.imap_unordered(extract_entry, [(j, out, wanted) for j in jobs]), 1):
                for kind, (files, b) in done.items():
                    count[kind] += files
                    size += b
                kept += k
                empty += m
                for x in errors:
                    bad += 1
                    print(f'entry {eid}: {x}', file=sys.stderr)
                if time.time() - shown > 10:
                    shown = time.time()
                    print(f'{n} of {len(jobs)} entries, {sum(count.values())} files, {amount(size)}', file=sys.stderr)
        except KeyboardInterrupt:
            stopped = 'stopped'
        except OSError as x:
            stopped = f'error: {x}'
    print(f'{sum(count.values())} files, {amount(size)}, written to {out}' + (': ' + ', '.join(f'{n} {k}' for k, n in count.most_common()) if count else ''))
    if kept:
        print(f'{kept} files were already there')
    if empty:
        print(f'{empty} empty placeholder files left out')
    for name, n in skipped.items():
        print(f'{n} entries were not read: {name} is missing or incomplete', file=sys.stderr)
    if only:
        bad += sum(skipped.values())                              # these were asked for by number
    bad += write_listing(out, names)
    if stopped:
        sys.exit(stopped + '\nRun the same command again to continue')
    return bad


def find(archive, wanted, names):
    match = matcher(wanted)
    jobs, skipped = all_entries(archive)
    count, entries, bad = collections.Counter(), set(), 0
    print('%-7s %-12s %10s  %s' % ('ENTRY', 'KIND', 'SIZE', 'FILE'))
    with multiprocessing.Pool(min(4, os.cpu_count() or 1)) as pool:
        for eid, found, error in pool.imap(search_entry, jobs, 4):
            if error:
                bad += 1
                print(f'entry {eid}: {error}', file=sys.stderr)
            for path, typ, head, size in found:
                k = kind_of(typ, head)
                if match(typ, head):
                    who = name_of(path, k, names)
                    print('%-7d %-12s %10d  %s%s' % (eid, k, size, path if path != '.bin' else '%05d.bin' % eid, who and '  ' + who))
                    count[k] += 1
                    entries.add(eid)
    print('%d files in %d entries%s' % (sum(count.values()), len(entries), ': ' + ', '.join(f'{n} {k}' for k, n in count.most_common()) if count else ''), file=sys.stderr)
    for name, n in skipped.items():
        print(f'{n} entries were not searched: {name} is missing or incomplete', file=sys.stderr)
    return bad


NAME = re.compile(r'\d{4}_([0-9a-f]{8})_([0-9a-f]{8})\.(bin|slz)|(\d{5,6}|part\d{4}|file)\.(bin|slz)')     # the names that --extract gives
LISTING = 'files.csv'
COLUMNS = ['file', 'kind', 'size', 'scripts', 'name']


def read_names(path):
    """{(file id, is it a map): name} from the models.csv of rof_tables.py"""
    names = {}
    with open(path, newline='', encoding='utf-8-sig') as f:
        r = csv.DictReader(f)
        if not {'id', 'name', 'what'} <= set(r.fieldnames or ()):
            sys.exit(f'error: {path} is not a models.csv of rof_tables.py')
        for x in r:
            i = int(x['id'], 16), x['what'] == 'map'
            name = 'part of ' + x['name'] if x['what'] == 'part' else 'map %d%s' % (i[0] & 0xFFFF, x['name'] and ': ' + x['name']) if i[1] else x['name']
            names[i] = '; '.join(filter(None, [names.get(i), name]))
    return names


def is_map(path):
    """Whether a model file is a map. 20000 to 20999 are the numbers of battle maps and of people; people lie in a folder _20000000_."""
    *_, above, name = '/', *path.split('/')
    m, folder = NAME.fullmatch(name), above[4:14]
    if not m or not m[2]:
        return False
    high, low = divmod(int(m[2], 16), 0x10000)
    return folder == '_40000000_' or folder not in ('_20000000_', '_00040000_') and (high == 1 and 20000 <= low < 21000 or 2 <= high <= 5 and 0 < low < 1000)


def name_of(path, kind, names):
    """What a model shows; the id is in the file name"""
    m = NAME.fullmatch(path.rsplit('/', 1)[-1]) if kind == 'model' else None
    return names.get((int(m[2], 16), is_map(path)), '') if m and m[2] else ''


def identify(path):
    """(kind, size, scripts) of a file on disk"""
    size = os.path.getsize(path)
    with open(path, 'rb') as f:
        head = f.read(16)
    slz = head[:3] == b'SLZ'
    if slz:
        try:
            head = peek(map_file(path))
        except (ValueError, struct.error):
            return 'other', size, ''                              # damaged
    if head[:4] == b'P@CK':
        return 'package', size, 'rof_pack.py'
    m = NAME.fullmatch(os.path.basename(path))
    typ = int(m[1], 16) if m and m[1] else 0x380000 if head[:4] == b'\1\0\0\0' and b'DRHC' in head else None
    kind = kind_of(typ, head)
    tools = next(k[4] for k in KINDS if k[0] == kind)
    return kind, size, 'rof_slz.py, then ' + (tools or '-') if slz else tools


def files_in(folder, extracted=False):
    """Paths of all files in a folder, in order; extracted: only those with a name that --extract gives"""
    for d, dirs, names in os.walk(folder):
        dirs.sort()
        for n in sorted(names):
            if not extracted or NAME.fullmatch(n):
                yield os.path.join(d, n)


def write_listing(out, names=None):
    """Write DIR/files.csv. An older listing is replaced, any other file of that name is kept. Returns the number of errors."""
    name = os.path.join(out, LISTING)
    if not os.path.isdir(out):
        return 0                                                  # nothing was extracted
    old = {}
    if os.path.lexists(name):
        with open(name, 'rb') as f:
            head = f.readline(200).strip().decode('latin-1').split(',')
            if head not in (COLUMNS, COLUMNS[:-1]):               # listings had no names at first
                print(f'{name} is not a listing of this script and was kept; no listing written', file=sys.stderr)
                return 1
        if names is None and head == COLUMNS:
            with open(name, newline='', encoding='utf-8') as f:
                old = {x['file']: x['name'] for x in csv.DictReader(f)}
    n = bad = 0
    top = os.path.abspath(out).replace(os.sep, '/')
    try:
        with open(name + '.tmp', 'w', newline='', encoding='utf-8') as f:
            w = csv.writer(f, lineterminator='\n')
            w.writerow(COLUMNS)
            for p in files_in(out, True):
                try:
                    kind, size, tools = identify(p)
                except OSError as x:
                    bad += 1
                    print(f'error: {x}', file=sys.stderr)
                    continue
                p = os.path.relpath(p, out).replace(os.sep, '/')
                w.writerow([p, kind, size, tools, old.get(p, '') if names is None else name_of(top + '/' + p, kind, names)])
                n += 1
        os.replace(name + '.tmp', name)
    except OSError as x:                                          # for example a full disk
        if os.path.exists(name + '.tmp'):
            os.remove(name + '.tmp')
        print(f'error: no listing written: {x}', file=sys.stderr)
        return bad + 1
    print(f'{name} lists the kind of {n} files', file=sys.stderr)
    return bad


def show_identity(paths, names):
    count, bad = collections.Counter(), 0
    print('%-12s %10s  %-28s %s' % ('KIND', 'SIZE', 'READ IT WITH', 'FILE'))
    for path in paths:
        for p in files_in(path) if os.path.isdir(path) else [path]:
            if os.path.basename(p) == LISTING and os.path.isdir(path):
                continue
            try:
                kind, size, tools = identify(p)
            except OSError as x:
                bad += 1
                print(f'error: {x}', file=sys.stderr)
                continue
            who = name_of(os.path.abspath(p).replace(os.sep, '/'), kind, names)
            print('%-12s %10d  %-28s %s%s' % (kind, size, tools or '-', p, who and '  ' + who))
            count[kind] += 1
    print('%d files%s' % (sum(count.values()), ': ' + ', '.join(f'{n} {k}' for k, n in count.most_common()) if count else ''), file=sys.stderr)
    return bad


def walk(b, out, unpack=False, depth=0):
    n = 0
    for i, typ, eid, flags, off, size in records(b):
        e = b[off:off + size]
        packed = e[:3] in (b'SLZ', b'SLE')
        u = slz_size(e) if packed else None
        if packed and unpack:
            e, packed = Z.decompress(e), False
        nested = e[:4] == b'P@CK'
        kind = 'slz' if packed else 'package' if nested else repr(bytes(e[:4]))[2:-1] if unpack else 'raw'
        print('%s%-4d type=%08x id=%08x flags=%x off=%#x size=%d %s%s%s' % (
            '  ' * depth, i, typ, eid, flags, off, size, kind, f' unpacked={u}' if u is not None else '',
            '' if nested else '  [%s]' % label(typ, e)))
        name = '%04d_%08x_%08x' % (i, typ, eid)
        sub = None
        if out:
            os.makedirs(out, exist_ok=True)
            if nested:
                sub = os.path.join(out, name)
            else:
                with open(os.path.join(out, name + ('.slz' if packed else '.bin')), 'xb') as f:
                    f.write(e)
        n += 1
        if nested:
            n += walk(e, sub, unpack, depth + 1)
    return n


def part(b, out, name, number, unpack):
    """List, and write, one part of an entry; returns the number of files."""
    slz = b[:3] in (b'SLZ', b'SLE')
    if slz and unpack:
        b = memoryview(Z.decompress(b))
        slz = False
    elif slz and b[:3] == b'SLZ':
        _, stored, _, off, _ = Z.header(b)
        b = b[:off + stored]
    if b[:4] == b'P@CK':
        return walk(b, os.path.join(out, name) if out and number else out, unpack)
    print('single file %r size=%d%s  [%s]' % (bytes(b[:4]), len(b), ' (compressed, add --unpack)' if slz else '', label(None, b)))
    if out:
        os.makedirs(out, exist_ok=True)
        with open(os.path.join(out, name + ('.slz' if slz else '.bin')), 'xb') as f:
            f.write(b)
    return 1


def read_entry(path, eid):
    w = index(path)
    if not 0 < eid < R.RECORDS - 1 or not w[3 * eid + 2]:
        sys.exit(f'no entry {eid}')
    size, loc = w[3 * eid + 1], w[3 * eid + 2]
    if loc >> 28:
        path = os.path.join(os.path.dirname(os.path.abspath(path)), '%04d.bin' % (loc >> 28))
    if not os.path.exists(path):
        sys.exit(f'entry {eid} is stored in {os.path.basename(path)}, which is not here')
    off = (loc & 0xFFFFFFF) * R.SECTOR
    if off + size > os.path.getsize(path):
        sys.exit(f'entry {eid}: {os.path.basename(path)} is incomplete')
    return map_file(path)[off:off + size]


def main():
    ap = argparse.ArgumentParser(allow_abbrev=False, description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('archive', nargs='?')
    ap.add_argument('entry', nargs='?', type=int)
    ap.add_argument('--file')
    ap.add_argument('--extract', metavar='DIR', help='new files only; existing files are never overwritten')
    ap.add_argument('--unpack', action='store_true')
    ap.add_argument('--find', metavar='KIND', nargs='+')
    ap.add_argument('--type', metavar='KIND', nargs='+', default=[], help='with --extract and no ENTRY_ID: only these kinds')
    ap.add_argument('--normal-only', action='store_true', help='with --extract and no ENTRY_ID: without the high-resolution versions')
    ap.add_argument('--entries', metavar='FIRST-LAST', type=entry_range, help='with --extract and no ENTRY_ID: only these entries')
    ap.add_argument('--identify', metavar='PATH', nargs='+', help='files or folders that are already extracted')
    ap.add_argument('--types', action='store_true')
    ap.add_argument('--names', metavar='CSV', help='models.csv of rof_tables.py: show what each model shows')
    a = ap.parse_args()
    if a.types:
        return show_types()
    if a.names and not (a.identify or a.find or a.extract):
        ap.error('--names needs --extract, --find or --identify')
    names = read_names(a.names) if a.names else None              # read first: a wrong file is reported before the work starts
    if a.identify:
        if a.archive or a.file or a.extract or a.find or a.type or a.unpack or a.normal_only or a.entries:
            ap.error('--identify takes only files and folders')
        return show_identity(a.identify, names or {}) > 0
    if a.find:
        if not a.archive or a.entry is not None or a.file or a.extract or a.entries:
            ap.error('--find only lists files. To write them: rof_pack.py 0000.bin --extract DIR --type KIND')
        return find(a.archive, a.find, names or {}) > 0
    if a.archive and a.entry is None and not a.file and a.extract:
        return extract_all(a.archive, a.extract, a.type, a.normal_only, names, a.entries) > 0
    if a.type or a.normal_only or a.entries:
        ap.error('--type, --normal-only and --entries need ARCHIVE and --extract DIR, without ENTRY_ID')
    if a.file:
        b = map_file(a.file)
    elif a.archive and a.entry is not None:
        b = read_entry(a.archive, a.entry)
    else:
        ap.error('give ARCHIVE --extract DIR, ARCHIVE ENTRY_ID, or --file')
    try:
        total = count = 0
        for i, (off, e) in enumerate(parts(b)):
            name = 'part%04d' % i if i else 'file' if a.file else '%05d' % a.entry
            if i:
                print(f'{name} at {off:#x}')
            total += part(e, a.extract, name, i, a.unpack)
            count += 1
        print(total, 'records' + (f' in {count} parts' if count > 1 else ''), file=sys.stderr)
        if a.extract:
            return write_listing(a.extract, names) > 0
    except (ValueError, FileExistsError) as x:
        sys.exit(f'error: {x}')


if __name__ == '__main__':
    try:
        sys.exit(main())
    except BrokenPipeError:
        os.dup2(os.open(os.devnull, os.O_WRONLY), 1)
    except OSError as x:
        sys.exit(f'error: {x}')
