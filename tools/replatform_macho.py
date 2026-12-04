#!/usr/bin/env python3
"""
replatform_macho.py - set the platform of Mach-O objects/executables.

Why this exists
---------------
libfirehose_kernel has to be compiled against the **macOS** SDK: its xcconfig
uses `-mkernel -nostdinc` and points HEADER_SEARCH_PATHS at
`$(SDKROOT)/System/Library/Frameworks/Kernel.framework/...`, and that framework
only exists in the macOS SDK. The resulting object files therefore carry
LC_BUILD_VERSION platform = macOS(1), while the TISSOT kernel links as iOS(2).
ld refuses that mix:

    ld: building for iOS, but linking in object file built for macOS

`vtool -set-build-version` would do it, but it is unavailable/behaves
differently across Xcode versions, so patch the load command directly. This is
the same field vtool rewrites; no code, symbols or relocations are touched.

Usage:
    replatform_macho.py --platform ios FILE [FILE ...]
    replatform_macho.py --platform ios --check FILE   # exit 1 if not iOS
    replatform_macho.py --show FILE                  # print current platform
"""

from __future__ import annotations

import argparse
import struct
import sys

MH_MAGIC = 0xFEEDFACE
MH_MAGIC_64 = 0xFEEDFACF
FAT_MAGIC = 0xCAFEBABE
FAT_MAGIC_64 = 0xCAFEBABF

LC_VERSION_MIN_MACOSX = 0x24
LC_VERSION_MIN_IPHONEOS = 0x25
LC_BUILD_VERSION = 0x32

PLATFORMS = {
    "macos": 1,
    "ios": 2,
    "tvos": 3,
    "watchos": 4,
    "bridgeos": 5,
    "maccatalyst": 6,
    "iossimulator": 7,
    "tvossimulator": 8,
    "watchossimulator": 9,
    "driverkit": 10,
}
PLATFORM_NAMES = {v: k for k, v in PLATFORMS.items()}


def _slices(data: bytes):
    """Yield (offset, size) for each architecture slice."""
    if len(data) < 8:
        return
    magic = struct.unpack_from(">I", data, 0)[0]
    if magic in (FAT_MAGIC, FAT_MAGIC_64):
        nfat = struct.unpack_from(">I", data, 4)[0]
        wide = magic == FAT_MAGIC_64
        for i in range(nfat):
            if wide:
                off, size = struct.unpack_from(">QQ", data, 8 + i * 32 + 8)
            else:
                off, size = struct.unpack_from(">II", data, 8 + i * 20 + 8)
            yield off, size
    else:
        yield 0, len(data)


def _iter_load_commands(data: bytes, base: int):
    magic = struct.unpack_from("<I", data, base)[0]
    if magic == MH_MAGIC_64:
        ncmds = struct.unpack_from("<I", data, base + 16)[0]
        lc_off = base + 32
    elif magic == MH_MAGIC:
        ncmds = struct.unpack_from("<I", data, base + 16)[0]
        lc_off = base + 28
    else:
        return
    for _ in range(ncmds):
        if lc_off + 8 > len(data):
            return
        cmd, cmdsize = struct.unpack_from("<II", data, lc_off)
        yield lc_off, cmd, cmdsize
        if cmdsize < 8:
            return
        lc_off += cmdsize


def show(path: str) -> int:
    data = open(path, "rb").read()
    found = False
    for base, _ in _slices(data):
        for lc_off, cmd, cmdsize in _iter_load_commands(data, base):
            if cmd == LC_BUILD_VERSION and cmdsize >= 24:
                plat = struct.unpack_from("<I", data, lc_off + 8)[0]
                minos = struct.unpack_from("<I", data, lc_off + 12)[0]
                sdk = struct.unpack_from("<I", data, lc_off + 16)[0]
                print(f"{path}: platform={PLATFORM_NAMES.get(plat, plat)} "
                      f"minos={minos} sdk={sdk}")
                found = True
            elif cmd in (LC_VERSION_MIN_MACOSX, LC_VERSION_MIN_IPHONEOS):
                name = ("macos" if cmd == LC_VERSION_MIN_MACOSX else "ios")
                print(f"{path}: legacy LC_VERSION_MIN_{name.upper()}")
                found = True
    if not found:
        print(f"{path}: no platform load command")
    return 0


def set_platform(path: str, target: int, check_only: bool = False) -> bool:
    """Return True if the file ends up (or already is) `target`."""
    data = bytearray(open(path, "rb").read())
    changed = False
    already = False
    for base, _ in _slices(bytes(data)):
        for lc_off, cmd, cmdsize in _iter_load_commands(bytes(data), base):
            if cmd == LC_BUILD_VERSION and cmdsize >= 24:
                cur = struct.unpack_from("<I", data, lc_off + 8)[0]
                if cur == target:
                    already = True
                elif not check_only:
                    struct.pack_into("<I", data, lc_off + 8, target)
                    changed = True
            elif cmd == LC_VERSION_MIN_MACOSX and target == PLATFORMS["ios"]:
                # Promote the legacy command to LC_VERSION_MIN_IPHONEOS; the
                # version fields keep the same layout.
                if not check_only:
                    struct.pack_into("<I", data, lc_off, LC_VERSION_MIN_IPHONEOS)
                    changed = True
                already = True
    if check_only:
        return already
    if changed:
        open(path, "wb").write(bytes(data))
        return set_platform(path, target, check_only=True)
    return already


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("files", nargs="+")
    ap.add_argument("--platform", choices=sorted(PLATFORMS), default="ios")
    ap.add_argument("--check", action="store_true",
                    help="do not modify; exit 1 if a file is not on --platform")
    ap.add_argument("--show", action="store_true", help="print current platform")
    args = ap.parse_args()

    if args.show:
        for f in args.files:
            show(f)
        return 0

    target = PLATFORMS[args.platform]
    bad = []
    for f in args.files:
        ok = set_platform(f, target, check_only=args.check)
        if not ok:
            bad.append(f)
    if args.check:
        for f in bad:
            print(f"::error::{f} is not {args.platform}")
        return 1 if bad else 0
    print(f"replatformed {len(args.files) - len(bad)}/{len(args.files)} "
          f"file(s) to {args.platform}")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
