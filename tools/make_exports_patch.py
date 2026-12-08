#!/usr/bin/env python3
"""Generate xnu/patches-8020/0022-tissot-drop-apple-symbols.patch.

The kernel links (`built kernel at .../mach.development.tissot` appears in the
log), and then `check_all_exports` rejects Apple's private export lists:

    exported name not in import list: IOUnifiedAddressTranslator::gMetaClass
    exported name not in import list: _pmap_iommu_map
    exported name not in import list: _t8110dart_vo_tte
    ... 82 lines in total

Every one of them belongs to an optional Apple feature this port does not build:
per-SoC IOMMU drivers (sart, t6000/t8020/t8110 DART), the pmap IOMMU and image4
hooks, PMAP_CS, the UAT C++ class and one NVMe PPL helper. The list below is
taken verbatim from check_all_exports in build.log, and every name is commented
out of the file that declares it (config/Private.exports and
config/Private.arm64.exports); nothing is hidden, the export lists just stop
claiming symbols the kernel does not have.

The C++ class is matched by name: Itanium mangling keeps the class name as text
(__ZN26IOUnifiedAddressTranslator...), so one substring rule covers the class,
its vtable and the metaClass/superClass entries.

  python3 tools/make_exports_patch.py [--check]
"""
import difflib, os, shutil, subprocess, sys, tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
_PRISTINE = os.path.join(ROOT, 'xnu-deps', 'build', 'xnu-xnu-8020.140.41')
SRC = _PRISTINE if os.path.isdir(_PRISTINE) else os.path.join(ROOT, 'xnu-src-8020')
OUT = os.path.join(ROOT, 'xnu', 'patches-8020', '0022-tissot-drop-apple-symbols.patch')
FILES = ['config/Private.exports', 'config/Private.arm64.exports']

DROP = {n: 'optional Apple feature, not built for Cortex-A53' for n in """
_nvme_ppl_get_desc
_pmap_cs_configuration
_pmap_cs_enabled
_pmap_image4_copy_nonce
_pmap_image4_copy_object
_pmap_image4_execute_object
_pmap_image4_pmap_data
_pmap_image4_roll_nonce
_pmap_image4_set_nonce
_pmap_iommu_alloc_contiguous_pages
_pmap_iommu_grant_page
_pmap_iommu_init
_pmap_iommu_ioctl
_pmap_iommu_iovmalloc
_pmap_iommu_iovmfree
_pmap_iommu_map
_pmap_iommu_unmap
_sart_get_desc
_t6000dart_get_desc
_t6000dart_vo_tte
_t8020dart_get_desc
_t8020dart_vo_tte
_t8110dart_get_desc
_t8110dart_max_translation_levels
""".split()}

DROP_SUBSTRINGS = {
    'IOUnifiedAddressTranslator': 'Apple unified address translation (UAT) class',
}


def edit(text):
    out, dropped = [], 0
    for line in text.splitlines(True):
        name = line.strip()
        if name in DROP:
            out.append('# HAKIOS: %s (%s)\n' % (name, DROP[name]))
            dropped += 1
            continue
        hit = next((k for k in DROP_SUBSTRINGS if k in name), None)
        if hit:
            out.append('# HAKIOS: %s (%s)\n' % (name, DROP_SUBSTRINGS[hit]))
            dropped += 1
            continue
        out.append(line)
    return ''.join(out), dropped


def main():
    blobs, patches, total = {}, [], 0
    for rel in FILES:
        path = os.path.join(SRC, *rel.split('/'))
        if not os.path.exists(path):
            continue
        before = open(path, 'rb').read().decode().replace('\r\n', '\n')
        after, dropped = edit(before)
        if not dropped:
            continue
        total += dropped
        blobs[rel] = (before, after)
        diff = ''.join(difflib.unified_diff(before.splitlines(True), after.splitlines(True),
                                           fromfile='a/' + rel, tofile='b/' + rel, n=3))
        patches.append('diff --git a/%s b/%s\nindex 1111111..2222222 100644\n' % (rel, rel) + diff)
    if not patches:
        sys.exit('nothing to drop (already patched?)')
    patch = ''.join(patches)
    if '--check' in sys.argv:
        print('would write %s (%d symbols in %d files)' % (OUT, total, len(blobs)))
        return
    open(OUT, 'w', newline='\n').write(patch)
    print('wrote %s (%d symbols in %d files)' % (OUT, total, len(blobs)))

    tmp = tempfile.mkdtemp()
    try:
        for rel, (before, _) in blobs.items():
            full = os.path.join(tmp, *rel.split('/'))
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
        for rel, (_, after) in blobs.items():
            got = open(os.path.join(tmp, *rel.split('/')), newline='').read().replace('\r\n', '\n')
            if got != after:
                sys.exit('applied %s differs' % rel)
        print('git apply --check ok')
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == '__main__':
    main()
