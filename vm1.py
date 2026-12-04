#!/usr/bin/env python3
"""Decoder for Panasonic SD-Voice .VM1 files that use the "ADPCM2" codec (IC voice recorders, around 2004).

Usage:
    python3 vm1.py INPUT.VM1 OUTPUT.wav    16-bit mono WAV at the recorder's rate (Python only)
    python3 vm1.py INPUT.VM1 OUTPUT.m4a    any other extension goes through ffmpeg, at 16 kHz (needs ffmpeg)
    python3 vm1.py --info FILE ...         facts about .VM1 files, or the tracks listed in SD_VOICE.TKM

Only the Python standard library is used. readme.md describes the format and where each fact comes from.
The codec arithmetic and step table are Panasonic's own, read from their ADPCM_DLL.dll (method "2bit ADPCM2").
"""
import os
import struct
import subprocess
import sys

__version__ = '1.0.0'

MAGIC = b'Panasonic SD Voice'
HEADER = 512
BLOCK = 512
SAMPLES_PER_BLOCK = (BLOCK - 2) * 4
RATES = {1: 6400}                     # mode word -> sample rate; only LP mode (1) has been seen
MAX_INDEX = 90
# Panasonic's step table for 2-bit ADPCM2, as stored in ADPCM_DLL.dll: round(16 * 1.08 ** i) for i = 0..90.
STEP = [16, 17, 18, 20, 21, 23, 25, 27, 29, 31, 34, 37, 40, 43, 46, 50, 54, 59, 63, 69, 74, 80, 86, 93, 101, 109,
        118, 127, 138, 149, 161, 173, 187, 202, 219, 236, 255, 275, 298, 321, 347, 375, 405, 437, 472, 510, 551, 595,
        643, 694, 750, 810, 875, 945, 1020, 1102, 1190, 1286, 1388, 1500, 1620, 1749, 1889, 2040, 2204, 2380, 2570,
        2776, 2998, 3238, 3497, 3777, 4079, 4406, 4758, 5139, 5550, 5994, 6474, 6991, 7551, 8155, 8807, 9512, 10273,
        11095, 11982, 12941, 13976, 15095, 16302]


class VM1Error(Exception):
    pass


def read_header(data):
    """Check the 512-byte file header and return (codec, mode, rate)."""
    if len(data) < HEADER or data[2:2 + len(MAGIC)] != MAGIC:
        raise VM1Error('not a Panasonic SD Voice file')
    codec = data[0x1A:0x22].split(b'\0')[0].decode('ascii', 'replace')
    mode = struct.unpack_from('<H', data, 0x22)[0]
    if codec != 'ADPCM2':
        raise VM1Error('codec %r is not supported, only ADPCM2 (TRC and G.726 are different codecs)' % codec)
    if mode not in RATES:
        raise VM1Error('ADPCM2 mode %d has not been seen before; only mode 1 (LP, 6400 Hz) is known' % mode)
    return codec, mode, RATES[mode]


def block_codes(block):
    """The 2-bit codes of one block, most-significant pair of each byte first."""
    return [(b >> s) & 3 for b in block[2:] for s in (6, 4, 2, 0)]


class Decoder:
    """One sample per 2-bit code. Bit 1 is the sign, bit 0 picks the small or large level.

    This is the arithmetic of Panasonic's ADPCM_DLL.dll for "2bit ADPCM2": the difference is step/2 for a small
    code and step + step/2 for a large one, integer, with no leak; the predictor is clamped to 16 bits and the
    step index moves -2 or +3 within 0..90.
    """

    def __init__(self, index=0, pred=0):
        self.index = index
        self.pred = pred

    def sample(self, code):
        step = STEP[self.index]
        diff = (step if code & 1 else 0) + (step >> 1)
        pred = self.pred - diff if code & 2 else self.pred + diff
        self.pred = min(max(pred, -32768), 32767)
        self.index = min(max(self.index + (3 if code & 1 else -2), 0), MAX_INDEX)
        return self.pred


def header_pred(block):
    """The predictor stored in a block header: its high byte, signed, centred in its 256-wide bin."""
    return (((block[1] ^ 0x80) - 0x80) << 8) + 128


def blocks(data):
    body = data[HEADER:]
    for start in range(0, len(body), BLOCK):
        block = body[start:start + BLOCK]
        if len(block) >= 3:
            yield block


