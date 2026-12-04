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

Penyebabnya: `osfmk/arm64/Makefile` di tag publik `xnu-8020.140.41` **hanya
memuat daftar header**, tanpa daftar source. Daftar source lengkap untuk arm64
ada di `osfmk/conf/files.arm64` (46 entri, 26 di antaranya `.s`), dan jalur itu
hanya dipakai oleh build gaya *config* (seperti port Raspberry Pi
`config/MASTER.arm64.bcm2837`), bukan jalur `make` Apple yang dipakai skrip ini.

Dua cara memperbaiki, pilih satu:

### Opsi A — jalur config (paling sesuai desain XNU)

1. Salin `config/MASTER.arm64.bcm2837` menjadi `config/MASTER.arm64.TISSOT`,
   ganti `KERNEL_BASE`/`ARM_EXTRAS_*` sesuai kebutuhan board, dan hapus bagian
   Pi-spesifik.
2. Buat `config/TISSOT` (nama config) yang meng-include MASTER itu.
3. Build dengan jalur `DOCONF`:
   ```bash
   make -C xnu-src-8020 ARCH_CONFIGS=ARM64 KERNEL_CONFIG=TISSOT DOCONF_ARCH_CONFIG_ARM64=TISSOT
   ```
4. Keuntungan: 21 file `.s` + seluruh C ikut otomatis, `__start`, `locore`,
   `cswitch`, `caches_asm` semua ada.
   Kekurangan: cara build berubah, perlu waktu untuk menyetel option board.

### Opsi B — tetap jalur `make` Apple, suntik daftar asm

Tambahkan daftar file `.s` ke `osfmk/arm64/Makefile` lewat patch baru
(`xnu/patches-8020/0017-arm64-sources.patch`), dengan bentuk yang sama seperti
direktori lain yang punya daftar, misalnya:

```make
KERNELFILES = \
	start.s \
	locore.s \
	cswitch.s \
	... (21 file) ...
```

Lalu pastikan `MakeInc.rule` benar-benar memakainya untuk target kernel:

```bash
grep -n 'KERNELFILES' xnu-src-8020/makedefs/MakeInc.* | head
grep -n 'S_RULE' xnu-src-8020/makedefs/MakeInc.rule | head
```

Kelebihan: tidak mengubah cara build.
Risiko: kalau `KERNELFILES` di direktori itu ternyata juga dipakai untuk daftar
header, file header bisa ikut dianggap source — jadi cek dulu satu direktori
yang sudah punya `KERNELFILES` (mis. `osfmk/vm/Makefile`) sebagai contoh bentuk
yang benar sebelum menulis patch.

Kalau ragu, jalankan dulu di macOS-mu:

```bash
cd ~/hakios-tissot/xnu-src-8020
make SDKROOT=macosx ARCH_CONFIGS=ARM64 CURRENT_MACHINE_CONFIG=TISSOT \
     CURRENT_BUILD_CONFIG=DEVELOPMENT CURRENT_KERNEL_CONFIG=DEVELOPMENT -n \
  | grep -E 'arm64/(start|locore)\.s' | head
```

Kalau `make -n` tidak pernah mencetak perintah kompilasi untuk `start.s`, berarti
opsi B memang perlu patch daftar file — bukan salah setelan.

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
