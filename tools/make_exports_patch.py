#!/usr/bin/env python3
"""Generate xnu/patches-8020/0022-tissot-drop-apple-symbols.patch.

With the kernel linked, the next gate is `check_all_exports`, which verifies that
every name in config/*.exports really exists in the built kernel:

    exported name not in import list: _t8110dart_vo_tte
    exported name not in import list: _t8110dart_vo_tt_index
    exported name not in import list: _uat_get_desc

Private.arm64.exports is Apple's list of private kernel symbols, and it includes
per-SoC IOMMU drivers that this port never builds: t8110dart is the DART in
Apple's A16/A17 SoCs, UAT is their unified address translation. The t8020/t6000
entries next to them do exist, which is why only these three failed.

Commenting them out keeps the export list honest for a Cortex-A53 kernel.

  python3 tools/make_exports_patch.py [--check]
"""
import difflib, os, shutil, subprocess, sys, tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
SRC = os.path.join(ROOT, 'xnu-src-8020')
TARGET = 'config/Private.arm64.exports'
OUT = os.path.join(ROOT, 'xnu', 'patches-8020', '0022-tissot-drop-apple-symbols.patch')

# Apple-silicon IOMMU symbols this build does not contain
DROP = {
    '_t8110dart_vo_tte': 'Apple A16/A17 DART driver, not built for Cortex-A53',
    '_t8110dart_vo_tt_index': 'idem',
    '_uat_get_desc': 'Apple unified address translation, not built here',
}


def edit(text):
    out = []
    for line in text.splitlines(True):
        name = line.strip()
        if name in DROP:
            out.append('# HakiOS/tissot: %s (%s)\n' % (name, DROP[name]))
        else:
            out.append(line)
    return ''.join(out)


def main():
    path = os.path.join(SRC, TARGET)
    if not os.path.exists(path):
        sys.exit('missing %s: run xnu/apply-8020.sh first' % path)
    before = open(path, 'rb').read().decode().replace('\r\n', '\n')
    after = edit(before)
    if after == before:
        sys.exit('nothing to drop (already patched?)')
    diff = ''.join(difflib.unified_diff(before.splitlines(True), after.splitlines(True),
                                        fromfile='a/' + TARGET, tofile='b/' + TARGET, n=3))
    patch = ('diff --git a/%s b/%s\nindex 0000000..1111111 100644\n' % (TARGET, TARGET)) + diff
    if '--check' in sys.argv:
        print('would write %s' % OUT)
        return
    open(OUT, 'w', newline='\n').write(patch)
    print('wrote %s' % OUT)

    tmp = tempfile.mkdtemp()
    try:
        p = os.path.join(tmp, *TARGET.split('/'))
        os.makedirs(os.path.dirname(p))
        open(p, 'w', newline='\n').write(before)
        run = lambda *a: subprocess.run(a[:1] + ('-c', 'core.autocrlf=false') + a[1:],
                                        cwd=tmp, capture_output=True, text=True)
        run('git', 'init', '-q')
        run('git', 'add', '-A')
        run('git', '-c', 'user.email=t@t', '-c', 'user.name=t', 'commit', '-qm', 'base')
        chk = run('git', 'apply', '--check', '-v', OUT)
        if chk.returncode:
            sys.exit('git apply --check failed:\n' + chk.stdout + chk.stderr)
        run('git', 'apply', OUT)
        got = open(p, newline='').read().replace('\r\n', '\n')
        if got != after:
            sys.exit('applied content differs')
        print('git apply --check ok, %d names commented out' % len(DROP))
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == '__main__':
    main()
