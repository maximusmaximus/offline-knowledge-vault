"""Zero-dependency pure-Python QR Code generator (Byte mode, versions 1–10, ECC L/M).

Produces SVG, terminal ASCII, and pure-stdlib PNG bytes completely offline for LAN device
pairing codes and printable Household Quick-Join Cards.
"""
from __future__ import annotations

import struct
import zlib
from typing import Iterable

# GF(256) with primitive polynomial 0x11D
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


def _gf_mul(a: int, b: int) -> int:
    if a == 0 or b == 0:
        return 0
    return _EXP[_LOG[a] + _LOG[b]]


def _rs_gen_poly(degree: int) -> list[int]:
    poly = [1]
    for i in range(degree):
        nxt = [0] * (len(poly) + 1)
        root = _EXP[i]
        for j, coef in enumerate(poly):
            nxt[j] ^= coef
            nxt[j + 1] ^= _gf_mul(coef, root)
        poly = nxt
    return poly


def _rs_encode(data: bytes, ec_len: int) -> bytes:
    gen = _rs_gen_poly(ec_len)
    buf = list(data) + [0] * ec_len
    for i in range(len(data)):
        coef = buf[i]
        if coef != 0:
            for j in range(1, len(gen)):
                buf[i + j] ^= _gf_mul(gen[j], coef)
    return bytes(buf[len(data):])


# Table: (version, ecc) -> (total_data_cw, ec_cw_per_block, g1_blocks, g1_data_cw, g2_blocks, g2_data_cw)
_QR_SPECS: dict[tuple[int, str], tuple[int, int, int, int, int, int]] = {
    (1, "L"): (19, 7, 1, 19, 0, 0),
    (2, "L"): (34, 10, 1, 34, 0, 0),
    (3, "L"): (55, 15, 1, 55, 0, 0),
    (4, "L"): (80, 20, 1, 80, 0, 0),
    (5, "L"): (108, 26, 1, 108, 0, 0),
    (6, "L"): (136, 18, 2, 68, 0, 0),
    (7, "L"): (156, 20, 2, 78, 0, 0),
    (8, "L"): (194, 24, 2, 97, 0, 0),
    (9, "L"): (232, 30, 2, 116, 0, 0),
    (10, "L"): (274, 18, 2, 68, 2, 69),
    (1, "M"): (16, 10, 1, 16, 0, 0),
    (2, "M"): (28, 16, 1, 28, 0, 0),
    (3, "M"): (44, 26, 1, 44, 0, 0),
    (4, "M"): (64, 18, 2, 32, 0, 0),
    (5, "M"): (86, 24, 2, 43, 0, 0),
    (6, "M"): (108, 16, 4, 27, 0, 0),
    (7, "M"): (124, 18, 4, 31, 0, 0),
    (8, "M"): (154, 22, 2, 38, 2, 39),
    (9, "M"): (182, 22, 3, 36, 2, 37),
    (10, "M"): (216, 26, 4, 43, 1, 44),
}

_ALIGNMENT_CENTERS: dict[int, list[int]] = {
    1: [],
    2: [6, 18],
    3: [6, 22],
    4: [6, 26],
    5: [6, 30],
    6: [6, 34],
    7: [6, 22, 38],
    8: [6, 24, 42],
    9: [6, 26, 46],
    10: [6, 28, 50],
}

# Precomputed 18-bit version info for versions 7..10 (BCH(18, 6))
def _bch_version(ver: int) -> int:
    val = ver << 12
    rem = val
    for i in range(17, 11, -1):
        if rem & (1 << i):
            rem ^= 0x1F25 << (i - 12)
    return val | rem


# 15-bit format info (BCH(15, 5) XOR 0x5412), L=01, M=00
def _bch_format(ecc: str, mask_id: int) -> int:
    ec_bits = 0b01 if ecc == "L" else 0b00
    data = (ec_bits << 3) | (mask_id & 0x7)
    val = data << 10
    rem = val
    for i in range(14, 9, -1):
        if rem & (1 << i):
            rem ^= 0x537 << (i - 10)
    return (val | rem) ^ 0x5412


def _select_version(byte_len: int, ecc: str) -> int:
    for ver in range(1, 11):
        total_data_cw = _QR_SPECS[(ver, ecc)][0]
        # Mode (4) + length (8 for v1-9, 16 for v10+) + byte_len*8 <= total_data_cw*8
        len_bits = 8 if ver <= 9 else 16
        if 4 + len_bits + byte_len * 8 <= total_data_cw * 8:
            return ver
    raise ValueError(f"QR payload too long ({byte_len} bytes; max ~271 bytes for ECC {ecc})")


