"""
Build a modified Ultimea Nova S50 (ULTIMEA U2120) v15.6 (v156) firmware package
based on stock v149.

Combines:
1. Base MCU firmware: stock v149 (keeps native 13 Bass levels BS-6..BS 6,
   silent Bluetooth chime with zero spoken prompts, and ARC/eARC mute/wakeup fixes).
2. 0-32 volume scale ported cleanly to v149:
   - master_vol_max set 100 -> 32, power-on safety caps (>90 -> 50) adjusted to (>28 -> 16),
     and AMP vol_cfg bStepNum bytes updated 100 -> 32.
   - Redistributed 33-step near-field/full-range curves (-65.0 dB to 0.0 dB L/R) with
     smooth ISO-226 equal-loudness subwoofer lift (+10.0 dB @ Vol 1 -> +5.0 dB mid -> 0.0 dB @ Vol 32).
3. app.bin .data AMP hardware patches:
   - +3.0 dB subwoofer chip 0x58 trim (47 -> 41) for both HW rev 2 and HW rev != 2.
   - Fixes 1-2 dB low-volume L/R channel mismatch on volume steps 2-5.
4. dsptool_config.xml custom 13-level Bass / Low-Volume Optical Loudness ladder
   across all 13 Bass modes (Bass 6..Bass -6), tightens crossover inside the active
   Bass module (En="1") to 230 Hz 4th-order Sub LPF + 200 Hz 4th-order Bar L/R HPF,
   and removes Dolby Filter3 subwoofer cuts.
5. Full v15.6 ("15.6" / "v156") MCU identity + version-check fix:
   - Outer manifest mcu_firmware.version = "15.6", version_check = 0
   - app.bin header code_version bumped 0xec1d -> 0xec36
   - Block 14 UI dialogs patched ('U156', 'MCU-156') and Block 15 patched ("15.6", (15, 6), 15).
   - Fixes stock sw_version_tick counter-stuck-at-3 bug so U156 opens every time.
6. Stock Bluetooth (v23) and HDMI (v25) firmware from v149 kept verbatim.
"""

import base64
import copy
import hashlib
import json
import os
import re
import struct
import sys
import xml.etree.ElementTree as ET

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(BASE_DIR, "v98_mod"))

from build_v98_mod import (  # noqa: E402
    OUTER_MAGIC_1,
    OUTER_MAGIC_2,
    OUTER_META_MODE,
    encode_dist,
    encode_len,
    sp_compress,
    sp_decompress,
    sum_u16_le,
    xor_mask,
)

V149_ZIP = os.path.join(BASE_DIR, "v149", "update.zip")
OUT_DIR = os.path.dirname(os.path.abspath(__file__))
OUT_ZIP = os.path.join(OUT_DIR, "update.zip")
ORIG_XML_PATH = os.path.join(OUT_DIR, "dsptool_config_orig.xml")
MOD_XML_PATH = os.path.join(OUT_DIR, "dsptool_config_mod.xml")

TBL149_OFF = 0x30D300
BLK149_BASE = 0x30D344
REGION149_LIMIT = 0x396F80

# Redistributed 33-step (vol=32..0) near-field/full-range curves (-65.0 dB to 0.0 dB L/R)
# with smooth ISO-226 equal-loudness subwoofer lift (+10.0 dB @ Vol 1 -> +5.0 dB mid -> 0.0 dB @ Vol 32)
VOL32_SUB_U16 = (
    24, 24, 24, 24, 24,
    30, 36, 42, 48, 54,
    60, 68, 76, 84, 92,
    99, 107, 114, 122, 131,
    140, 149, 158, 167, 176,
    185, 194, 204, 214, 224,
    234, 244, 255,
)
VOL32_LR_FLOATS = (
    0.0, -1.0, -2.0, -3.5, -5.0,
    -6.5, -8.0, -9.5, -11.0, -12.5,
    -14.0, -16.0, -18.0, -20.0, -22.0,
    -24.0, -26.0, -28.0, -30.0, -32.5,
    -35.0, -37.5, -40.0, -42.5, -45.0,
    -47.5, -50.0, -53.0, -56.0, -59.0,
    -62.0, -65.0, -81.0,
)

SUB_LPF_230 = {
    0: ("1;4;300;0;100;0;1;0;0;", "1;4;230;0;100;0;1;0;0;"),
    1: ("1;4;300;0;100;0;1;0;0;", "1;4;230;0;100;0;1;0;0;"),
}

