"""qrmake.py: QR codes for the phone card, standard library only (DEV A6 2026-12-15: two codes on the phone card,
one that joins the WiFi and one that opens the home page, made offline with no new Python package).

Byte mode, error correction level M (about 15% of a damaged or badly printed code can still be read), versions 1
to 10 (up to 213 bytes, far more than a WiFi name or an address needs), the mask with the lowest penalty, as in
ISO/IEC 18004. svg(text) gives an inline SVG picture; matrix(text) the modules (True = dark), for tests.
"""

# Per version 1-10 at level M: (error correction codewords per block, [(blocks, data codewords per block), ...]).
_EC_M = {
    1: (10, [(1, 16)]), 2: (16, [(1, 28)]), 3: (26, [(1, 44)]), 4: (18, [(2, 32)]), 5: (24, [(2, 43)]),
    6: (16, [(4, 27)]), 7: (18, [(4, 31)]), 8: (22, [(2, 38), (2, 39)]), 9: (22, [(3, 36), (2, 37)]),
    10: (26, [(4, 43), (1, 44)]),
}
_ALIGN = {1: [], 2: [6, 18], 3: [6, 22], 4: [6, 26], 5: [6, 30], 6: [6, 34], 7: [6, 22, 38], 8: [6, 24, 42],
          9: [6, 26, 46], 10: [6, 28, 50]}
_EC_BITS_M = 0b00                      # format information bits for level M

# GF(256) with the QR polynomial x^8 + x^4 + x^3 + x^2 + 1.
_EXP = [0] * 512
_LOG = [0] * 256
_x = 1
for _i in range(255):
    _EXP[_i] = _x
    _LOG[_x] = _i
    _x <<= 1
    if _x & 0x100:
        _x ^= 0x11D
for _i in range(255, 512):
    _EXP[_i] = _EXP[_i - 255]


def _mul(a, b):
    return 0 if a == 0 or b == 0 else _EXP[_LOG[a] + _LOG[b]]


def _rs_remainder(data, n):
    """Reed-Solomon error correction codewords for data (n of them)."""
    gen = [1]
    for i in range(n):                 # product of (x - 2^i)
        gen = [a ^ _mul(b, _EXP[i]) for a, b in zip(gen + [0], [0] + gen)]
    rem = [0] * n
    for byte in data:
        factor = byte ^ rem[0]
        rem = rem[1:] + [0]
        for i in range(n):
            rem[i] ^= _mul(gen[i + 1], factor)
    return rem


def _capacity(version):
    return sum(count * size for count, size in _EC_M[version][1])


def _codewords(data, version):
    """Data bits (mode, length, bytes, terminator, padding), split into blocks, interleaved with their ECC."""
    bits = [0, 1, 0, 0]                                    # byte mode
    length_bits = 8 if version <= 9 else 16
    bits += [(len(data) >> i) & 1 for i in range(length_bits - 1, -1, -1)]
    for byte in data:
        bits += [(byte >> i) & 1 for i in range(7, -1, -1)]
    cap = _capacity(version) * 8
    bits += [0] * min(4, cap - len(bits))
    bits += [0] * (-len(bits) % 8)
    words = [int("".join(map(str, bits[i:i + 8])), 2) for i in range(0, len(bits), 8)]
    pad = 0xEC
    while len(words) < cap // 8:
        words.append(pad)
        pad ^= 0xEC ^ 0x11
    ec_len, groups = _EC_M[version]
    blocks, pos = [], 0
    for count, size in groups:
        for _ in range(count):
            blocks.append(words[pos:pos + size])
            pos += size
    eccs = [_rs_remainder(b, ec_len) for b in blocks]
    out = []
    for i in range(max(len(b) for b in blocks)):
        out += [b[i] for b in blocks if i < len(b)]
    for i in range(ec_len):
        out += [e[i] for e in eccs]
    return out


def _bch(value, poly, bits):
    rem = value << bits
    top = poly.bit_length() - 1
    for i in range(rem.bit_length() - 1, top - 1, -1):
        if rem >> i & 1:
            rem ^= poly << (i - top)
    return (value << bits) | rem