def _encode_codewords(payload: bytes, ver: int, ecc: str) -> list[int]:
    total_data_cw, ec_per_block, g1_b, g1_len, g2_b, g2_len = _QR_SPECS[(ver, ecc)]
    bits: list[int] = []

    def push(val: int, nbits: int) -> None:
        for i in range(nbits - 1, -1, -1):
            bits.append((val >> i) & 1)

    push(0b0100, 4)  # Byte mode
    push(len(payload), 8 if ver <= 9 else 16)
    for b in payload:
        push(b, 8)
    # Terminator (up to 4 zeros)
    max_bits = total_data_cw * 8
    term = min(4, max_bits - len(bits))
    push(0, term)
    # Byte align
    if len(bits) % 8:
        push(0, 8 - (len(bits) % 8))

    data_bytes = bytearray()
    for i in range(0, len(bits), 8):
        val = 0
        for j in range(8):
            val = (val << 1) | bits[i + j]
        data_bytes.append(val)

    pad_idx = 0
    while len(data_bytes) < total_data_cw:
        data_bytes.append(0xEC if (pad_idx % 2 == 0) else 0x11)
        pad_idx += 1

    # Split into blocks and compute Reed-Solomon EC codewords
    data_blocks: list[bytes] = []
    ec_blocks: list[bytes] = []
    pos = 0
    for _ in range(g1_b):
        blk = bytes(data_bytes[pos : pos + g1_len])
        pos += g1_len
        data_blocks.append(blk)
        ec_blocks.append(_rs_encode(blk, ec_per_block))
    for _ in range(g2_b):
        blk = bytes(data_bytes[pos : pos + g2_len])
        pos += g2_len
        data_blocks.append(blk)
        ec_blocks.append(_rs_encode(blk, ec_per_block))

    # Interleave data & EC codewords
    interleaved: list[int] = []
    max_data = max(len(b) for b in data_blocks)
    for i in range(max_data):
        for b in data_blocks:
            if i < len(b):
                interleaved.append(b[i])
    for i in range(ec_per_block):
        for eb in ec_blocks:
            interleaved.append(eb[i])
    return interleaved


def _place_function_patterns(ver: int) -> tuple[list[list[bool]], list[list[bool]]]:
    size = 17 + 4 * ver
    mods = [[False] * size for _ in range(size)]
    func = [[False] * size for _ in range(size)]

    def set_f(r: int, c: int, val: bool) -> None:
        if 0 <= r < size and 0 <= c < size:
            mods[r][c] = val
            func[r][c] = True

    def finder(tr: int, tc: int) -> None:
        for dr in range(-1, 8):
            for dc in range(-1, 8):
                r, c = tr + dr, tc + dc
                if not (0 <= r < size and 0 <= c < size):
                    continue
                if 0 <= dr <= 6 and 0 <= dc <= 6:
                    on_outer = dr in (0, 6) or dc in (0, 6)
                    in_center = 2 <= dr <= 4 and 2 <= dc <= 4
                    set_f(r, c, on_outer or in_center)
                else:
                    set_f(r, c, False)

    finder(0, 0)
    finder(0, size - 7)
    finder(size - 7, 0)

    # Alignment patterns
    centers = _ALIGNMENT_CENTERS[ver]
    for cr in centers:
        for cc in centers:
            if (cr == 6 and cc == 6) or (cr == 6 and cc == centers[-1]) or (cr == centers[-1] and cc == 6):
                continue
            for dr in range(-2, 3):
                for dc in range(-2, 3):
                    is_dark = max(abs(dr), abs(dc)) in (0, 2)
                    set_f(cr + dr, cc + dc, is_dark)

    # Timing patterns
    for i in range(8, size - 8):
        set_f(6, i, i % 2 == 0)
        set_f(i, 6, i % 2 == 0)

    # Reserve format info strips & dark module
    for i in range(9):
        if not func[8][i]:
            set_f(8, i, False)
        if not func[i][8]:
            set_f(i, 8, False)
    for i in range(8):
        set_f(8, size - 1 - i, False)
        set_f(size - 1 - i, 8, False)
    set_f(4 * ver + 9, 8, True)

    # Version info for v7+
    if ver >= 7:
        vbits = _bch_version(ver)
        for i in range(18):
            bit = bool((vbits >> i) & 1)
            r = i // 3
            c = size - 11 + (i % 3)
            set_f(r, c, bit)
            set_f(c, r, bit)

    return mods, func


