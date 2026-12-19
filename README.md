# Ultimea Nova S50 (`ULTIMEA U2120`) — Custom Firmware `v15.6` (`U156`)

Custom combined firmware for the **Ultimea Nova S50 (`ULTIMEA U2120`)** soundbar built cleanly on top of **stock `v149`** (`MCU` + `BT v23` + `HDMI v25`).

It keeps all of stock `v149`'s fixes (chime-only Bluetooth with no spoken voice prompts, HDMI ARC/eARC mute & TV wakeup fixes, and native 13-step Bass controls) while adding a **0–32 volume scale**, a **near-field friendly `-65.0 dB` to `0.0 dB` curve**, **smooth equal-loudness bass**, a **tightened `200 Hz` / `230 Hz` crossover**, **hardware AMP fixes**, and **version-check UX fixes**.

> [!WARNING]
> **Flash at your own risk.** This firmware is built and verified strictly for the **Ultimea Nova S50 (`ULTIMEA U2120`)**. Do **not** flash it on other Ultimea models. Never unplug power while updating, and always verify checksums before copying `update.zip` to your USB drive.

---

## Features & Changelog (vs Stock `v149`)

- **Classic `0–32` Master Volume Scale (all inputs):**
  - Reverted from stock `v149`'s `0–100` scale back to **`0–32`** (`bStepNum=32`, `master_vol_max=32`).
  - Power-on safety cap adjusted from `>90 → 50` to **`>28 → 16`** (`-26.0 dB`, preventing jarring loud boots).
  - Applies uniformly across **Optical, HDMI ARC/eARC, Bluetooth, AUX, and USB**.
- **Redistributed `-65.0 dB` to `0.0 dB` Curve + Auto Equal-Loudness Bass:**
  - Smooth `1.0–3.0 dB` steps with **14 usable quiet steps (`Vol 1–14`)** — ideal for desktop/PC listening and late-night TV without sacrificing full `0.0 dB` max loudness at `Vol 32`.
  - Automatic ISO-226-inspired subwoofer lift tapers smoothly as volume increases (**`+10.0 dB`** at `Vol 1` → **`+5.0 dB`** mid-volume → **`0.0 dB`** at `Vol 32`).
- **Hardware ACM8625 Amplifier Fixes (`app.bin` `.data`):**
  - **`+3.0 dB` subwoofer trim boost** (`47 → 41`) applied to both hardware revisions (`HW rev 2` and `HW rev != 2`).
  - Fixes the stock `1–2 dB` Left/Right channel imbalance on low volume steps `2–5` (`[102, 110, 118, 126] → [100, 108, 116, 122]`).
- **Tightened Active Crossover (`dsptool_config.xml`, `Bass` module `En="1"`):**
  - **Subwoofer (`ch=5`):** 4th-order LPF lowered from `300 Hz` → **`230 Hz`** (`Band 0/1`, all 13 Bass modes) to cut upper-bass/vocal bleed into the sub.
  - **Soundbar L/R (`ch=0/1`):** HPF upgraded from 2nd-order `150 Hz` → **4th-order `200 Hz` (`-24 dB/oct`)** (`Band 0/1`, all 13 Bass modes). Unused `Filter2` (`En="0"`) is left stock.
- **Custom 13-Step Bass Ladder (`BS-6` to `BS 6`) + Dolby Sub Fix:**
  - Removes the `-1.0 dB` / `-2.0 dB` subwoofer cuts in `Filter3` for `Dolby_Movie`, `Dolby_Music`, and `Dolby_Game`.
  - Full 13-step control ranging from high-pass night modes (`BS-6`, `BS-5`) to deep `65 Hz` punch (`BS 4–6`).
- **Stock `v149` Perks Preserved:**
  - **Bluetooth `v23`:** Clean chime-only notifications (zero spoken voice prompts).
  - **HDMI `v25`:** Native `v131`/`v149` ARC/eARC mute and TV wakeup fixes.
