#!/usr/bin/env python3
"""Generate xnu/patches-8020/0020-tissot-kpc-stub.patch from xnu/sources-tissot/kpc.c.

`osfmk/conf/files.arm64` lists osfmk/arm64/kpc.c as `optional kpc nos_arm_asm`.
The kpc token has to stay on (osfmk/kern/processor.c names RUNNING_TIMER_KPERF and
kperf_timer_expire unconditionally, and osfmk/kperf/kperf_kpc.h needs
KPC_MAX_COUNTERS), but the file itself is Apple's PMU backend, which ships only
in the KDK's closed per-SoC library - so make dies with

    make[7]: *** No rule to make target 'osfmk/arm64/kpc.c'

The source kept in this repo reports no counters at all: every class is empty and
every configuration request fails cleanly. Same stub ios-sweet uses for its
ARMv8.0 boards, which have no Apple PMU either.

  python3 tools/make_kpc_patch.py [--check]
"""
import difflib, os, shutil, subprocess, sys, tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
SRC_FILE = os.path.join(ROOT, 'xnu', 'sources-tissot', 'kpc.c')
TARGET = 'osfmk/arm64/kpc.c'
OUT = os.path.join(ROOT, 'xnu', 'patches-8020', '0020-tissot-kpc-stub.patch')


def main():
    if not os.path.exists(SRC_FILE):
        sys.exit('missing %s' % SRC_FILE)
    content = open(SRC_FILE, 'rb').read().decode().replace('\r\n', '\n')
    diff = ''.join(difflib.unified_diff([], content.splitlines(True), fromfile='/dev/null',
                                        tofile='b/' + TARGET, n=3))
    patch = ('diff --git a/%s b/%s\nnew file mode 100644\nindex 0000000..1111111\n'
             % (TARGET, TARGET)) + diff
    if '--check' in sys.argv:
        print('would write %s (%d lines)' % (OUT, content.count('\n')))
        return
    open(OUT, 'w', newline='\n').write(patch)
    print('wrote %s (%d lines)' % (OUT, content.count('\n')))

    tmp = tempfile.mkdtemp()
    try:
        run = lambda *a: subprocess.run(a[:1] + ('-c', 'core.autocrlf=false') + a[1:],
                                        cwd=tmp, capture_output=True, text=True)
        run('git', 'init', '-q')
        open(os.path.join(tmp, 'README'), 'w').write('empty base\n')
        run('git', 'add', '-A')
        run('git', '-c', 'user.email=t@t', '-c', 'user.name=t', 'commit', '-qm', 'base')
        chk = run('git', 'apply', '--check', '-v', OUT)
        if chk.returncode:
            sys.exit('git apply --check failed:\n' + chk.stdout + chk.stderr)
        run('git', 'apply', OUT)
        got = open(os.path.join(tmp, *TARGET.split('/')), newline='').read().replace('\r\n', '\n')
        if got != content:
            sys.exit('applied file differs from xnu/sources-tissot/kpc.c')
        print('git apply --check ok, stub matches the source file')
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == '__main__':
    main()
