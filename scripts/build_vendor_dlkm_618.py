#!/usr/bin/env python3
import argparse
import os
import re
import shutil
import subprocess

KOUT = "/home/sanketrohilla/tapas-k618-build/k618/out-gki"
SOC = "/home/sanketrohilla/tapas-k618-build/k618/soc"
with open(os.path.join(KOUT, "include/config/kernel.release")) as _kf:
    _KREL = _kf.read().strip()
PAYLOAD = f"/home/sanketrohilla/tapas-k618-build/gate4-payload/lib/modules/{_KREL}"
TPMODS = "/home/sanketrohilla/tapas-k618-build/k618/tpmods"
OPLUS_MODS = "/home/sanketrohilla/tapas-k618-build/k618/src/oplus-modules"
STOCK_VDLKM = "/home/sanketrohilla/stock_backup/vendor_dlkm_b.img"
VENDOR_DLKM_FC = "/home/sanketrohilla/tapas-k618-build/vendor_dlkm_file_contexts"
PREBUILTS_BIN = "/home/sanketrohilla/tapas-k618-build/k618/ws/prebuilts/kernel-build-tools/linux_musl-x86/bin"
STRIP = "/home/sanketrohilla/tapas-k618-build/k618/ws/prebuilts/clang/host/linux-x86/clang-r584948c/bin/llvm-strip"
CHECK_MODULES = "/home/sanketrohilla/check_modules.py"

