#!/usr/bin/env python3
import argparse
import os
import re
import shutil
import subprocess
from pathlib import Path

HOME = Path.home()
BUILD_ROOT = Path(os.environ.get("BUILD_ROOT", HOME / "tapas-k618-build"))
K618_ROOT = Path(os.environ.get("K618", BUILD_ROOT / "k618"))
KOUT = os.environ.get("KOUT", str(K618_ROOT / "out-gki"))
SOC = os.environ.get("SOC", str(K618_ROOT / "soc"))
TPMODS = os.environ.get("TPMODS", str(K618_ROOT / "tpmods"))
OPLUS_MODS = os.environ.get("OPLUS_MODS", str(K618_ROOT / "src/oplus-modules"))
STOCK_VB = os.environ.get("STOCK_VB", str(HOME / "stock_backup/vendor_boot_b.img"))
STRIP = os.environ.get(
    "STRIP",
    str(K618_ROOT / "ws/prebuilts/clang/host/linux-x86/clang-r584948c/bin/llvm-strip"),
)
CHECK_MODULES = os.environ.get(
    "CHECK_MODULES", str(Path(__file__).resolve().with_name("check_modules.py"))
)

# Overridden GKI modules whose symbols are provided by soc/gate4 modules instead.
EXCLUDE_GKI_MODS = {
    "icc_bengal_rpm",
    "qcom_common",
    "qcom_tzmem",
    "qnoc_qos_bengal",
}
EXCLUDE_GKI_SYMVERS_RE = re.compile(
    r"\tdrivers/mmc/host/cqhci\t"
    r"|\tdrivers/interconnect/qcom/(icc-bengal-rpm|qnoc-qos-bengal)\t"
    r"|\tdrivers/remoteproc/qcom_common\t"
    r"|\tdrivers/firmware/qcom/qcom_tzmem\t"
)


def is_test_module(filename):
    return (
        filename.startswith("test_")
        or filename.endswith(("_test.ko", "-test.ko"))
        or "-test-" in filename
        or "kunit" in filename
    )


def norm_name(filename):
    return filename[:-3].replace("-", "_")


def write_filtered_gki_symvers(out_path):
    with open(os.path.join(KOUT, "Module.symvers")) as rf, open(out_path, "w") as wf:
        for line in rf:
            if not EXCLUDE_GKI_SYMVERS_RE.search(line):
                wf.write(line)


def run_preflight(mod_dir, work, kernel_rel):
    gki_sv = os.path.join(work, "gki_filtered.symvers")
    write_filtered_gki_symvers(gki_sv)
    cmd = [
        "python3", "-I", CHECK_MODULES,
        "--kernelrelease", kernel_rel,
        "--symvers", gki_sv,
        "--symvers", os.path.join(SOC, "Module.symvers"),
    ]
    for r, _ds, fs in os.walk(OPLUS_MODS):
        if "Module.symvers" in fs:
            cmd.extend(["--symvers", os.path.join(r, "Module.symvers")])
    cmd.append(mod_dir)
    print("[*] Running check_modules.py preflight on Stage 1...")
    subprocess.run(cmd, check=True)


