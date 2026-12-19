"""
Comprehensive multi-layer verification suite for v149-based v156_mod/update.zip.
Checks outer container, JSON manifest, sub-firmware MD5s/slices, HDR_PART_MAP,
dsptool_config.xml (20-line Bass + Filter3 diff), app.bin header/checksum,
.data byte diff (AMP trims + balance + bStepNum=32), all 16 compressed MIPS blocks,
tail padding, and MIPS simulation across blk0, blk14, and blk15.
"""

import base64
import difflib
import hashlib
import json
import os
import struct
import sys
import xml.etree.ElementTree as ET

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(BASE_DIR, "v98_mod"))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from build_v98_mod import (  # noqa: E402
    OUTER_MAGIC_1,
    OUTER_MAGIC_2,
    OUTER_META_MODE,
    sp_decompress,
    sum_u16_le,
    xor_mask,
)
from build_v156_mod import (  # noqa: E402
    BASS_LR_PATCHES_V149,
    BASS_PATCHES_V149,
    BLK149_BASE,
    FILTER3_PATCHES_V149,
    REGION149_LIMIT,
    TBL149_OFF,
    VOL32_LR_FLOATS,
    VOL32_SUB_U16,
)

V149_ZIP = os.path.join(BASE_DIR, "v149", "update.zip")
MOD_ZIP = os.path.join(os.path.dirname(os.path.abspath(__file__)), "update.zip")


def parse_outer(path: str) -> tuple[bytes, dict, dict[str, bytes]]:
    with open(path, "rb") as f:
        data = f.read()
    magic1, magic2, meta_mode, meta_len, _ = struct.unpack("<5I", data[:20])
    assert magic1 == OUTER_MAGIC_1, f"{path}: bad magic1 0x{magic1:08x}"
    assert magic2 == OUTER_MAGIC_2, f"{path}: bad magic2 0x{magic2:08x}"
    assert meta_mode == OUTER_META_MODE, f"{path}: bad meta_mode 0x{meta_mode:08x}"

    meta = json.loads(base64.b64decode(data[20 : 20 + meta_len]))
    payload = data[20 + meta_len :]

    slices = {}
    expected_off = 0
    for item in meta["firmware"]["contents"]:
        assert item["offset"] == expected_off, f"{path}: non-contiguous offset in {item['type']}"
        sl = payload[item["offset"] : item["offset"] + item["size"]]
        assert len(sl) == item["size"], f"{path}: short slice for {item['type']}"
        assert hashlib.md5(sl).hexdigest() == item["md5"], f"{path}: MD5 mismatch for {item['type']}"
        slices[item["type"]] = sl
        expected_off += item["size"]
    assert expected_off == len(payload), f"{path}: trailing payload bytes ({len(payload) - expected_off})"
    return data, meta, slices


def parse_part_map(mcu: bytes) -> dict[str, tuple[int, int, int, int, int, int]]:
    assert mcu[:16].startswith(b"HDR_PART_MAP")
    parts = {}
    for idx in range(3):
        off = 0x20 + idx * 0x30
        pname = mcu[off : off + 24].split(b"\x00")[0].decode("ascii")
        fo, psz, ro, dsz, csum, flg = struct.unpack("<6I", mcu[off + 24 : off + 48])
        assert fo + psz <= len(mcu)
        assert dsz <= psz
        calc = sum_u16_le(mcu[fo : fo + dsz])
        assert calc == csum, f"{pname}: csum mismatch (got 0x{calc:08x}, expected 0x{csum:08x})"
        parts[pname] = (fo, psz, ro, dsz, csum, flg)
    return parts