BASS_PATCHES_V149: dict[str, dict[int, tuple[str, str]]] = {
    "Bass 6": {
        **SUB_LPF_230,
        2: ("1;1;200;30;7;0;1;0;0;", "1;1;180;65;7;0;1;0;0;"),
        3: ("0;4;180;0;10;0;1;0;0;", "1;3;65;25;10;0;1;0;0;"),
    },
    "Bass 5": {
        **SUB_LPF_230,
        2: ("1;1;200;20;7;0;1;0;0;", "1;1;180;60;7;0;1;0;0;"),
        3: ("0;4;180;0;10;0;1;0;0;", "1;3;65;20;10;0;1;0;0;"),
    },
    "Bass 4": {
        **SUB_LPF_230,
        2: ("1;1;200;10;7;0;1;0;0;", "1;1;180;50;7;0;1;0;0;"),
        3: ("0;4;180;0;10;0;1;0;0;", "1;3;65;15;10;0;1;0;0;"),
    },
    "Bass 3": {
        **SUB_LPF_230,
        2: ("1;1;200;0;7;0;1;0;0;", "1;1;200;40;7;0;1;0;0;"),
    },
    "Bass 2": {
        **SUB_LPF_230,
        2: ("1;1;200;-10;7;0;1;0;0;", "1;1;200;30;7;0;1;0;0;"),
    },
    "Bass 1": {
        **SUB_LPF_230,
        2: ("1;1;200;-20;7;0;1;0;0;", "1;1;200;15;7;0;1;0;0;"),
    },
    "Bass 0": {
        **SUB_LPF_230,
        2: ("1;1;200;-30;7;0;1;0;0;", "1;1;200;0;7;0;1;0;0;"),
    },
    "Bass -1": {
        **SUB_LPF_230,
        2: ("1;1;200;-40;7;0;1;0;0;", "1;1;200;-15;7;0;1;0;0;"),
    },
    "Bass -2": {
        **SUB_LPF_230,
        2: ("1;1;200;-50;7;0;1;0;0;", "1;1;200;-30;7;0;1;0;0;"),
    },
    "Bass -3": {
        **SUB_LPF_230,
        2: ("1;1;200;-60;7;0;1;0;0;", "1;1;200;-45;7;0;1;0;0;"),
    },
    "Bass -4": {
        **SUB_LPF_230,
        2: ("1;1;200;-70;7;0;1;0;0;", "1;1;200;-60;7;0;1;0;0;"),
    },
    "Bass -5": {
        **SUB_LPF_230,
        2: ("1;5;150;0;7;0;1;0;0;", "1;5;130;0;7;0;1;0;0;"),
    },
    "Bass -6": {
        **SUB_LPF_230,
        2: ("1;5;150;0;7;0;1;0;0;", "1;5;160;0;7;0;1;0;0;"),
        3: ("1;5;150;0;10;0;0;0;0;", "0;3;65;30;10;0;0;0;0;"),
    },
}

# Upgrade active Bar L/R HPF inside Bass (En="1", ch=0/1) from 2nd-order 150 Hz
# to 4th-order 200 Hz (-24 dB/oct) across all 13 Bass modes (Filter2 is En="0").
BASS_LR_HPF_200: dict[int, tuple[str, str]] = {
    0: ("1;5;150;20;100;0;1;0;0;", "1;5;200;0;100;0;1;0;0;"),
    1: ("0;5;150;0;100;0;1;0;0;", "1;5;200;0;100;0;1;0;0;"),
}
BASS_LR_PATCHES_V149: dict[str, dict[int, tuple[str, str]]] = {
    mode: BASS_LR_HPF_200 for mode in BASS_PATCHES_V149
}

FILTER3_PATCHES_V149: dict[str, dict[int, tuple[str, str]]] = {
    "Dolby_Movie": {0: ("1;0;21;-10;5;0;1;0;0;", "1;0;21;0;5;0;1;0;0;")},
    "Dolby_Music": {0: ("1;0;21;-20;5;0;1;0;0;", "1;0;21;0;5;0;1;0;0;")},
    "Dolby_Game": {0: ("1;0;21;-20;5;0;1;0;0;", "1;0;21;0;5;0;1;0;0;")},
}