def main():
    ap = argparse.ArgumentParser(description="Assemble Stage 1 vendor_boot_618.img")
    ap.add_argument(
        "--first-stage-console",
        type=int,
        default=None,
        help="Optional androidboot.first_stage_console=<N> diagnostic switch (e.g. 2)",
    )
    args = ap.parse_args()

    print("[*] Assembling minimal self-contained Stage 1 vendor_boot image...")

    with open(os.path.join(KOUT, "include/config/kernel.release")) as f:
        kernel_rel = f.read().strip()
    payload = os.environ.get(
        "PAYLOAD", str(BUILD_ROOT / "gate4-payload" / "lib/modules" / kernel_rel)
    )

    work = os.environ.get("STAGE1_WORK_DIR", "/tmp/vb_stage1_work")
    stock_unpack = os.path.join(work, "stock_unpack")
    stock_ramdisk = os.path.join(work, "stock_ramdisk")
    root = os.path.join(work, "root")
    mod_dir = os.path.join(root, "lib/modules")
    fstab_dir = os.path.join(root, "first_stage_ramdisk")
    out_dir = os.environ.get("OUT_DIR", str(HOME / "test_boot"))
    out_img = os.environ.get(
        "VENDOR_BOOT_OUT", os.path.join(out_dir, "vendor_boot_618.img")
    )

    shutil.rmtree(work, ignore_errors=True)
    os.makedirs(stock_unpack, exist_ok=True)
    os.makedirs(stock_ramdisk, exist_ok=True)
    os.makedirs(mod_dir, exist_ok=True)
    os.makedirs(fstab_dir, exist_ok=True)

    # 1. Extract stock vendor_boot_b.img for fstab.qcom, dtb, bootconfig, and stock modules.load
    subprocess.run(["unpack_bootimg", "--boot_img", STOCK_VB, "--out", stock_unpack], check=True)
    subprocess.run(
        f'for r in "{stock_unpack}"/vendor_ramdisk*; do '
        f'(cd "{stock_ramdisk}" && {{ lz4 -dc "$r" 2>/dev/null || cat "$r"; }} | cpio -idm 2>/dev/null); '
        f"done",
        shell=True,
        check=True,
    )

    shutil.copy2(
        os.path.join(stock_ramdisk, "first_stage_ramdisk/fstab.qcom"),
        os.path.join(fstab_dir, "fstab.qcom"),
    )
    print("[+] Extracted fstab.qcom, dtb, and stock Stage 1 module list")

    with open(os.path.join(stock_ramdisk, "lib/modules/modules.load")) as f:
        stock_stage1_list = [l.strip() for l in f if l.strip()]

    rec_load_path = os.path.join(stock_ramdisk, "lib/modules/modules.load.recovery")
    if os.path.exists(rec_load_path):
        with open(rec_load_path) as f:
            stock_recovery_list = [l.strip() for l in f if l.strip()]
    else:
        stock_recovery_list = list(stock_stage1_list)

    # 6.18 equivalents and essential USB/display/touch modules for fastbootd & recovery
    recovery_extra = [
        "qti_pmic_glink.ko",
        "ucsi_qti_glink.ko",
        "qcom_pd_mapper.ko",
        "qcom_pdr_msg.ko",
        "pinctrl-spmi-gpio.ko",
        "pinctrl-spmi-mpp.ko",
        "i2c-msm-geni.ko",
        "phy-generic.ko",
        "phy-msm-snps-hs.ko",
        "phy-msm-ssusb-qmp.ko",
        "dwc3-msm.ko",
        "wcd_usbss_i2c.ko",
        "repeater.ko",
        "redriver.ko",
        "tcpc_class.ko",
        "tcpc_rt1711h.ko",
        "rt_pd_manager.ko",
        "pd_policy_manager.ko",
        "xm_adapter_class.ko",
        "xm_pd_adapter.ko",
        "class-dual-role.ko",
        "dispcc-khaje.ko",
        "gpucc-khaje.ko",
        "msm_drm.ko",
        "msm-mmrm.ko",
        "xiaomi_touch.ko",
        "xiaomi_touch_game.ko",
        "focaltech_ts_i2c.ko",
        "goodix_ts_9896.ko",
        "leds-qpnp-vibrator-ldo-tz.ko",
        "rtc-pm8xxx.ko",
        "qcom_q6v5_pas.ko",
        "qcom_sysmon.ko",
        "rproc_qcom_common.ko",
        "mdt_loader.ko",
    ]
    for m in recovery_extra:
        if m not in stock_recovery_list:
            stock_recovery_list.append(m)

    blocklist = {"msm_sysstats.ko"}

    # 2. Index candidate modules across gate4-payload > soc > tpmods > out-gki and resolve full 6.18 closure
    candidates = {}
    for src_dir in [payload, SOC, TPMODS, KOUT]:
        for r, _ds, fs in os.walk(src_dir):
            for fname in sorted(fs):
                if not fname.endswith(".ko") or is_test_module(fname):
                    continue
                n = norm_name(fname)
                # BakaSU requires ksuinit's symbol resolver, not Android modprobe.
                if n == "kernelsu":
                    continue
                if n in EXCLUDE_GKI_MODS:
                    continue
                if n not in candidates:
                    candidates[n] = os.path.join(r, fname)
    full_dm_root = os.path.join(work, "full_depmod_root")
    full_dm_dir = os.path.join(full_dm_root, "lib/modules", kernel_rel)
    os.makedirs(full_dm_dir, exist_ok=True)
    for src_path in candidates.values():
        shutil.copy2(src_path, os.path.join(full_dm_dir, os.path.basename(src_path)))

    sys_map = os.path.join(KOUT, "System.map")
    subprocess.run(["depmod", "-b", full_dm_root, "-F", sys_map, kernel_rel], check=True)

    full_deps = {}
    full_by_norm = {}
    with open(os.path.join(full_dm_dir, "modules.dep")) as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            mod, dep_str = line.split(":", 1)
            mb = os.path.basename(mod.strip())
            db = [os.path.basename(d.strip()) for d in dep_str.split() if d.strip()]
            full_deps[mb] = db
            full_by_norm[norm_name(mb)] = mb

    # Compute transitive closures for normal Stage-1 (modules.load) and recovery (modules.load.recovery)
    def compute_closure(seed_list):
        c_set = set()
        c_seed = []

        def add_closure(mod_name):
            mb = full_by_norm.get(norm_name(mod_name))
            if not mb or mb in blocklist or mb in c_set:
                return
            c_set.add(mb)
            for d in full_deps.get(mb, []):
                add_closure(d)
            c_seed.append(mb)

        for sm in seed_list:
            add_closure(sm)
        return c_set, c_seed

    normal_set, normal_seed = compute_closure(stock_stage1_list)
    recovery_set, recovery_seed = compute_closure(stock_recovery_list)
    stage1_set = normal_set | recovery_set

    # 3. Copy closed Stage 1 union set and strip ONLY debug symbols (preserves __ksymtab_*)
    for mb in sorted(stage1_set):
        dst = os.path.join(mod_dir, mb)
        shutil.copy2(os.path.join(full_dm_dir, mb), dst)
        subprocess.run([STRIP, "--strip-debug", dst], check=True)

    print(f"[+] Staged {len(stage1_set)} Stage 1 modules ({len(normal_set)} normal, {len(recovery_set)} recovery) in /lib/modules/ (--strip-debug)")

    # 4. Run depmod on Stage 1 set alone
    depmod_root = os.path.join(work, "depmod_root")
    depmod_dir = os.path.join(depmod_root, "lib/modules", kernel_rel)
    os.makedirs(depmod_dir, exist_ok=True)
    for f in os.listdir(mod_dir):
        if f.endswith(".ko"):
            shutil.copy2(os.path.join(mod_dir, f), depmod_dir)

    subprocess.run(["depmod", "-b", depmod_root, "-F", sys_map, kernel_rel], check=True)
    for f in os.listdir(depmod_dir):
        if f.startswith("modules."):
            shutil.copy2(os.path.join(depmod_dir, f), mod_dir)

    # 5. Topologically sort modules.load AND modules.load.recovery
    deps = {}
    with open(os.path.join(depmod_dir, "modules.dep")) as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            mod, dep_str = line.split(":", 1)
            mb = os.path.basename(mod.strip())
            deps[mb] = [os.path.basename(d.strip()) for d in dep_str.split() if d.strip()]

    softdeps = {
        "rpm-smd.ko": ["rproc_qcom_common.ko", "qcom_glink.ko", "qcom_glink_rpm.ko"],
        "rpm-smd-regulator.ko": ["rpm-smd.ko", "qcom_glink_rpm.ko"],
        "qnoc-bengal.ko": ["rpm-smd.ko", "icc-rpm.ko", "qnoc-qos-rpm.ko", "qcom-mpm.ko"],
        "refgen.ko": ["debug-regulator.ko", "proxy-consumer.ko"],
        "ufs-qcom.ko": ["rpm-smd-regulator.ko", "qnoc-bengal.ko", "phy-qcom-ufs-qmp-v4-khaje.ko", "nvmem_qfprom.ko"],
        "dwc3-msm.ko": ["phy-generic.ko", "phy-msm-snps-hs.ko", "phy-msm-ssusb-qmp.ko", "qti_pmic_glink.ko", "ucsi_qti_glink.ko"],
    }
    for k, v in softdeps.items():
        if k in deps:
            deps[k] = list(dict.fromkeys([d for d in v if d in deps] + deps[k]))

    def topo_sort(target_set, seed_order):
        out = []
        vis = set()

        def add_mod(m):
            if m in vis or m not in target_set or m not in deps:
                return
            for d in deps.get(m, []):
                add_mod(d)
            vis.add(m)
            out.append(m)

        for m in seed_order:
            add_mod(m)
        for m in sorted(target_set):
            add_mod(m)

        seen = set()
        for m in out:
            for d in deps.get(m, []):
                if d not in seen:
                    raise RuntimeError(f"Topological violation: {m} depends on {d} which appears later!")
            seen.add(m)
        return out

    final_load = topo_sort(normal_set, normal_seed)
    final_rec_load = topo_sort(recovery_set, recovery_seed)

    with open(os.path.join(mod_dir, "modules.load"), "w") as f:
        for m in final_load:
            f.write(m + "\n")

    with open(os.path.join(mod_dir, "modules.load.recovery"), "w") as f:
        for m in final_rec_load:
            f.write(m + "\n")

    print(f"[+] Generated modules.load ({len(final_load)} modules) and modules.load.recovery ({len(final_rec_load)} modules) (topological order verified)")

    # 6. Preflight Gate (§5): abort before packing if any ERROR exists
    run_preflight(mod_dir, work, kernel_rel)

    # 7. Pack vendor ramdisk
    subprocess.run("find . -exec touch -h -d @0 {} +", cwd=root, shell=True, check=True)
    cpio_path = os.path.join(work, "vendor_ramdisk.cpio")
    lz4_path = os.path.join(work, "vendor_ramdisk.lz4")
    subprocess.run(
        f"find . -print0 | sort -z | cpio --null -o -H newc --reproducible --owner=0:0 --quiet > {cpio_path}",
        cwd=root,
        shell=True,
        check=True,
    )
    subprocess.run(["lz4", "-l", "-12", "-f", cpio_path, lz4_path], check=True)
    print(f"[+] Ramdisk compressed: {os.path.getsize(lz4_path)} bytes ({os.path.getsize(lz4_path)/(1024*1024):.2f} MB)")

    # 8. Run mkbootimg
    bootconfig_path = os.path.join(work, "bootconfig")
    with open(bootconfig_path, "w") as f:
        f.write("androidboot.hardware=qcom\nandroidboot.memcg=1\nandroidboot.usbcontroller=4e00000.dwc3\n")
        if args.first_stage_console is not None:
            f.write(f"androidboot.first_stage_console={args.first_stage_console}\n")

    mkbootimg_cmd = [
        "mkbootimg",
        "--header_version", "4",
        "--vendor_boot", out_img,
        "--vendor_ramdisk", lz4_path,
        "--dtb", os.path.join(stock_unpack, "dtb"),
        "--vendor_cmdline", "rcu_nocbs=all rcutree.enable_rcu_lazy=1 disable_dma32=on bootconfig",
        "--vendor_bootconfig", bootconfig_path,
        "--base", "0x00000000",
        "--kernel_offset", "0x00008000",
        "--ramdisk_offset", "0x01000000",
        "--tags_offset", "0x00000100",
        "--dtb_offset", "0x01f00000",
        "--pagesize", "4096",
    ]
    os.makedirs(os.path.dirname(os.path.abspath(out_img)), exist_ok=True)
    subprocess.run(mkbootimg_cmd, check=True)

    # 9. Add AVB footer
    salt_cmd = f"sha256sum {lz4_path} | cut -d' ' -f1 | sha256sum | cut -d' ' -f1"
    salt = subprocess.check_output(salt_cmd, shell=True).decode().strip()
    avb_cmd = [
        "avbtool", "add_hash_footer",
        "--image", out_img,
        "--partition_name", "vendor_boot",
        "--partition_size", "100663296",
        "--algorithm", "NONE",
        "--hash_algorithm", "sha256",
        "--salt", salt,
    ]
    subprocess.run(avb_cmd, check=True)

    print(f"[+] Built {out_img} ({os.path.getsize(out_img)} bytes) successfully!")


if __name__ == "__main__":
    main()
