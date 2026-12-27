"""
Build Ultimea Nova S50 (ULTIMEA U2120) custom firmware v15.7 (v157_mod/update.zip)
based cleanly on stock v149/update.zip.

Combines everything in v156_mod plus:
1. Option 1 deep-standby hardware SPDIF auto-wakeup (ab @ 0x305B9A: 0x12 -> 0x52).
2. Dark standby LED (turns off '-' and powers off TM1629 in standby; keeps '----' on boot/wake).
3. Hold-MOVIE (~2s) auto-sleep timer selector with persistent NVRAM storage (offset 214):
   Cycles: 15M -> 30M -> 1H -> 2H -> 3H -> 6H -> 12H -> 24H (default on fresh flash: 24H).
   Works both from home screen and while mode_dialog (MUSC/MOVI/GAME/DLOG) is open.
4. Bass press-and-hold repeat support (0xD3/0xD4/0xD5 in home_wgt & bass_volume_dialog,
   plus clearing stale Window-4 blockers in volume_wgt).
5. Optical (OPT, src[0]) auto-standby checks live SPDIF carrier lock (916(gp) != 0,
   red light on/off) instead of PCM audio silence/energy, so silence while PC is on never sleeps.
6. Full v15.7 / U157 / MCU-157 identity (code_version=0xec37, mcu_firmware.version="15.7").

All outputs are written strictly inside v157_mod/.
"""

import base64
import copy
import hashlib
import json
import os
import struct
import sys

OUT_DIR = os.path.dirname(os.path.abspath(__file__))
BASE_DIR = os.path.dirname(OUT_DIR)
sys.path.insert(0, os.path.join(BASE_DIR, "v156_mod"))

from build_v156_mod import (  # noqa: E402
    BLK149_BASE,
    OUTER_MAGIC_1,
    OUTER_MAGIC_2,
    OUTER_META_MODE,
    REGION149_LIMIT,
    TBL149_OFF,
    V149_ZIP,
    load_update_package,
    patch_blk0_v149,
    patch_blk14_v149,
    patch_dsptool_xml_v149,
    patch_ult149,
    patch_words_checked,
    recompress_patched_block,
    sp_compress,
    sp_decompress,
    sum_u16_le,
    xor_mask,
)

OUT_ZIP = os.path.join(OUT_DIR, "update.zip")

# board_cfg (VA 0x801d896c, ab offset 0x305a9c) + 252 (standby sub-struct) + 2 (wakeup_cfg u16 LE)
BOARD_CFG_STANDBY_OFF = 0x305B98
WAKEUP_CFG_OFF = 0x305B9A
EXPECTED_STANDBY_BYTES = bytes([0x01, 0x03, 0x12, 0x00, 0x0A, 0x00, 0xC8, 0x00])
NEW_WAKEUP_CFG_LO = 0x52  # 0x0012 -> 0x0052 (enable SPDIF bits [7:6]=1 => 0x0040)

# blk15 VA base and isolated code cave (replaces unused UART CLI cmd_baud)
B15_VA = 0x80136800
CAVE_OFF = 0x5AFFC
CAVE_END = 0x5B248
CAVE_VA = B15_VA + CAVE_OFF  # 0x801917FC
CAVE_SIZE = CAVE_END - CAVE_OFF  # 588 bytes

TICKS_TBL = (30, 90, 180, 360, 720, 1080, 2160, 4320, 8640)  # 10s ticks: 5m..24h
LABEL_TBL = (
    b"  5M\x00\x00\x00\x00",
    b" 15M\x00\x00\x00\x00",
    b" 30M\x00\x00\x00\x00",
    b"  1H\x00\x00\x00\x00",
    b"  2H\x00\x00\x00\x00",
    b"  3H\x00\x00\x00\x00",
    b"  6H\x00\x00\x00\x00",
    b" 12H\x00\x00\x00\x00",
    b" 24H\x00\x00\x00\x00",
)

# Register numbers
ZERO = 0
V0, V1 = 2, 3
A0, A1, A2, A3 = 4, 5, 6, 7
T0, T1 = 8, 9
S0, S1, S2 = 16, 17, 18
GP, SP, RA = 28, 29, 31


