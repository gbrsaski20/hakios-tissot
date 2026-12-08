#!/usr/bin/env python3
"""Generate xnu/patches-8020/0017-master-arm64-tissot.patch.

The published xnu-8020 tree has no `config/MASTER.arm64.tissot`, so `doconf`
falls back to `config/MASTER.arm64`, which is Apple's ARM64 default. That file's
config-name block does **not** include ARM_EXTRAS_BASE, and the arm64 assembly
is gated on it:

    osfmk/arm64/start.s   optional nos_arm_asm
    osfmk/arm64/locore.s  optional nos_arm_asm

`doconf` parses exactly those `#  NAME = [ tokens ]` comment lines as the config
data (SETUP/config/doconf, the sed rule `s;^# *\\([^ ]*\\)[ ]*=[ ]*\\[\\(.*\\)\\].*`),
so without the token none of the 21 `.s` files are compiled and the link dies
with `ld: entry point (__start) undefined`.

The Raspberry Pi port solves this with `config/MASTER.arm64.bcm2837`; its
KERNEL_BASE pulls in ARM_EXTRAS_BASE = [ nos_arm_pmap nos_arm_asm ]. This script
copies that file to `config/MASTER.arm64.tissot` (same ARMv8.0, non-Apple board)
and writes the patch for it.

  python3 tools/make_master_tissot.py [--check]
"""
import difflib, os, shutil, subprocess, sys, tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
SRC = os.path.join(ROOT, 'xnu-deps', 'build', 'xnu-xnu-8020.140.41')
DONOR = os.path.join(SRC, 'config', 'MASTER.arm64.bcm2837')
OUT = os.path.join(ROOT, 'xnu', 'patches-8020', '0017-master-arm64-tissot.patch')
TARGET = 'config/MASTER.arm64.tissot'

HEADER = """\
#
# HakiOS: Mi A1 (tissot) ARM64 board configuration.
#
# Copied from MASTER.arm64.bcm2837 because that is the one published ARM64
# board config whose KERNEL_BASE pulls in ARM_EXTRAS_BASE (nos_arm_pmap,
# nos_arm_asm). Without those tokens doconf never emits a compile rule for
# osfmk/arm64/*.s (they are "optional nos_arm_asm"), the kernel links without
# __start and ld fails with "entry point (__start) undefined".
#
# doconf picks this file because the build passes -soc tissot
# (MAKE_CMD in xnu-build-arm64.sh sets CURRENT_MACHINE_CONFIG=TISSOT).
#
# Target: MSM8953 / Cortex-A53 r0p4, ARMv8.0, no 16 KiB granule, GICv2.
"""


def build_file():
    body = open(DONOR, 'rb').read().decode()
    # kperf/kpc program Apple's PMU, which this SoC does not have, and osfmk/arm64/kpc.c
    # is not in the public drop either. ios-sweet drops both for the same reason.
    a = '#  PERF_DBG_BASE =  [ mach_kdp config_serial_kdp kperf kpc ]'
    b = ('#  PERF_DBG_BASE =  [ mach_kdp config_serial_kdp ]\n'
         '#  (kperf and kpc dropped: they program Apple\'s PMU and osfmk/arm64/kpc.c\n'
         '#   is not in the public drop, so the file list would ask for a missing file)')
    if a in body:
        body = body.replace(a, b)
    # keep the whole donor file: the `#  NAME = [ tokens ]` block at the top *is*
    # the config data (doconf parses those comment lines), and it is what carries
    # ARM_EXTRAS_BASE -> nos_arm_asm
    return HEADER + '\n' + body


def main():
    if not os.path.exists(DONOR):
        sys.exit('missing %s: unpack the xnu-8020 source first (xnu/apply-8020.sh)' % DONOR)
    new = build_file()
    diff = difflib.unified_diff([], new.splitlines(True), fromfile='/dev/null',
                                tofile='b/' + TARGET, n=3)
    body = ''.join(diff)
    patch = ('diff --git a/%s b/%s\nnew file mode 100644\nindex 0000000..1111111\n' % (TARGET, TARGET)) + body
    if '--check' in sys.argv:
        print('would write %s (%d lines)' % (OUT, new.count('\n')))
        return
    open(OUT, 'w', newline='\n').write(patch)
    print('wrote %s' % OUT)

    # validate against a throwaway tree that has the pristine xnu-8020 config dir
    # validate against a throwaway tree built from the *pristine* source, not the
    # patched xnu-src-8020 (which already contains this file)
    pristine = os.path.join(SRC, '..', '..', 'xnu-deps', 'build', 'xnu-xnu-8020.140.41', 'config')
    if not os.path.isdir(pristine):
        pristine = os.path.join(SRC, 'config')
    tmp = tempfile.mkdtemp()
    try:
        shutil.copytree(pristine, os.path.join(tmp, 'config'))
        os.path.exists(os.path.join(tmp, TARGET)) and os.remove(os.path.join(tmp, TARGET))
        run = lambda *a: subprocess.run(a[:1] + ('-c', 'core.autocrlf=false') + a[1:], cwd=tmp,
                                        capture_output=True, text=True)
        run('git', 'init', '-q')
        run('git', 'add', '-A')
        run('git', '-c', 'user.email=t@t', '-c', 'user.name=t', 'commit', '-qm', 'base')
        chk = run('git', 'apply', '--check', '-v', OUT)
        if chk.returncode:
            sys.exit('git apply --check failed:\n' + chk.stdout + chk.stderr)
        run('git', 'apply', OUT)
        applied = open(os.path.join(tmp, TARGET), newline='').read().replace('\r\n', '\n')
        if applied != new.replace('\r\n', '\n'):
            sys.exit('applied file differs from the generated one')
        print('git apply --check ok, %d lines, ARM_EXTRAS_BASE present: %s'
              % (applied.count('\n'), 'yes' if 'nos_arm_asm' in applied else 'NO'))
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == '__main__':
    main()
