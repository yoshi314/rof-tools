#!/usr/bin/env python3
"""Turn Resonance of Fate sounds, music and voices into WAV files.

usage: rof_audio.py FILE.bin...              summary: length, channels
       rof_audio.py FILE.bin... --wav DIR    write DIR/NAME.wav for each file (existing files are never overwritten)
       ... --pairs                           write 4-channel music as two stereo files, NAME_1.wav (channels 1+2)
                                             and NAME_2.wav (channels 3+4)
FILE.bin is an unpacked voice record (starts with byte 86) or sound file (starts with " CAA"), as rof_pack.py
--unpack --extract writes them. Voices line up with the animation that rof_faa.py --voice makes. Needs numpy.
"""
import argparse, os, struct, sys, wave
sys.dont_write_bytecode = True
import numpy as np

class AudioError(Exception): pass

SCALE = np.array([57, 57, 57, 57, 77, 102, 128, 153], np.int32)   # new step = step * SCALE / 64

def decode(b, channels, block):
    """The engine's "ASKA-ADPCM" -> int16 [samples, channels]. A block starts with (value, step) for every channel;
    then 4 bits per sample, channel after channel, low half of a byte first."""
    out = []; many = 65536 * block
    for at in range(0, len(b), many):
        c = b[at:at + many]; n = len(c) // block; q = np.frombuffer(c, 'u1').reshape(n, block)
        head = np.frombuffer(c, '<i2').reshape(n, -1)[:, :2 * channels].astype(np.int32); value = head[:, 0::2]; step = head[:, 1::2]
        d = q[:, 4 * channels:]; bits = np.stack([d & 15, d >> 4], 2).reshape(n, -1, channels); r = np.empty(bits.shape, '<i2')
        for i in range(bits.shape[1]):
            m = bits[:, i] & 7; e = (2 * m.astype(np.int32) + 1) * step >> 3
            value = np.clip(np.where(bits[:, i] & 8, value - e, value + e), -32768, 32767)
            step = np.clip(step * SCALE[m] >> 6, 127, 24576); r[:, i] = value
        out.append(r.reshape(-1, channels))
    return np.concatenate(out) if out else np.zeros((0, channels), '<i2')

class Sound:
    def __init__(self, b):
        o = 0
        if b[:4] == b'\x86\0\0\0' and len(b) >= 8: o = struct.unpack_from('<I', b, 4)[0]; o += -o % 16      # voice: mouth movement first
        if b[o:o + 4] != b' CAA': raise AudioError('not a sound file')
        try:
            size, = struct.unpack_from('<I', b, o + 4); waves, _, _, _, _, _, _, _, bank = struct.unpack_from('<9I', b, o + 0x20)
            w = b.index(b'EVAW', o + waves, o + bank)
            codec, self.channels, _, bits, self.rate, self.bytes = struct.unpack_from('<4B2I', b, w + 0x14)
            self.block, = struct.unpack_from('<I', b, w + 0x54); again, until = struct.unpack_from('<2I', b, w + 0x40); skip, short = struct.unpack_from('<2I', b, w + 0x58); start, room = struct.unpack_from('<2I', b, o + bank + 0x30)
        except (struct.error, ValueError): raise AudioError('the file is damaged or cut short')
        if codec != 13 or bits != 16 or not self.channels or self.block != 32 * self.channels: raise AudioError('unknown sound format')
        start += o + bank
        if o + size > len(b) or self.bytes > room or start + self.bytes > o + size: raise AudioError('the file is damaged or cut short')
        whole, rest = divmod(self.bytes, self.block)              # the last block may be cut off
        self.samples = whole * 56 + max(0, rest - 4 * self.channels) * 2 // self.channels
        # first sample of the part that repeats, and the end of it. The file holds the bytes where their blocks start or end, and samples to leave out
        self.loop = (again // self.block * 56 + skip, until // self.block * 56 - short - 1) if until else None
        if self.loop and not 0 <= self.loop[0] < self.loop[1] <= self.samples: self.loop = None
        self.raw = b[start:start + self.bytes] + bytes(-self.bytes % self.block)
    def pcm(self, first=0, end=None):
        """int16 [samples, channels]; first, end: only these samples"""
        end = self.samples if end is None else min(end, self.samples); a = first // 56
        return decode(self.raw[a * self.block:-(-end // 56) * self.block], self.channels, self.block)[first - a * 56:end - a * 56]
    def play(self, first, n, again=True):
        """n samples from the sample first on, as the game plays them: with again, the middle part repeats"""
        if not (again and self.loop) or first + n <= self.loop[1]: return self.pcm(min(first, self.samples), first + n)
        a, b = self.loop; t = np.arange(first, first + n); return self.pcm(0, b)[np.where(t < b, t, a + (t - a) % (b - a))]

def save(name, pcm, rate):
    with open(name, 'xb') as f, wave.open(f, 'wb') as w:
        w.setnchannels(pcm.shape[1]); w.setsampwidth(2); w.setframerate(rate); w.writeframes(np.ascontiguousarray(pcm, '<i2').tobytes())

def main():
    p = argparse.ArgumentParser(usage=__doc__.split('usage: ')[1]); p.add_argument('files', nargs='+')
    p.add_argument('--wav', metavar='DIR'); p.add_argument('--pairs', action='store_true'); a = p.parse_args(); bad = 0
    if a.wav: os.makedirs(a.wav, exist_ok=True)
    for n in a.files:
        try:
            with open(n, 'rb') as f: s = Sound(f.read())
            made = ''
            if a.wav:
                base = os.path.join(a.wav, os.path.splitext(os.path.basename(n))[0]); v = s.pcm()
                parts = [('_1', v[:, :2]), ('_2', v[:, 2:])] if a.pairs and s.channels == 4 else [('', v)]
                for tail, x in parts: save(base + tail + '.wav', x, s.rate); made += ' ' + base + tail + '.wav'
            print('%s: %.2f s, %d channel%s, %d Hz%s' % (n, s.samples / s.rate, s.channels, 's' * (s.channels > 1), s.rate, made and ' ->' + made))
        except (AudioError, OSError) as e: bad += 1; print('rof_audio: %s: %s' % (n, e) if isinstance(e, AudioError) else 'rof_audio: %s' % e, file=sys.stderr)
    return bad > 0

if __name__ == '__main__':
    try: sys.exit(main())
    except OSError as e: sys.exit('rof_audio: %s' % e)