def load_update_package(path: str) -> tuple[dict, dict[str, tuple[dict, bytes]]]:
    """Parse an update.zip container, verify slice MD5s, and return metadata and slices."""
    with open(path, "rb") as f:
        data = f.read()

    magic1, magic2, meta_mode, meta_len, _ = struct.unpack("<5I", data[:20])
    assert magic1 == OUTER_MAGIC_1 and magic2 == OUTER_MAGIC_2, f"Bad outer magic in {path}"
    assert meta_mode == OUTER_META_MODE, f"Unexpected meta_mode 0x{meta_mode:08x} in {path}"

    meta = json.loads(base64.b64decode(data[20 : 20 + meta_len]))
    payload = data[20 + meta_len :]

    slices: dict[str, tuple[dict, bytes]] = {}
    for item in meta["firmware"]["contents"]:
        sl = payload[item["offset"] : item["offset"] + item["size"]]
        assert len(sl) == item["size"], f"Truncated slice {item['type']} in {path}"
        assert hashlib.md5(sl).hexdigest() == item["md5"], f"MD5 mismatch for {item['type']} in {path}"
        slices[item["type"]] = (item, sl)
    return meta, slices


def patch_filter_node_channels(
    xml_text: str,
    node_name: str,
    has_filter_module: bool,
    expected_bands: int,
    channels: tuple[int, ...],
    patches: dict[str, dict[int, tuple[str, str]]],
) -> str:
    """Apply exact band replacements across the given channel indices inside a <CfgG> XML node."""
    node_start = xml_text.find(f'<CfgG Node="{node_name}" ')
    assert node_start >= 0, f'Could not find <CfgG Node="{node_name}">'
    node_end = xml_text.find("</CfgG>", node_start)
    assert node_end >= 0, f"Could not find closing </CfgG> for {node_name}"

    block = xml_text[node_start:node_end]
    mode_matches = list(re.finditer(r'<CfgI ModeName="([^"]+)"[^>]*>', block))
    mode_names = [m.group(1) for m in mode_matches]
    assert mode_names == list(patches.keys()), f"Unexpected {node_name} modes: {mode_names}"

    out_parts = []
    prev_pos = 0
    for idx, m in enumerate(mode_matches):
        m_name = m.group(1)
        m_start = m.start()
        m_end = mode_matches[idx + 1].start() if idx + 1 < len(mode_matches) else len(block)
        out_parts.append(block[prev_pos:m_start])
        mode_chunk = block[m_start:m_end]

        search_pos = 0
        if has_filter_module:
            search_pos = mode_chunk.find('<CfgI Module="Filter"')
            assert search_pos >= 0, f"Filter module missing in {node_name}/{m_name}"

        ch_spans = []
        max_ch = max(channels) + 1
        for _ in range(max_ch):
            cs = mode_chunk.find("<CfgI>\r\n", search_pos)
            assert cs >= 0, f"Channel block missing in {node_name}/{m_name}"
            ce = mode_chunk.find("</CfgI>", cs)
            assert ce >= 0, f"Channel closing tag missing in {node_name}/{m_name}"
            ch_spans.append((cs, ce + len("</CfgI>")))
            search_pos = ce + len("</CfgI>")

        edits = patches[m_name]
        mode_parts = []
        m_prev = 0
        for ch_idx, (ch_s, ch_e) in enumerate(ch_spans):
            mode_parts.append(mode_chunk[m_prev:ch_s])
            ch_chunk = mode_chunk[ch_s:ch_e]
            if ch_idx in channels and edits:
                band_matches = list(re.finditer(r'<CfgI Val="([^"]+)"/>', ch_chunk))
                assert len(band_matches) == expected_bands, (
                    f"Expected {expected_bands} bands in {node_name}/{m_name} ch={ch_idx}, got {len(band_matches)}"
                )
                ch_parts = []
                ch_prev = 0
                for b_idx, bm in enumerate(band_matches):
                    ch_parts.append(ch_chunk[ch_prev : bm.start()])
                    if b_idx in edits:
                        expected_old, new_val = edits[b_idx]
                        actual_old = bm.group(1)
                        assert actual_old == expected_old, (
                            f"{node_name}/{m_name} ch={ch_idx} band={b_idx}: "
                            f"expected '{expected_old}', got '{actual_old}'"
                        )
                        ch_parts.append(f'<CfgI Val="{new_val}"/>')
                    else:
                        ch_parts.append(bm.group(0))
                    ch_prev = bm.end()
                ch_parts.append(ch_chunk[ch_prev:])
                mode_parts.append("".join(ch_parts))
            else:
                mode_parts.append(ch_chunk)
            m_prev = ch_e
        mode_parts.append(mode_chunk[m_prev:])

        out_parts.append("".join(mode_parts))
        prev_pos = m_end

    out_parts.append(block[prev_pos:])
    return xml_text[:node_start] + "".join(out_parts) + xml_text[node_end:]