# --- Minimal MIPS32 LE encoder + 2-pass label assembler ---
def _r(fn, rd=0, rs=0, rt=0, sh=0):
    return ((rs & 31) << 21) | ((rt & 31) << 16) | ((rd & 31) << 11) | ((sh & 31) << 6) | (fn & 63)


def _i(op, rs, rt, imm):
    return ((op & 63) << 26) | ((rs & 31) << 21) | ((rt & 31) << 16) | (imm & 0xFFFF)


def _j(op, target_va):
    return ((op & 63) << 26) | ((target_va >> 2) & 0x03FFFFFF)


def nop():
    return 0


def sll(rd, rt, sh):
    return _r(0x00, rd=rd, rt=rt, sh=sh)


def jr(rs):
    return _r(0x08, rs=rs)


def addu(rd, rs, rt):
    return _r(0x21, rd=rd, rs=rs, rt=rt)


def jal(target_va):
    return _j(0x03, target_va)


def beq(rs, rt, label):
    return ("B", 0x04, rs, rt, label)


def bne(rs, rt, label):
    return ("B", 0x05, rs, rt, label)


def blez(rs, label):
    return ("B", 0x06, rs, 0, label)


def addiu(rt, rs, imm):
    assert -32768 <= imm <= 32767
    return _i(0x09, rs, rt, imm)


def sltiu(rt, rs, imm):
    assert -32768 <= imm <= 32767
    return _i(0x0B, rs, rt, imm)


def andi(rt, rs, imm):
    assert 0 <= imm <= 0xFFFF
    return _i(0x0C, rs, rt, imm)


def ori(rt, rs, imm):
    assert 0 <= imm <= 0xFFFF
    return _i(0x0D, rs, rt, imm)


def lui(rt, imm):
    assert 0 <= imm <= 0xFFFF
    return _i(0x0F, 0, rt, imm)


def lb(rt, imm, rs):
    return _i(0x20, rs, rt, imm)


def lw(rt, imm, rs):
    return _i(0x23, rs, rt, imm)


def lbu(rt, imm, rs):
    return _i(0x24, rs, rt, imm)


def lhu(rt, imm, rs):
    return _i(0x25, rs, rt, imm)


def sb(rt, imm, rs):
    return _i(0x28, rs, rt, imm)


def sw(rt, imm, rs):
    return _i(0x2B, rs, rt, imm)


def assemble_mips(base_va: int, items: list) -> tuple[bytes, dict[str, int]]:
    labels: dict[str, int] = {}
    pc = base_va
    resolved_items = []
    for item in items:
        if isinstance(item, str) and item.endswith(":"):
            name = item[:-1]
            assert name not in labels, f"Duplicate label: {name}"
            labels[name] = pc
        else:
            resolved_items.append((pc, item))
            pc += 4

    out = bytearray()
    for cur_pc, item in resolved_items:
        if isinstance(item, int):
            word = item
        elif isinstance(item, tuple) and item[0] == "B":
            _, op, rs, rt, target = item
            target_va = labels[target]
            disp = (target_va - (cur_pc + 4)) >> 2
            assert -32768 <= disp <= 32767, f"Branch out of range to {target}"
            word = _i(op, rs, rt, disp)
        else:
            raise AssertionError(f"Unknown asm item: {item!r}")
        out.extend(struct.pack("<I", word))
    return bytes(out), labels


