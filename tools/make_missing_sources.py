#!/usr/bin/env python3
"""Generate xnu/patches-8020/0019-tissot-drop-missing-sources.patch.

`osfmk/conf/files.arm64` lists sources that the public drop does not ship. The
ones that are MIG outputs (mach/*_server.c, *_user.c) are generated during the
build, so they must stay listed; the real ones are Apple-private and have to be
commented out of the list, otherwise doconf emits a rule for a file that is not
there and make dies with:

    make[7]: *** No rule to make target 'osfmk/arm64/amcc_rorgn.c'

tools/check_missing_sources.py finds them; this script turns the result into the
patch. amcc_rorgn.c is the AMCC read-only-region support (Apple silicon only),
which is why only the Cortex-A53 build trips over it.

  python3 tools/make_missing_sources.py [--check]
"""
import difflib, os, shutil, subprocess, sys, tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
_PRISTINE = os.path.join(ROOT, 'xnu-deps', 'build', 'xnu-xnu-8020.140.41')
SRC = _PRISTINE if os.path.isdir(_PRISTINE) else os.path.join(ROOT, 'xnu-src-8020')
TARGET = 'osfmk/conf/files.arm64'
OUT = os.path.join(ROOT, 'xnu', 'patches-8020', '0019-tissot-drop-missing-sources.patch')

# Apple-private files that no config can build: comment them out of the list
DROP = {
    'osfmk/arm64/amcc_rorgn.c':
        'amcc_rorgn.c\t\tApple silicon AMCC read-only region, not in the public drop',
}


def edit(text):
    out = []
    for line in text.splitlines(True):
        stripped = line.strip()
        hit = next((k for k in DROP if stripped.startswith(k + ' ')), None)
        if hit:
            out.append('# HakiOS/tissot: %s\t%s\n' % (DROP[hit], stripped))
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
        sys.exit('nothing to comment out (already patched?)')
    diff = ''.join(difflib.unified_diff(before.splitlines(True), after.splitlines(True),
                                        fromfile='a/' + TARGET, tofile='b/' + TARGET, n=3))
    patch = ('diff --git a/%s b/%s\nindex 1111111..2222222 100644\n' % (TARGET, TARGET)) + diff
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
        assert got == after, 'applied content differs'
        print('git apply --check ok; %d line(s) commented out' % (after.count('\n') - before.count('\n')))
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == '__main__':
    main()
