# Android Kernel 6.18 for Qualcomm SM6225 (`tapas` / `topaz`)

[![Status](https://img.shields.io/badge/status-WIP-orange.svg)](#current-status--progress)
[![Target](https://img.shields.io/badge/target-SM6225%20%2F%20khaje-blue.svg)](#target-device)
[![Verified%20Base](https://img.shields.io/badge/verified-ACK%206.18.32-brightgreen.svg)](#current-status--progress)
[![Next%20Base](https://img.shields.io/badge/updating%20to-6.18.66-yellow.svg)](#next-up-linux-61866-update)
[![Releases](https://img.shields.io/badge/releases-none%20yet-lightgrey.svg)](#releases)

> **Work in Progress (WIP):** This repository is an active bring-up tree bringing **Linux 6.18 (Android 17 ACK)** to Qualcomm Snapdragon 680/685 (**SM6225 / `khaje`**) devices, tested on **Xiaomi Redmi Note 12 4G (`tapas` / `topaz`)**.
>
> **We are currently updating the kernel base from `6.18.32` to `6.18.66`.** No public releases have been published yet while the `6.18.66` rebase and final hardware validation are underway.

---

## Target Device

| Component | Details |
|---|---|
| **Device** | Xiaomi Redmi Note 12 4G (`tapas` / `topaz`) |
| **SoC / Platform** | Qualcomm SM6225-AD (Snapdragon 685) / `khaje` |
| **Stock Base** | Linux `5.15` vendor userspace (tested on Android 16 / HyperOS userspace) |
| **Kernel Tree** | Android 17 ACK (`6.18.32` verified, rebasing to `6.18.66`) |
| **SELinux & Root** | `Enforcing`; BakaSU LKM build integration added, build/device validation pending |

---

## Current Status & Progress

On the **ACK `6.18.32`** baseline, the full boot chain—including Stage-1 `vendor_boot`, Stage-2 `vendor_dlkm`, native `fastbootd`, and Android userspace boot—has been brought up on real hardware (`tapas`):

| Subsystem | Status | Notes |
|---|---|---|
| **GKI & Boot (`Image`, `boot.img`)** | Previously verified | Existing boot validation predates the BakaSU LKM change; the new module still needs build/device validation |
| **Clocks, Pinctrl & NoC** | Working | `gcc/dispcc/gpucc/debugcc-khaje`, `pinctrl-khaje/bengal`, Bengal NoC, `smd-rpm` |
| **Storage (`UFS` & `microSD`)** | Working | `phy-qcom-ufs-qmp-v4-khaje`, `ufs-qcom`, `sdhci-msm` + `cqhci` (`/dev/block/mmcblk1p1`) |
| **USB, `fastbootd` & Recovery** | Working | Stage-1 `vendor_boot` (`93` boot / `174` recovery modules) with `dwc3-msm`, `phy-msm-snps-hs`, `phy-msm-ssusb-qmp`; native 6.18 `fastbootd` verified |
| **Display & GPU** | Working | `msm_drm.ko` and `msm_kgsl.ko` ported and rendering (`1080p` playback verified) |
| **Audio & SmartPA** | Working | `audio-kernel` + `aw87xxx` SmartPA (`0-0059`); `wcd937x` `AW87XXX_DEV_0` routing fixed and live speaker playback verified |
| **Touch & Peripherals** | Compiles / Verified | FocalTech & Goodix touch drivers, fingerprint (`goodix_fp`, `fpc1020`), PM8xxx RTC, vibrator |
| **Power & Charging** | Compiles / Ported | Tapas non-PMI charging, BQ/LN/SC/SM5602 fuel gauge & Type-C stack (`15` modules) |
| **Camera, Video, WLAN, BT, RMNet, FastRPC** | Compiles / Ported | `camera-kernel`, `msm_video`, `mmrm`, `qca_cld3_wlan` + `icnss2`, `bt-kernel`, `datarmnet`, `securemsm`, `frpc-adsprpc` (`324` `vendor_dlkm` modules, `0` ELF CRC mismatches) |
| **Linux `6.18.66` Update** | **In Progress** | Updating ACK common tree from `6.18.32` to `6.18.66` and re-verifying all modules & patches |

---

## Next Up: Linux `6.18.66` Update

This fresh repository was cleaned up and reorganized from our earlier bring-up fork so that every script, patch, and module manifest is tracked cleanly without leftover experimental clutter or other-SoC artifacts:

1. **Rebase ACK `common` workspace from `6.18.32` to `6.18.66`** (`k618_gki.sh` + `susfs` + sched updates).
2. **Re-apply and validate all verified subsystem patches** under `patches/` (`soc`, `audio-kernel`, `display-drivers`, `graphics-kernel`, `camera-kernel`, `video-driver`, `wlan`, `datarmnet`, `securemsm-kernel`, `adsprpc-515`, `tapas-extra`).
3. **Run full Stage-1 + Stage-2 ELF `__versions` CRC & DT binding audits** (`scripts/check_modules.py`, `tools/tapas/audit_dt_bindings.py`).
4. **Hardware test `6.18.66` on `tapas` / `topaz`** before tagging any release.

---

## Repository Structure

```text
.
├── .github/workflows/       # CI gates (gate1..gate4, vendor-modules, tapas-media)
├── docs/
│   └── PORTING_SM6225.md    # SM6225 / khaje architecture and bring-up notes
├── kernel-6.18/             # GKI, SoC, Khaje, Tapas power/compat, sched & SUSFS helpers
├── patches/                 # Verified subsystem patches & OOT SM6225 driver sources
│   ├── adsprpc-515/         # FastRPC compatibility module (frpc-adsprpc)
│   ├── tapas-extra/         # Tapas RTC, vibrator & Goodix/FPC fingerprint drivers
│   ├── audio-kernel.patch   # Audio + wcd937x/aw87xxx SmartPA fixes
│   ├── display-drivers.patch
│   ├── graphics-kernel.patch
│   ├── soc.patch / ws_common.patch / ...
│   └── tp-autoconf.h
├── profiles/
│   └── tapas-stock.json     # Reference stock firmware & DT inventory
├── provenance/              # Pinned input manifests, DT bindings & module load maps
├── scripts/
│   ├── bootstrap.sh         # Reproducible source bootstrapper
│   ├── run-limited.sh       # Resource-capped execution wrapper (12G RAM, 4 CPUs)
│   ├── gate1.sh .. gate4.sh # Phased bring-up & dependency closure gates
│   ├── vendor-modules.sh    # Full vendor_dlkm module compile & coverage report
│   ├── tapas-media.sh       # Display & KGSL build gate
│   ├── build_stage1_vendor_boot.py   # Stage-1 vendor_boot image & recovery module packer
│   ├── build_vendor_dlkm_618.py      # Stage-2 vendor_dlkm EROFS + AVB image packer
│   ├── check_modules.py              # ELF vermagic / license / symbol preflight checker
│   └── package-tapas-ak3.sh          # AnyKernel3 packager
└── tools/
    ├── ak3/anykernel-tapas.sh
    └── tapas/               # Payload assembly, DT extraction & binding audit tools
```

---

## Building (Developers Only)

> **Warning:** This is an active WIP development tree. Do not flash test images without keeping a verified stock backup of `boot`, `vendor_boot`, `dtbo`, and `vendor_dlkm`.

All scripts isolate heavy workspaces outside this repository via `BUILD_ROOT` (defaulting to `~/tapas-k618-build`):

```bash
# 1. Bootstrap pinned upstream sources (ACK, SM8850 API base, MiCode topaz, OPlus SM6225, toolchains)
bash scripts/run-limited.sh bootstrap --only sources

# 2. Run staged platform & module gates
bash scripts/run-limited.sh gate4

# 3. Build Stage-2 vendor modules & media drivers
bash scripts/run-limited.sh vendor-modules
bash scripts/run-limited.sh tapas-media
```

After Gate 4, build the Stage-1 `vendor_boot` image containing the platform's boot and recovery modules:

```bash
BUILD_ROOT="$HOME/tapas-k618-build" \
STOCK_VB="$HOME/stock_backup/vendor_boot_b.img" \
OUT_DIR="$HOME/test_boot" \
python3 scripts/build_stage1_vendor_boot.py
```

The Stage-1 packer accepts `BUILD_ROOT`, `STOCK_VB`, and `OUT_DIR` overrides. Its output is separate from the AnyKernel3 boot-image package and must be installed as `vendor_boot`.

BakaSU is pinned to `8b98ae9133db451b18069e162fd888742f7d2dd3` and configured as an LKM (`CONFIG_KSU=m`) with its GKI tracepoint hook, syscall tracing, kprobes/kretprobes, and full kallsyms support, following [GKI_Kernel_BakaSU](https://github.com/zaneeeene/GKI_Kernel_BakaSU). Gate 1 builds and records `kernelsu.ko` at `$BUILD_ROOT/k618/out-gki/drivers/kernelsu/kernelsu.ko`. The build permits BakaSU's private imports at modpost, then verifies them against the exact kernel's `System.map` and rejects unresolved imports in other modules. The AnyKernel3 packager also exports `dist/tapas-release/kernelsu-bakasu-lkm.ko` with its checksum.

To install the LKM, patch the ROM's actual first-stage ramdisk image with a compatible BakaSU `ksud` and this build's module. For example, on a host/device supported by that `ksud` binary:

```bash
./ksud boot-patch --boot /path/to/ramdisk-image.img \
  --module /path/to/kernelsu-bakasu-lkm.ko --out /path/to/patched-output
```

The BakaSU patcher installs `ksuinit` as `/init` and bundles `/kernelsu.ko`, preserving the original init handoff. Select the partition image actually providing `/init` for your ROM (`boot`, `init_boot`, or `vendor_boot`); use the newly assembled image if patching this tree's `vendor_boot`. Install the patched image alongside the matching kernel. Do not add `kernelsu.ko` to `modules.load`: BakaSU's shim resolves non-exported kernel symbols before loading it. Both platform image packers exclude this LKM from normal module sets. The in-tree SUSFS integration is skipped for this LKM configuration. The updated integration has not yet passed a full kernel build or device boot.

Run the integration regression checks with `python3 scripts/test_bakasu_integration.py`.

---

## Releases

**None yet.** Prebuilt images and AnyKernel3 zips will only be published once the **Linux `6.18.66`** update and hardware validation are complete.

---

## Credits & References

- **Upstream 6.18 Porting Architecture & Gates**: [zaneeeene/android_kernel_618_for_sm6225](https://github.com/zaneeeene/android_kernel_618_for_sm6225)
- **Android Common Kernel (ACK)**: AOSP `kernel/common` (`android17-6.18`)
- **Qualcomm API & SoC Donors**: OnePlusOSS (`android_kernel_oneplus_sm8850`), OPlus SM6225 (`android_kernel_modules_and_devicetree_oppo_sm6225`), MiCode (`Xiaomi_Kernel_OpenSource`)
- **Root & Packaging**: [BakaSU](https://github.com/Baka-SU/BakaSU), [simonpunk/susfs4ksu](https://gitlab.com/simonpunk/susfs4ksu), [osm0sis/AnyKernel3](https://github.com/osm0sis/AnyKernel3)
