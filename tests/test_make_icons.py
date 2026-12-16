"""graphics/make_icons.py packs the app icon into .ico and .icns files with the standard library (DEV A3
2026-12-15), and stage.py link puts the drive icon files at the top of the staging folder."""
import struct
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "graphics"))
sys.path.insert(0, str(REPO / "content"))
import make_icons  # noqa: E402
import stage  # noqa: E402


def fake_png(w, h):
    return b"\x89PNG\r\n\x1a\n" + struct.pack(">I", 13) + b"IHDR" + struct.pack(">II", w, h) + b"\x08\x06\x00\x00\x00"


class PackTest(unittest.TestCase):
    def test_ico_directory_points_at_each_png(self):
        pngs = [fake_png(16, 16), fake_png(256, 256)]
        ico = make_icons.pack_ico(pngs)
        self.assertEqual(struct.unpack("<HHH", ico[:6]), (0, 1, 2))
        for i, data in enumerate(pngs):
            w, h, _c, _r, planes, bpp, size, offset = struct.unpack("<BBBBHHII", ico[6 + 16 * i:22 + 16 * i])
            self.assertEqual((w, h), (16, 16) if i == 0 else (0, 0))      # 256 is written as 0
            self.assertEqual((planes, bpp, size), (1, 32, len(data)))
            self.assertEqual(ico[offset:offset + size], data)

    def test_icns_blocks_add_up(self):
        icns = make_icons.pack_icns([(b"ic07", fake_png(128, 128)), (b"ic08", fake_png(256, 256))])
        self.assertEqual(icns[:4], b"icns")
        self.assertEqual(struct.unpack(">I", icns[4:8])[0], len(icns))
        kinds, pos = [], 8
        while pos < len(icns):
            kinds.append(icns[pos:pos + 4])
            pos += struct.unpack(">I", icns[pos + 4:pos + 8])[0]
        self.assertEqual(kinds, [b"ic07", b"ic08"])
        self.assertEqual(pos, len(icns))

    def test_not_a_png_is_refused(self):
        with self.assertRaises(ValueError):
            make_icons.pack_ico([b"GIF89a" + bytes(30)])

    def test_committed_files_are_there(self):
        """The repo carries make_icons.py's output, so a build needs no rsvg-convert."""
        for path in list(make_icons.PNGS) + [make_icons.ICO, make_icons.ICNS]:
            self.assertTrue(path.is_file(), path)
        self.assertEqual(make_icons.ICNS.read_bytes()[:4], b"icns")
        self.assertEqual(make_icons.ICO.read_bytes()[:4], b"\x00\x00\x01\x00")


class DriveIconTest(unittest.TestCase):
    def test_link_writes_autorun_and_icons(self):
        with tempfile.TemporaryDirectory() as tmp:
            content = Path(tmp)
            self.assertTrue(stage.write_drive_icon(content))
            inf = (content / "autorun.inf").read_bytes()
            self.assertEqual(inf, b"[autorun]\r\nicon=autorun.ico\r\nlabel=Emergency Info\r\n")  # Windows line ends
            self.assertEqual((content / "autorun.ico").read_bytes(), make_icons.ICO.read_bytes())
            self.assertEqual((content / ".VolumeIcon.icns").read_bytes(), make_icons.ICNS.read_bytes())
            self.assertFalse((content / "autorun.ico").is_symlink())

    def test_missing_icon_in_repo_is_reported(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.assertFalse(stage.write_drive_icon(Path(tmp), src=Path(tmp) / "none"))
            self.assertFalse((Path(tmp) / "autorun.inf").exists())


if __name__ == "__main__":
    unittest.main()
