#!/usr/bin/env python3
"""Find every source file that a conf/files list wants but the tree does not ship.

doconf builds the object list from `*/conf/files*`; a path listed there that does
not exist is a hard `make: *** No rule to make target` - and you only find out one
CI run at a time. This checks them all at once.

  python3 tools/check_missing_sources.py [SRC]
"""
import os, sys, glob

SRC = sys.argv[1] if len(sys.argv) > 1 else os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'xnu-src-8020')

FILES = ['osfmk/conf/files', 'osfmk/conf/files.arm64', 'bsd/conf/files',
         'bsd/conf/files.arm64', 'bsd/conf/ports/files', 'iokit/conf/files',
         'iokit/conf/files.arm64', 'libkern/conf/files', 'pexpert/conf/files',
         'san/conf/files', 'security/conf/files', 'firehose/conf/files']


def entries(path):
    out = []
    if not os.path.exists(path):
        return out
    for line in open(path, 'rb').read().decode('utf8', 'replace').splitlines():
        line = line.split('#')[0].strip()
        if not line:
            continue
        first = line.split()[0]
        if first.startswith('OPTIONS/') or first.startswith('pseudo-device') or '=' in first:
            continue
        if first.endswith(('.c', '.s', '.cpp', '.m', '.S')):
            cond = line.split('\t')[-1].strip()
            out.append((first, cond))
    return out


def main():
    total = missing = 0
    for rel in FILES:
        path = os.path.join(SRC, rel)
        if not os.path.exists(path):
            continue
        bad = []
        for f, cond in entries(path):
            total += 1
            if not os.path.exists(os.path.join(SRC, f)):
                bad.append((f, cond))
        missing += len(bad)
        if bad:
            print('=== %s: %d missing' % (rel, len(bad)))
            for f, cond in bad:
                print('    %-52s %s' % (f, cond))
    print('\nchecked %d entries, %d missing' % (total, missing))


if __name__ == '__main__':
    main()