def build_sleep_timer_cave() -> tuple[bytes, dict[str, int]]:
    """Build the 588-byte cmd_baud replacement cave containing tables and 3 handlers."""
    header = bytearray()
    # 0x801917FC (8 B): cmd_baud no-op stub returning 0
    header.extend(struct.pack("<2I", jr(RA), addu(V0, ZERO, ZERO)))
    # 0x80191804 (20 B): TICKS_TBL (<9H + 2-byte pad for 4-byte alignment)
    ticks_va = CAVE_VA + len(header)
    assert ticks_va == 0x80191804
    header.extend(struct.pack("<9H", *TICKS_TBL))
    header.extend(b"\x00\x00")
    # 0x80191818 (72 B): LABEL_TBL (9 x 8-byte null-padded strings)
    labels_va = CAVE_VA + len(header)
    assert labels_va == 0x80191818
    for s in LABEL_TBL:
        assert len(s) == 8
        header.extend(s)

    code_base_va = CAVE_VA + len(header)
    assert code_base_va == 0x80191860

    # External firmware targets (blk15 / blk0)
    FN_USER_READ = 0x8017703C
    FN_USER_WRITE = 0x80177054
    FN_SET_AUTO_OFF = 0x80142BB8
    FN_WAKE_LED = 0x8018E3A4
    FN_QTIME_REARM = 0x80052E44
    FN_LED_SHOW = 0x8018DE8C
    NVRAM_SLEEP_OFF = 214
    HOLD_CNT_OFF = -16479  # 0x801e0000 - 16479 = 0x801dbfa1 (home+12865)
    SLEEP_IDX_OFF = -16478  # 0x801e0000 - 16478 = 0x801dbfa2 (home+12866)
    HOLD_THRESHOLD = 6  # ~1.8-2.0s hold

    asm_items = [
        "boot_init:",
        addiu(SP, SP, -32),
        sw(RA, 28, SP),
        sw(S0, 24, SP),
        sb(ZERO, 16, SP),
        addiu(A0, ZERO, NVRAM_SLEEP_OFF),
        addiu(A1, SP, 16),
        jal(FN_USER_READ),
        addiu(A2, ZERO, 1),
        addiu(S0, ZERO, 8),  # default index = 8 (24H)
        bne(V0, ZERO, "use_default"),
        nop(),
        lbu(V1, 16, SP),
        nop(),
        andi(T0, V1, 0x00F0),
        addiu(T1, ZERO, 0x00B0),
        bne(T0, T1, "use_default"),
        nop(),
        andi(T0, V1, 0x000F),
        sltiu(T1, T0, 9),
        beq(T1, ZERO, "use_default"),
        nop(),
        addu(S0, T0, ZERO),
        "use_default:",
        lui(V0, 0x801E),
        sb(ZERO, HOLD_CNT_OFF, V0),
        sb(S0, SLEEP_IDX_OFF, V0),
        sll(V0, S0, 1),
        lui(V1, 0x8019),
        addu(V1, V1, V0),
        lhu(A0, ticks_va & 0xFFFF, V1),
        nop(),
        jal(FN_SET_AUTO_OFF),
        nop(),
        lw(RA, 28, SP),
        lw(S0, 24, SP),
        jr(RA),
        addiu(SP, SP, 32),

        "movie_release:",
        lui(V0, 0x801E),
        sb(ZERO, HOLD_CNT_OFF, V0),
        jr(RA),
        addiu(V0, ZERO, 1),

        "movie_hold:",
        addiu(SP, SP, -40),
        sw(RA, 32, SP),
        sw(S2, 28, SP),
        sw(S1, 24, SP),
        sw(S0, 20, SP),
        lui(T0, 0x801E),
        lbu(V0, HOLD_CNT_OFF, T0),
        nop(),
        addiu(V0, V0, 1),
        andi(V1, V0, 0x00FF),
        sb(V1, HOLD_CNT_OFF, T0),
        addiu(T1, ZERO, HOLD_THRESHOLD),
        bne(V1, T1, "done"),
        nop(),
        # Threshold reached: reset hold counter & cycle sleep index 0..8
        sb(ZERO, HOLD_CNT_OFF, T0),
        lbu(S0, SLEEP_IDX_OFF, T0),
        nop(),
        addiu(S0, S0, 1),
        sltiu(T1, S0, 9),
        bne(T1, ZERO, "idx_ok"),
        nop(),
        addu(S0, ZERO, ZERO),
        "idx_ok:",
        sb(S0, SLEEP_IDX_OFF, T0),
        # Apply timeout immediately via set_auto_power_dowm_time(TICKS_TBL[s0])
        sll(V0, S0, 1),
        lui(V1, 0x8019),
        addu(V1, V1, V0),
        lhu(A0, ticks_va & 0xFFFF, V1),
        nop(),
        jal(FN_SET_AUTO_OFF),
        nop(),
        # Reset silence elapsed counter 656(sl_src_srv) = 0
        lw(V0, 1132, GP),
        nop(),
        beq(V0, ZERO, "skip_rst"),
        nop(),
        sw(ZERO, 656, V0),
        "skip_rst:",
        # Persist (0xB0 | s0) to NVRAM offset 214
        ori(V0, S0, 0x00B0),
        sb(V0, 16, SP),
        addiu(A0, ZERO, NVRAM_SLEEP_OFF),
        addiu(A1, SP, 16),
        addiu(A2, ZERO, 1),
        jal(FN_USER_WRITE),
        addu(A3, ZERO, ZERO),
        # Wake LED brightness
        jal(FN_WAKE_LED),
        addu(A0, ZERO, ZERO),
        # Refresh active dialog timer (300 ticks = 3.0s) if a dialog is open
        addiu(S2, ZERO, 300),
        lw(S1, 1140, GP),
        nop(),
        beq(S1, ZERO, "show_led"),
        nop(),
        lb(V0, 692, S1),
        nop(),
        blez(V0, "show_led"),
        nop(),
        addiu(A0, S1, 696),
        jal(FN_QTIME_REARM),
        addiu(A1, ZERO, 300),
        addu(S2, ZERO, ZERO),
        "show_led:",
        sll(V0, S0, 3),
        lui(A0, 0x8019),
        addu(A0, A0, V0),
        addiu(A0, A0, labels_va & 0xFFFF),
        jal(FN_LED_SHOW),
        addu(A1, S2, ZERO),
        "done:",
        lw(RA, 32, SP),
        lw(S2, 28, SP),
        lw(S1, 24, SP),
        lw(S0, 20, SP),
        addiu(V0, ZERO, 1),
        jr(RA),
        addiu(SP, SP, 40),
    ]

    code_bytes, labels = assemble_mips(code_base_va, asm_items)
    cave = bytes(header) + code_bytes
    assert len(cave) <= CAVE_SIZE, f"Cave overflow: {len(cave)} > {CAVE_SIZE}"
    cave_padded = cave + b"\x00" * (CAVE_SIZE - len(cave))

    addrs = {
        "cave_va": CAVE_VA,
        "ticks_va": ticks_va,
        "labels_va": labels_va,
        "boot_init": labels["boot_init"],
        "movie_release": labels["movie_release"],
        "movie_hold": labels["movie_hold"],
        "used_bytes": len(cave),
        "free_bytes": CAVE_SIZE - len(cave),
    }
    return cave_padded, addrs