def patch_dsptool_xml_v149(xml_text: str) -> str:
    """Patch v149 Filter3 (remove Dolby cuts) and Bass (200Hz 4th-order Bar HPF + 230Hz Sub LPF + 13 levels)."""
    out = patch_filter_node_channels(xml_text, "Filter3", False, 20, (5,), FILTER3_PATCHES_V149)
    out = patch_filter_node_channels(out, "Bass", True, 16, (0, 1), BASS_LR_PATCHES_V149)
    out = patch_filter_node_channels(out, "Bass", True, 16, (5,), BASS_PATCHES_V149)
    ET.fromstring(out)
    return out


def extract_tokens(buf: bytes, start_off: int = 4) -> list[tuple]:
    """Decode a single-chunk Sunplus LZ77 stream into explicit literal/match tokens."""
    s3 = struct.unpack_from("<I", buf, start_off)[0]
    s2 = s3 & 0x000FFFFF
    if s2 == 0:
        s2 = 0x100000
    assert (s3 & 0x80000000) and not (s3 & 0x40000000), "Expected single compressed LZ77 chunk"
    s4 = struct.unpack_from("<I", buf, start_off + 4)[0]
    assert s2 != s4, "Expected compressed chunk (s2 != s4)"

    ptr = start_off + 8
    rem = s4
    out_len = 0
    t1 = -1
    t6 = 0
    t7 = 0

    def getbit() -> int:
        nonlocal ptr, t6, t7
        if t6 == 0:
            t7 = struct.unpack_from("<I", buf, ptr)[0]
            ptr += 4
            t6 = 1
        b = 1 if (t7 & t6) else 0
        t6 = (t6 << 1) & 0xFFFFFFFF
        return b

    tokens: list[tuple] = [("lit", 0, 1, buf[ptr])]
    ptr += 1
    out_len += 1
    rem -= 1
    t0 = -1

    while rem > 0:
        if getbit() == 0:
            tokens.append(("lit", out_len, 1, buf[ptr]))
            ptr += 1
            out_len += 1
            rem -= 1
            t0 = -1
        else:
            need_new_off = True
            if t0 < 0:
                s0 = 1
                if getbit() == 0:
                    need_new_off = False
            if need_new_off:
                t0_d = out_len
                s0 = 2
                t2 = 256
                t3 = 0
                a2 = 50 if t0_d > 440000 else 64
                a3 = buf[ptr]
                ptr += 1
                t4 = 0x005FFC00
                early = False
                t2 <<= 1
                while t2 < t0_d + a2:
                    if t2 & t4:
                        a2 = (a2 * 9) >> 3
                    t0_d += a2
                    if a3 < a2:
                        early = True
                        break
                    t3 -= a2
                    a2 <<= 1
                    a3 = (a3 << 1) | getbit()
                    t2 <<= 1
                if not early:
                    a1 = t2 - t0_d
                    if a3 >= a1:
                        a3 = ((a3 << 1) | getbit()) - a1
                dist = t3 + a3 + 1
                if dist >= 5400:
                    s0 = 3
                if dist > 439999:
                    s0 += 1
                t1 = -dist

            if getbit() == 0:
                length = s0 + getbit()
            else:
                a2 = 0
                while True:
                    a1 = (a2 << 1) | getbit()
                    b_cont = getbit()
                    a2 = a1 + 1
                    if b_cont == 0:
                        break
                length = s0 + a1 + 2

            dist = -t1
            tokens.append(("match", out_len, length, dist))
            out_len += length
            rem -= length
            t0 = length

    return tokens


