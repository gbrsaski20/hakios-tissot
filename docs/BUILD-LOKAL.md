# Build XNU tissot di macOS lokal (VMware / Mac asli)

Dokumen ini untuk kamu yang mau menjalankan build sendiri, bukan lewat GitHub
Actions. Isinya sama dengan job `Build kernel (macOS runner)` di
`.github/workflows/xnu-tissot.yml`, tapi dijalankan di mesinmu.

Ringkasnya: **tiga perintah**.

```bash
git clone https://github.com/gbrsaski20/hakios-tissot
cd hakios-tissot
./tools/local-build-macos.sh
```

Sisanya dokumen ini menjelaskan kenapa, apa yang terjadi, dan apa yang harus
dilakukan kalau gagal.

---

## 1. Kenapa harus macOS (dan Xcode penuh)

XNU bukan kernel yang bisa dibangun dengan `gcc` Linux. Build system-nya
memanggil:

| Kebutuhan | Kenapa |
|---|---|
| `clang` + `ld64` | hasilnya Mach-O, bukan ELF |
| `ctf_insert`, `kextsymboltool` | menyisipkan CTF dan simbol kext ke kernel |
| `Kernel.framework` | header privat kernel; **hanya ada di SDK macOS** |
| SDK iPhoneOS | target akhir kernel = iOS 15 (`arm64-apple-ios15.0`) |

Karena itu `xcode-select --install` (Command Line Tools saja) **tidak cukup**.
Butuh Xcode penuh dari App Store / developer.apple.com. Cek cepat:

```bash
xcodebuild -version                                  # harus keluar, bukan error
xcrun --sdk macosx --show-sdk-path                   # ada isinya
ls "$(xcrun --sdk macosx --show-sdk-path)/System/Library/Frameworks/" | grep Kernel
```

Kalau `Kernel.framework` tidak ada di daftar terakhir, Xcode-mu tidak lengkap
dan build akan berhenti di `installhdrs` atau saat menyiapkan firehose.

---

## 2. Setelan VM yang bikin build tidak menyiksa

Build ini menulis file objek berukuran besar; RAM 4 GB akan sering swap.

- **RAM guest 8 GB** (host-mu 16 GB ke atas), vCPU 4–6.
- **VMware Tools** terpasang (drag & drop, clipboard, jaringan lebih stabil).
- VM Settings → Advanced → *Disable side channel mitigations* → build bisa
  20–30% lebih cepat.
- Sisakan **disk ≥ 40 GB**: source XNU + objek + libdispatch saja ±12 GB.
- Jangan `suspend` VM saat build; `make` akan kehilangan proses anak.

Cek di guest:

```bash
sysctl -n hw.memsize | awk '{print $1/1073741824 " GB RAM"}'
sysctl -n hw.ncpu
df -h / | tail -1
```

---

## 3. Satu perintah yang menjalankan semuanya

```bash
cd ~/hakios-tissot
./tools/local-build-macos.sh              # config DEVELOPMENT
CONFIG=RELEASE JOBS=6 ./tools/local-build-macos.sh
./tools/local-build-macos.sh --dry        # hanya cek toolchain
./tools/local-build-macos.sh --clean      # hapus xnu-src-8020 lalu patch ulang
```

Saat pertama kali, `sudo` akan minta password beberapa kali: skrip menulis ke
dalam SDK (`usr/local/include`, `usr/local/lib`) — itu memang cara resmi XNU
menemukan header privat dan `libfirehose_kernel.a`.

### Apa yang dilakukan skrip (6 tahap)

| Tahap | Isi | Output yang normal |
|---|---|---|
| 0 | cek Xcode, SDK, `Kernel.framework` | `macosSDK: /Applications/Xcode…/MacOSX…sdk` |
| 1 | unduh `availability.pl` (AvailabilityVersions-121) ke kedua SDK | `terpasang: …/usr/local/libexec/availability.pl` |
| 2 | unduh `xnu-8020.140.41` + patch 0001…0016 | `semua patch diterapkan` |
| 3 | `installhdrs` lalu salin `BUILD/dst` ke SDK macOS **dan** iPhoneOS | `ok …/os/atomic_private.h`, `ok …/firehose/firehose_types_private.h` |
| 4 | build `libfirehose_kernel` untuk platform **iOS** | `stage: …/lib/kernel/libfirehose_kernel.a` |
| 5 | `make` kernel TISSOT | berhenti/berhasil, lihat `build.log` |
| 6 | ringkas hasil + diagnosa assembly | path `mach.*tissot` atau daftar error |

Semua output juga disimpan: `build.log` di root repo.

---

## 4. Membaca hasil

Kalau berhasil, kernel ada di:

```bash
ls -l xnu-src-8020/BUILD/obj/DEVELOPMENT_ARM64_TISSOT/mach.*tissot*
file xnu-src-8020/BUILD/obj/DEVELOPMENT_ARM64_TISSOT/mach.development.tissot.*
```

`file` harus bilang **Mach-O 64-bit arm64**, bukan `ELF` dan bukan `script`.
Ukuran kernel iOS 15 wajar di kisaran 20–40 MB.

Kalau gagal, jangan baca 4000 baris log. Pakai tiga perintah ini:

```bash
grep -nE ':[0-9]+:[0-9]+: (fatal )?error:' build.log | head -20   # error asli
grep -n 'make\[[0-9]\]: \*\*\*' build.log | tail -5                 # target yang gagal
tail -40 build.log                                                 # konteks akhir
```