CAVE_BYTES, CAVE_ADDRS = build_sleep_timer_cave()
assert CAVE_ADDRS["boot_init"] == 0x80191860


def patch_blk0_v157(blk0: bytes) -> bytes:
    """Apply v156_mod blk0 patch and switch Optical check_signal() to live SPDIF carrier lock."""
    buf = bytearray(patch_blk0_v149(blk0))
    # Replace src[0] (OPT) check_signal() at blk0 @ 0x09F34..0x09F50:
    #   lw   v0, 916(gp)   ; live SPDIFGetInSampleRate global (0 when optical light is off)
    #   nop
    #   jr   ra
    #   sltu v0, $0, v0    ; returns 1 when optical carrier locked, 0 when light off
    patch_words_checked(
        buf,
        [
            (0x09F34, 0x27BDFFE8, 0x8F820394),
            (0x09F38, 0xAFBF0010, 0x00000000),
            (0x09F3C, 0x0C0605B6, 0x03E00008),
            (0x09F40, 0x24840018, 0x0002102B),
            (0x09F44, 0x8FBF0010, 0x00000000),
            (0x09F48, 0x2C420001, 0x00000000),
            (0x09F4C, 0x03E00008, 0x00000000),
            (0x09F50, 0x27BD0018, 0x00000000),
        ],
        "blk0_v157",
    )
    return bytes(buf)