def replay_compress(new_data: bytes, orig_tokens: list[tuple]) -> tuple[bytes, int]:
    """Recompress new_data replaying original LZ77 match tokens, falling back to literals on diffs."""
    n = len(new_data)
    out = bytearray()
    flag_pos = None
    flag_val = 0
    flag_bit = 0

    def put_bit(b: int) -> None:
        nonlocal flag_pos, flag_val, flag_bit
        if flag_pos is None:
            flag_pos = len(out)
            out.extend(b"\x00\x00\x00\x00")
            flag_val = 0
            flag_bit = 0
        if b:
            flag_val |= 1 << flag_bit
        flag_bit += 1
        if flag_bit == 32:
            struct.pack_into("<I", out, flag_pos, flag_val)
            flag_pos = None

    prev_was_lit = True
    last_dist = 1
    fallbacks = 0

    def emit_lit(byte_val: int) -> None:
        nonlocal prev_was_lit
        put_bit(0)
        out.append(byte_val)
        prev_was_lit = True

    first_tok = orig_tokens[0]
    assert first_tok[0] == "lit" and first_tok[1] == 0
    out.append(new_data[0])
    pos = 1

    for tok in orig_tokens[1:]:
        kind, t_pos, t_len, t_arg = tok
        assert t_pos == pos, f"Token desync at pos={pos}, expected {t_pos}"
        if kind == "lit":
            emit_lit(new_data[pos])
            pos += 1
            continue

        dist = t_arg
        match_ok = dist <= pos
        if match_ok:
            for k in range(t_len):
                if new_data[pos + k] != new_data[pos - dist + k]:
                    match_ok = False
                    break

        reuse = prev_was_lit and (dist == last_dist)
        s0 = 1 if reuse else (2 if dist < 5400 else (3 if dist <= 439999 else 4))
        if match_ok and t_len >= s0:
            put_bit(1)
            if reuse:
                put_bit(0)
            else:
                if prev_was_lit:
                    put_bit(1)
                first, ebits = encode_dist(pos, dist)
                out.append(first)
                for b in ebits:
                    put_bit(b)
                last_dist = dist
            for b in encode_len(t_len, s0):
                put_bit(b)
            pos += t_len
            prev_was_lit = False
        else:
            for k in range(t_len):
                emit_lit(new_data[pos + k])
                fallbacks += 1
            pos += t_len

    assert pos == n
    if flag_pos is not None:
        struct.pack_into("<I", out, flag_pos, flag_val)

    hdr = struct.pack("<3I", n, 0x80000000 | len(out), n)
    return hdr + bytes(out), fallbacks


def patch_words_checked(buf: bytearray, patches: list[tuple[int, int, int]], label: str) -> None:
    """Assert expected 32-bit LE MIPS words and overwrite them."""
    for off, expected, new_val in patches:
        got = struct.unpack_from("<I", buf, off)[0]
        assert got == expected, f"{label} @ 0x{off:05x}: expected 0x{expected:08x}, got 0x{got:08x}"
        struct.pack_into("<I", buf, off, new_val)


def patch_blk0_v149(blk0: bytes) -> bytes:
    """Patch v149 Block 0 volume index caps (100 -> 32) and 33-step Sub / L-R curves."""
    buf = bytearray(blk0)
    patch_words_checked(
        buf,
        [
            (0x0A508, 0x944400C8, 0x94440040),  # lhu a0, 200(v0) -> lhu a0, 64(v0)
            (0x0A614, 0x24030064, 0x24030020),  # addiu v1, zero, 100 -> 32
        ],
        "blk0_v149",
    )

    got_sub = struct.unpack_from("<4H", buf, 0x10798)
    assert got_sub == (24, 24, 24, 24), f"Unexpected blk0 sub table head: {got_sub}"
    struct.pack_into("<33H", buf, 0x10798, *VOL32_SUB_U16)

    got_lr = struct.unpack_from("<4f", buf, 0x10864)
    assert got_lr == (0.0, 0.0, 0.0, -0.5), f"Unexpected blk0 L/R float table head: {got_lr}"
    struct.pack_into("<33f", buf, 0x10864, *VOL32_LR_FLOATS)
    return bytes(buf)


def patch_blk14_v149(blk14: bytes) -> bytes:
    """Patch v149 Block 14 UI version display ('U149'/'MCU-149' -> 'U156'/'MCU-156')."""
    buf = bytearray(blk14)
    patch_words_checked(
        buf,
        [
            (0x070D8, 0x24020034, 0x24020035),  # '4' -> '5'
            (0x070E0, 0x24020039, 0x24020036),  # '9' -> '6' -> U156
            (0x0931C, 0x24070009, 0x24070006),  # minor 9 -> 6
            (0x0932C, 0x2406000E, 0x2406000F),  # major 14 -> 15 -> MCU-156
        ],
        "blk14_v149",
    )
    return bytes(buf)


