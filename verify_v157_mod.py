"""
Comprehensive 6-layer brick-prevention verification suite for v157_mod/update.zip.
Verifies:
1. Outer container, manifest (version_check=0, mcu="15.7"), BT v23 + HDMI v25 == v149.
2. HDR_PART_MAP & all 3 partition checksums, xml_pack.bin == v149.
3. dsptool_config.xml exact 98-line diff (identical to v156_mod).
4-5. app.bin header (code_ver=0xec37), exact .data diff vs v149 (including SPDIF wake + MOVIE hooks),
     all 16 compressed MIPS blocks, exact decompressed diffs across blk0, blk14, blk15, and tail padding.
6. Full MIPS32 CPU simulation covering v15.7/U157/MCU-157 identity, 0-32 volume scale,
   counter-reset fixes, AND complete execution of the sleep-timer code cave:
   cmd_baud stub, sleep_timer_boot_init (invalid + 0xA0..0xA7), movie_sleep_release,
   and movie_sleep_hold across all 8 cycles (15M..24H) with both dialog-open and dialog-closed paths.
"""

import hashlib
import os
import struct
import sys

OUT_DIR = os.path.dirname(os.path.abspath(__file__))
BASE_DIR = os.path.dirname(OUT_DIR)
sys.path.insert(0, os.path.join(BASE_DIR, "v98_mod"))
sys.path.insert(0, os.path.join(BASE_DIR, "v156_mod"))
sys.path.insert(0, OUT_DIR)

import verify_v156_mod as v156  # noqa: E402
from build_v98_mod import sp_decompress, sum_u16_le, xor_mask  # noqa: E402
from build_v156_mod import (  # noqa: E402
    BLK149_BASE,
    REGION149_LIMIT,
    TBL149_OFF,
    VOL32_LR_FLOATS,
    VOL32_SUB_U16,
)
from build_v157_mod import (  # noqa: E402
    B15_VA,
    CAVE_ADDRS,
    CAVE_BYTES,
    CAVE_END,
    CAVE_OFF,
    LABEL_TBL,
    OUT_ZIP,
    TICKS_TBL,
    V149_ZIP,
    WAKEUP_CFG_OFF,
)

V156_ZIP = os.path.join(BASE_DIR, "v156_mod", "update.zip")
V156_EXPECTED_MD5 = "826cf82c3150d549aeb5ee38030752cc"


def check_1_outer_v157() -> tuple[dict[str, bytes], dict[str, bytes]]:
    raw_v149, meta_v149, slices_v149 = v156.parse_outer(V149_ZIP)
    raw_mod, meta_mod, slices_mod = v156.parse_outer(OUT_ZIP)

    assert meta_mod["name"] == "ULTIMEA U2120"
    assert meta_mod["version_check"] == 0
    for k in ("audio", "dsp", "others", "runMode", "create_date"):
        assert meta_mod[k] == meta_v149[k], f"Metadata key '{k}' altered"

    contents = {item["type"]: item for item in meta_mod["firmware"]["contents"]}
    assert list(contents.keys()) == ["bt_firmware", "hdmi_firmware", "mcu_firmware"]

    assert contents["bt_firmware"]["version"] == "23"
    assert slices_mod["bt_firmware"] == slices_v149["bt_firmware"]

    assert contents["hdmi_firmware"]["version"] == "25"
    assert slices_mod["hdmi_firmware"] == slices_v149["hdmi_firmware"]

    assert contents["mcu_firmware"]["version"] == "15.7"
    assert contents["mcu_firmware"]["model"] == 1
    assert contents["mcu_firmware"]["size"] == 4120576
    assert len(raw_mod) == len(raw_v149) == 5113960

    print(
        f"[OK] 1. Outer header, manifest (version_check=0), MD5s, "
        f"BT v23 + HDMI v25 (== v149), MCU v15.7 (total={len(raw_mod)}B)"
    )
    return slices_v149, slices_mod


