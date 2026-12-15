"""qrmake.py (DEV A6 2026-12-15): QR codes for the phone card, standard library only. The reference hashes were
made with the python-qrcode package (level M, byte mode, the same mask) and the codes were read back with the
zxing-cpp decoder when this was written; neither package is needed to run these tests."""
import hashlib
import re
import sys
import unittest
from pathlib import Path

LIB = Path(__file__).resolve().parent.parent / "phase2" / "rootfs" / "usr" / "local" / "lib" / "emergency-info"
sys.path.insert(0, str(LIB))
import qrmake  # noqa: E402


def digest(m):
    return hashlib.sha256("\n".join("".join("1" if d else "0" for d in row) for row in m).encode()).hexdigest()


class QRTest(unittest.TestCase):
    def test_matches_reference_encoder(self):
        for text, mask, want in (
                ("http://info.lan/", 2, "9aeb79f15f5dee3c9cddd87050ca0fe45a161a1aa622b40e666160e7d93e2374"),
                ("WIFI:T:nopass;S:Emergency-Info;;", 5,
                 "e228dd02042372ffd36dfdf9f5640e7ec68c9166c846dc46a5dd1b3f69519312"),
                ("b" * 213, 7, "fe720ace1ddaa5b0c81f2b0a48bab708362ab2686088a4f0204b3a68988c9ce9")):
            with self.subTest(text=text[:20]):
                self.assertEqual(digest(qrmake.matrix(text, mask)), want)

    def test_size_grows_with_the_text(self):
        self.assertEqual(len(qrmake.matrix("http://info.lan/")), 25)          # version 2
        self.assertEqual(len(qrmake.matrix("b" * 213)), 57)                  # version 10, the largest here
        with self.assertRaises(ValueError):
            qrmake.matrix("b" * 214)

    def test_finder_patterns_in_three_corners(self):
        m = qrmake.matrix("http://info.lan/")
        n = len(m)
        for r0, c0 in ((0, 0), (0, n - 7), (n - 7, 0)):
            ring = [m[r0][c0 + i] for i in range(7)]
            self.assertEqual(ring, [True] * 7)
            self.assertEqual([m[r0 + 2][c0 + i] for i in range(7)], [True, False, True, True, True, False, True])

    def test_wifi_text_escapes(self):
        self.assertEqual(qrmake.wifi_text("Emergency-Info"), "WIFI:T:nopass;S:Emergency-Info;;")
        self.assertEqual(qrmake.wifi_text('a;b,c:d\\e"f'), 'WIFI:T:nopass;S:a\;b\\,c\\:d\\\\e\\"f;;')

    def test_svg(self):
        svg = qrmake.svg("http://info.lan/", size=160, label="Open")
        self.assertIn('viewBox="0 0 33 33"', svg)                            # 25 modules + 4 quiet each side
        self.assertIn('width="160"', svg)
        self.assertIn("<title>Open</title>", svg)
        dark = sum(sum(row) for row in qrmake.matrix("http://info.lan/"))
        self.assertEqual(len(re.findall(r"M\d+,\d+h1v1h-1z", svg)), dark)


if __name__ == "__main__":
    unittest.main()