EXCLUDE_GKI_MODS = {
    "icc_bengal_rpm",
    "irq_qcom_mpm",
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


def run_preflight(mod_dir, preflight_dir, kernel_rel):
    os.makedirs(preflight_dir, exist_ok=True)
    gki_sv = os.path.join(preflight_dir, "gki_filtered.symvers")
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
    print("[*] Running check_modules.py preflight on Stage 1+2 module set...")
    subprocess.run(cmd, check=True)


def main():
    ap = argparse.ArgumentParser(description="Assemble Linux 6.18 vendor_dlkm_618.img")
    ap.add_argument(
        "--exclude-display",
        action="store_true",
        help="Headless test (§3.1): keep .ko files, omit msm_drm and its dependents from modules.load",
    )
    args = ap.parse_args()

    print("[*] Assembling Linux 6.18 vendor_dlkm image for Redmi Note 12 4G (tapas)...")

    with open(os.path.join(KOUT, "include/config/kernel.release")) as f:
        kernel_ver = f.read().strip()

    work = "/tmp/vdlkm_618_work"
    preflight_dir = "/tmp/vdlkm_618_preflight"
    stock_dir = "/tmp/vdlkm_stock"
    shutil.rmtree(work, ignore_errors=True)
    shutil.rmtree(preflight_dir, ignore_errors=True)
    os.makedirs(work, exist_ok=True)

    # 1. Base structure from stock vendor_dlkm
    if not os.path.exists(os.path.join(stock_dir, "etc")):
        shutil.rmtree(stock_dir, ignore_errors=True)
        print("[-] Extracting stock vendor_dlkm_b.img...")
        fsck = os.path.join(PREBUILTS_BIN, "fsck.erofs")
        subprocess.run([fsck, "--extract=" + stock_dir, "--force", STOCK_VDLKM], check=True)

    shutil.copytree(os.path.join(stock_dir, "etc"), os.path.join(work, "etc"))
    mod_dir = os.path.join(work, "lib/modules")
    os.makedirs(mod_dir, exist_ok=True)

    # 2. Collect unique 6.18 modules (deduped by normalized module name)
    sources = [
        ("gate4", PAYLOAD),
        ("soc", SOC),
        ("tpmods", TPMODS),
        ("out-gki", KOUT),
    ]

    staged_modules = {}
    for _src_name, src_path in sources:
        for r, _dirs, files in os.walk(src_path):
            for f in sorted(files):
                if not f.endswith(".ko") or is_test_module(f):
                    continue
                n = norm_name(f)
                # BakaSU is loaded by the separately patched ramdisk's ksuinit.
                if n == "kernelsu":
                    continue
                if n in EXCLUDE_GKI_MODS:
                    continue
                if args.exclude_display and n == "msm_drm":
                    continue
                if n not in staged_modules:
                    staged_modules[n] = os.path.join(r, f)

    print(f"[+] Found {len(staged_modules)} unique 6.18 modules across build trees.")

    for _n, src in staged_modules.items():
        dst = os.path.join(mod_dir, os.path.basename(src))
        shutil.copy2(src, dst)
        subprocess.run([STRIP, "--strip-debug", dst], check=True)

    print(f"[+] Staged and stripped (--strip-debug) {len(os.listdir(mod_dir))} modules in {mod_dir}")

    # 3. Preflight Gate (§5): abort before packing if any ERROR exists
    run_preflight(mod_dir, preflight_dir, kernel_ver)

    # 4. Run depmod
    depmod_root = os.path.join(work, "depmod_root")
    depmod_dir = os.path.join(depmod_root, "lib/modules", kernel_ver)
    os.makedirs(depmod_dir, exist_ok=True)

    for f in os.listdir(mod_dir):
        if f.endswith(".ko"):
            shutil.copy2(os.path.join(mod_dir, f), depmod_dir)

    sys_map = os.path.join(KOUT, "System.map")
    subprocess.run(["depmod", "-b", depmod_root, "-F", sys_map, kernel_ver], check=True)

    # 5. Format modules.dep with /vendor/lib/modules/
    raw_dep = os.path.join(depmod_dir, "modules.dep")
    formatted_dep = os.path.join(mod_dir, "modules.dep")
    deps_map = {}
    with open(raw_dep) as rf, open(formatted_dep, "w") as wf:
        for line in rf:
            line = line.strip()
            if not line:
                continue
            mod, dlist = line.split(":", 1)
            mod_base = os.path.basename(mod.strip())
            deps_bases = [os.path.basename(d.strip()) for d in dlist.split() if d.strip()]
            deps_map[mod_base] = deps_bases

            line_out = f"/vendor/lib/modules/{mod_base}:"
            if deps_bases:
                line_out += " " + " ".join([f"/vendor/lib/modules/{d}" for d in deps_bases])
            wf.write(line_out + "\n")

    print("[+] Formatted /vendor_dlkm/lib/modules/modules.dep with /vendor/lib/modules/ prefixes.")

    # 6. Copy depmod metadata files
    for meta in ["modules.alias", "modules.softdep", "modules.symbols", "modules.devname"]:
        src = os.path.join(depmod_dir, meta)
        if os.path.exists(src):
            shutil.copy2(src, mod_dir)

    # Merge stock softdeps
    stock_softdep = os.path.join(stock_dir, "lib/modules/modules.softdep")
    if os.path.exists(stock_softdep):
        with open(stock_softdep) as sf, open(os.path.join(mod_dir, "modules.softdep"), "a") as df:
            df.write("\n# Additional platform softdeps\n")
            for line in sf:
                if not line.startswith("#") and line.strip():
                    df.write(line)

    # 7. Copy stock blocklists
    for blk in ["modules.blocklist", "system_dlkm.modules.blocklist"]:
        src = os.path.join(stock_dir, "lib/modules", blk)
        if os.path.exists(src):
            shutil.copy2(src, mod_dir)

    # 8. Generate modules.load in topological order with socinfo.ko first
    visited = set()
    load_order = []

    def visit(m):
        if m in visited:
            return
        visited.add(m)
        for d in deps_map.get(m, []):
            visit(d)
        load_order.append(m)

    visit("socinfo.ko")
    for f in sorted(os.listdir(mod_dir)):
        if f.endswith(".ko"):
            visit(f)

    blocklist = {
        # Triggers kernel panic/reboot loop on 6.18 when queried during early userspace boot.
        "msm_sysstats.ko",
    }
    blk_path = os.path.join(mod_dir, "modules.blocklist")
    if os.path.exists(blk_path):
        with open(blk_path) as bf:
            for line in bf:
                parts = line.strip().split()
                if len(parts) >= 2 and parts[0] == "blocklist":
                    blocklist.add(parts[1] + ".ko")
                    blocklist.add(parts[1].replace("-", "_") + ".ko")

    if args.exclude_display:
        # Remove msm_drm.ko and any transitive dependent
        display_excl = {"msm_drm.ko"}
        changed = True
        while changed:
            changed = False
            for m, ds in deps_map.items():
                if m not in display_excl and any(d in display_excl for d in ds):
                    display_excl.add(m)
                    changed = True
        print(f"[*] Headless mode (§3.1): omitting {sorted(display_excl)} from modules.load")
        blocklist |= display_excl

    filtered_load = [m for m in load_order if m not in blocklist]
    with open(os.path.join(mod_dir, "modules.load"), "w") as lf:
        for m in filtered_load:
            lf.write(m + "\n")

    print(f"[+] Generated modules.load with {len(filtered_load)} modules (socinfo.ko first).")

    # 9. Clean up depmod_root from staging directory
    shutil.rmtree(depmod_root, ignore_errors=True)

    # 10. Pack EROFS image
    out_img = "/home/sanketrohilla/test_boot/vendor_dlkm_618.img"
    if os.path.exists(out_img):
        os.remove(out_img)

    mkfs = os.path.join(PREBUILTS_BIN, "mkfs.erofs")
    cmd = [
        mkfs,
        "-z", "lz4",
        "-C", "4096",
        "--mount-point", "/vendor_dlkm",
        "--file-contexts", VENDOR_DLKM_FC,
        out_img,
        work,
    ]
    subprocess.run(cmd, check=True)
    print(f"[+] EROFS packed: {os.path.getsize(out_img)} bytes ({os.path.getsize(out_img)/(1024*1024):.2f} MB)")

    # 11. Add AVB Hashtree footer
    env = dict(os.environ)
    env["PATH"] = PREBUILTS_BIN + ":" + env.get("PATH", "")
    salt_cmd = f"sha256sum {out_img} | cut -d' ' -f1"
    salt = subprocess.check_output(salt_cmd, shell=True).decode().strip()

    avb_cmd = [
        "avbtool", "add_hashtree_footer",
        "--image", out_img,
        "--partition_name", "vendor_dlkm",
        "--partition_size", "385839104",
        "--hash_algorithm", "sha256",
        "--salt", salt,
        "--algorithm", "NONE",
    ]
    subprocess.run(avb_cmd, env=env, check=True)
    print(f"[+] Built {out_img} ({os.path.getsize(out_img)} bytes, {os.path.getsize(out_img)/(1024*1024):.2f} MB) successfully!")


if __name__ == "__main__":
    main()