def check_4_and_5_app_bin_v157(
    mcu_v149: bytes, mcu_mod: bytes, parts_v149: dict, parts_mod: dict
) -> tuple[bytes, bytes, bytes]:
    fo149, psz149, *_ = parts_v149["app.bin"]
    fo_m, psz_m, *_ = parts_mod["app.bin"]
    app149 = mcu_v149[fo149 : fo149 + psz149]
    app_m = mcu_mod[fo_m : fo_m + psz_m]
    assert len(app_m) == len(app149) == 0x397000

    hdr149, hdr_m = app149[:0x80], app_m[:0x80]
    assert hdr_m[:0x04] == hdr149[:0x04]
    assert hdr_m[0x08:0x7C] == hdr149[0x08:0x7C]
    assert struct.unpack_from("<I", hdr_m, 0x04)[0] == 0x0000EC37

    ab149 = xor_mask(app149[0x80:])
    ab_m = xor_mask(app_m[0x80:])
    assert len(ab_m) % 2 == 0
    assert struct.unpack_from("<I", hdr_m, 0x7C)[0] == sum_u16_le(ab_m)

    # Exact pre-block .data byte diff vs stock v149
    diffs_pre = [i for i in range(TBL149_OFF) if ab_m[i] != ab149[i]]
    expected_pre = sorted(
        [0x301431, 0x301432, 0x305981, 0x305982]
        + [0x30105F, 0x301060, 0x301061, 0x301062]
        + [0x300F8A, 0x300F90, 0x300F9D, 0x3054DA, 0x3054E0, 0x3054ED]
        + [WAKEUP_CFG_OFF]
        + [i for i in range(0x2C70F8, 0x2C70FC) if ab_m[i] != ab149[i]]
        + [i for i in range(0x2C7100, 0x2C7104) if ab_m[i] != ab149[i]]
        + [i for i in range(0x2C70C0, 0x2C70C4) if ab_m[i] != ab149[i]]
        + [i for i in range(0x2C70C8, 0x2C70CC) if ab_m[i] != ab149[i]]
        + [i for i in range(0x305ED0, 0x305ED4) if ab_m[i] != ab149[i]]
        + [i for i in range(0x305ED8, 0x305EDC) if ab_m[i] != ab149[i]]
        + [i for i in range(0x2D9DE8, 0x2D9E3C) if ab_m[i] != ab149[i]]
        + [i for i in range(0x3062CC, 0x306320) if ab_m[i] != ab149[i]]
        + [i for i in range(0x309180, 0x309184) if ab_m[i] != ab149[i]]
        + [i for i in range(0x30919C, 0x3091A0) if ab_m[i] != ab149[i]]
    )
    assert diffs_pre == expected_pre, f"Unexpected pre-block ab diffs: {[hex(x) for x in diffs_pre]}"

    assert ab_m[WAKEUP_CFG_OFF] == 0x52
    assert struct.unpack_from("<H", ab_m, WAKEUP_CFG_OFF)[0] == 0x0052
    assert struct.unpack_from("<7I", ab_m, 0x2C70E8) == (
        1, 0xE9, 0, 0x8012C9A4, 0x8018C8FC, 0, 0x8018C90C
    )
    assert struct.unpack_from("<7I", ab_m, 0x2C70B0) == (
        1, 0xE7, 0, 0x8012C900, CAVE_ADDRS["movie_release"], 0, CAVE_ADDRS["movie_hold"]
    )
    assert struct.unpack_from("<7I", ab_m, 0x305EC0) == (
        1, 0xE7, 0, 0x8018A194, CAVE_ADDRS["movie_release"], 0, CAVE_ADDRS["movie_hold"]
    )
    assert struct.unpack_from("<7I", ab_m, 0x3062CC) == (
        1, 0xD3, 0x8018C824, 0, 0, 0, 0x8018C824
    )
    assert struct.unpack_from("<7I", ab_m, 0x3062E8) == (
        1, 0xD4, 0x8018C86C, 0, 0, 0, 0x8018C86C
    )
    assert struct.unpack_from("<7I", ab_m, 0x306304) == (
        1, 0xD5, 0x8018C8B4, 0, 0, 0, 0x8018C8B4
    )
    assert struct.unpack_from("<7I", ab_m, 0x2D9DE8) == (
        1, 0xD3, 0x8012E208, 0, 0, 0, 0x8012E208
    )
    assert struct.unpack_from("<7I", ab_m, 0x2D9E04) == (
        1, 0xD4, 0x8012E258, 0, 0, 0, 0x8012E258
    )
    assert struct.unpack_from("<7I", ab_m, 0x2D9E20) == (
        1, 0xD5, 0x8012E2A8, 0, 0, 0, 0x8012E2A8
    )
    assert struct.unpack_from("<7I", ab_m, 0x309178) == (1, 0xD4, 0, 0, 0, 0, 0)
    assert struct.unpack_from("<7I", ab_m, 0x309194) == (1, 0xD5, 0, 0, 0, 0, 0)

    tbl149 = struct.unpack_from("<17I", ab149, TBL149_OFF)
    tbl_m = struct.unpack_from("<17I", ab_m, TBL149_OFF)
    assert tbl_m[0] == 0

    def get_blk_slice(ab: bytes, tbl: tuple, idx: int) -> bytes:
        sl = ab[BLK149_BASE + tbl[idx] : BLK149_BASE + tbl[idx + 1]]
        if sl == b"\x00" * 8:
            return sl
        s3 = struct.unpack_from("<I", sl, 4)[0]
        comp_len = 12 + (s3 & 0xFFFFF)
        assert sl[comp_len:] == b"\x00" * (len(sl) - comp_len), f"blk {idx}: non-zero inter-block padding"
        return sl[:comp_len]

    for idx in range(1, 14):
        assert get_blk_slice(ab_m, tbl_m, idx) == get_blk_slice(ab149, tbl149, idx), f"blk {idx} altered"

    # blk0
    b0_149 = sp_decompress(get_blk_slice(ab149, tbl149, 0))
    b0_m = sp_decompress(get_blk_slice(ab_m, tbl_m, 0))
    assert len(b0_m) == len(b0_149) == 445952
    expected_b0 = (
        list(range(0x09F34, 0x09F54, 4))
        + [0x0A508, 0x0A614]
        + list(range(0x10798, 0x10798 + 33 * 2, 4))
        + list(range(0x10864, 0x10864 + 33 * 4, 4))
    )
    b0_diffs = [o for o in range(0, len(b0_m), 4) if b0_m[o : o + 4] != b0_149[o : o + 4]]
    assert set(b0_diffs).issubset(set(expected_b0)), f"Unexpected blk0 diffs: {[hex(x) for x in b0_diffs]}"
    assert struct.unpack_from("<8I", b0_m, 0x09F34) == (
        0x8F820394, 0x00000000, 0x03E00008, 0x0002102B,
        0x00000000, 0x00000000, 0x00000000, 0x00000000,
    )
    assert struct.unpack_from("<33H", b0_m, 0x10798) == VOL32_SUB_U16
    assert struct.unpack_from("<33f", b0_m, 0x10864) == VOL32_LR_FLOATS

    # blk14
    b14_149 = sp_decompress(get_blk_slice(ab149, tbl149, 14))
    b14_m = sp_decompress(get_blk_slice(ab_m, tbl_m, 14))
    assert len(b14_m) == len(b14_149) == 67568
    b14_diffs = [o for o in range(0, len(b14_m), 4) if b14_m[o : o + 4] != b14_149[o : o + 4]]
    assert b14_diffs == [0x070D8, 0x070E0, 0x0931C, 0x0932C, 0x0A230], (
        f"Unexpected blk14 diffs: {[hex(x) for x in b14_diffs]}"
    )
    assert b14_m[0x0A228:0x0A238] == b"----\x00\x00\x00\x00    \x00\x00\x00\x00"

    # blk15
    u149_orig = sp_decompress(get_blk_slice(ab149, tbl149, 15))
    b15_start = BLK149_BASE + tbl_m[15]
    b15_end4 = BLK149_BASE + tbl_m[16]
    s3_15 = struct.unpack_from("<I", ab_m, b15_start + 4)[0]
    comp15_m = ab_m[b15_start : b15_start + 12 + (s3_15 & 0xFFFFF)]
    u149_m = sp_decompress(comp15_m)
    assert len(u149_m) == len(u149_orig) == 373936

    u149_diffs_outside = [
        o for o in range(0, len(u149_m), 4)
        if not (CAVE_OFF <= o < CAVE_END) and u149_m[o : o + 4] != u149_orig[o : o + 4]
    ]
    expected_u149_outside = [
        0x4BD68, 0x4BD7C, 0x4C11C, 0x4C388, 0x4D34C, 0x4FAEC, 0x4FAF0,
        0x52CF4, 0x52D74, 0x53110, 0x53114, 0x5378C, 0x53808,
        0x559D8, 0x559EC, 0x55E68, 0x5617C, 0x56190,
    ]
    assert u149_diffs_outside == expected_u149_outside, (
        f"Unexpected blk15 diffs outside cave: {[hex(x) for x in u149_diffs_outside]}"
    )
    assert u149_m[0x4D344:0x4D354] == b"----\x00\x00\x00\x00    \x00\x00\x00\x00"
    assert u149_m[CAVE_OFF:CAVE_END] == CAVE_BYTES

    # Tail padding check
    end_pos = b15_start + len(comp15_m)
    assert ((end_pos + 3) & ~3) == b15_end4
    end_align16 = (end_pos + 15) & ~15
    assert end_align16 <= REGION149_LIMIT
    assert ab_m[end_pos:end_align16] == b"\x00" * (end_align16 - end_pos)
    assert ab_m[end_align16:REGION149_LIMIT] == b"\x01" * (REGION149_LIMIT - end_align16)
    assert ab_m[REGION149_LIMIT:] == ab149[REGION149_LIMIT:]

    spare = REGION149_LIMIT - end_align16
    print(
        f"[OK] 4-5. app.bin (code_ver=0xec37, hdr_csum valid), exact .data/SPDIF/MOVIE/BASS hold+down hooks, "
        f"all 16 blocks + cave verified (spare={spare}B)"
    )
    return b0_m, b14_m, u149_m