def patch_ult149(ult149: bytes) -> bytes:
    """Patch v149 Block 15: master_vol_max=32, power-on cap <=28->16, v15.6/15 identity, and sw_version_tick reset."""
    buf = bytearray(ult149)
    patch_words_checked(
        buf,
        [
            # set_mcu_version "14.9" -> "15.6" (preceding '1' at 0x4bd60 & '.' at 0x4bd70 intact)
            (0x4BD68, 0x24020034, 0x24020035),
            (0x4BD7C, 0x24020039, 0x24020036),
            # set_master_vol_max(100 -> 32)
            (0x4C388, 0x24040064, 0x24040020),
            # compare_mcu_version(14, 9 -> 15, 6)
            (0x4FAEC, 0x2406000E, 0x2406000F),
            (0x4FAF0, 0x24070009, 0x24070006),
            # Power-on safety cap 1: >90 -> 50 becomes >28 -> 16
            (0x52CF4, 0x2842005B, 0x2842001D),
            (0x52D74, 0x24020032, 0x24020010),
            # Power-on safety cap 2: >90 -> 50 becomes >28 -> 16
            (0x5378C, 0x2842005B, 0x2842001D),
            (0x53808, 0x24020032, 0x24020010),
            # sw_version_tick (14 -> 15)
            (0x559D8, 0x2415000E, 0x2415000F),
            # Fix stock sw_version_tick stuck-at-3 bug: reset home->sw_version_tick = 0
            # in jal 0x0003277c delay slot (nop -> sb zero, 0x323c(s0))
            (0x559EC, 0x00000000, 0xA200323C),
            # Fix stock Music-button (0xe9) & factory-version (0x9a) hold counter stuck-at-21/41 bug:
            # reset home->byte_3243 = 0 in jal 0x00058538 delay slot (nop -> sb zero, 0x3243(a3)),
            # and shorten Music-button (0xe9) version-check hold threshold: 21 ticks (~6.5-7s) -> 8 ticks (~2.5s)
            (0x55E68, 0x00000000, 0xA0E03243),
            (0x5617C, 0x24020015, 0x24020008),
            (0x56190, 0x00000000, 0xA0E03243),
        ],
        "ult149",
    )
    return bytes(buf)


def recompress_patched_block(
    orig_comp: bytes, expected_dec_len: int, patch_fn, label: str
) -> tuple[bytes, int]:
    """Decompress stock block, patch it, replay-compress, and assert exact round-trip."""
    orig_dec = sp_decompress(orig_comp)
    assert len(orig_dec) == expected_dec_len, f"{label}: dec len {len(orig_dec)} != {expected_dec_len}"
    tokens = extract_tokens(orig_comp)
    mod_dec = patch_fn(orig_dec)
    new_comp, fallbacks = replay_compress(mod_dec, tokens)
    assert sp_decompress(new_comp) == mod_dec, f"{label}: LZ77 round-trip failed"
    return new_comp, fallbacks