- **Full `v15.6` Identity & Version-Check Fixes:**
  - Manifest `mcu_firmware.version = "15.6"` (`version_check = 0`), `app.bin` `code_version = 0x0000ec36`, LED shows **`U156`**, factory screen shows **`MCU-156`**.
  - Fixes **both** stock hold-counter stuck bugs (`0x323c` and `0x3243` auto-reset to `0` on trigger).
  - Fixes **`mode_dialog` (`MUSC`) swallowing `MUSIC` (`0xe9`) hold ticks** by forwarding `f3`/`f5` to `home_wgt`'s version-check handlers.
  - Shortens the remote **MUSIC** version-check hold from `21` ticks (`~6.5–7s`) down to **`8` ticks (`~2.5s`)**.

---

## Volume & Subwoofer Curves

<details>
<summary><strong>Click to expand full 0–32 Master Volume & Subwoofer Curve</strong></summary>

*(DSP curve stacks on top of the `+3.0 dB` hardware ACM8625 Sub AMP trim `47 → 41`. Sub formula from `blk0`: `sub_rel = (u16 - 24) * -0.25 dB`.)*

| Vol | L/R (dB) | L/R Step Δ | Sub (`u16`) | Sub DSP (dB) | Sub rel Vol 32 | Auto Sub Lift (vs L/R) |
|---:|---:|---:|---:|---:|---:|---:|
| **0** | `Mute (-81.0)` | — | `255` | `Mute` | `Mute` | — |
| **1** | `-65.0 dB` | — | `244` | `-61.00 dB` | `-55.00 dB` | `+10.00 dB` |
| **2** | `-62.0 dB` | `+3.0 dB` | `234` | `-58.50 dB` | `-52.50 dB` | `+9.50 dB` |
| **3** | `-59.0 dB` | `+3.0 dB` | `224` | `-56.00 dB` | `-50.00 dB` | `+9.00 dB` |
| **4** | `-56.0 dB` | `+3.0 dB` | `214` | `-53.50 dB` | `-47.50 dB` | `+8.50 dB` |
| **5** | `-53.0 dB` | `+3.0 dB` | `204` | `-51.00 dB` | `-45.00 dB` | `+8.00 dB` |
| **6** | `-50.0 dB` | `+3.0 dB` | `194` | `-48.50 dB` | `-42.50 dB` | `+7.50 dB` |
| **7** | `-47.5 dB` | `+2.5 dB` | `185` | `-46.25 dB` | `-40.25 dB` | `+7.25 dB` |
| **8** | `-45.0 dB` | `+2.5 dB` | `176` | `-44.00 dB` | `-38.00 dB` | `+7.00 dB` |
| **9** | `-42.5 dB` | `+2.5 dB` | `167` | `-41.75 dB` | `-35.75 dB` | `+6.75 dB` |
| **10** | `-40.0 dB` | `+2.5 dB` | `158` | `-39.50 dB` | `-33.50 dB` | `+6.50 dB` |
| **11** | `-37.5 dB` | `+2.5 dB` | `149` | `-37.25 dB` | `-31.25 dB` | `+6.25 dB` |
| **12** | `-35.0 dB` | `+2.5 dB` | `140` | `-35.00 dB` | `-29.00 dB` | `+6.00 dB` |
| **13** | `-32.5 dB` | `+2.5 dB` | `131` | `-32.75 dB` | `-26.75 dB` | `+5.75 dB` |
| **14** | `-30.0 dB` | `+2.5 dB` | `122` | `-30.50 dB` | `-24.50 dB` | `+5.50 dB` |
| **15** | `-28.0 dB` | `+2.0 dB` | `114` | `-28.50 dB` | `-22.50 dB` | `+5.50 dB` |
| **16** | `-26.0 dB` | `+2.0 dB` | `107` | `-26.75 dB` | `-20.75 dB` | `+5.25 dB` |
| **17** | `-24.0 dB` | `+2.0 dB` | `99` | `-24.75 dB` | `-18.75 dB` | `+5.25 dB` |
| **18** | `-22.0 dB` | `+2.0 dB` | `92` | `-23.00 dB` | `-17.00 dB` | `+5.00 dB` |
| **19** | `-20.0 dB` | `+2.0 dB` | `84` | `-21.00 dB` | `-15.00 dB` | `+5.00 dB` |
| **20** | `-18.0 dB` | `+2.0 dB` | `76` | `-19.00 dB` | `-13.00 dB` | `+5.00 dB` |
| **21** | `-16.0 dB` | `+2.0 dB` | `68` | `-17.00 dB` | `-11.00 dB` | `+5.00 dB` |
| **22** | `-14.0 dB` | `+2.0 dB` | `60` | `-15.00 dB` | `-9.00 dB` | `+5.00 dB` |
| **23** | `-12.5 dB` | `+1.5 dB` | `54` | `-13.50 dB` | `-7.50 dB` | `+5.00 dB` |
| **24** | `-11.0 dB` | `+1.5 dB` | `48` | `-12.00 dB` | `-6.00 dB` | `+5.00 dB` |
| **25** | `-9.5 dB` | `+1.5 dB` | `42` | `-10.50 dB` | `-4.50 dB` | `+5.00 dB` |
| **26** | `-8.0 dB` | `+1.5 dB` | `36` | `-9.00 dB` | `-3.00 dB` | `+5.00 dB` |
| **27** | `-6.5 dB` | `+1.5 dB` | `30` | `-7.50 dB` | `-1.50 dB` | `+5.00 dB` |
| **28** | `-5.0 dB` | `+1.5 dB` | `24` | `-6.00 dB` | `0.00 dB` | `+5.00 dB` |
| **29** | `-3.5 dB` | `+1.5 dB` | `24` | `-6.00 dB` | `0.00 dB` | `+3.50 dB` |
| **30** | `-2.0 dB` | `+1.5 dB` | `24` | `-6.00 dB` | `0.00 dB` | `+2.00 dB` |
| **31** | `-1.0 dB` | `+1.0 dB` | `24` | `-6.00 dB` | `0.00 dB` | `+1.00 dB` |
| **32** | `0.0 dB` | `+1.0 dB` | `24` | `-6.00 dB` | `0.00 dB` | `0.00 dB` |

