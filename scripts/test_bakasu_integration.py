#!/usr/bin/env python3
"""Exercise BakaSU setup without downloading or compiling a kernel."""

import os
from pathlib import Path
import runpy
import shutil
import subprocess
import tempfile
import unittest
from unittest.mock import patch


PROJECT_ROOT = Path(__file__).resolve().parents[1]
GKI_SCRIPT = PROJECT_ROOT / "kernel-6.18/k618_gki.sh"
STAGE1_SCRIPT = PROJECT_ROOT / "scripts/build_stage1_vendor_boot.py"
LKM_CHECKER = PROJECT_ROOT / "scripts/check_bakasu_lkm.py"


def script_section(start, end):
    text = GKI_SCRIPT.read_text()
    begin = text.index(start)
    return text[begin:text.index(end, begin)]


def run_shell(script, **variables):
    env = os.environ.copy()
    env.update({name: str(value) for name, value in variables.items()})
    return subprocess.run(
        [shutil.which("bash"), "-e", "-c", script],
        env=env,
        capture_output=True,
        text=True,
    )


class BakaSUSetupTests(unittest.TestCase):
    def test_iorap_injection_handles_literal_tabs_and_is_idempotent(self):
        # At the pinned BakaSU revision the tab inside the C string is literal;
        # its newline is an escaped backslash+n. Preserve that distinction here.
        original = (
            'static const char ksu_rc[] =\n'
            '    "on post-fs-data\\n"\n'
            '    "\tstart logd\\n"\n'
            '    "\texec root -- /data/adb/ksud post-fs-data\\n";\n'
        )
        setup = script_section("KI=$BAKASU/kernel/runtime/", "# LKM uses the tracepoint hook")
        with tempfile.TemporaryDirectory() as work:
            root = Path(work)
            source = root / "kernel/runtime/ksud_integration.c"
            source.parent.mkdir(parents=True)
            source.write_text(original)

            first = run_shell(setup, BAKASU=root)
            self.assertEqual(first.returncode, 0, first.stdout + first.stderr)
            updated = source.read_text()
            self.assertEqual(updated.count("k618: iorap_dev"), 1)
            self.assertEqual(updated.count("chown system system /dev/iorap_dev"), 1)
            self.assertEqual(updated.count("chmod 0666 /dev/iorap_dev"), 1)
            self.assertIn('    "\tstart logd\\n"\n', updated)
            self.assertLess(updated.index("start logd"), updated.index("chown"))
            self.assertLess(updated.index("chmod"), updated.index("exec root"))

            second = run_shell(setup, BAKASU=root)
            self.assertEqual(second.returncode, 0, second.stdout + second.stderr)
            self.assertEqual(source.read_text(), updated)

    def test_iorap_injection_rejects_an_unknown_source_layout(self):
        setup = script_section("KI=$BAKASU/kernel/runtime/", "# LKM uses the tracepoint hook")
        with tempfile.TemporaryDirectory() as work:
            root = Path(work)
            source = root / "kernel/runtime/ksud_integration.c"
            source.parent.mkdir(parents=True)
            original = "/* upstream init.rc layout changed */\n"
            source.write_text(original)
            result = run_shell(setup, BAKASU=root)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("could not find post-fs-data insertion point", result.stderr)
            self.assertEqual(source.read_text(), original)

    def test_lkm_configuration_and_required_dependency_guards(self):
        configure = script_section(
            "# BakaSU's tracepoint path", "$W/common/scripts/config --file $O/.config --set-val LOG_BUF_SHIFT"
        )
        guards = script_section(
            "grep -q '^CONFIG_KSU=m'", "grep -E '^CONFIG_DRM_DISPLAY_"
        )
        with tempfile.TemporaryDirectory() as work:
            root = Path(work)
            config_tool = root / "common/scripts/config"
            config_tool.parent.mkdir(parents=True)
            # A small stand-in for scripts/config lets us execute the real shell
            # argument block and then test its guards against the resulting file.
            config_tool.write_text(
                "#!/usr/bin/env python3\n"
                "from pathlib import Path\n"
                "import sys\n"
                "args = sys.argv[1:]\n"
                "assert args.pop(0) == '--file'\n"
                "path = Path(args.pop(0))\n"
                "lines = path.read_text().splitlines()\n"
                "while args:\n"
                "    mode, symbol = args[:2]; del args[:2]\n"
                "    lines = [line for line in lines if not line.startswith('CONFIG_' + symbol + '=') "
                "and line != '# CONFIG_' + symbol + ' is not set']\n"
                "    lines.append('# CONFIG_' + symbol + ' is not set' if mode == '-d' "
                "else 'CONFIG_' + symbol + '=' + {'-e': 'y', '-m': 'm'}[mode])\n"
                "path.write_text('\\n'.join(lines) + '\\n')\n"
            )
            config_tool.chmod(0o755)
            output = root / "out"
            output.mkdir()
            config = output / ".config"
            config.write_text(
                "CONFIG_MODULES=y\nCONFIG_KALLSYMS=y\n"
                "CONFIG_HAVE_SYSCALL_TRACEPOINTS=y\nCONFIG_KSU=y\n"
                "CONFIG_KSU_SUSFS=y\n"
            )
            result = run_shell(configure + guards, W=root, O=output)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            configured = config.read_text()
            self.assertIn("CONFIG_KSU=m\n", configured)
            self.assertNotIn("CONFIG_KSU=y\n", configured)
            self.assertIn("# CONFIG_KSU_MANUAL_HOOK is not set\n", configured)
            self.assertIn("# CONFIG_KSU_SUSFS is not set\n", configured)

            requirements = {
                "KSU": "m",
                "KSU_TRACEPOINT_HOOK": "y",
                "KSU_MULTI_MANAGER_SUPPORT": "y",
                "FTRACE": "y",
                "FTRACE_SYSCALLS": "y",
                "KPROBES": "y",
                "KRETPROBES": "y",
                "KALLSYMS": "y",
                "KALLSYMS_ALL": "y",
                "HAVE_SYSCALL_TRACEPOINTS": "y",
                "MODULES": "y",
            }
            for symbol, value in requirements.items():
                with self.subTest(disabled_requirement=symbol):
                    config.write_text(configured.replace(f"CONFIG_{symbol}={value}\n", ""))
                    rejected = run_shell(guards, O=output)
                    self.assertNotEqual(rejected.returncode, 0, symbol)