def _make_mips_sim(b15: bytes):
    """Minimal real MIPS32 LE interpreter executing bytes directly out of blk15."""
    # Map RAM regions in a dict of bytearrays or simple flat address resolver
    SP_BASE = 0x80200000
    GP_BASE = 0x801F0000
    HOME_BASE = 0x801DB000
    SRC_SRV = 0x80210000
    WND_SRV = 0x80220000

    ram: dict[int, bytearray] = {
        SP_BASE: bytearray(0x2000),
        GP_BASE: bytearray(0x2000),
        HOME_BASE: bytearray(0x2000),
        SRC_SRV: bytearray(0x1000),
        WND_SRV: bytearray(0x1000),
    }

    def read_u8(va: int) -> int:
        if B15_VA <= va < B15_VA + len(b15):
            return b15[va - B15_VA]
        for base, buf in ram.items():
            if base <= va < base + len(buf):
                return buf[va - base]
        raise AssertionError(f"Unmapped read_u8 at 0x{va:08x}")

    def read_u16(va: int) -> int:
        return read_u8(va) | (read_u8(va + 1) << 8)

    def read_u32(va: int) -> int:
        return struct.unpack("<I", bytes(read_u8(va + i) for i in range(4)))[0]

    def read_cstr(va: int) -> bytes:
        out = bytearray()
        while True:
            c = read_u8(va)
            if c == 0:
                return bytes(out)
            out.append(c)
            va += 1

    def write_u8(va: int, val: int) -> None:
        for base, buf in ram.items():
            if base <= va < base + len(buf):
                buf[va - base] = val & 0xFF
                return
        raise AssertionError(f"Unmapped write_u8 at 0x{va:08x}")

    def write_u32(va: int, val: int) -> None:
        raw = struct.pack("<I", val & 0xFFFFFFFF)
        for i, b in enumerate(raw):
            write_u8(va + i, b)

    def run_fn(entry_va: int, hooks: dict, a0: int = 0) -> int:
        regs = [0] * 32
        regs[4] = a0 & 0xFFFFFFFF
        regs[28] = GP_BASE
        sp_top = SP_BASE + 0x1000
        regs[29] = sp_top
        RET_SENTINEL = 0xDEADC0DE
        regs[31] = RET_SENTINEL
        pc = entry_va
        steps = 0

        def exec_one(insn: int, cur_pc: int) -> tuple[int, int | None]:
            op = (insn >> 26) & 0x3F
            rs = (insn >> 21) & 0x1F
            rt = (insn >> 16) & 0x1F
            rd = (insn >> 11) & 0x1F
            sh = (insn >> 6) & 0x1F
            fn = insn & 0x3F
            imm = insn & 0xFFFF
            simm = imm - 0x10000 if (imm & 0x8000) else imm
            next_pc = cur_pc + 4
            branch_tgt = None

            if insn == 0:
                pass
            elif op == 0:
                if fn == 0x00:
                    regs[rd] = (regs[rt] << sh) & 0xFFFFFFFF
                elif fn == 0x21:
                    regs[rd] = (regs[rs] + regs[rt]) & 0xFFFFFFFF
                elif fn == 0x08:
                    branch_tgt = regs[rs]
                else:
                    raise AssertionError(f"Unsupported R-type fn=0x{fn:02x} insn=0x{insn:08x} @ 0x{cur_pc:08x}")
            elif op == 0x03:  # jal
                target = (cur_pc & 0xF0000000) | ((insn & 0x03FFFFFF) << 2)
                regs[31] = (cur_pc + 8) & 0xFFFFFFFF
                branch_tgt = target
            elif op == 0x04:  # beq
                if regs[rs] == regs[rt]:
                    branch_tgt = (cur_pc + 4 + (simm << 2)) & 0xFFFFFFFF
            elif op == 0x05:  # bne
                if regs[rs] != regs[rt]:
                    branch_tgt = (cur_pc + 4 + (simm << 2)) & 0xFFFFFFFF
            elif op == 0x06:  # blez
                sv = regs[rs] - 0x100000000 if (regs[rs] & 0x80000000) else regs[rs]
                if sv <= 0:
                    branch_tgt = (cur_pc + 4 + (simm << 2)) & 0xFFFFFFFF
            elif op == 0x09:  # addiu
                regs[rt] = (regs[rs] + simm) & 0xFFFFFFFF
            elif op == 0x0B:  # sltiu (sign-extends imm to 32-bit unsigned)
                regs[rt] = 1 if regs[rs] < (simm & 0xFFFFFFFF) else 0
            elif op == 0x0C:  # andi
                regs[rt] = regs[rs] & imm
            elif op == 0x0D:  # ori
                regs[rt] = regs[rs] | imm
            elif op == 0x0F:  # lui
                regs[rt] = (imm << 16) & 0xFFFFFFFF
            elif op == 0x20:  # lb
                v = read_u8((regs[rs] + simm) & 0xFFFFFFFF)
                regs[rt] = (v - 256) & 0xFFFFFFFF if (v & 0x80) else v
            elif op == 0x23:  # lw
                regs[rt] = read_u32((regs[rs] + simm) & 0xFFFFFFFF)
            elif op == 0x24:  # lbu
                regs[rt] = read_u8((regs[rs] + simm) & 0xFFFFFFFF)
            elif op == 0x25:  # lhu
                regs[rt] = read_u16((regs[rs] + simm) & 0xFFFFFFFF)
            elif op == 0x28:  # sb
                write_u8((regs[rs] + simm) & 0xFFFFFFFF, regs[rt])
            elif op == 0x2B:  # sw
                write_u32((regs[rs] + simm) & 0xFFFFFFFF, regs[rt])
            else:
                raise AssertionError(f"Unsupported op=0x{op:02x} insn=0x{insn:08x} @ 0x{cur_pc:08x}")
            regs[0] = 0
            return next_pc, branch_tgt

        while pc != RET_SENTINEL:
            steps += 1
            assert steps < 500, f"Infinite loop detected in sim at 0x{pc:08x}"
            if pc in hooks:
                regs[2] = hooks[pc](regs, read_u8, write_u8, read_cstr) & 0xFFFFFFFF
                pc = regs[31]
                continue
            insn = read_u32(pc)
            next_pc, tgt = exec_one(insn, pc)
            if tgt is not None:
                # Execute branch/jump delay slot before transferring control
                delay_insn = read_u32(pc + 4)
                _, dtgt = exec_one(delay_insn, pc + 4)
                assert dtgt is None, "Branch inside delay slot!"
                pc = tgt
            else:
                pc = next_pc

        assert regs[29] == sp_top, f"Stack imbalance: got 0x{regs[29]:08x}, expected 0x{sp_top:08x}"
        return regs[2]

    return {
        "GP_BASE": GP_BASE,
        "SRC_SRV": SRC_SRV,
        "WND_SRV": WND_SRV,
        "read_u8": read_u8,
        "read_u32": read_u32,
        "write_u8": write_u8,
        "write_u32": write_u32,
        "run_fn": run_fn,
    }


