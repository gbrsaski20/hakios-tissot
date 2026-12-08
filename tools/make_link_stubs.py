#!/usr/bin/env python3
"""Generate xnu/patches-8020/0021-tissot-linker-stubs.patch.

The kernel finally compiles; the link fails on four symbols that the public
xnu-8020 drop references but never defines (all Apple-private monitor/PPL or
debug-instrumentation code):

    _ml_enable_monitor            from arm_vm_init
    _pmap_cs_allow_invalid        from vm_map_cs_wx_enable
    _pmap_cs_fork_prepare         from vm_map_fork
    _pmap_pending_preemption      from pmap_remove_range_options & friends

The definitions are appended to osfmk/arm/pmap/pmap_ppl_interface.c, which this
target already compiles (files.arm64: `optional nos_arm_pmap`):

  - ml_enable_monitor()        this SoC has no secure monitor runtime, so the
                               call is a no-op
  - pmap_cs_allow_invalid()    same answer x86_64 gives: code signing is not
                               enforced by the pmap on this port
  - pmap_cs_fork_prepare()     idem, PMAP_CS is not enabled
  - pmap_pending_preemption()  the real implementation, pmap.h's inline
                               _pmap_pending_preemption_real() (it is only an
                               out-of-line function because
                               SCHED_PREEMPTION_DISABLE_DEBUG wants to wrap it)

  python3 tools/make_link_stubs.py [--check]
"""
import difflib, os, shutil, subprocess, sys, tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
_PRISTINE = os.path.join(ROOT, 'xnu-deps', 'build', 'xnu-xnu-8020.140.41')
SRC = _PRISTINE if os.path.isdir(_PRISTINE) else os.path.join(ROOT, 'xnu-src-8020')
TARGET = 'osfmk/arm/pmap/pmap_ppl_interface.c'
OUT = os.path.join(ROOT, 'xnu', 'patches-8020', '0021-tissot-linker-stubs.patch')

BLOCK = '''
/*
 * HakiOS/tissot: the four symbols below are referenced by the public xnu-8020
 * sources but defined nowhere in the drop (Apple-private monitor runtime, pmap
 * code-signing hooks and the preemption instrumentation). Linking the kernel for
 * a non-Apple board fails with "symbol(s) not found for architecture arm64"
 * until they exist.
 */

/* No secure monitor runtime on this SoC, and nothing calls into EL3 here. */
void
ml_enable_monitor(void)
{
}

/*
 * PMAP_CS (code-signing enforcement in the pmap) is not enabled for this port;
 * osfmk/x86_64/pmap.c answers exactly the same way.
 */
kern_return_t
pmap_cs_allow_invalid(__unused pmap_t pmap)
{
	return KERN_SUCCESS;
}

kern_return_t
pmap_cs_fork_prepare(__unused pmap_t old_pmap, __unused pmap_t new_pmap)
{
	return KERN_SUCCESS;
}

/*
 * pmap.h turns this into a macro unless SCHED_PREEMPTION_DISABLE_DEBUG is on, in
 * which case it expects an out-of-line function. Give it the real check.
 */
#if SCHED_PREEMPTION_DISABLE_DEBUG && (DEBUG || DEVELOPMENT)
bool
pmap_pending_preemption(void)
{
	return _pmap_pending_preemption_real();
}
#endif
'''


def edit(text):
    return text.rstrip('\n') + '\n' + BLOCK


def main():
    path = os.path.join(SRC, *TARGET.split('/'))
    if not os.path.exists(path):
        sys.exit('missing %s: run xnu/apply-8020.sh first' % path)
    before = open(path, 'rb').read().decode().replace('\r\n', '\n')
    after = edit(before)
    diff = ''.join(difflib.unified_diff(before.splitlines(True), after.splitlines(True),
                                        fromfile='a/' + TARGET, tofile='b/' + TARGET, n=3))
    patch = ('diff --git a/%s b/%s\nindex 1111111..2222222 100644\n' % (TARGET, TARGET)) + diff
    if '--check' in sys.argv:
        print('would write %s (%d lines)' % (OUT, BLOCK.count('\n')))
        return
    open(OUT, 'w', newline='\n').write(patch)
    print('wrote %s (%d lines)' % (OUT, BLOCK.count('\n')))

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
        print('git apply --check ok')
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == '__main__':
    main()