class Stage1ConfigurationTests(unittest.TestCase):
    def test_help_requires_no_build_workspace(self):
        with tempfile.TemporaryDirectory() as work:
            result = subprocess.run(
                [shutil.which("python3"), str(STAGE1_SCRIPT), "--help"],
                env={**os.environ, "BUILD_ROOT": str(Path(work) / "absent")},
                capture_output=True,
                text=True,
            )
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertIn("--first-stage-console", result.stdout)

    def test_import_uses_environment_paths_without_opening_build_outputs(self):
        path_names = (
            "BUILD_ROOT", "K618", "KOUT", "SOC", "TPMODS", "OPLUS_MODS",
            "STOCK_VB", "STRIP", "CHECK_MODULES",
        )
        clean_env = {key: value for key, value in os.environ.items() if key not in path_names}
        with tempfile.TemporaryDirectory() as work:
            build_root = Path(work) / "absent-build"
            with patch.dict(os.environ, {**clean_env, "BUILD_ROOT": str(build_root)}, clear=True):
                config = runpy.run_path(str(STAGE1_SCRIPT))
            self.assertEqual(config["KOUT"], str(build_root / "k618/out-gki"))
            self.assertEqual(config["SOC"], str(build_root / "k618/soc"))
            self.assertEqual(config["CHECK_MODULES"], str(STAGE1_SCRIPT.with_name("check_modules.py")))

            overrides = {name: str(Path(work) / name.lower()) for name in path_names}
            with patch.dict(os.environ, {**clean_env, **overrides}, clear=True):
                config = runpy.run_path(str(STAGE1_SCRIPT))
            for name in path_names:
                with self.subTest(environment_path=name):
                    target = "K618_ROOT" if name == "K618" else name
                    self.assertEqual(str(config[target]), overrides[name])