def decode(data):
    """Decode a whole .VM1 file to a list of int16 samples.

    Every block restarts from its own header: the step index, and the predictor's high byte (the low byte is not
    stored, so the decoder starts in the middle of its range). The codec has no leak, so this reload is what keeps
    the predictor from wandering; decoding straight through the headers drifts by thousands within seconds.
    """
    read_header(data)
    out = []
    for block in blocks(data):
        dec = Decoder(min(block[0], MAX_INDEX), header_pred(block))
        out.extend(dec.sample(c) for c in block_codes(block))
    return out


def index_continuity(data):
    """How often walking a block's codes from its header index lands on the next block's header index."""
    bl = list(blocks(data))
    full = [b for b in bl if len(b) == BLOCK]
    hits = 0
    for cur, nxt in zip(full, full[1:]):
        dec = Decoder(min(cur[0], MAX_INDEX))
        for c in block_codes(cur):
            dec.index = min(max(dec.index + (3 if c & 1 else -2), 0), MAX_INDEX)
        hits += dec.index == nxt[0]
    return hits, max(len(full) - 1, 0)


def write_wav(path, samples, rate):
    import wave
    with wave.open(path, 'wb') as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(struct.pack('<%dh' % len(samples), *samples))


def write_ffmpeg(path, samples, rate):
    # AAC and MP3 have no 6,400 Hz mode, so lossy outputs are resampled to 16 kHz, which every player handles.
    cmd = ['ffmpeg', '-v', 'error', '-y', '-f', 's16le', '-ar', str(rate), '-ac', '1', '-i', 'pipe:0', '-ar', '16000',
           path]
    try:
        p = subprocess.run(cmd, input=struct.pack('<%dh' % len(samples), *samples))
    except FileNotFoundError:
        raise VM1Error('ffmpeg is not on the path; write a .wav instead')
    if p.returncode:
        raise VM1Error('ffmpeg failed')


def bcd(b):
    return (b >> 4) * 10 + (b & 15)


def tkm_tracks(data):
    """Track records from an SD_VOICE.TKM index: one big-endian 0x400-byte record per track, tagged 'M4'."""
    tracks = []
    for off in range(0, len(data) - 0x57, 0x400):
        rec = data[off:off + 0x400]
        if rec[:2] != b'M4':
            continue
        y = bcd(rec[0x51]) * 100 + bcd(rec[0x52])
        start = '%04d-%02d-%02d %02d:%02d' % (y, bcd(rec[0x53]), bcd(rec[0x54]), bcd(rec[0x55]), bcd(rec[0x56]))
        tracks.append({
            'track': struct.unpack_from('>H', rec, 2)[0],
            'file': 'MOB%03d.VM1' % struct.unpack_from('>H', rec, 2)[0],
            'duration_ms': struct.unpack_from('>I', rec, 0x0C)[0],
            'size': struct.unpack_from('>I', rec, 0x40)[0],
            'start': start,
        })
    return tracks


def info(path):
    with open(path, 'rb') as f:
        data = f.read()
    if data[:2] == b'M4':
        for t in tkm_tracks(data):
            print('%s  track %d  %s  %.0f s  %d bytes' % (path, t['track'], t['start'], t['duration_ms'] / 1000,
                                                          t['size']))
        return
    codec, mode, rate = read_header(data)
    n = sum(len(b) - 2 for b in blocks(data)) * 4
    hits, pairs = index_continuity(data)
    print('%s  %s mode %d  %d Hz mono  %d blocks  %.1f s  step index continues into the next header in %d of %d '
          'blocks' % (path, codec, mode, rate, len(list(blocks(data))), n / rate, hits, pairs))


def main(argv):
    if argv and argv[0] == '--info' and len(argv) > 1:
        for path in argv[1:]:
            info(path)
        return 0
    if len(argv) != 2:
        sys.stderr.write(__doc__.split('Only the')[0])
        return 2
    src, dst = argv
    with open(src, 'rb') as f:
        data = f.read()
    rate = read_header(data)[2]
    samples = decode(data)
    if dst.lower().endswith('.wav'):
        write_wav(dst, samples, rate)
    else:
        write_ffmpeg(dst, samples, rate)
    print('%s -> %s  %.1f s' % (src, dst, len(samples) / rate))
    return 0


if __name__ == '__main__':
    try:
        sys.exit(main(sys.argv[1:]))
    except VM1Error as e:
        sys.stderr.write('vm1: %s\n' % e)
        sys.exit(1)
