#!/usr/bin/env python3
"""Make every copy of the app icon from graphics/icon_512px.png (DEV 2026-12-15: the icon goes on the browser
tab, the phone "add to home screen" icon, the desktop "Home page" icon, the home page's top bar, the drive's
icon on Windows and Mac, and the boot splash). Run it after changing the icon, then commit what it writes:

  phase2/rootfs/usr/local/lib/emergency-info/icon-96.png   browser tab icon and top bar (build_pages.py copies it)
  phase2/rootfs/usr/local/lib/emergency-info/icon-180.png  phone "add to home screen" icon
  phase2/rootfs/usr/share/pixmaps/emergency-info.png       desktop icons (256 x 256)
  usb/drive-icon/autorun.ico                               Windows drive icon (stage.py link puts it on the drive)
  usb/drive-icon/VolumeIcon.icns                           Mac drive icon, as .VolumeIcon.icns ([GUESS] on exFAT)

The boot splash, boot menu and wallpaper take the icon through phase2/branding/render.sh instead.
Needs rsvg-convert (sudo apt install librsvg2-bin) to scale the picture; the .ico and .icns files are packed
here with the standard library (both hold plain PNG pictures).
"""
import argparse
import shutil
import struct
import subprocess
import sys
import tempfile
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
SRC = REPO / "graphics" / "icon_512px.png"
LIB = REPO / "phase2" / "rootfs" / "usr" / "local" / "lib" / "emergency-info"
PNGS = {LIB / "icon-96.png": 96, LIB / "icon-180.png": 180,
        REPO / "phase2" / "rootfs" / "usr" / "share" / "pixmaps" / "emergency-info.png": 256}
ICO = REPO / "usb" / "drive-icon" / "autorun.ico"
ICNS = REPO / "usb" / "drive-icon" / "VolumeIcon.icns"
ICO_SIZES = (16, 24, 32, 48, 64, 128, 256)
# Apple icon types that hold a PNG picture of this many pixels (macOS 10.7 and later).
ICNS_TYPES = ((b"icp4", 16), (b"icp5", 32), (b"icp6", 64), (b"ic07", 128), (b"ic08", 256), (b"ic09", 512))


def scale(src, size, tmp):
    """The icon as a size x size PNG, scaled by rsvg-convert (an SVG that only shows the picture)."""
    shutil.copyfile(src, tmp / "icon.png")       # rsvg-convert loads pictures only from the SVG's own folder
    svg = tmp / "scale.svg"
    svg.write_text('<svg xmlns="http://www.w3.org/2000/svg" width="512" height="512" viewBox="0 0 512 512">'
                   '<image width="512" height="512" href="icon.png"/></svg>')
    out = tmp / f"icon-{size}.png"
    subprocess.run(["rsvg-convert", "-w", str(size), "-h", str(size), str(svg), "-o", str(out)], check=True)
    return out.read_bytes()


def png_size(data):
    if data[:8] != b"\x89PNG\r\n\x1a\n":
        raise ValueError("not a PNG picture")
    return struct.unpack(">II", data[16:24])


def pack_ico(pngs):
    """A Windows .ico file holding each PNG as is (Windows Vista and later read PNG pictures in .ico files)."""
    head = struct.pack("<HHH", 0, 1, len(pngs))
    offset = 6 + 16 * len(pngs)
    entries, body = b"", b""
    for data in pngs:
        w, h = png_size(data)
        entries += struct.pack("<BBBBHHII", w % 256, h % 256, 0, 0, 1, 32, len(data), offset + len(body))
        body += data
    return head + entries + body


def pack_icns(pngs):
    """A Mac .icns file: 'icns', the total length, then one (type, length, PNG) block per size."""
    body = b"".join(kind + struct.pack(">I", 8 + len(data)) + data for kind, data in pngs)
    return b"icns" + struct.pack(">I", 8 + len(body)) + body


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--src", type=Path, default=SRC, help=f"the icon picture (default {SRC.relative_to(REPO)})")
    args = ap.parse_args(argv)
    if not shutil.which("rsvg-convert"):
        print("ERROR: rsvg-convert is missing; install it with: sudo apt install librsvg2-bin", file=sys.stderr)
        return 1
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        sizes = sorted(set(PNGS.values()) | set(ICO_SIZES) | {s for _, s in ICNS_TYPES})
        pics = {s: scale(args.src, s, tmp) for s in sizes}
    for path, size in PNGS.items():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(pics[size])
    ICO.parent.mkdir(parents=True, exist_ok=True)
    ICO.write_bytes(pack_ico([pics[s] for s in ICO_SIZES]))
    ICNS.write_bytes(pack_icns([(kind, pics[s]) for kind, s in ICNS_TYPES]))
    for path in list(PNGS) + [ICO, ICNS]:
        print(f"  {path.relative_to(REPO)} ({path.stat().st_size:,} bytes)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