def check_1_outer_and_subfirmwares() -> tuple[dict, dict, dict, dict]:
    raw_v149, meta_v149, slices_v149 = parse_outer(V149_ZIP)
    raw_mod, meta_mod, slices_mod = parse_outer(MOD_ZIP)

    assert meta_mod["name"] == "ULTIMEA U2120"
    assert meta_mod["version_check"] == 0
    for k in ("audio", "dsp", "others", "runMode", "create_date"):
        assert meta_mod[k] == meta_v149[k], f"Metadata key '{k}' altered unexpectedly"

    contents = {item["type"]: item for item in meta_mod["firmware"]["contents"]}
    assert list(contents.keys()) == ["bt_firmware", "hdmi_firmware", "mcu_firmware"]

    assert contents["bt_firmware"]["version"] == "23"
    assert contents["bt_firmware"]["model"] == 0
    assert slices_mod["bt_firmware"] == slices_v149["bt_firmware"]

    assert contents["hdmi_firmware"]["version"] == "25"
    assert contents["hdmi_firmware"]["model"] == 3
    assert slices_mod["hdmi_firmware"] == slices_v149["hdmi_firmware"]

    assert contents["mcu_firmware"]["version"] == "15.6"
    assert contents["mcu_firmware"]["model"] == 1
    assert contents["mcu_firmware"]["size"] == 4120576
    assert len(raw_mod) == len(raw_v149) == 5113960

    print(
        f"[OK] 1. Outer header, manifest (version_check={meta_mod['version_check']}), MD5s, "
        f"BT v23 + HDMI v25 (== v149), MCU v15.6 (total={len(raw_mod)}B)"
    )
    return meta_v149, meta_mod, slices_v149, slices_mod


def check_2_part_map(mcu_v149: bytes, mcu_mod: bytes) -> tuple[dict, dict]:
    parts_v149 = parse_part_map(mcu_v149)
    parts_mod = parse_part_map(mcu_mod)

    assert list(parts_mod.keys()) == ["xml_pack.bin", "dsptool_config.xml", "app.bin"]
    assert mcu_mod[:0x20] == mcu_v149[:0x20], "HDR_PART_MAP 0x00..0x20 changed"
    assert mcu_mod[0xB0:0x1000] == mcu_v149[0xB0:0x1000], "HDR_PART_MAP 0xb0..0x1000 padding changed"

    fo_x, psz_x, *_ = parts_mod["xml_pack.bin"]
    assert mcu_mod[fo_x : fo_x + psz_x] == mcu_v149[fo_x : fo_x + psz_x], "xml_pack.bin altered"

    for name in ("xml_pack.bin", "dsptool_config.xml", "app.bin"):
        assert parts_mod[name][:3] == parts_v149[name][:3]
        assert parts_mod[name][5] == parts_v149[name][5]

    print("[OK] 2. HDR_PART_MAP (xml_pack.bin == v149, all 3 partition sum_u16_le checksums valid)")
    return parts_v149, parts_mod


def check_3_dsptool_xml(mcu_v149: bytes, mcu_mod: bytes, parts_v149: dict, parts_mod: dict) -> None:
    fo149, _, _, dsz149, _, _ = parts_v149["dsptool_config.xml"]
    fo_m, psz_m, _, dsz_m, _, _ = parts_mod["dsptool_config.xml"]
    assert dsz_m <= psz_m and dsz_m % 2 == 0

    slot_plain = xor_mask(mcu_mod[fo_m : fo_m + psz_m])
    assert slot_plain[dsz_m:] == b"\x00" * (psz_m - dsz_m), "dsptool_config.xml trailing padding non-zero"

    xml_v149 = sp_decompress(xor_mask(mcu_v149[fo149 : fo149 + dsz149])).decode("utf-8")
    xml_mod = sp_decompress(slot_plain[:dsz_m]).decode("utf-8")
    ET.fromstring(xml_mod)

    lines_v149 = xml_v149.splitlines(keepends=True)
    lines_mod = xml_mod.splitlines(keepends=True)
    assert len(lines_v149) == len(lines_mod), (
        f"XML line count changed: {len(lines_v149)} -> {len(lines_mod)}"
    )
    changed = [(a.strip(), b.strip()) for a, b in zip(lines_v149, lines_mod) if a != b]
    removed = [a for a, _ in changed]
    added = [b for _, b in changed]

    expected_pairs = []
    for edits in FILTER3_PATCHES_V149.values():
        for old_v, new_v in edits.values():
            expected_pairs.append((f'<CfgI Val="{old_v}"/>', f'<CfgI Val="{new_v}"/>'))
    for mode, sub_edits in BASS_PATCHES_V149.items():
        lr_edits = BASS_LR_PATCHES_V149[mode]
        for _ch in (0, 1):
            for old_v, new_v in lr_edits.values():
                expected_pairs.append((f'<CfgI Val="{old_v}"/>', f'<CfgI Val="{new_v}"/>'))
        for old_v, new_v in sub_edits.values():
            expected_pairs.append((f'<CfgI Val="{old_v}"/>', f'<CfgI Val="{new_v}"/>'))

    assert len(removed) == len(added) == len(expected_pairs) == 98, (
        f"Expected 98 XML line edits (3 Filter3 + 52 Bass L/R 200Hz HPF + 43 Bass Sub/LPF), "
        f"got {len(removed)}/{len(added)}"
    )
    for (exp_old, exp_new), (got_old, got_new) in zip(expected_pairs, zip(removed, added)):
        assert got_old == exp_old and got_new == exp_new, (
            f"XML diff mismatch: {got_old} -> {got_new} (expected {exp_old} -> {exp_new})"
        )

    print(
        f"[OK] 3. dsptool_config.xml ({dsz_m}/{psz_m}B, clean zero tail, valid XML, "
        f"exact 98-line diff: 3 Filter3 + 52 Bass L/R 200Hz 4th-order HPF + 43 Bass Sub/230Hz LPF)"
    )