def patch_blk14_v157(blk14: bytes) -> bytes:
    """Apply v156_mod blk14 patch, bump to U157/MCU-157, and blank standby '-   ' (keep '----')."""
    buf = bytearray(patch_blk14_v149(blk14))
    patch_words_checked(
        buf,
        [
            (0x070E0, 0x24020036, 0x24020037),  # '6' -> '7' (U157)
            (0x0931C, 0x24070006, 0x24070007),  # minor 6 -> 7 (MCU-157)
        ],
        "blk14_v157",
    )
    assert buf[0x0A228:0x0A238] == b"----\x00\x00\x00\x00-   \x00\x00\x00\x00", (
        f"Unexpected blk14 @ 0x0a228: {bytes(buf[0x0A228:0x0A238])!r}"
    )
    buf[0x0A230:0x0A235] = b"    \x00"
    return bytes(buf)


def patch_ult149_v157(ult149: bytes) -> bytes:
    """Apply v156_mod blk15 patch, bump to 15.7, dark standby LED, and install sleep timer cave."""
    buf = bytearray(patch_ult149(ult149))
    patch_words_checked(
        buf,
        [
            # Version 15.6 -> 15.7
            (0x4BD7C, 0x24020036, 0x24020037),  # "15.7"
            (0x4FAF0, 0x24070006, 0x24070007),  # compare_mcu_version(15, 7)
            # Dark standby LED: tm1629_set_skip_standby(1 -> 0)
            (0x4C11C, 0x24040001, 0x24040000),
            # Boot hook: jal set_auto_power_dowm_time(8640) -> jal sleep_timer_boot_init(); nop
            (0x53110, 0x0C050AEE, jal(CAVE_ADDRS["boot_init"])),
            (0x53114, 0x240421C0, 0x00000000),
        ],
        "ult149_v157",
    )

    assert buf[0x4D344:0x4D354] == b"----\x00\x00\x00\x00-   \x00\x00\x00\x00", (
        f"Unexpected blk15 @ 0x4d344: {bytes(buf[0x4D344:0x4D354])!r}"
    )
    buf[0x4D34C:0x4D351] = b"    \x00"

    # Install isolated code cave over unused cmd_baud
    assert struct.unpack_from("<I", buf, CAVE_OFF)[0] == 0x27BDFFE0, "Unexpected cmd_baud prologue"
    assert struct.unpack_from("<I", buf, CAVE_END - 4)[0] == 0x27BD0020, "Unexpected cmd_baud epilogue"
    buf[CAVE_OFF:CAVE_END] = CAVE_BYTES
    return bytes(buf)


