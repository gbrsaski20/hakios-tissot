#!/bin/bash
# ============================================================================
# local-build-macos.sh — build XNU 8020 for tissot (Mi A1) on a real Mac / macOS VM
#
# Ini adalah versi lokal dari apa yang dilakukan .github/workflows/xnu-tissot.yml
# job "Build kernel (macOS runner)". Tujuannya: satu perintah, log lengkap,
# iterasi beberapa menit tanpa menunggu runner.
#
# Yang dibutuhkan:
#   - macOS + Xcode PENUH (bukan hanya Command Line Tools), karena build ini
#     memakai Kernel.framework dan cctools yang hanya ada di Xcode.
#     Cek:  xcodebuild -version && xcrun --sdk iphoneos --show-sdk-path
#   - sudo (beberapa langkah menulis ke dalam SDK: usr/local/include, usr/local/lib)
#   - koneksi internet (unduh xnu-8020 + libdispatch)
#
# Pakai:
#   ./tools/local-build-macos.sh                 # config DEVELOPMENT, job = jumlah core
#   CONFIG=RELEASE JOBS=6 ./tools/local-build-macos.sh
#   ./tools/local-build-macos.sh --dry           # cuma cek toolchain + versi
#
# Hasil:
#   xnu-src-8020/BUILD/obj/${CONFIG}_ARM64_TISSOT/mach.${CONFIG,,}.tissot*
#   build.log                                    # log penuh
# ============================================================================
set -uo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"

CONFIG="${CONFIG:-DEVELOPMENT}"
JOBS="${JOBS:-$(sysctl -n hw.ncpu 2>/dev/null || echo 4)}"
CLEAN=0
DRY=0
for a in "$@"; do
  case "$a" in
    --clean) CLEAN=1 ;;
    --dry)   DRY=1 ;;
    -h|--help) sed -n '2,25p' "$0" | sed 's/^# \{0,1\}//'; exit 0 ;;
    *) echo "opsi tidak dikenal: $a"; exit 1 ;;
  esac
done

say()  { printf '\n=== %s\n' "$*"; }
note() { printf '    %s\n' "$*"; }
die()  { printf '\n!! %s\n' "$*" >&2; exit 1; }

# ---------------------------------------------------------------- 0. toolchain
say "[0/6] cek toolchain"
command -v clang >/dev/null || die "clang tidak ada — install Xcode"
command -v make  >/dev/null || die "make tidak ada — install Xcode Command Line Tools"
XCODE_VER="$(xcodebuild -version 2>/dev/null | head -1 || true)"
note "xcode   : ${XCODE_VER:-<tidak terdeteksi>}"
MACOS_SDK="$(xcrun --sdk macosx --show-sdk-path 2>/dev/null || true)"
IOS_SDK="$(xcrun --sdk iphoneos --show-sdk-path 2>/dev/null || true)"
note "macosSDK: ${MACOS_SDK:-<tidak ada>}"
note "iosSDK  : ${IOS_SDK:-<tidak ada>}"
[ -n "$MACOS_SDK" ] || die "SDK macOS tidak ditemukan — Xcode penuh belum terpasang?"
[ -n "$IOS_SDK" ]   || die "SDK iPhoneOS tidak ditemukan — install platform iOS di Xcode"
[ -d "$MACOS_SDK/System/Library/Frameworks/Kernel.framework" ] \
  || die "Kernel.framework tidak ada di SDK macOS — Xcode penuh diperlukan"
note "clang   : $(clang --version | head -1)"
note "jobs    : $JOBS   config: $CONFIG"
[ "$DRY" = "1" ] && { say "mode --dry: berhenti di sini"; exit 0; }

