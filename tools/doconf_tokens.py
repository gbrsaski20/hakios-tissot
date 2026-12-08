#!/usr/bin/env python3
"""Re-implement the token resolution of SETUP/config/doconf, without csh.

doconf pipes MASTER + MASTER.<cpu>[.<soc>] through `unifdef`, then uses one sed
rule and one awk program:

    s;^# *\\([^ ]*\\)[ ]*=[ ]*\\[\\(.*\\)\\].*;\\1#\\2;p      # "NAME = [ a b c ]" defines group NAME
    s;^\\([^#]*\\).*#[ \\t]*<\\(.*\\)>[ \\t]*$;\\2#\\1;        # "options X # <a,b>" -> condition + option

The awk then expands the config name (e.g. DEVELOPMENT) through the groups and
enables an option when any of its tokens is active. This script does the same so
a MASTER file can be tested on Windows, before spending a 20 minute CI run.

  python3 tools/doconf_tokens.py CONFIGDIR ARCH CONFIG [SOC]
  python3 tools/doconf_tokens.py <xnu-src>/config arm64 DEVELOPMENT tissot
"""
import os, re, sys

GROUP = re.compile(r'^#\s*([^ \t=]+)\s*=\s*\[(.*?)\]')
OPTION = re.compile(r'^\s*(?:options|option|makeoptions|pseudo-device|device|machine|config)\s+(.*)$')


def read_masters(cfgdir, arch, soc):
    """MASTER plus the arch file doconf would pick (same order as the csh loop)."""
    base = os.path.join(cfgdir, 'MASTER')
    cands = ['MASTER.%s.%s' % (arch, soc), 'MASTER.%s' % arch] if soc else ['MASTER.%s' % arch]
    picked = [c for c in cands if os.path.exists(os.path.join(cfgdir, c))]
    text = ''
    for f in ['MASTER'] + picked:
        p = os.path.join(cfgdir, f)
        if os.path.exists(p):
            text += open(p, 'rb').read().decode('utf8', 'replace').replace('\r\n', '\n') + '\n'
    return picked, text


def groups_of(text):
    g = {}
    for line in text.split('\n'):
        m = GROUP.match(line)
        if m:
            g[m.group(1)] = m.group(2).split()
    return g


def expand(groups, name, seen=None):
    seen = seen or set()
    if name in seen:
        return []
    seen.add(name)
    if name in groups:
        out = []
        for t in groups[name]:
            out.extend(expand(groups, t, seen) if t in groups else [t])
        return out
    return [name]


def main():
    cfgdir, arch, config = sys.argv[1], sys.argv[2], (sys.argv[3] if len(sys.argv) > 3 else 'DEVELOPMENT')
    soc = sys.argv[4] if len(sys.argv) > 4 else ''
    picked, text = read_masters(cfgdir, arch, soc)
    groups = groups_of(text)
    tokens = set(expand(groups, config))
    print('master files used : %s' % ', '.join(picked) if picked else 'none')
    print('config            : %s' % config)
    for t in ('nos_arm_asm', 'nos_arm_pmap', 'arm64', 'config_embedded', 'config_sleep'):
        print('  token %-18s %s' % (t, 'ACTIVE' if t in tokens else '-'))
    print('tokens (%d)       : %s' % (len(tokens), ' '.join(sorted(tokens))[:600]))
    print('nos_arm_asm -> osfmk/arm64/start.s compiled: %s'
          % ('YES' if 'nos_arm_asm' in tokens else 'NO'))


if __name__ == '__main__':
    main()