def patch_app_bin_v149_to_v157(app_bin: bytes) -> tuple[bytes, dict]:
    """Apply all v15.7 .data, identity, SPDIF wake, dark standby, and sleep-timer patches."""
    assert len(app_bin) == 0x397000, f"Unexpected v149 app.bin size: 0x{len(app_bin):x}"
    app_hdr = bytearray(app_bin[:0x80])
    ab = bytearray(xor_mask(app_bin[0x80:]))

    orig_hdr_csum = struct.unpack_from("<I", app_hdr, 0x7C)[0]
    assert orig_hdr_csum == sum_u16_le(ab), "Stock v149 app.bin hdr[0x7c] checksum mismatch"

    orig_code_ver = struct.unpack_from("<I", app_hdr, 0x04)[0]
    assert orig_code_ver == 0x0000EC1D, f"Unexpected stock v149 code_version: 0x{orig_code_ver:x}"
    struct.pack_into("<I", app_hdr, 0x04, 0x0000EC37)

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

    # Wire mode_dialog (dialog_id=11, MUSC) key=0xe9 f3/f5 to home_wgt version-check handlers
    assert struct.unpack_from("<7I", ab, 0x2C70E8) == (
        1, 0xE9, 0, 0x8012C9A4, 0, 0, 0
    ), "Unexpected mode_dialog key=0xe9 entry"
    struct.pack_into("<I", ab, 0x2C70F8, 0x8018C8FC)
    struct.pack_into("<I", ab, 0x2C7100, 0x8018C90C)

    # Wire home_wgt & mode_dialog key=0xe7 (MOVIE) f3/f5 to sleep-timer release/hold handlers
    assert struct.unpack_from("<7I", ab, 0x305EC0) == (
        1, 0xE7, 0, 0x8018A194, 0, 0, 0
    ), "Unexpected home_wgt key=0xe7 entry"
    struct.pack_into("<I", ab, 0x305ED0, CAVE_ADDRS["movie_release"])
    struct.pack_into("<I", ab, 0x305ED8, CAVE_ADDRS["movie_hold"])

    assert struct.unpack_from("<7I", ab, 0x2C70B0) == (
        1, 0xE7, 0, 0x8012C900, 0, 0, 0
    ), "Unexpected mode_dialog key=0xe7 entry"
    struct.pack_into("<I", ab, 0x2C70C0, CAVE_ADDRS["movie_release"])
    struct.pack_into("<I", ab, 0x2C70C8, CAVE_ADDRS["movie_hold"])

    # Enable Bass press-and-hold repeat (0xD3/0xD4/0xD5) matching VOL+/VOL- behavior
    bass_key_patches = [
        # home_wgt (Window 0): open/refresh bass_volume_dialog on press and hold
        (0x3062CC, (1, 0xD3, 0, 0x8018C824, 0, 0, 0), (1, 0xD3, 0x8018C824, 0, 0, 0, 0x8018C824)),
        (0x3062E8, (1, 0xD4, 0, 0x8018C86C, 0, 0, 0), (1, 0xD4, 0x8018C86C, 0, 0, 0, 0x8018C86C)),
        (0x306304, (1, 0xD5, 0, 0x8018C8B4, 0, 0, 0), (1, 0xD5, 0x8018C8B4, 0, 0, 0, 0x8018C8B4)),
        # bass_volume_dialog (Window 12): step immediately on press and repeat on hold
        (0x2D9DE8, (1, 0xD3, 0, 0x8012E208, 0, 0, 0), (1, 0xD3, 0x8012E208, 0, 0, 0, 0x8012E208)),
        (0x2D9E04, (1, 0xD4, 0, 0x8012E258, 0, 0, 0), (1, 0xD4, 0x8012E258, 0, 0, 0, 0x8012E258)),
        (0x2D9E20, (1, 0xD5, 0, 0x8012E2A8, 0, 0, 0), (1, 0xD5, 0x8012E2A8, 0, 0, 0, 0x8012E2A8)),
        # volume_wgt (Window 1): clear stale Window-4 blockers that consumed KEY_DOWN
        (0x309178, (1, 0xD4, 0x8018F4D8, 0, 0, 0, 0), (1, 0xD4, 0, 0, 0, 0, 0)),
        (0x309194, (1, 0xD5, 0x8018F574, 0, 0, 0, 0), (1, 0xD5, 0, 0, 0, 0, 0)),
    ]
    for off, expected_entry, new_entry in bass_key_patches:
        got_entry = struct.unpack_from("<7I", ab, off)
        assert got_entry == expected_entry, (
            f"Unexpected key entry @ 0x{off:06x}: {got_entry!r}"
        )
        struct.pack_into("<7I", ab, off, *new_entry)

    # Enable Option 1 deep-standby hardware SPDIF auto-wakeup (0x0012 -> 0x0052)
    got_standby = bytes(ab[BOARD_CFG_STANDBY_OFF : BOARD_CFG_STANDBY_OFF + 8])
    assert got_standby == EXPECTED_STANDBY_BYTES, (
        f"Unexpected standby sub-struct @ 0x{BOARD_CFG_STANDBY_OFF:06x}: {got_standby.hex(' ')}"
    )
    assert ab[WAKEUP_CFG_OFF] == 0x12
    ab[WAKEUP_CFG_OFF] = NEW_WAKEUP_CFG_LO
    assert struct.unpack_from("<H", ab, WAKEUP_CFG_OFF)[0] == 0x0052

    # 2. Extract all 16 blocks BEFORE modifying ab block region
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

    new_b0, fb0 = recompress_patched_block(raw_slots[0], 445952, patch_blk0_v157, "blk0")
    new_b14, fb14 = recompress_patched_block(raw_slots[14], 67568, patch_blk14_v157, "blk14")
    new_b15, fb15 = recompress_patched_block(raw_slots[15], 373936, patch_ult149_v157, "blk15")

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

    # 1. Patch dsptool_config.xml (identical to v156_mod)
    _, dsp_fo, dsp_psz, _, dsp_dsz, _, _ = parts["dsptool_config.xml"]
    orig_xml_bytes = sp_decompress(xor_mask(bytes(mcu_fw[dsp_fo : dsp_fo + dsp_dsz])))
    mod_xml_text = patch_dsptool_xml_v149(orig_xml_bytes.decode("utf-8"))
    mod_xml_bytes = mod_xml_text.encode("utf-8")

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
    assert app_psz == app_dsz == 0x397000
    new_app_bin, stats = patch_app_bin_v149_to_v157(bytes(mcu_fw[app_fo : app_fo + app_dsz]))
    app_part_csum = sum_u16_le(new_app_bin)

    mcu_fw[app_fo : app_fo + app_dsz] = new_app_bin
    struct.pack_into("<I", mcu_fw, 0x80 + 24 + 16, app_part_csum)
    new_mcu = bytes(mcu_fw)
    assert len(new_mcu) == len(mcu_raw_v149) == 4120576

    # 3. Rebuild outer container (clone v149 manifest, version_check=0, mcu="15.7")
    bt_entry = dict(bt_item)
    hdmi_entry = dict(hdmi_item)
    mcu_entry = dict(mcu_item)

    bt_entry["offset"] = 0
    hdmi_entry["offset"] = len(bt_fw)
    mcu_entry["offset"] = len(bt_fw) + len(hdmi_fw)
    mcu_entry["size"] = len(new_mcu)
    mcu_entry["md5"] = hashlib.md5(new_mcu).hexdigest()
    mcu_entry["version"] = "15.7"

    out_meta = copy.deepcopy(meta_v149)
    out_meta["version_check"] = 0
    out_meta["firmware"]["contents"] = [bt_entry, hdmi_entry, mcu_entry]

    meta_json = json.dumps(out_meta, separators=(",", ":")).encode("utf-8")
    meta_b64 = base64.b64encode(meta_json)
    outer_hdr = struct.pack("<5I", OUTER_MAGIC_1, OUTER_MAGIC_2, OUTER_META_MODE, len(meta_b64), 0)

    out_data = outer_hdr + meta_b64 + bt_fw + hdmi_fw + new_mcu
    assert len(out_data) == 5113960

    with open(OUT_ZIP, "wb") as f:
        f.write(out_data)

    out_md5 = hashlib.md5(out_data).hexdigest()
    out_sha256 = hashlib.sha256(out_data).hexdigest()

    print(f"Built {OUT_ZIP} ({len(out_data)} bytes)")
    print(f"  cave:          VA 0x{CAVE_ADDRS['cave_va']:08x}, used={CAVE_ADDRS['used_bytes']}/{CAVE_SIZE}B (free={CAVE_ADDRS['free_bytes']}B)")
    print(f"    boot_init:     0x{CAVE_ADDRS['boot_init']:08x}")
    print(f"    movie_release: 0x{CAVE_ADDRS['movie_release']:08x}")
    print(f"    movie_hold:    0x{CAVE_ADDRS['movie_hold']:08x}")
    print(f"  bt_firmware:   v{bt_entry['version']} ({len(bt_fw)}B, md5={bt_entry['md5']}) [v149]")
    print(f"  hdmi_firmware: v{hdmi_entry['version']} ({len(hdmi_fw)}B, md5={hdmi_entry['md5']}) [v149]")
    print(f"  dsptool_config.xml: comp={len(comp_xml)}B / {dsp_psz}B, csum=0x{dsp_csum:08x}")
    print(
        f"  app.bin: b0={stats['b0'][0]}->{stats['b0'][1]}(fb={stats['b0'][2]}), "
        f"b14={stats['b14'][0]}->{stats['b14'][1]}(fb={stats['b14'][2]}), "
        f"b15={stats['b15'][0]}->{stats['b15'][1]}(fb={stats['b15'][2]}), "
        f"end4=0x{stats['end_align4']:x} (spare={stats['spare']}B), "
        f"hdr_csum=0x{stats['app_csum_hdr']:08x}, part_csum=0x{app_part_csum:08x}"
    )
    print(f"  mcu_firmware:  v{mcu_entry['version']} ({len(new_mcu)}B, md5={mcu_entry['md5']})")
    print(f"  update.zip:    md5={out_md5}")
    print(f"  update.zip:    sha256={out_sha256}")


if __name__ == "__main__":
    main()