# ------------------------------------------------------------ 1. availability
say "[1/6] availability.pl (AvailabilityVersions-121, era iOS 15)"
AV_TAG="AvailabilityVersions-121"
AV_URL="https://raw.githubusercontent.com/apple-oss-distributions/AvailabilityVersions/${AV_TAG}/availability.pl"
if curl -fsSL "$AV_URL" -o /tmp/availability.pl; then
  for SDK in "$MACOS_SDK" "$IOS_SDK"; do
    sudo mkdir -p "$SDK/usr/local/libexec"
    sudo install -m 0755 /tmp/availability.pl "$SDK/usr/local/libexec/availability.pl"
    note "terpasang: $SDK/usr/local/libexec/availability.pl"
  done
else
  echo "    (lewati: gagal unduh — patch 0004 memakai daftar versi bawaan)"
fi

# ------------------------------------------------------- 2. source + patching
say "[2/6] unduh xnu-8020 + terapkan patch 0001..0016"
mkdir -p xnu-deps/build
if [ "$CLEAN" = "1" ] && [ -d xnu-src-8020 ]; then
  note "menghapus xnu-src-8020 (--clean)"
  rm -rf xnu-src-8020
fi
./xnu/apply-8020.sh || die "apply-8020.sh gagal — baca output di atas"

# ----------------------------------------------- 3. header XNU ke kedua SDK
say "[3/6] installhdrs XNU lalu salin ke SDK macOS dan iPhoneOS"
make -C xnu-src-8020 SDKROOT=macosx ARCH_CONFIGS=ARM64 installhdrs \
  || die "installhdrs gagal"
sudo ditto xnu-src-8020/BUILD/dst "$MACOS_SDK"
sudo ditto xnu-src-8020/BUILD/dst "$IOS_SDK"
for h in "$IOS_SDK/usr/local/include/os/atomic_private.h" \
         "$IOS_SDK/usr/local/include/firehose/firehose_types_private.h"; do
  [ -f "$h" ] && note "ok  $h" || note "MISS $h"
done

# ------------------------------------------------- 4. libfirehose_kernel (iOS)
say "[4/6] libfirehose_kernel untuk platform iOS"
DEPS="$ROOT/.deps"; mkdir -p "$DEPS"
DISPATCH_TAG="libdispatch-1325.120.2"
if [ ! -d "$DEPS/libdispatch-$DISPATCH_TAG" ]; then
  curl -fL "https://github.com/apple-oss-distributions/libdispatch/archive/refs/tags/${DISPATCH_TAG}.tar.gz" \
    -o "$DEPS/libdispatch.tar.gz" || die "unduh libdispatch gagal"
  tar -xzf "$DEPS/libdispatch.tar.gz" -C "$DEPS"
fi
DISPATCH_SRC="$(find "$DEPS" -maxdepth 1 -type d -name "libdispatch-*" | head -1)"
[ -n "$DISPATCH_SRC" ] || die "source libdispatch tidak ditemukan"

KF_PRIV="$MACOS_SDK/System/Library/Frameworks/Kernel.framework/PrivateHeaders"
KF_PUB="$MACOS_SDK/System/Library/Frameworks/Kernel.framework/Headers"
HS="$DISPATCH_SRC $KF_PRIV $KF_PUB $IOS_SDK/usr/local/include/os $IOS_SDK/usr/local/include/firehose"

build_fh() {  # $1=sdk  $2=tag  $3=log  sisa=extra
  local sdk="$1" tag="$2" log="$3"; shift 3
  xcodebuild -project "$DISPATCH_SRC/libdispatch.xcodeproj" \
    -target libfirehose_kernel -configuration Release \
    -sdk "$sdk" ARCHS=arm64 VALID_ARCHS=arm64 ONLY_ACTIVE_ARCH=NO \
    CODE_SIGNING_ALLOWED=NO CODE_SIGN_IDENTITY="" CODE_SIGNING_REQUIRED=NO \
    CONFIGURATION_BUILD_DIR="$DEPS/products-$tag" \
    SYMROOT="$DEPS/sym-$tag" OBJROOT="$DEPS/obj-$tag" \
    DSTROOT="$DEPS/dst-$tag" "$@" install > "$log" 2>&1
}

