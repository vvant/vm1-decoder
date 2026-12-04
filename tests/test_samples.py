"""Regression test on the real samples in samples/: each must decode to the same audio as before.

The expected hashes come from this decoder, which uses Panasonic's own step table and arithmetic. A changed hash
means the decoder's output changed.
Run with:  python3 -m unittest discover tests
"""
import hashlib
import os
import struct
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
import vm1  # noqa: E402

EXPECTED = {
    'MOB001-first-6s': (40800, (11, 19), 'a398aabf850f51f5bdea200fc6ebeab8d79aa1462417cf295c473f3963c64b33'),
    'MOB002': (48572, (15, 22), '1ea79b5b1c23286e20ed0d3c4f652b52c0752d4b2329154e5e001671249ad3ad'),
}


class Samples(unittest.TestCase):
    def test_samples_decode_to_known_audio(self):
        for name, (count, continuity, digest) in EXPECTED.items():
            with self.subTest(sample=name):
                with open(os.path.join(ROOT, 'samples', name + '.VM1'), 'rb') as f:
                    data = f.read()
                self.assertEqual(vm1.read_header(data), ('ADPCM2', 1, 6400))
                samples = vm1.decode(data)
                self.assertEqual(len(samples), count)
                self.assertEqual(vm1.index_continuity(data), continuity)
                self.assertEqual(hashlib.sha256(struct.pack('<%dh' % len(samples), *samples)).hexdigest(), digest)


if __name__ == '__main__':
    unittest.main()