</details>

### 13-Step Subwoofer Bass Ladder (`BS-6` to `BS 6`)

*(Stock `v149` `BS 0` was `-3.0 dB` DSP with `0 dB` extra AMP trim; `v15.6` adds `+3.0 dB` hardware Sub AMP trim and lowers the stacked Sub LPF from `300 Hz` to `230 Hz` on all 13 levels.)*

| Bass Level | Band 2 (Low Shelf / HPF) | Band 3 (`65 Hz` Peak) | Net Gain vs Stock `v149` `BS 0` |
|---:|---|---|---:|
| **BS-6** | `160 Hz` High-Pass (Night Cut) | Off | Minimal / Deep Sub Cut |
| **BS-5** | `130 Hz` High-Pass (Gentle Night) | Off | Soft Sub Roll-off |
| **BS-4** | `200 Hz` Low Shelf `-6.0 dB` | Off | `0.0 dB` (matches stock `BS 0`) |
| **BS-3** | `200 Hz` Low Shelf `-4.5 dB` | Off | `+1.5 dB` |
| **BS-2** | `200 Hz` Low Shelf `-3.0 dB` | Off | `+3.0 dB` |
| **BS-1** | `200 Hz` Low Shelf `-1.5 dB` | Off | `+4.5 dB` |
| **BS 0** | `200 Hz` Low Shelf `0.0 dB` | Off | `+6.0 dB` |
| **BS 1** | `200 Hz` Low Shelf `+1.5 dB` | Off | `+7.5 dB` |
| **BS 2** | `200 Hz` Low Shelf `+3.0 dB` | Off | `+9.0 dB` |
| **BS 3** | `200 Hz` Low Shelf `+4.0 dB` | Off | `+10.0 dB` |
| **BS 4** | `180 Hz` Low Shelf `+5.0 dB` | `+1.5 dB` @ `65 Hz` | `+11.0 dB` (`+12.5 dB` @ 65 Hz) |
| **BS 5** | `180 Hz` Low Shelf `+6.0 dB` | `+2.0 dB` @ `65 Hz` | `+12.0 dB` (`+14.0 dB` @ 65 Hz) |
| **BS 6** | `180 Hz` Low Shelf `+6.5 dB` | `+2.5 dB` @ `65 Hz` | `+12.5 dB` (`+15.0 dB` @ 65 Hz) |