def patch_app_bin_v149_to_v156(app_bin: bytes) -> tuple[bytes, dict]:
    """Apply AMP .data fixes, 0-32 volume scale, and v15.6 identity onto stock v149 app.bin."""
    assert len(app_bin) == 0x397000, f"Unexpected v149 app.bin size: 0x{len(app_bin):x}"
    app_hdr = bytearray(app_bin[:0x80])
    ab = bytearray(xor_mask(app_bin[0x80:]))

    orig_hdr_csum = struct.unpack_from("<I", app_hdr, 0x7C)[0]
    assert orig_hdr_csum == sum_u16_le(ab), "Stock v149 app.bin hdr[0x7c] checksum mismatch"

    orig_code_ver = struct.unpack_from("<I", app_hdr, 0x04)[0]
    assert orig_code_ver == 0x0000EC1D, f"Unexpected stock v149 code_version: 0x{orig_code_ver:x}"
    struct.pack_into("<I", app_hdr, 0x04, 0x0000EC36)

    # 1. Uncompressed .data AMP patches
    assert ab[0x301431:0x301433] == bytes([47, 47]), "Unexpected v149 amp_cfg_1 sub trim"
    ab[0x301431:0x301433] = bytes([41, 41])

    assert ab[0x305981:0x305983] == bytes([47, 47]), "Unexpected v149 amp_cfg_2 sub trim"
    ab[0x305981:0x305983] = bytes([41, 41])

    assert ab[0x300FFB:0x300FFF] == bytes([100, 108, 116, 122]), "Unexpected v149 vol_cfg_1 ch2_ref"
    assert ab[0x30105F:0x301063] == bytes([102, 110, 118, 126]), "Unexpected v149 vol_cfg_1 ch1_ref"
    ab[0x30105F:0x301063] = bytes([100, 108, 116, 122])

    for step_off in (0x300F8A, 0x300F90, 0x300F9D, 0x3054DA, 0x3054E0, 0x3054ED):
        assert ab[step_off] == 100, f"Expected bStepNum=100 at 0x{step_off:06x}, got {ab[step_off]}"
        ab[step_off] = 32

    # Wire mode_dialog (dialog_id=11, MUSC) key=0xe9 f3/f5 to home_wgt's version-check
    # release/hold handlers (0x8018c8fc / 0x8018c90c) so MUSC no longer swallows MUSIC holds.
    assert struct.unpack_from("<7I", ab, 0x2C70E8) == (
        1, 0xE9, 0, 0x8012C9A4, 0, 0, 0
    ), "Unexpected mode_dialog key=0xe9 entry"
    struct.pack_into("<I", ab, 0x2C70F8, 0x8018C8FC)
    struct.pack_into("<I", ab, 0x2C7100, 0x8018C90C)

    # 2. Extract all 16 blocks BEFORE modifying ab
    orig_tbl = struct.unpack_from("<17I", ab, TBL149_OFF)
    raw_slots = []
    for idx in range(16):
        s_off = BLK149_BASE + orig_tbl[idx]
        e_off = BLK149_BASE + orig_tbl[idx + 1]
        sl = bytes(ab[s_off:e_off])
        if idx in (0, 14, 15):
            s3 = struct.unpack_from("<I", sl, 4)[0]
            raw_slots.append(sl[: 12 + (s3 & 0xFFFFF)])
        else:
            raw_slots.append(sl)

    assert len(raw_slots[0]) == 147584
    assert len(raw_slots[14]) == 22708
    assert len(raw_slots[15]) == 114717

    new_b0, fb0 = recompress_patched_block(raw_slots[0], 445952, patch_blk0_v149, "blk0")
    new_b14, fb14 = recompress_patched_block(raw_slots[14], 67568, patch_blk14_v149, "blk14")
    new_b15, fb15 = recompress_patched_block(raw_slots[15], 373936, patch_ult149, "blk15")

    # 3. Repack all 16 blocks contiguously from BLK149_BASE (4-byte aligned between blocks)
    out_blocks = [new_b0] + raw_slots[1:14] + [new_b14, new_b15]
    new_tbl = [0]
    cur = BLK149_BASE
    for idx, blk in enumerate(out_blocks):
        ab[cur : cur + len(blk)] = blk
        end_pos = cur + len(blk)
        if idx < 15:
            next_start = (end_pos + 3) & ~3
            ab[end_pos:next_start] = b"\x00" * (next_start - end_pos)
            new_tbl.append(next_start - BLK149_BASE)
            cur = next_start
        else:
            end_align4 = (end_pos + 3) & ~3
            end_align16 = (end_pos + 15) & ~15
            assert end_align16 <= REGION149_LIMIT, (
                f"Patched blocks end 0x{end_align16:x} exceeds limit 0x{REGION149_LIMIT:x}"
            )
            ab[end_pos:end_align16] = b"\x00" * (end_align16 - end_pos)
            ab[end_align16:REGION149_LIMIT] = b"\x01" * (REGION149_LIMIT - end_align16)
            new_tbl.append(end_align4 - BLK149_BASE)

    struct.pack_into("<17I", ab, TBL149_OFF, *new_tbl)

    new_hdr_csum = sum_u16_le(ab)
    struct.pack_into("<I", app_hdr, 0x7C, new_hdr_csum)
    new_app_bin = bytes(app_hdr) + xor_mask(ab)
    assert len(new_app_bin) == len(app_bin)

    stats = {
        "b0": (len(raw_slots[0]), len(new_b0), fb0),
        "b14": (len(raw_slots[14]), len(new_b14), fb14),
        "b15": (len(raw_slots[15]), len(new_b15), fb15),
        "end_align4": BLK149_BASE + new_tbl[16],
        "spare": REGION149_LIMIT - ((BLK149_BASE + new_tbl[16] + 15) & ~15),
        "app_csum_hdr": new_hdr_csum,
    }
    return new_app_bin, stats