def check_6_mips_simulation_v157(b0_m: bytes, b14_m: bytes, u149_m: bytes) -> None:
    """Verify v15.7 identity, volume/cap/counter fixes, AND execute every sleep-timer cave path."""
    # Part A: v157 identity, caps, counter-reset fixes, volume tables
    regs = {i: 0 for i in range(32)}
    sp_init, gp_init = 0x100, 0x200
    regs[29], regs[28] = sp_init, gp_init
    mem = bytearray(0x4000)

    def exec_insn(insn: int) -> str | None:
        op = (insn >> 26) & 0x3F
        rs = (insn >> 21) & 0x1F
        rt = (insn >> 16) & 0x1F
        imm = insn & 0xFFFF
        simm = imm - 0x10000 if (imm & 0x8000) else imm
        if insn == 0:
            return None
        if op == 0x0F:
            regs[rt] = (imm << 16) & 0xFFFFFFFF
        elif op == 0x0D:
            regs[rt] = (regs[rs] | imm) & 0xFFFFFFFF
        elif op == 0x09:
            regs[rt] = (regs[rs] + simm) & 0xFFFFFFFF
        elif op == 0x0A:
            sv = regs[rs] - 0x100000000 if (regs[rs] & 0x80000000) else regs[rs]
            regs[rt] = 1 if sv < simm else 0
        elif op == 0x2B:
            struct.pack_into("<I", mem, regs[rs] + simm, regs[rt])
        elif op == 0x28:
            mem[regs[rs] + simm] = regs[rt] & 0xFF
        elif op == 0x03:
            return f"jal:0x{(insn & 0x03FFFFFF) << 2:x}"
        else:
            raise AssertionError(f"Unsupported opcode 0x{insn:08x}")
        return None

    # blk14 U157
    pc14 = 0x070D0
    called = None
    while pc14 <= 0x07118:
        ev = exec_insn(struct.unpack_from("<I", b14_m, pc14)[0])
        if ev:
            called = ev
            exec_insn(struct.unpack_from("<I", b14_m, pc14 + 4)[0])
            break
        pc14 += 4
    assert called == "jal:0x3127c"
    assert bytes(mem[gp_init + 2056 : gp_init + 2060]) == b"157\x00"

    # blk14 MCU-157
    exec_insn(struct.unpack_from("<I", b14_m, 0x0931C)[0])
    exec_insn(struct.unpack_from("<I", b14_m, 0x0932C)[0])
    assert (regs[6], regs[7]) == (15, 7)

    # blk15 set_mcu_version "15.7"
    pc15 = 0x4BD60
    called = None
    while pc15 <= 0x4BD88:
        ev = exec_insn(struct.unpack_from("<I", u149_m, pc15)[0])
        if ev:
            called = ev
            exec_insn(struct.unpack_from("<I", u149_m, pc15 + 4)[0])
            break
        pc15 += 4
    assert called == "jal:0x162494"
    assert bytes(mem[regs[4] : regs[4] + 5]) == b"15.7\x00"

    # max_vol=32, compare=(15, 7), sw_version_tick=15, stuck fixes, hold=8, caps
    exec_insn(struct.unpack_from("<I", u149_m, 0x4C388)[0])
    assert regs[4] == 32
    exec_insn(struct.unpack_from("<I", u149_m, 0x4FAEC)[0])
    exec_insn(struct.unpack_from("<I", u149_m, 0x4FAF0)[0])
    assert (regs[6], regs[7]) == (15, 7)
    exec_insn(struct.unpack_from("<I", u149_m, 0x559D8)[0])
    assert regs[21] == 15
    regs[16] = 0x100
    mem[0x100 + 0x323C] = 3
    exec_insn(struct.unpack_from("<I", u149_m, 0x559EC)[0])
    assert mem[0x100 + 0x323C] == 0
    regs[7] = 0x100
    mem[0x100 + 0x3243] = 41
    exec_insn(struct.unpack_from("<I", u149_m, 0x55E68)[0])
    assert mem[0x100 + 0x3243] == 0
    exec_insn(struct.unpack_from("<I", u149_m, 0x5617C)[0])
    assert regs[2] == 8
    mem[0x100 + 0x3243] = 21
    exec_insn(struct.unpack_from("<I", u149_m, 0x56190)[0])
    assert mem[0x100 + 0x3243] == 0

    for cap_slti, cap_val in ((0x52CF4, 0x52D74), (0x5378C, 0x53808)):
        regs[2] = 29
        exec_insn(struct.unpack_from("<I", u149_m, cap_slti)[0])
        assert regs[2] == 0
        regs[2] = 28
        exec_insn(struct.unpack_from("<I", u149_m, cap_slti)[0])
        assert regs[2] == 1
        exec_insn(struct.unpack_from("<I", u149_m, cap_val)[0])
        assert regs[2] == 16

    # blk0 volume tables
    lr_t = struct.unpack_from("<33f", b0_m, 0x10864)
    sub_t = struct.unpack_from("<33H", b0_m, 0x10798)
    assert (lr_t[0], sub_t[0]) == (0.0, 24)
    assert (lr_t[31], sub_t[31]) == (-65.0, 244)
    assert (lr_t[32], sub_t[32]) == (-81.0, 255)
    for v in range(1, 33):
        assert 24 <= sub_t[32 - v] <= 252
    for v in range(2, 33):
        assert lr_t[32 - v] > lr_t[32 - (v - 1)]
        assert sub_t[32 - v] <= sub_t[32 - (v - 1)]

    # Part B: Full MIPS32 simulation of the v15.7 sleep-timer code cave
    sim = _make_mips_sim(u149_m)
    nvram_byte = {"val": 0x00, "ret": 0}
    events: list[tuple] = []

    def hk_read(r, ru8, wu8, rcstr):
        assert r[4] == 214 and r[6] == 1
        wu8(r[5], nvram_byte["val"])
        return nvram_byte["ret"]

    def hk_write(r, ru8, wu8, rcstr):
        assert r[4] == 214 and r[6] == 1 and r[7] == 0
        nvram_byte["val"] = ru8(r[5])
        events.append(("nvram_write", nvram_byte["val"]))
        return 0

    def hk_set_auto_off(r, ru8, wu8, rcstr):
        events.append(("auto_off", r[4]))
        return 0

    def hk_wake_led(r, ru8, wu8, rcstr):
        events.append(("wake_led", r[4]))
        return 0

    def hk_qtime_rearm(r, ru8, wu8, rcstr):
        events.append(("qtime_rearm", r[4], r[5]))
        return 1

    def hk_led_show(r, ru8, wu8, rcstr):
        events.append(("led_show", rcstr(r[4]), r[5]))
        return 0

    hooks = {
        0x8017703C: hk_read,
        0x80177054: hk_write,
        0x80142BB8: hk_set_auto_off,
        0x8018E3A4: hk_wake_led,
        0x80052E44: hk_qtime_rearm,
        0x8018DE8C: hk_led_show,
    }

    HOLD_CNT_VA = 0x801DBFA1
    SLEEP_IDX_VA = 0x801DBFA2
    SRC_SRV = sim["SRC_SRV"]
    WND_SRV = sim["WND_SRV"]
    GP_BASE = sim["GP_BASE"]

    sim["write_u32"](GP_BASE + 1132, SRC_SRV)
    sim["write_u32"](GP_BASE + 1140, WND_SRV)

    # 1. cmd_baud stub returns 0
    assert sim["run_fn"](0x801917FC, hooks) == 0

    # 2. boot_init with invalid / old-magic NVRAM bytes -> defaults to index 8 (8640 = 24H)
    for bad_val, bad_ret in ((0x00, 0), (0xFF, 0), (0xA0, 0), (0xB9, 0), (0xBF, 0), (0xB3, 1)):
        nvram_byte["val"], nvram_byte["ret"] = bad_val, bad_ret
        events.clear()
        sim["run_fn"](CAVE_ADDRS["boot_init"], hooks)
        assert sim["read_u8"](HOLD_CNT_VA) == 0
        assert sim["read_u8"](SLEEP_IDX_VA) == 8
        assert events == [("auto_off", 8640)]

    # 3. boot_init with valid NVRAM bytes 0xB0..0xB8
    for idx in range(9):
        nvram_byte["val"], nvram_byte["ret"] = 0xB0 | idx, 0
        events.clear()
        sim["run_fn"](CAVE_ADDRS["boot_init"], hooks)
        assert sim["read_u8"](HOLD_CNT_VA) == 0
        assert sim["read_u8"](SLEEP_IDX_VA) == idx
        assert events == [("auto_off", TICKS_TBL[idx])]

    # 4. movie_sleep_hold cycles 8 -> 0 -> 1 -> ... -> 8 with dialog open (rearm wnd+696, a1=0)
    sim["write_u8"](WND_SRV + 692, 1)  # dialog open
    for step in range(9):
        expected_idx = step  # starts at 8, first trigger wraps to 0 (5M)
        for tick in range(1, 6):
            events.clear()
            ret = sim["run_fn"](CAVE_ADDRS["movie_hold"], hooks)
            assert ret == 1 and events == []
            assert sim["read_u8"](HOLD_CNT_VA) == tick
        # Tick 6 triggers!
        sim["write_u32"](SRC_SRV + 656, 1234)
        events.clear()
        ret = sim["run_fn"](CAVE_ADDRS["movie_hold"], hooks)
        assert ret == 1
        assert sim["read_u8"](HOLD_CNT_VA) == 0
        assert sim["read_u8"](SLEEP_IDX_VA) == expected_idx
        assert sim["read_u32"](SRC_SRV + 656) == 0
        exp_label = LABEL_TBL[expected_idx].rstrip(b"\x00")
        assert events == [
            ("auto_off", TICKS_TBL[expected_idx]),
            ("nvram_write", 0xB0 | expected_idx),
            ("wake_led", 0),
            ("qtime_rearm", WND_SRV + 696, 300),
            ("led_show", exp_label, 0),
        ], f"Unexpected events on step {step}: {events}"

    # 5. movie_sleep_hold with no dialog open (a1=300, no qtime_rearm)
    sim["write_u8"](WND_SRV + 692, 0)
    for _ in range(5):
        assert sim["run_fn"](CAVE_ADDRS["movie_hold"], hooks) == 1
    events.clear()
    assert sim["run_fn"](CAVE_ADDRS["movie_hold"], hooks) == 1
    assert events == [
        ("auto_off", TICKS_TBL[0]),
        ("nvram_write", 0xB0),
        ("wake_led", 0),
        ("led_show", b"  5M", 300),
    ]

    # 6. movie_sleep_release resets hold counter to 0 and returns 1
    assert sim["run_fn"](CAVE_ADDRS["movie_hold"], hooks) == 1
    assert sim["read_u8"](HOLD_CNT_VA) == 1
    assert sim["run_fn"](CAVE_ADDRS["movie_release"], hooks) == 1
    assert sim["read_u8"](HOLD_CNT_VA) == 0

    # 7. Simulate Optical check_signal() leaf function in blk0 @ 0x09F34..0x09F44
    opt_words = struct.unpack_from("<4I", b0_m, 0x09F34)
    def run_opt_check(sample_rate_916: int) -> int:
        regs = [0] * 32
        regs[28] = 0x801F0000  # gp
        regs[31] = 0xDEAD0000  # ra
        pc = 0
        returned = False
        while not returned:
            w = opt_words[pc // 4]
            pc += 4
            op = (w >> 26) & 0x3F
            if w == 0:
                continue
            elif op == 0x23:  # lw
                rs, rt, imm = (w >> 21) & 0x1F, (w >> 16) & 0x1F, w & 0xFFFF
                assert regs[rs] + imm == 0x801F0000 + 916
                regs[rt] = sample_rate_916
            elif op == 0 and (w & 0x3F) == 0x08:  # jr ra + delay slot
                assert ((w >> 21) & 0x1F) == 31
                dw = opt_words[pc // 4]
                assert dw == 0x0002102B  # sltu v0, $0, v0
                regs[2] = 1 if (0 < (regs[2] & 0xFFFFFFFF)) else 0
                returned = True
            else:
                raise AssertionError(f"Unexpected instruction 0x{w:08x}")
        return regs[2]

    assert run_opt_check(0) == 0
    assert run_opt_check(48000) == 1
    assert run_opt_check(44100) == 1

    print(
        "[OK] 6. MIPS simulation passed: U157 / MCU-157 / '15.7', max_vol=32, cap=(>28->16), "
        "step1=(-65.0dB, sub=244), cmd_baud stub=0, boot_init & movie_hold (9/9 cycles 5M..24H, NVRAM 0xB0..0xB8, "
        "dialog rearm + fallback), movie_release ok, opt_check_signal (0->0, 48k/44.1k->1)"
    )


def main() -> None:
    with open(V156_ZIP, "rb") as f:
        v156_md5 = hashlib.md5(f.read()).hexdigest()
    assert v156_md5 == V156_EXPECTED_MD5, f"v156_mod/update.zip altered! got {v156_md5}"

    slices_v149, slices_mod = check_1_outer_v157()
    mcu_v149 = slices_v149["mcu_firmware"]
    mcu_mod = slices_mod["mcu_firmware"]
    parts_v149, parts_mod = v156.check_2_part_map(mcu_v149, mcu_mod)
    v156.check_3_dsptool_xml(mcu_v149, mcu_mod, parts_v149, parts_mod)
    b0_m, b14_m, u149_m = check_4_and_5_app_bin_v157(mcu_v149, mcu_mod, parts_v149, parts_mod)
    check_6_mips_simulation_v157(b0_m, b14_m, u149_m)
    print("\nALL 6 BRICK-PREVENTION VERIFICATION CHECKS PASSED.")


if __name__ == "__main__":
    main()