find_fh() { find "$DEPS" -name 'lib*firehose_kernel.a' 2>/dev/null | head -1; }

note "percobaan A: -sdk iphoneos + header Kernel macOS"
if build_fh iphoneos a "$DEPS/build-a.log" HEADER_SEARCH_PATHS="$HS"; then
  LIB="$(find_fh)"
  note "A ok: ${LIB:-<tidak ada arsip>}"
else
  note "A gagal (lihat $DEPS/build-a.log) -> percobaan B: -sdk macosx + replatform"
  build_fh macosx b "$DEPS/build-b.log" || die "B juga gagal (lihat $DEPS/build-b.log)"
  LIB="$(find_fh)"
  [ -n "$LIB" ] || die "arsip firehose tidak ditemukan"
  rm -rf "$DEPS/replat"; mkdir -p "$DEPS/replat"
  ( cd "$DEPS/replat" && ar -x "$LIB" )
  python3 tools/replatform_macho.py --platform ios "$DEPS"/replat/*.o || die "replatform gagal"
  python3 tools/replatform_macho.py --platform ios --check "$DEPS"/replat/*.o || die "masih ada objek non-iOS"
  ( cd "$DEPS/replat" && libtool -static -o "$DEPS/libfirehose_kernel.a" ./*.o )
  LIB="$DEPS/libfirehose_kernel.a"
fi
[ -n "$LIB" ] || die "arsip firehose kosong"
sudo mkdir -p "$IOS_SDK/usr/local/lib/kernel"
sudo install -m 0644 "$LIB" "$IOS_SDK/usr/local/lib/kernel/libfirehose_kernel.a"
note "stage: $IOS_SDK/usr/local/lib/kernel/libfirehose_kernel.a"

# ------------------------------------------------------------- 5. build XNU
say "[5/6] build kernel TISSOT ($CONFIG, -j$JOBS)"
FORCE_ARG=""; [ "$CLEAN" = "1" ] && FORCE_ARG="--force"
./xnu-build-arm64.sh $FORCE_ARG --config "$CONFIG" --jobs "$JOBS" \
    --no-werror --keep-going 2>&1 | tee build.log
RC=${PIPESTATUS[0]}
note "exit code make: $RC"

# ------------------------------------------------------------ 6. hasil + sisa
say "[6/6] hasil"
KERNEL="$(find xnu-src-8020/BUILD -type f -name "mach.*tissot*" 2>/dev/null | head -3)"
if [ -n "$KERNEL" ]; then
  for k in $KERNEL; do note "kernel: $k ($(wc -c < "$k" | tr -d ' ') byte)"; done
  file $KERNEL | sed 's/^/    /'
else
  note "mach.*tissot tidak ditemukan"
fi

# Diagnosa yang sama dengan CI: berapa file .s yang benar-benar dikompilasi?
N_SRC_S="$(ls xnu-src-8020/osfmk/arm64/*.s 2>/dev/null | wc -l | tr -d ' ')"
N_LOG_S="$(grep -cE -- '-c [^ ]*\.s( |$)' build.log 2>/dev/null || echo 0)"
note "file .s di osfmk/arm64 : ${N_SRC_S:-0}"
note "kompilasi .s di log    : ${N_LOG_S:-0}"
if [ "${N_LOG_S:-0}" -eq 0 ] 2>/dev/null; then
  cat <<'EOF'

    ---------------------------------------------------------------
    CATATAN: tidak ada file .s (assembly) yang dikompilasi.
    Itu sebab kegagalan link yang sekarang:
        ld: entry point (__start) undefined. for architecture arm64
    `_start` ada di osfmk/arm64/start.s dan tidak dibungkus #if apa pun,
    jadi file itu memang tidak masuk daftar build. Lihat docs/BUILD-LOKAL.md
    bagian "Blocker __start" untuk dua cara memperbaikinya.
    ---------------------------------------------------------------
EOF
fi

say "log penuh: $ROOT/build.log"
exit "$RC"
