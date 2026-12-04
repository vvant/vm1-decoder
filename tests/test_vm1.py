"""Round-trip tests: a small ADPCM2 encoder writes synthetic audio, and the decoder must reproduce it.

These tests show that the decoder agrees with its own encoder and with the format rules in readme.md. The
step table and arithmetic themselves come from Panasonic's codec library, not from these tests.
Run with:  python3 -m unittest discover tests
"""
import math
import os
import struct
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import vm1  # noqa: E402


def file_header(codec=b'ADPCM2', mode=1):
    h = bytearray(vm1.HEADER)
    h[0:2] = b'\x02\x00'
    h[2:2 + len(vm1.MAGIC)] = vm1.MAGIC
    h[0x1A:0x1A + len(codec)] = codec
    struct.pack_into('<H', h, 0x22, mode)
    return bytes(h)


def encode(samples):
    """Greedy encoder: for each sample, pick the code whose decoded value lands closest.

    Returns the .VM1 bytes and the decoder output the encoder tracked while choosing codes.
    """
    dec = None
    body = bytearray()
    tracked = []
    for start in range(0, len(samples), vm1.SAMPLES_PER_BLOCK):
        chunk = samples[start:start + vm1.SAMPLES_PER_BLOCK]
        chunk = chunk + [chunk[-1]] * (-len(chunk) % 4)
        if dec is None:
            dec = vm1.Decoder(40, 0)
        hi = max(-128, min(127, dec.pred >> 8))
        dec = vm1.Decoder(dec.index, (hi << 8) + 128)   # every block restarts from its header
        block = bytearray([dec.index, hi & 0xFF])
        codes = []
        for x in chunk:
            best = None
            for code in range(4):
                trial = vm1.Decoder(dec.index, dec.pred)
                y = trial.sample(code)
                if best is None or abs(y - x) < best[0]:
                    best = (abs(y - x), code, trial, y)
            codes.append(best[1])
            dec = best[2]
            tracked.append(best[3])
        for i in range(0, len(codes), 4):
            a, b, c, d = codes[i:i + 4]
            block.append(a << 6 | b << 4 | c << 2 | d)
        body += block
    return file_header() + bytes(body), tracked


def tone(n, freq=300.0, amp=6000.0, rate=6400):
    return [int(amp * math.sin(2 * math.pi * freq * i / rate) + 0.3 * amp * math.sin(2 * math.pi * 3.1 * freq * i
                                                                                       / rate)) for i in range(n)]


class RoundTrip(unittest.TestCase):
    def test_decoder_matches_encoder_exactly(self):
        src = tone(3 * vm1.SAMPLES_PER_BLOCK + 500)
        data, tracked = encode(src)
        out = vm1.decode(data)
        self.assertEqual(len(out), len(tracked))
        self.assertEqual(out, tracked)

    def test_tone_survives(self):
        src = tone(5 * vm1.SAMPLES_PER_BLOCK)
        out = vm1.decode(encode(src)[0])[:len(src)]
        skip = 200                                   # let the step index settle
        sig = sum(x * x for x in src[skip:])
        err = sum((x - y) ** 2 for x, y in zip(src[skip:], out[skip:]))
        self.assertGreater(10 * math.log10(sig / err), 10.0)

    def test_index_continuity_is_perfect_for_own_encoder(self):
        data, _ = encode(tone(4 * vm1.SAMPLES_PER_BLOCK))
        hits, pairs = vm1.index_continuity(data)
        self.assertEqual((hits, pairs), (3, 3))

    def test_codes_are_read_most_significant_pair_first(self):
        self.assertEqual(vm1.block_codes(b'\0\0' + bytes([0b00011011])), [0, 1, 2, 3])


class Headers(unittest.TestCase):
    def test_header_is_read(self):
        self.assertEqual(vm1.read_header(file_header()), ('ADPCM2', 1, 6400))

    def test_other_codecs_are_refused(self):
        with self.assertRaises(vm1.VM1Error):
            vm1.read_header(file_header(codec=b'TRC'))

    def test_unknown_mode_is_refused(self):
        with self.assertRaises(vm1.VM1Error):
            vm1.read_header(file_header(mode=2))

    def test_not_sd_voice(self):
        with self.assertRaises(vm1.VM1Error):
            vm1.read_header(bytes(1024))

    def test_tkm_record(self):
        rec = bytearray(0x400)
        rec[0:2] = b'M4'
        struct.pack_into('>H', rec, 2, 3)
        struct.pack_into('>I', rec, 0x0C, 1387000)
        struct.pack_into('>I', rec, 0x40, 2229465)
        rec[0x51:0x57] = bytes([0x20, 0x04, 0x03, 0x22, 0x18, 0x07])
        self.assertEqual(vm1.tkm_tracks(bytes(rec)), [{'track': 3, 'file': 'MOB003.VM1', 'duration_ms': 1387000,
                                                       'size': 2229465, 'start': '2004-03-22 18:07'}])


if __name__ == '__main__':
    unittest.main()