---

## PC Optical (TOSLINK) Setup

> [!TIP]
> Because Optical (TOSLINK) is one-way and cannot sync volume with Windows, setting Windows volume too low digitally crushes your audio into the noise floor and causes **hissing**.
>
> 1. Open **Control Panel → Sound → Playback → Digital Audio (S/PDIF) → Properties → Advanced**.
> 2. Set the default format to **24-bit, 48000 Hz (Studio Quality)** and disable **Audio Enhancements**.
> 3. Keep Windows volume at **80–100%** for a clean, hiss-free signal and control listening volume on the soundbar (`Vol 1–14` for near-field PC use).

---

## How to Flash via USB

1. Format a USB flash drive as **FAT32** (or erase previous files).
   - **Important:** Delete any leftover `spupdate.bin` or `bt-update.bin` generated by earlier updates before copying the new firmware.
2. Copy `update.zip` to the **root directory** of the USB drive.
3. Plug the USB drive into the soundbar's USB port and start the update.
4. Wait until **all stages complete** and the soundbar reboots automatically. Do **not** unplug power during flashing.
5. **Verify the version:** While the LED display is awake, hold the **MUSIC** (sound effect) button on the remote for **~2.5 seconds** — the display should read **`U156`**.

*(To revert to stock at any time, repeat the same steps with an official stock `update.zip`, e.g., `v149`.)*

---

## Building & Verifying From Source

Requires Python 3.10+ (standard library only) and the stock `v149/update.zip` alongside the repository scripts.

```bash
# 1. Build v156_mod/update.zip from stock v149
python build_v156_mod.py

# 2. Run the 6-layer brick-prevention verification suite
python verify_v156_mod.py
```

`verify_v156_mod.py` validates:
1. Outer container header, JSON manifest (`version_check=0`), slice MD5s, and byte-identical `BT v23` / `HDMI v25`.
2. `HDR_PART_MAP` layout, untouched `xml_pack.bin`, and `sum_u16_le` checksums for all 3 partitions.
3. `dsptool_config.xml` validity, even compressed size, zero padding, and exact **98-line diff** (`3` Filter3 + `52` Bass L/R `200 Hz` HPF + `43` Bass Sub/`230 Hz` LPF).
4. `app.bin` header (`code_version=0xec36`), checksum, and exact **22 `.data` byte edits**.
5. All 16 compressed MIPS blocks, inter-block alignment, and tail padding (`2,608 B` spare).
6. Simulated MIPS execution for `U156`, `MCU-156`, `"15.6"`, `max_vol=32`, power-on cap (`>28 → 16`), monotonic `0–32` volume curves, hold-counter auto-resets (`0x323c` & `0x3243`), and `8`-tick MUSIC hold threshold.

---

## Files & Checksums

| Component | Size (bytes) | MD5 | SHA-256 |
|---|---:|---|---|
| **`update.zip`** | `5,113,960` | `826cf82c3150d549aeb5ee38030752cc` | `9d5a33a1b5f86e42fec045eb140482834d72a7a788cf2efce3c47f7a544f6506` |
| `mcu_firmware` (`v15.6`) | `4,120,576` | `05db65edb1fe783ba9af9f9ebd32c187` | — |
| `bt_firmware` (`v23`, stock `v149`) | `865,280` | `809130de457b787e2744fb3d809fdbd8` | — |
| `hdmi_firmware` (`v25`, stock `v149`) | `126,976` | `c298c9b346d0d3fab221e8d870ddf26e` | — |

### Folder Contents
- `update.zip` — Flashable custom firmware container (`v15.6`)
- `build_v156_mod.py` — Reproducible build script
- `verify_v156_mod.py` — 6-layer integrity & brick-prevention verifier
- `dsptool_config_orig.xml` — Extracted stock `v149` DSP config (reference)
- `dsptool_config_mod.xml` — Patched `v15.6` DSP config (reference)
- `README.txt` — Plain-text summary