def _apply_format_bits(mods: list[list[bool]], ecc: str, mask_id: int) -> None:
    size = len(mods)
    fmt = _bch_format(ecc, mask_id)
    # Around top-left finder
    for i in range(0, 6):
        mods[8][i] = bool((fmt >> i) & 1)
    mods[8][7] = bool((fmt >> 6) & 1)
    mods[8][8] = bool((fmt >> 7) & 1)
    mods[7][8] = bool((fmt >> 8) & 1)
    for i in range(9, 15):
        mods[14 - i][8] = bool((fmt >> i) & 1)
    # Bottom-left vertical & top-right horizontal
    for i in range(0, 7):
        mods[size - 1 - i][8] = bool((fmt >> i) & 1)
    for i in range(7, 15):
        mods[8][size - 15 + i] = bool((fmt >> i) & 1)


def _mask_cond(mask_id: int, r: int, c: int) -> bool:
    if mask_id == 0:
        return (r + c) % 2 == 0
    if mask_id == 1:
        return r % 2 == 0
    if mask_id == 2:
        return c % 3 == 0
    if mask_id == 3:
        return (r + c) % 3 == 0
    if mask_id == 4:
        return (r // 2 + c // 3) % 2 == 0
    if mask_id == 5:
        return ((r * c) % 2) + ((r * c) % 3) == 0
    if mask_id == 6:
        return (((r * c) % 2) + ((r * c) % 3)) % 2 == 0
    return (((r + c) % 2) + ((r * c) % 3)) % 2 == 0


def _penalty_score(mods: list[list[bool]]) -> int:
    n = len(mods)
    score = 0
    # Rule 1: runs of 5+
    for line in mods:
        run = 1
        for i in range(1, n):
            if line[i] == line[i - 1]:
                run += 1
            else:
                if run >= 5:
                    score += run - 2
                run = 1
        if run >= 5:
            score += run - 2
    for c in range(n):
        run = 1
        for r in range(1, n):
            if mods[r][c] == mods[r - 1][c]:
                run += 1
            else:
                if run >= 5:
                    score += run - 2
                run = 1
        if run >= 5:
            score += run - 2
    # Rule 2: 2x2 blocks
    for r in range(n - 1):
        for c in range(n - 1):
            v = mods[r][c]
            if v == mods[r][c + 1] == mods[r + 1][c] == mods[r + 1][c + 1]:
                score += 3
    # Rule 3: finder-like patterns
    p1 = [True, False, True, True, True, False, True, False, False, False, False]
    p2 = [False, False, False, False, True, False, True, True, True, False, True]
    for line in mods:
        for i in range(n - 10):
            seg = line[i : i + 11]
            if seg == p1 or seg == p2:
                score += 40
    for c in range(n):
        col = [mods[r][c] for r in range(n)]
        for i in range(n - 10):
            seg = col[i : i + 11]
            if seg == p1 or seg == p2:
                score += 40
    # Rule 4: dark balance
    dark = sum(1 for row in mods for v in row if v)
    pct = (dark * 100) / (n * n)
    score += int(abs(pct - 50) // 5) * 10
    return score


def encode_qr_matrix(text: str, ecc: str = "M") -> list[list[bool]]:
    """Encode a UTF-8 string into a square boolean QR code matrix."""
    ec = ecc.upper()
    if ec not in ("L", "M"):
        raise ValueError("Supported ECC levels are 'L' and 'M'")
    payload = text.encode("utf-8")
    ver = _select_version(len(payload), ec)
    codewords = _encode_codewords(payload, ver, ec)
    base_mods, func = _place_function_patterns(ver)
    size = len(base_mods)

    # Zig-zag data bit placement
    data_bits = [(cw >> b) & 1 for cw in codewords for b in range(7, -1, -1)]
    bi = 0
    col = size - 1
    upward = True
    while col > 0:
        if col == 6:
            col -= 1
        rows: Iterable[int] = range(size - 1, -1, -1) if upward else range(size)
        for r in rows:
            for dc in (0, -1):
                cc = col + dc
                if not func[r][cc]:
                    if bi < len(data_bits):
                        base_mods[r][cc] = bool(data_bits[bi])
                        bi += 1
        col -= 2
        upward = not upward

    best_score = 1 << 30
    best_grid: list[list[bool]] = base_mods
    for mid in range(8):
        grid = [row[:] for row in base_mods]
        for r in range(size):
            for c in range(size):
                if not func[r][c] and _mask_cond(mid, r, c):
                    grid[r][c] = not grid[r][c]
        _apply_format_bits(grid, ec, mid)
        sc = _penalty_score(grid)
        if sc < best_score:
            best_score = sc
            best_grid = grid
    return best_grid


def qr_svg(
    text: str,
    *,
    ecc: str = "M",
    box_size: int = 6,
    border: int = 4,
    dark: str = "#0f172a",
    light: str = "#ffffff",
) -> str:
    """Render QR code as a crisp, self-contained inline SVG string."""
    mat = encode_qr_matrix(text, ecc=ecc)
    n = len(mat)
    dim = (n + border * 2) * box_size
    parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {dim} {dim}" '
        f'width="{dim}" height="{dim}" shape-rendering="crispEdges" role="img" aria-label="QR Code">',
        f'<rect width="{dim}" height="{dim}" fill="{light}"/>',
    ]
    d_cmds: list[str] = []
    for r, row in enumerate(mat):
        y = (r + border) * box_size
        c = 0
        while c < n:
            if row[c]:
                start = c
                while c < n and row[c]:
                    c += 1
                x = (start + border) * box_size
                w = (c - start) * box_size
                d_cmds.append(f"M{x},{y}h{w}v{box_size}h{-w}z")
            else:
                c += 1
    if d_cmds:
        parts.append(f'<path fill="{dark}" d="{" ".join(d_cmds)}"/>')
    parts.append("</svg>")
    return "".join(parts)


def qr_ascii(text: str, *, ecc: str = "M", border: int = 2) -> str:
    """Render QR code using Unicode half-blocks for terminal display."""
    mat = encode_qr_matrix(text, ecc=ecc)
    n = len(mat)
    padded_w = n + border * 2
    grid = [[False] * padded_w for _ in range(border)]
    for row in mat:
        grid.append([False] * border + row + [False] * border)
    grid.extend([[False] * padded_w for _ in range(border)])
    lines: list[str] = []
    for r in range(0, len(grid), 2):
        top = grid[r]
        bot = grid[r + 1] if r + 1 < len(grid) else [False] * padded_w
        chars: list[str] = []
        for t, b in zip(top, bot):
            if t and b:
                chars.append(" ")
            elif t and not b:
                chars.append("▄")
            elif not t and b:
                chars.append("▀")
            else:
                chars.append("█")
        lines.append("".join(chars))
    return "\n".join(lines)


def _png_chunk(tag: bytes, data: bytes) -> bytes:
    crc = zlib.crc32(tag + data) & 0xFFFFFFFF
    return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", crc)


def qr_png_bytes(
    text: str,
    *,
    ecc: str = "M",
    box_size: int = 6,
    border: int = 4,
    dark: tuple[int, int, int] = (15, 23, 42),
    light: tuple[int, int, int] = (255, 255, 255),
) -> bytes:
    """Render QR code to raw RGB PNG bytes using Python stdlib only."""
    mat = encode_qr_matrix(text, ecc=ecc)
    n = len(mat)
    dim = (n + border * 2) * box_size
    dark_px = bytes(dark)
    light_px = bytes(light)
    rows: list[bytes] = []
    light_row = b"\x00" + (light_px * dim)
    for _ in range(border * box_size):
        rows.append(light_row)
    for r in mat:
        scan = bytearray(b"\x00")
        scan.extend(light_px * (border * box_size))
        for cell in r:
            scan.extend((dark_px if cell else light_px) * box_size)
        scan.extend(light_px * (border * box_size))
        line_b = bytes(scan)
        for _ in range(box_size):
            rows.append(line_b)
    for _ in range(border * box_size):
        rows.append(light_row)
    ihdr = struct.pack(">IIBBBBB", dim, dim, 8, 2, 0, 0, 0)
    idat = zlib.compress(b"".join(rows), level=6)
    return b"\x89PNG\r\n\x1a\n" + _png_chunk(b"IHDR", ihdr) + _png_chunk(b"IDAT", idat) + _png_chunk(b"IEND", b"")