def check_4_and_5_app_bin_and_mips(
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
    assert struct.unpack_from("<I", hdr_m, 0x04)[0] == 0x0000EC36

    ab149 = xor_mask(app149[0x80:])
    ab_m = xor_mask(app_m[0x80:])
    assert len(ab_m) % 2 == 0
    assert struct.unpack_from("<I", hdr_m, 0x7C)[0] == sum_u16_le(ab_m)

    # Byte-level diff before compressed block region at TBL149_OFF (0x30d300)
    diffs_pre = [i for i in range(TBL149_OFF) if ab_m[i] != ab149[i]]
    expected_pre_diffs = sorted(
        [0x301431, 0x301432, 0x305981, 0x305982]
        + [0x30105F, 0x301060, 0x301061, 0x301062]
        + [0x300F8A, 0x300F90, 0x300F9D, 0x3054DA, 0x3054E0, 0x3054ED]
        + list(range(0x2C70F8, 0x2C70FC))
        + list(range(0x2C7100, 0x2C7104))
    )
    assert diffs_pre == expected_pre_diffs, (
        f"Unexpected ab diffs before block table: {[hex(x) for x in diffs_pre]}"
    )
    assert struct.unpack_from("<7I", ab_m, 0x2C70E8) == (
        1, 0xE9, 0, 0x8012C9A4, 0x8018C8FC, 0, 0x8018C90C
    )

    tbl149 = struct.unpack_from("<17I", ab149, TBL149_OFF)
    tbl_m = struct.unpack_from("<17I", ab_m, TBL149_OFF)
    assert tbl_m[0] == 0

    # Extract and verify all 16 blocks
    def get_blk_slice(ab: bytes, tbl: tuple, idx: int) -> bytes:
        sl = ab[BLK149_BASE + tbl[idx] : BLK149_BASE + tbl[idx + 1]]
        if sl == b"\x00" * 8:
            return sl
        s3 = struct.unpack_from("<I", sl, 4)[0]
        comp_len = 12 + (s3 & 0xFFFFF)
        assert sl[comp_len:] == b"\x00" * (len(sl) - comp_len), f"blk {idx}: non-zero inter-block padding"
        return sl[:comp_len]

    # Blocks 1..13 must be identical to v149
    nonempty_unchanged = 0
    empty_unchanged = 0
    for idx in range(1, 14):
        s149 = get_blk_slice(ab149, tbl149, idx)
        s_m = get_blk_slice(ab_m, tbl_m, idx)
        if s149 == b"\x00" * 8:
            assert s_m == s149
            empty_unchanged += 1
        else:
            d149 = sp_decompress(s149)
            d_m = sp_decompress(s_m)
            assert s_m == s149 and d_m == d149, f"blk {idx} altered"
            nonempty_unchanged += 1
    assert nonempty_unchanged == 8 and empty_unchanged == 5

    # Block 0: 0-32 volume curves + 2 code words
    b0_149 = sp_decompress(get_blk_slice(ab149, tbl149, 0))
    b0_m = sp_decompress(get_blk_slice(ab_m, tbl_m, 0))
    assert len(b0_m) == len(b0_149) == 445952
    b0_diffs = [off for off in range(0, len(b0_m), 4) if b0_m[off : off + 4] != b0_149[off : off + 4]]
    expected_b0 = (
        [0x0A508, 0x0A614]
        + list(range(0x10798, 0x10798 + 33 * 2, 4))
        + list(range(0x10864, 0x10864 + 33 * 4, 4))
    )
    assert set(b0_diffs).issubset(set(expected_b0)), f"Unexpected blk0 word diffs: {[hex(x) for x in b0_diffs]}"
    assert struct.unpack_from("<I", b0_m, 0x0A508)[0] == 0x94440040
    assert struct.unpack_from("<I", b0_m, 0x0A614)[0] == 0x24030020
    assert struct.unpack_from("<33H", b0_m, 0x10798) == VOL32_SUB_U16
    assert struct.unpack_from("<33f", b0_m, 0x10864) == VOL32_LR_FLOATS

    # Block 14: U156 / MCU-156
    b14_149 = sp_decompress(get_blk_slice(ab149, tbl149, 14))
    b14_m = sp_decompress(get_blk_slice(ab_m, tbl_m, 14))
    assert len(b14_m) == len(b14_149) == 67568
    b14_diffs = [off for off in range(0, len(b14_m), 4) if b14_m[off : off + 4] != b14_149[off : off + 4]]
    assert b14_diffs == [0x070D8, 0x070E0, 0x0931C, 0x0932C], f"Unexpected blk14 diffs: {[hex(x) for x in b14_diffs]}"

    # Block 15 (ult149): max_vol=32, power-on caps, v15.6 identity
    u149_orig = sp_decompress(get_blk_slice(ab149, tbl149, 15))
    b15_start = BLK149_BASE + tbl_m[15]
    b15_end4 = BLK149_BASE + tbl_m[16]
    assert b15_end4 <= REGION149_LIMIT
    s3_15 = struct.unpack_from("<I", ab_m, b15_start + 4)[0]
    comp15_m = ab_m[b15_start : b15_start + 12 + (s3_15 & 0xFFFFF)]
    u149_m = sp_decompress(comp15_m)
    assert len(u149_m) == len(u149_orig) == 373936
    u149_diffs = [off for off in range(0, len(u149_m), 4) if u149_m[off : off + 4] != u149_orig[off : off + 4]]
    expected_u149 = [
        0x4BD68, 0x4BD7C, 0x4C388, 0x4FAEC, 0x4FAF0, 0x52CF4, 0x52D74,
        0x5378C, 0x53808, 0x559D8, 0x559EC, 0x55E68, 0x5617C, 0x56190,
    ]
    assert u149_diffs == expected_u149, f"Unexpected blk15 diffs: {[hex(x) for x in u149_diffs]}"

    # Tail padding check
    end_pos = b15_start + len(comp15_m)
    assert ((end_pos + 3) & ~3) == b15_end4
    end_align16 = (end_pos + 15) & ~15
    assert ab_m[end_pos:end_align16] == b"\x00" * (end_align16 - end_pos)
    assert ab_m[end_align16:REGION149_LIMIT] == b"\x01" * (REGION149_LIMIT - end_align16)
    assert ab_m[REGION149_LIMIT:] == ab149[REGION149_LIMIT:], "Trailing bytes after 0x396f80 modified!"

    print(
        f"[OK] 4-5. app.bin (code_ver=0xec36, hdr_csum valid), 22 exact .data AMP/bStepNum/mode_dialog bytes, "
        f"all 16 blocks verified (spare={REGION149_LIMIT - end_align16}B)"
    )
    return b0_m, b14_m, u149_m


def check_6_mips_simulation(b0_m: bytes, b14_m: bytes, u149_m: bytes) -> None:
    """Simulate patched MIPS instructions across blk0, blk14, and blk15."""
    regs = {i: 0 for i in range(32)}
    sp_init = 0x100
    gp_init = 0x200
    regs[29] = sp_init
    regs[28] = gp_init
    mem = bytearray(0x4000)

    def exec_insn(insn: int) -> str | None:
        op = (insn >> 26) & 0x3F
        rs = (insn >> 21) & 0x1F
        rt = (insn >> 16) & 0x1F
        imm = insn & 0xFFFF
        simm = imm - 0x10000 if (imm & 0x8000) else imm
        if insn == 0:
            return None
        if op == 0x0F:  # lui
            regs[rt] = (imm << 16) & 0xFFFFFFFF
        elif op == 0x0D:  # ori
            regs[rt] = (regs[rs] | imm) & 0xFFFFFFFF
        elif op == 0x09:  # addiu
            regs[rt] = (regs[rs] + simm) & 0xFFFFFFFF
        elif op == 0x0A:  # slti
            sval = regs[rs] - 0x100000000 if (regs[rs] & 0x80000000) else regs[rs]
            regs[rt] = 1 if sval < simm else 0
        elif op == 0x2B:  # sw
            struct.pack_into("<I", mem, regs[rs] + simm, regs[rt])
        elif op == 0x28:  # sb
            mem[regs[rs] + simm] = regs[rt] & 0xFF
        elif op == 0x03:  # jal
            target = (insn & 0x03FFFFFF) << 2
            return f"jal:0x{target:x}"
        else:
            raise AssertionError(f"Unsupported opcode 0x{insn:08x}")
        return None

    # 1. blk14 version_info_dialog 0x070d0..0x0711c -> '1','5','6','\x00' (appended after 'U')
    called_dlg_jal = None
    pc14 = 0x070D0
    while pc14 <= 0x07118:
        event = exec_insn(struct.unpack_from("<I", b14_m, pc14)[0])
        if event and event.startswith("jal:"):
            called_dlg_jal = event
            assert exec_insn(struct.unpack_from("<I", b14_m, pc14 + 4)[0]) is None
            break
        pc14 += 4
    assert called_dlg_jal == "jal:0x3127c"
    ver_chars = bytes(mem[gp_init + 2056 : gp_init + 2060])
    assert ver_chars == b"156\x00", f"Simulated blk14 LED version mismatch: {ver_chars!r}"

    # 2. blk14 factory_version_display MCU-%d%d -> (15, 6)
    exec_insn(struct.unpack_from("<I", b14_m, 0x0931C)[0])
    exec_insn(struct.unpack_from("<I", b14_m, 0x0932C)[0])
    factory_ver = (regs[6], regs[7])
    assert factory_ver == (15, 6)

    # 3. blk15 set_mcu_version 0x4bd60..0x4bd8c -> b"15.6\x00" @ jal 0x162494
    called_ver_jal = None
    pc15 = 0x4BD60
    while pc15 <= 0x4BD88:
        event = exec_insn(struct.unpack_from("<I", u149_m, pc15)[0])
        if event and event.startswith("jal:"):
            called_ver_jal = event
            assert exec_insn(struct.unpack_from("<I", u149_m, pc15 + 4)[0]) is None
            break
        pc15 += 4
    assert called_ver_jal == "jal:0x162494"
    a0_off = regs[4]
    ver_str = bytes(mem[a0_off : a0_off + 5])
    assert ver_str == b"15.6\x00", f"Simulated set_mcu_version mismatch: {ver_str!r}"

    # 4. blk15 master_vol_max=32, compare=(15, 6), power-on cap=(<=28 -> 16), sw_version_tick=15
    exec_insn(struct.unpack_from("<I", u149_m, 0x4C388)[0])
    assert regs[4] == 32
    exec_insn(struct.unpack_from("<I", u149_m, 0x4FAEC)[0])
    exec_insn(struct.unpack_from("<I", u149_m, 0x4FAF0)[0])
    assert (regs[6], regs[7]) == (15, 6)
    exec_insn(struct.unpack_from("<I", u149_m, 0x559D8)[0])
    assert regs[21] == 15  # s5

    # Simulate sw_version_tick (0x323c) and Music/factory hold counter (0x3243) stuck fixes
    regs[16] = 0x100  # s0
    mem[0x100 + 0x323C] = 3
    exec_insn(struct.unpack_from("<I", u149_m, 0x559EC)[0])
    assert mem[0x100 + 0x323C] == 0

    regs[7] = 0x100  # a3
    mem[0x100 + 0x3243] = 41
    exec_insn(struct.unpack_from("<I", u149_m, 0x55E68)[0])
    assert mem[0x100 + 0x3243] == 0

    exec_insn(struct.unpack_from("<I", u149_m, 0x5617C)[0])
    assert regs[2] == 8

    mem[0x100 + 0x3243] = 21
    exec_insn(struct.unpack_from("<I", u149_m, 0x56190)[0])
    assert mem[0x100 + 0x3243] == 0

    # Test power-on safety cap: vol=29 sets v0=0 (triggers cap -> 16); vol=28 sets v0=1 (skips cap)
    for cap_slti, cap_val in ((0x52CF4, 0x52D74), (0x5378C, 0x53808)):
        regs[2] = 29
        exec_insn(struct.unpack_from("<I", u149_m, cap_slti)[0])
        assert regs[2] == 0
        regs[2] = 28
        exec_insn(struct.unpack_from("<I", u149_m, cap_slti)[0])
        assert regs[2] == 1
        exec_insn(struct.unpack_from("<I", u149_m, cap_val)[0])
        assert regs[2] == 16

    # 5. blk0 volume table lookup & monotonicity check for vol=0..32
    lr_t = struct.unpack_from("<33f", b0_m, 0x10864)
    sub_t = struct.unpack_from("<33H", b0_m, 0x10798)
    assert (lr_t[32 - 32], sub_t[32 - 32]) == (0.0, 24)
    assert (lr_t[32 - 16], sub_t[32 - 16]) == (-26.0, 107)
    assert (lr_t[32 - 14], sub_t[32 - 14]) == (-30.0, 122)
    assert (lr_t[32 - 1], sub_t[32 - 1]) == (-65.0, 244)
    assert (lr_t[32 - 0], sub_t[32 - 0]) == (-81.0, 255)
    for v in range(1, 33):
        assert 24 <= sub_t[32 - v] <= 252, f"Out-of-range sub u16 at vol={v}: {sub_t[32 - v]}"
    for v in range(2, 33):
        assert lr_t[32 - v] > lr_t[32 - (v - 1)], f"Non-monotonic L/R at vol={v}"
        assert sub_t[32 - v] <= sub_t[32 - (v - 1)], f"Non-monotonic sub at vol={v}"

    print(
        f'[OK] 6. MIPS simulation passed: LED=U+{ver_chars!r}, factory=MCU-{factory_ver[0]}{factory_ver[1]}, '
        f"set_mcu_version({ver_str!r}), max_vol=32, cap=(>28->16), step1=(-65.0dB, sub=244), sw_tick_reset=ok, music_ver_ticks=8"
    )


def main() -> None:
    _, _, slices_v149, slices_mod = check_1_outer_and_subfirmwares()
    mcu_v149 = slices_v149["mcu_firmware"]
    mcu_mod = slices_mod["mcu_firmware"]
    parts_v149, parts_mod = check_2_part_map(mcu_v149, mcu_mod)
    check_3_dsptool_xml(mcu_v149, mcu_mod, parts_v149, parts_mod)
    b0_m, b14_m, u149_m = check_4_and_5_app_bin_and_mips(mcu_v149, mcu_mod, parts_v149, parts_mod)
    check_6_mips_simulation(b0_m, b14_m, u149_m)
    print("\nALL 6 BRICK-PREVENTION VERIFICATION CHECKS PASSED.")


if __name__ == "__main__":
    main()