@unittest.skipUnless(shutil.which("clang"), "clang is required for real ELF fixtures")
class LKMImportCheckerTests(unittest.TestCase):
    release = "6.18.66-test"

    def setUp(self):
        workspace = tempfile.TemporaryDirectory()
        self.addCleanup(workspace.cleanup)
        self.root = Path(workspace.name)
        self.module = self.root / "drivers/kernelsu/kernelsu.ko"
        self.system_map = self.root / "System.map"
        self.build_log = self.root / "build.log"
        self.system_map.write_text("ffff800000001000 T private_kernel_helper\n")
        self.build_log.write_text(
            'WARNING: modpost: "private_kernel_helper" '
            '[drivers/kernelsu/kernelsu.ko] undefined!\n'
        )
        # A private BakaSU import is deliberately absent from Module.symvers.
        (self.root / "Module.symvers").write_text(
            "0x12345678\texported_kernel_helper\tvmlinux\tEXPORT_SYMBOL\n"
        )
        (self.root / "modules.order").write_text("drivers/kernelsu/kernelsu.o\n")
        self.compile_module(self.module, "kernelsu", "private_kernel_helper")

    def compile_module(self, destination, module_name, import_name):
        destination.parent.mkdir(parents=True, exist_ok=True)
        source = (
            '__attribute__((used, section(".modinfo")))\n'
            f'static const char module_name[] = "name={module_name}";\n'
            '__attribute__((used, section(".modinfo")))\n'
            'static const char module_license[] = "license=GPL";\n'
            '__attribute__((used, section(".modinfo")))\n'
            f'static const char module_vermagic[] = "vermagic={self.release} SMP";\n'
            f'extern int {import_name}(void);\n'
            f'int fixture_entry(void) {{ return {import_name}(); }}\n'
        )
        result = subprocess.run(
            [shutil.which("clang"), "-c", "-x", "c", "-ffreestanding",
             "-fno-stack-protector", "-fno-pic", "-nostdinc",
             "-o", str(destination), "-"],
            input=source,
            capture_output=True,
            text=True,
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def check(self):
        return subprocess.run(
            [shutil.which("python3"), str(LKM_CHECKER),
             "--module", str(self.module), "--system-map", str(self.system_map),
             "--build-log", str(self.build_log), "--release", self.release],
            capture_output=True,
            text=True,
        )

    def test_private_bakasu_import_resolves_through_system_map(self):
        result = self.check()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_missing_bakasu_import_fails(self):
        self.system_map.write_text("ffff800000002000 T unrelated_symbol\n")
        result = self.check()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("BakaSU import missing from kernel kallsyms: private_kernel_helper", result.stdout)

    def test_unrelated_unresolved_import_fails_after_warning_suppression(self):
        other = self.root / "drivers/other/broken.ko"
        self.compile_module(other, "broken", "missing_vendor_helper")
        with (self.root / "modules.order").open("a") as order:
            order.write("drivers/other/broken.o\n")
        with self.build_log.open("a") as log:
            # There is no per-symbol warning for the other module: modpost has
            # already reached its warning limit on BakaSU's private imports.
            log.write("WARNING: modpost: suppressed 30 unresolved symbol warnings "
                      "because there were too many)\n")
        result = self.check()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("Unresolved import in", result.stdout)
        self.assertIn("missing_vendor_helper", result.stdout)

    def test_unrelated_module_can_use_exported_kernel_symbols(self):
        other = self.root / "drivers/other/working.ko"
        self.compile_module(other, "working", "exported_kernel_helper")
        with (self.root / "modules.order").open("a") as order:
            order.write("drivers/other/working.o\n")
        result = self.check()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)


if __name__ == "__main__":
    unittest.main(verbosity=2)