_MASKS = [
    lambda r, c: (r + c) % 2 == 0, lambda r, c: r % 2 == 0, lambda r, c: c % 3 == 0,
    lambda r, c: (r + c) % 3 == 0, lambda r, c: (r // 2 + c // 3) % 2 == 0,
    lambda r, c: (r * c) % 2 + (r * c) % 3 == 0, lambda r, c: ((r * c) % 2 + (r * c) % 3) % 2 == 0,
    lambda r, c: ((r + c) % 2 + (r * c) % 3) % 2 == 0,
]


class _Grid:
    def __init__(self, version):
        self.version = version
        self.size = n = 17 + 4 * version
        self.dark = [[False] * n for _ in range(n)]
        self.fixed = [[False] * n for _ in range(n)]

    def set(self, r, c, dark):
        self.dark[r][c] = dark
        self.fixed[r][c] = True

    def function_patterns(self):
        n = self.size
        for i in range(n):                                  # timing patterns
            self.set(6, i, i % 2 == 0)
            self.set(i, 6, i % 2 == 0)
        for r0, c0 in ((0, 0), (0, n - 7), (n - 7, 0)):     # finders with their white separators
            for dr in range(-1, 8):
                for dc in range(-1, 8):
                    r, c = r0 + dr, c0 + dc
                    if 0 <= r < n and 0 <= c < n:
                        ring = max(abs(dr - 3), abs(dc - 3))
                        self.set(r, c, ring != 2 and ring != 4)
        pos = _ALIGN[self.version]
        for r in pos:
            for c in pos:
                if (r == 6 and c == 6) or (r == 6 and c == pos[-1]) or (r == pos[-1] and c == 6):
                    continue                                 # under a finder
                for dr in range(-2, 3):
                    for dc in range(-2, 3):
                        self.set(r + dr, c + dc, max(abs(dr), abs(dc)) != 1)
        self.format_bits(0)                                 # reserve the format areas
        if self.version >= 7:
            info = _bch(self.version, 0x1F25, 12)
            for i in range(18):
                bit = bool(info >> i & 1)
                a, b = n - 11 + i % 3, i // 3
                self.set(a, b, bit)
                self.set(b, a, bit)
        self.set(n - 8, 8, True)                            # the dark module

    def format_bits(self, mask):
        n = self.size
        info = _bch(_EC_BITS_M << 3 | mask, 0x537, 10) ^ 0x5412
        bit = [bool(info >> i & 1) for i in range(15)]
        for i in range(6):
            self.set(i, 8, bit[i])
        self.set(7, 8, bit[6])
        self.set(8, 8, bit[7])
        self.set(8, 7, bit[8])
        for i in range(9, 15):
            self.set(8, 14 - i, bit[i])
        for i in range(8):
            self.set(8, n - 1 - i, bit[i])
        for i in range(8, 15):
            self.set(n - 15 + i, 8, bit[i])

    def place(self, words):
        n = self.size
        bits = [(w >> (7 - i)) & 1 for w in words for i in range(8)]
        i = 0
        right = n - 1
        while right >= 1:
            if right == 6:
                right = 5
            for vert in range(n):
                for j in range(2):
                    c = right - j
                    upward = ((right + 1) & 2) == 0
                    r = n - 1 - vert if upward else vert
                    if not self.fixed[r][c]:
                        self.dark[r][c] = i < len(bits) and bits[i] == 1
                        i += 1
            right -= 2

    def masked(self, mask):
        f = _MASKS[mask]
        g = _Grid.__new__(_Grid)
        g.version, g.size = self.version, self.size
        g.dark = [[d ^ (not fx and f(r, c)) for c, (d, fx) in enumerate(zip(row, frow))]
                  for r, (row, frow) in enumerate(zip(self.dark, self.fixed))]
        g.fixed = [row[:] for row in self.fixed]
        g.format_bits(mask)
        return g


def _penalty(m):
    n = len(m)
    score = 0
    lines = m + [list(col) for col in zip(*m)]
    for line in lines:                                      # runs of 5 or more
        run, prev = 0, None
        for d in line:
            if d == prev:
                run += 1
            else:
                if run >= 5:
                    score += run - 2
                run, prev = 1, d
        if run >= 5:
            score += run - 2
        s = "".join("1" if d else "0" for d in line)       # finder-like patterns
        for pat in ("10111010000", "00001011101"):
            start = s.find(pat)
            while start != -1:
                score += 40
                start = s.find(pat, start + 1)
    for r in range(n - 1):                                  # 2x2 blocks
        for c in range(n - 1):
            if m[r][c] == m[r][c + 1] == m[r + 1][c] == m[r + 1][c + 1]:
                score += 3
    dark = sum(sum(row) for row in m)                       # balance of dark and light
    score += abs(dark * 20 - n * n * 10) // (n * n) * 10
    return score


def matrix(text, mask=None):
    """The QR code for text (UTF-8) as rows of booleans, without the quiet zone. mask (0-7) is for tests; by
    default the mask with the lowest penalty is used."""
    data = text.encode("utf-8")
    for version in range(1, 11):
        header = 4 + (8 if version <= 9 else 16)
        if header + 8 * len(data) <= _capacity(version) * 8:
            break
    else:
        raise ValueError(f"too long for a QR code here ({len(data)} bytes; at most 213)")
    grid = _Grid(version)
    grid.function_patterns()
    grid.place(_codewords(data, version))
    if mask is not None:
        return grid.masked(mask).dark
    best = min((grid.masked(m) for m in range(8)), key=lambda g: _penalty(g.dark))
    return best.dark


def svg(text, size=180, label=""):
    """An inline SVG of the QR code (4-module white quiet zone), size pixels wide, black on white."""
    m = matrix(text)
    n = len(m) + 8
    path = "".join(f"M{c + 4},{r + 4}h1v1h-1z" for r, row in enumerate(m) for c, d in enumerate(row) if d)
    title = f"<title>{label}</title>" if label else ""
    return (f'<svg class="qr" xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {n} {n}" width="{size}" '
            f'height="{size}" shape-rendering="crispEdges" role="img">{title}'
            f'<rect width="{n}" height="{n}" fill="#fff"/><path d="{path}" fill="#000"/></svg>')


def wifi_text(ssid):
    """The text phones read as "join this WiFi": an open network (no password), with \\ ; , : " escaped."""
    esc = "".join("\\" + ch if ch in '\\;,:"' else ch for ch in ssid)
    return f"WIFI:T:nopass;S:{esc};;"
