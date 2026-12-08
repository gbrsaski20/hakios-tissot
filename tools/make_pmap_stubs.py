#!/usr/bin/env python3
"""Generate xnu/patches-8020/0018-tissot-pmap-ppl-stubs.patch.

xnu-8020.140.41's `osfmk/arm/pmap.c` calls three helpers the published tree
never defines, and uses a fourth before its own definition:

    pmap_ppl_lockdown_pages()     from pmap_cs_lockdown_pages()   (both branches)
    pmap_ppl_unlockdown_pages()   from pmap_cs_unlockdown_pages() (both branches)
    ptep_get_iommu()             from pmap_page_protect(), inside #ifdef
                                 PVH_FLAG_IOMMU - which is a *value* macro, so
                                 that block is always compiled
    pmap_phys_write_disable()    used ~6000 lines before its static definition

The Page Protection Layer is Apple-private arm64 code. This port builds without
XNU_MONITOR, so the lockdown hooks are no-ops (the pages are already mapped
read-only by pmap_cs_*), and ptep_get_iommu() only ever feeds a panic message.

Two edits, one patch:
  - pmap_internal.h gets the three definitions as `static inline`, so every
    translation unit that includes it sees the same one
  - pmap.c gets the missing prototype for pmap_phys_write_disable(), placed
    right before the function that first calls it

  python3 tools/make_pmap_stubs.py [--check]
"""
import difflib, os, shutil, subprocess, sys, tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
SRC = os.path.join(ROOT, 'xnu-src-8020')
OUT = os.path.join(ROOT, 'xnu', 'patches-8020', '0018-tissot-pmap-ppl-stubs.patch')

HEADER_PATH = 'osfmk/arm/pmap/pmap_internal.h'
PMAP_PATH = 'osfmk/arm/pmap.c'

HEADER_BLOCK = '''
/*
 * HakiOS/tissot: xnu-8020.140.41 calls pmap_ppl_lockdown_pages(),
 * pmap_ppl_unlockdown_pages() and ptep_get_iommu() from osfmk/arm/pmap.c, but
 * the published tree ships no definition of any of them (they live in Apple's
 * private Page Protection Layer). This port builds without XNU_MONITOR, so the
 * protection layer is not in use and the lockdown hooks are no-ops.
 *
 * Guarded by HAKIOS_PMAP_PPL_STUBS_DEFINED so a tree that does ship the real
 * PPL code can still be built by removing that define.
 */
#ifndef HAKIOS_PMAP_PPL_STUBS_DEFINED
#define HAKIOS_PMAP_PPL_STUBS_DEFINED 1

#if !XNU_MONITOR
static inline void
pmap_ppl_lockdown_pages(__unused vm_address_t kva, __unused vm_size_t size,
    __unused unsigned int lockdown_flag, __unused bool ppl_writable)
{
}

static inline void
pmap_ppl_unlockdown_pages(__unused vm_address_t kva, __unused vm_size_t size,
    __unused unsigned int lockdown_flag, __unused bool ppl_writable)
{
}
#endif /* !XNU_MONITOR */

static inline void *
ptep_get_iommu(arm_ptep_t pte_p)
{
	return (void *)(uintptr_t)pte_p;
}

#endif /* HAKIOS_PMAP_PPL_STUBS_DEFINED */
'''

PMAP_DECL = '''/*
 * HakiOS/tissot: the definition sits at the bottom of this file, but the first
 * call is in pmap_page_protect_options_with_flush_range() below, and the
 * published tree has no prototype for it anywhere.
 */
static void pmap_phys_write_disable(vm_address_t va);

'''

PMAP_ANCHOR = 'MARK_AS_PMAP_TEXT static void\npmap_page_protect_options_with_flush_range(\n'


def edit_header(text):
    lines = text.splitlines(True)
    for i in range(len(lines) - 1, -1, -1):
        if lines[i].startswith('#endif'):
            return ''.join(lines[:i]) + HEADER_BLOCK + ''.join(lines[i:])
    return text + HEADER_BLOCK


def edit_pmap(text):
    if PMAP_ANCHOR not in text:
        sys.exit('anchor not found in %s' % PMAP_PATH)
    return text.replace(PMAP_ANCHOR, PMAP_DECL + PMAP_ANCHOR, 1)


EDITS = [(HEADER_PATH, edit_header), (PMAP_PATH, edit_pmap)]


def unified(path, before, after):
    return ('diff --git a/%s b/%s\nindex 0000000..1111111 100644\n' % (path, path) +
            ''.join(difflib.unified_diff(before.splitlines(True), after.splitlines(True),
                                         fromfile='a/' + path, tofile='b/' + path, n=3)))


def main():
    blobs = {}
    for path, fn in EDITS:
        full = os.path.join(SRC, *path.split('/'))
        if not os.path.exists(full):
            sys.exit('missing %s: run xnu/apply-8020.sh first' % full)
        before = open(full, 'rb').read().decode().replace('\r\n', '\n')
        blobs[path] = (before, fn(before))
    patch = ''.join(unified(p, *blobs[p]) for p, _ in EDITS)
    if '--check' in sys.argv:
        print('would write %s (%d files)' % (OUT, len(EDITS)))
        return
    open(OUT, 'w', newline='\n').write(patch)
    print('wrote %s' % OUT)

    tmp = tempfile.mkdtemp()
    try:
        for path, (before, _) in blobs.items():
            full = os.path.join(tmp, *path.split('/'))
            os.makedirs(os.path.dirname(full), exist_ok=True)
            open(full, 'w', newline='\n').write(before)
        run = lambda *a: subprocess.run(a[:1] + ('-c', 'core.autocrlf=false') + a[1:],
                                        cwd=tmp, capture_output=True, text=True)
        run('git', 'init', '-q')
        run('git', 'add', '-A')
        run('git', '-c', 'user.email=t@t', '-c', 'user.name=t', 'commit', '-qm', 'base')
        chk = run('git', 'apply', '--check', '-v', OUT)
        if chk.returncode:
            sys.exit('git apply --check failed:\n' + chk.stdout + chk.stderr)
        run('git', 'apply', OUT)
        for path, (_, after) in blobs.items():
            got = open(os.path.join(tmp, *path.split('/')), newline='').read().replace('\r\n', '\n')
            if got != after:
                sys.exit('applied %s differs from the generated one' % path)
        print('git apply --check ok, both files match after applying')
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == '__main__':
    main()