Iterasi berikutnya **jangan** `--clean`. `make` hanya mengompilasi file yang
berubah, jadi putaran kedua biasanya 1–3 menit, bukan 15 menit.

---

## 5. Blocker yang sekarang di depan: `ld: entry point (__start) undefined`

Ini yang sedang dihadapi CI. Gejalanya:

```
ld: entry point (__start) undefined. for architecture arm64
clang++: error: linker command failed with exit code 1
```

Artinya: **semua file C berhasil dikompilasi, tapi tidak satu pun file assembly
ikut dibangun.** `__start` didefinisikan di `osfmk/arm64/start.s` baris 221 dan
tidak dibungkus `#if` apa pun — jadi kalau simbolnya hilang, file itu memang
tidak pernah masuk daftar build.

Bukti cepat (skrip sudah mencetaknya di tahap 6):

```bash
ls xnu-src-8020/osfmk/arm64/*.s | wc -l                       # 21 file
grep -cE -- '-c [^ ]*\.s( |$)' build.log                      # 0  <- tidak dikompilasi
find xnu-src-8020/BUILD -name 'start.o'                       # kosong
```

Penyebabnya **bukan** Makefile yang kurang daftar: di xnu-8020 seluruh daftar
source dihitung oleh `doconf` dari `osfmk/conf/files.arm64`, dan baris-baris
assembly di sana berbentuk:

```
osfmk/arm64/start.s   optional nos_arm_asm
osfmk/arm64/locore.s  optional nos_arm_asm
```

`optional <token>` artinya file itu hanya ikut kalau token `nos_arm_asm` ada di
set config. Token itu masuk lewat `KERNEL_BASE`/`ARM_EXTRAS_BASE` yang
dideklarasikan di file MASTER — dan `doconf` mem-parse baris komentar
`#  NAMA = [ token ]` sebagai data, bukan dokumentasi (lihat aturan `sed` di
`SETUP/config/doconf`).

Masalahnya: `-soc tissot` tidak punya `config/MASTER.arm64.tissot`, jadi
`doconf` jatuh ke `config/MASTER.arm64` (default Apple) yang `KERNEL_BASE`-nya
**tidak** memuat `ARM_EXTRAS_BASE`. Hasilnya nol file `.s` dikompilasi sementara
seluruh C lolos — build terlihat hampir sehat.

**Perbaikan yang dipakai: `xnu/patches-8020/0017-master-arm64-tissot.patch`.**
Isinya `config/MASTER.arm64.tissot`, disalin dari `MASTER.arm64.bcm2837` (satu-
satunya board config ARM64 publik yang `KERNEL_BASE`-nya menarik
`ARM_EXTRAS_BASE = [ nos_arm_pmap nos_arm_asm ]`), sama-sama ARMv8.0 non-Apple.
Regenerasi + verifikasi: `python3 tools/make_master_tissot.py`.

### Kalau ingin memeriksa sendiri

```bash
grep -n "optional nos_arm_asm" xnu-src-8020/osfmk/conf/files.arm64 | head
ls config/MASTER.arm64.*                        # harus ada MASTER.arm64.tissot
grep -n "ARM_EXTRAS_BASE =" config/MASTER.arm64.tissot
```

Kalau `MASTER.arm64.tissot` tidak ada, jangan cari kesalahan di clang/Xcode —
assembly-nya memang tidak pernah masuk daftar build.


---

## 6. Kalau macet, cocokkan dengan tabel ini

| Pesan | Arti | Tindakan |
|---|---|---|
| `SDK macOS tidak ditemukan` | Xcode belum penuh / belum di-`xcode-select` | install Xcode, `sudo xcode-select -s /Applications/Xcode.app` |
| `Kernel.framework tidak ada` | Xcode tanpa platform macOS SDK | install Xcode penuh, buka sekali untuk menerima lisensi |
| `availability.pl : MISSING` | Xcode 26 tidak mengirim file itu | tidak fatal (patch 0004 punya fallback) — skrip menambalnya sendiri |
| `firehose_types_private.h not found` | header XNU belum disalin ke SDK | jalankan ulang tahap 3 (`mkdir -p xnu-deps/build && ./xnu/apply-8020.sh`) |
| `libfirehose archive not produced` | `xcodebuild` gagal, lihat `.deps/build-*.log` | biasanya `-sdk iphoneos` + header kurang; skrip otomatis coba jalur B |
| `building for iOS, but linking in object file built for macOS` | objek firehose masih macOS | `python3 tools/replatform_macho.py --platform ios --check .deps/replat/*.o` |
| `ld: entry point (__start) undefined` | asm tidak dibangun | lihat bagian 5 di atas |
| `Killed: 9` / sistem freeze | RAM VM kurang | naikkan ke 8 GB, turunkan `JOBS` ke 2–3 |

---

## 7. Setelah kernel jadi

Boot image dirakit murni dengan Python (tidak butuh macOS):

```bash
python3 tools/build_tissot_dtb.py
python3 tools/make_tissot_bootimg.py --allow-foreign-kernel
```

Hasilnya `prebuilt/tissot-boot.img`. Ingat: kernel XNU masih Mach-O dan ABL
melompat ke offset 0 payload, jadi image ini **belum akan boot** — itu tugas
SHIM berikutnya (lihat `docs/XNU8020-PORT-PLAN.md`).