def main() -> None:
    os.makedirs(OUT_DIR, exist_ok=True)
    meta_v149, slices_v149 = load_update_package(V149_ZIP)

    bt_item, bt_fw = slices_v149["bt_firmware"]
    hdmi_item, hdmi_fw = slices_v149["hdmi_firmware"]
    mcu_item, mcu_raw_v149 = slices_v149["mcu_firmware"]
    mcu_fw = bytearray(mcu_raw_v149)

    assert mcu_fw[:16].startswith(b"HDR_PART_MAP")
    parts = {}
    for idx in range(3):
        off = 0x20 + idx * 0x30
        pname = mcu_fw[off : off + 24].split(b"\x00")[0].decode("ascii")
        fo, psz, ro, dsz, csum, flg = struct.unpack("<6I", mcu_fw[off + 24 : off + 48])
        assert sum_u16_le(bytes(mcu_fw[fo : fo + dsz])) == csum, f"Stock csum mismatch for {pname}"
        parts[pname] = (off, fo, psz, ro, dsz, csum, flg)

    # 1. Patch dsptool_config.xml
    _, dsp_fo, dsp_psz, _, dsp_dsz, _, _ = parts["dsptool_config.xml"]
    orig_xml_bytes = sp_decompress(xor_mask(bytes(mcu_fw[dsp_fo : dsp_fo + dsp_dsz])))
    with open(ORIG_XML_PATH, "wb") as f:
        f.write(orig_xml_bytes)

    mod_xml_text = patch_dsptool_xml_v149(orig_xml_bytes.decode("utf-8"))
    mod_xml_bytes = mod_xml_text.encode("utf-8")
    with open(MOD_XML_PATH, "wb") as f:
        f.write(mod_xml_bytes)

    comp_xml = sp_compress(mod_xml_bytes)
    assert len(comp_xml) <= dsp_psz, f"Compressed XML ({len(comp_xml)}) exceeds slot ({dsp_psz})"
    assert len(comp_xml) % 2 == 0
    assert sp_decompress(comp_xml) == mod_xml_bytes, "dsptool_config.xml LZ77 round-trip failed!"

    slot_plain = comp_xml + b"\x00" * (dsp_psz - len(comp_xml))
    slot_xored = xor_mask(slot_plain)
    dsp_csum = sum_u16_le(slot_xored[: len(comp_xml)])

    mcu_fw[dsp_fo : dsp_fo + dsp_psz] = slot_xored
    struct.pack_into("<I", mcu_fw, 0x50 + 24 + 12, len(comp_xml))
    struct.pack_into("<I", mcu_fw, 0x50 + 24 + 16, dsp_csum)

    # 2. Patch app.bin
    _, app_fo, app_psz, _, app_dsz, _, _ = parts["app.bin"]
    assert app_psz == app_dsz
    new_app_bin, stats = patch_app_bin_v149_to_v156(bytes(mcu_fw[app_fo : app_fo + app_dsz]))
    app_part_csum = sum_u16_le(new_app_bin)

    mcu_fw[app_fo : app_fo + app_dsz] = new_app_bin
    struct.pack_into("<I", mcu_fw, 0x80 + 24 + 16, app_part_csum)
    new_mcu = bytes(mcu_fw)
    assert len(new_mcu) == len(mcu_raw_v149) == 4120576

    # 3. Rebuild outer container (clone v149 manifest, version_check=0, mcu="15.6")
    bt_entry = dict(bt_item)
    hdmi_entry = dict(hdmi_item)
    mcu_entry = dict(mcu_item)

    bt_entry["offset"] = 0
    hdmi_entry["offset"] = len(bt_fw)
    mcu_entry["offset"] = len(bt_fw) + len(hdmi_fw)
    mcu_entry["size"] = len(new_mcu)
    mcu_entry["md5"] = hashlib.md5(new_mcu).hexdigest()
    mcu_entry["version"] = "15.6"

    out_meta = copy.deepcopy(meta_v149)
    out_meta["version_check"] = 0
    out_meta["firmware"]["contents"] = [bt_entry, hdmi_entry, mcu_entry]

    meta_json = json.dumps(out_meta, separators=(",", ":")).encode("utf-8")
    meta_b64 = base64.b64encode(meta_json)
    outer_hdr = struct.pack("<5I", OUTER_MAGIC_1, OUTER_MAGIC_2, OUTER_META_MODE, len(meta_b64), 0)

    out_data = outer_hdr + meta_b64 + bt_fw + hdmi_fw + new_mcu
    with open(OUT_ZIP, "wb") as f:
        f.write(out_data)

    print(f"Built {OUT_ZIP} ({len(out_data)} bytes)")
    print(f"  bt_firmware:   v{bt_entry['version']} ({len(bt_fw)}B, md5={bt_entry['md5']}) [v149]")
    print(f"  hdmi_firmware: v{hdmi_entry['version']} ({len(hdmi_fw)}B, md5={hdmi_entry['md5']}) [v149]")
    print(f"  dsptool_config.xml: {len(orig_xml_bytes)} -> {len(mod_xml_bytes)}B XML, comp={len(comp_xml)}B / {dsp_psz}B, csum=0x{dsp_csum:08x}")
    print(
        f"  app.bin: b0={stats['b0'][0]}->{stats['b0'][1]}(fb={stats['b0'][2]}), "
        f"b14={stats['b14'][0]}->{stats['b14'][1]}(fb={stats['b14'][2]}), "
        f"b15={stats['b15'][0]}->{stats['b15'][1]}(fb={stats['b15'][2]}), "
        f"end4=0x{stats['end_align4']:x} (spare={stats['spare']}B), "
        f"hdr_csum=0x{stats['app_csum_hdr']:08x}, part_csum=0x{app_part_csum:08x}"
    )
    print(f"  mcu_firmware:  v{mcu_entry['version']} ({len(new_mcu)}B, md5={mcu_entry['md5']})")


if __name__ == "__main__":
    main()
