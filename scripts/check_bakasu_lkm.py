#!/usr/bin/env python3
"""Check BakaSU's private imports against the exact kernel that will load it."""

import argparse
from pathlib import Path
import re

from check_modules import Elf, SHN_UNDEF, STB_GLOBAL, modinfo


def normalize_symbol(name):
    # Match the name normalization in BakaSU's ksuinit kallsyms reader.
    return name.split("$", 1)[0] if "$" in name else name.split(".llvm.", 1)[0]


def check(module, system_map, build_log, release):
    elf = Elf(module)
    info = modinfo(elf)
    errors = []
    vermagic = info.get("vermagic", [""])[0].split()
    if not vermagic or vermagic[0] != release:
        errors.append("BakaSU LKM vermagic does not match the built kernel")
    if info.get("name") != ["kernelsu"]:
        errors.append("BakaSU LKM has no kernelsu module name")
    if info.get("license") != ["GPL"]:
        errors.append("BakaSU LKM has no GPL module license")
    symbols = set()
    for line in Path(system_map).read_text().splitlines():
        fields = line.split()
        if len(fields) == 3 and int(fields[0], 16):
            symbols.add(normalize_symbol(fields[2]))
    for name, binding, section in elf.symbols():
        if binding != STB_GLOBAL or section != SHN_UNDEF:
            continue
        if name.startswith("__kcfi_typeid_"):
            continue
        if name not in symbols:
            errors.append(f"BakaSU import missing from kernel kallsyms: {name}")
    # KBUILD_MODPOST_WARN is needed only for BakaSU's private kernel imports.
    # Do not let it turn unresolved imports in unrelated GKI modules into success.
    for line in Path(build_log).read_text().splitlines():
        if "modpost:" not in line or "undefined!" not in line:
            continue
        match = re.search(r'"([^"]+)" \[([^\]]+)\] undefined!', line)
        if not match or not match[2].endswith("drivers/kernelsu/kernelsu.ko"):
            errors.append(f"Unexpected unresolved module import: {line.strip()}")
        elif match[1] not in symbols:
            errors.append(f"modpost import missing from kernel kallsyms: {match[1]}")
    # modpost prints at most ten undefined imports. Audit every other built module
    # too, so BakaSU's expected warnings cannot hide a later unrelated failure.
    kernel_out = Path(system_map).parent
    exports = {
        fields[1]
        for line in (kernel_out / "Module.symvers").read_text().splitlines()
        if len(fields := line.split()) >= 4
    }
    for entry in (kernel_out / "modules.order").read_text().splitlines():
        other = kernel_out / Path(entry).with_suffix(".ko")
        if other.resolve() == Path(module).resolve():
            continue
        for name, binding, section in Elf(other).symbols():
            if binding != STB_GLOBAL or section != SHN_UNDEF:
                continue
            if name.startswith("__kcfi_typeid_"):
                continue
            if name not in exports:
                errors.append(f"Unresolved import in {other}: {name}")
    return errors


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--module", required=True, type=Path)
    parser.add_argument("--system-map", required=True, type=Path)
    parser.add_argument("--build-log", required=True, type=Path)
    parser.add_argument("--release", required=True)
    args = parser.parse_args()
    errors = check(args.module, args.system_map, args.build_log, args.release)
    for error in errors:
        print(f"ERROR: {error}")
    if errors:
        return 1
    print("BakaSU LKM imports resolve in the built kernel; modpost exceptions are scoped to BakaSU")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
