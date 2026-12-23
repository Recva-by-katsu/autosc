# Dokumentasi teknis

Untuk pengembang dan pengelola yang ingin tahu cara kerjanya. Panduan pemakaian
sehari-hari ada di [README](../README.md).

## Dashboard dan tampilan menu

Login interaktif menampilkan `katsu-dashboard`: header biru, informasi VPS,
status layanan, jumlah akun, metadata script, dan bandwidth, mengikuti contoh
GEMILANG KINASIH STORE. Ketik `menu` untuk membuka pengelolaan akun dan tools;
nomor menu 01–14 tetap sama. Login tidak lagi menunggu tombol atau memutar ASCII art.

Dashboard maksimal 60 kolom (minimum 32); terminal sempit menumpuk status dan
bandwidth agar tidak meluber. Gunakan font monospace UTF-8 dan latar `#111526`
di JuiceSSH untuk mendekati contoh. `KATSU_ASCII=1 katsu-dashboard` memakai garis
ASCII; `NO_COLOR=1 katsu-dashboard` menonaktifkan warna.

Opsional: isi `/etc/katsutun/dashboard.json` (tidak ditimpa updater):

```json
{
  "title": "GEMILANG KINASIH STORE",
  "username": "nama-pengelola",
  "interface": "eth0"
}
```

`username` default adalah user Linux saat ini. Field opsional `expires` memakai
format `YYYY-MM-DD` dan hanya metadata tampilan, **bukan enforcement lisensi**;
tanpa konfigurasi tampil `N/A [NOT CONFIGURED]`, bukan tanggal fiktif. Label
`LOCAL` menandai identitas lokal, bukan hasil pemeriksaan lisensi online.
`PROXY` memeriksa Xray, `NGINX` memeriksa nginx, `SSHWS` memeriksa ws-stunnel.
Jumlah akun Xray dihitung unik per username agar WS/gRPC tidak dihitung ganda;
SSH memakai daftar akun script, bukan seluruh user Linux.

Bandwidth `M` berarti MiB (RX + TX), memakai vnStat JSON v2 pada interface rute
default atau `interface` di konfigurasi. Data yang hilang, vnStat lama, atau
interface yang tidak dapat ditentukan ditampilkan `N/A`, bukan nol palsu.
Semua submenu memakai komponen yang sama (`data/katsu-ui.sh`): frame otomatis 36–60 kolom
dengan sudut membulat, title bar penuh berisi versi skrip, status berbentuk badge
`● ON` / `○ OFF` / `◌ N/A` rata kanan, heading grup, dan opsi dua kolom pada layar
lebar / satu kolom pada layar sempit, `[00] Back` / `[x] Exit` di setiap layar.
`KATSU_ASCII=1` mengganti semua glyph kotak dengan ASCII, `NO_COLOR=1` mematikan
warna, dan `ui_copy` memastikan link/payload/pubkey tidak pernah terpotong. Tes: `python3 tests/test-dashboard.py`, `python3 tests/test-ui.py`, dan `python3 tests/test-menus.py` (merender semua menu terhadap VPS stub).

## Kompatibilitas Sistem

Installer memvalidasi sistem sebelum mengubah VPS dan memilih profil instalasi
berdasarkan RAM/CPU yang tersedia. Rilis yang didukung adalah Ubuntu 20.04,
22.04, 24.04 dan Debian 10, 11, 12. Dependency dan kesehatan layanan tetap
perlu diverifikasi pada setiap rilis baru sebelum dipromosikan ke pelanggan.

## Konfigurasi Repo (pindah repo / fork)

Identitas repo tidak lagi ditulis ulang di tiap script. Semuanya ada di satu
file, `data/repo.conf`, yang dipasang ke `/etc/katsutun/repo.conf` saat install:

```
GH_USER="${GH_USER:-Recva-by-katsu}"
GH_REPO="${GH_REPO:-autosc}"
GH_BRANCH="${GH_BRANCH:-main}"
BRAND="${BRAND:-KatsuTun Premium}"
```

Dari situ diturunkan `$RAW`, `$REPO_URL`, dan `$ISSUES_URL` yang dipakai semua
script, menu, banner, dan installer. Jadi untuk memakai fork sendiri cukup ubah
satu tempat:

```bash
# saat install
GH_USER=namaku GH_REPO=forkku ./setup.sh

# setelah terpasang
katsu-update repo namaku/forkku    # atau: menu-update -> 10
katsu-update branch dev            # atau: menu-update -> 06
katsu-update apply --force
```

`/etc/katsutun/repo.conf` adalah data milik VPS dan sengaja tidak terdaftar di
`data/manifest.txt`, sehingga auto update tidak pernah mengembalikannya ke repo
asal. Instalasi lama yang masih menyimpan `REPO=`/`BRANCH=` di `update.conf`
dipindahkan otomatis saat `katsu-update` pertama kali jalan.

Tes offline untuk aturan ini: `bash tests/test-repo-conf.sh`.

## Versi & Auto Update

Installer selalu memasang **commit terbaru** dari branch `main` repo ini, jadi
VPS baru langsung mendapat versi paling baru tanpa perlu `update` manual.

Setelah instalasi, `katsu-update` mengecek GitHub setiap 5 menit (cron di
`/etc/cron.d/katsu-update`). Jika ada commit baru, semua file yang terdaftar di
`data/manifest.txt` dipasang ulang dari commit tersebut — hanya file yang
berubah yang ditulis, dan service terkait (ws-stunnel, ws-dropbear, ws-ovpn,
autosc-api) di-restart hanya bila file-nya berubah.

Kelola lewat `menu` → `14` atau perintah `menu-update`:

```
[01] CHECK UPDATE        [06] SET BRANCH
[02] UPDATE NOW          [07] UPDATE LOG
[03] AUTO UPDATE ON/OFF  [08] ROLLBACK
[04] SET INTERVAL        [09] GITHUB TOKEN
[05] AUTO RESTART ON/OFF [10] SET REPO
```

CLI: `katsu-update check|apply|enable|disable|interval <menit>|branch <nama>|repo <user/repo>|rollback|status|log`.
Konfigurasi update ada di `/etc/katsutun/update.conf`, sumber repo di
`/etc/katsutun/repo.conf`, log di `/etc/katsutun/update.log`.

Setelah `rollback`, auto update melewati commit yang dibatalkan dan jalan lagi
pada commit berikutnya. Untuk berhenti total, pakai `katsu-update disable`.

> Menambah file baru ke script? Daftarkan di `data/manifest.txt`
> (`<path repo> <path install> <mode> [service]`) supaya ikut terpasang otomatis.

## REST API & Dokumentasi

Sejak v1.2.0 seluruh fitur panel juga tersedia lewat REST API. API dan situs
dokumentasinya dipasang otomatis saat instalasi, memakai domain yang sama
dengan yang Anda masukkan di awal install.

| | URL |
|---|---|
| Dokumentasi interaktif | `https://DOMAIN-ANDA/docs/` |
| Base URL API | `https://DOMAIN-ANDA/api` |
| Spesifikasi OpenAPI | `https://DOMAIN-ANDA/api/openapi.json` |
| Health check (tanpa key) | `https://DOMAIN-ANDA/api/health` |

API key pertama ditampilkan di akhir proses instalasi dan disimpan di
`/etc/autosc-api/first-key.txt`.

### Menu API

Kelola API key lewat `menu` → `13`, atau langsung dengan perintah `menu-api`:

```
[01] GENERATE API KEY     [05] RESTART API
[02] LIST API KEY         [06] TEST API
[03] REVOKE API KEY       [07] API INFO
[04] DELETE API KEY
```

Key disimpan sebagai hash SHA-256 di `/etc/autosc-api/keys.json`; nilai
mentahnya hanya ditampilkan satu kali saat dibuat.

### Endpoint

Autentikasi memakai header `X-API-Key: <key>` atau `Authorization: Bearer <key>`.

| Method | Path | Keterangan |
|---|---|---|
| `GET` | `/system/info` | Info VPS, jumlah akun, status service |
| `GET` | `/system/services` | Status seluruh service |
| `POST` | `/system/services/restart` | Restart service |
| `GET` | `/{protokol}` | Daftar akun |
| `POST` | `/{protokol}` | Buat akun |
| `DELETE` | `/{protokol}/{username}` | Hapus akun |
| `POST` | `/{protokol}/{username}/renew` | Perpanjang akun |
| `GET` | `/ssh/online` | User SSH yang sedang online |
| `GET` `POST` | `/keys` | Daftar / buat API key |
| `POST` | `/keys/{id}/revoke` | Cabut API key |
| `DELETE` | `/keys/{id}` | Hapus API key |

`{protokol}` = `ssh`, `vmess`, `vless`, `trojan`, atau `ss`.

Contoh membuat akun VMess 30 hari:

```bash
curl -X POST https://DOMAIN-ANDA/api/vmess \
  -H "X-API-Key: KEY_ANDA" \
  -H "Content-Type: application/json" \
  -d '{"username":"budi","expired":30}'
```

Response berisi link `vmess://` siap impor untuk WS TLS, WS non-TLS dan gRPC.

Akun yang dibuat lewat API memakai file dan format yang sama persis dengan menu
interaktif, sehingga keduanya bisa dipakai bergantian.

### Catatan keamanan

Service API hanya mendengarkan di `127.0.0.1:8081`; akses publik selalu melewati
nginx pada domain Anda sehingga terlindungi TLS. Cabut key yang bocor dengan
`menu-api` → `03`.

## Backup terenkripsi

Backup mencakup konfigurasi dan database akun yang sensitif. Sebelum memakai
backup, jalankan `rclone config`, lalu buka `menu-backup` → **Backup Settings**
untuk mengatur remote, email penerima, dan password enkripsi. Arsip diunggah
dalam format `.zip.enc` menggunakan AES-256-CBC dengan PBKDF2; password itu
diperlukan kembali saat restore. Kredensial penyimpanan dan SMTP hanya disimpan
di `/etc/katsutun/backup.conf` (mode `600`), tidak pernah di repository.

Backup harian aktif setelah `menu-backup` → **Auto backup** dinyalakan. Restore
memeriksa arsip dulu, lalu menyimpan data lama di `/root/pre-restore-<waktu>`.


## Port SSH tambahan dan limit IP

`katsu-fix-ssh` (`data/fix-ssh.sh`) memasang port berikut. Aman dijalankan
berulang kali; bagian yang ditolak service-nya dikembalikan seperti semula.

| Port | Dilayani oleh | Keterangan |
|---|---|---|
| 444 | OpenSSH | `Port` tambahan di `sshd_config`; port lama tetap terbuka. Bila VPS mematikan login password, `Match LocalPort 444` mengizinkannya khusus akun SSH, bukan root/sudo |
| 90 | Dropbear | `DROPBEAR_EXTRA_ARGS` |
| 8443 | nginx | Sama persis dengan 443, termasuk Xray |
| 8880 | `ws-any.service` | `ws-dropbear` tanpa nginx: menerima payload apa pun |
| 2083 | stunnel `[ws-any]` | 8880 dengan TLS, meneruskan IP client lewat PROXY protocol |
| 9080 | `ohp-ssh.service` | OHP ke Dropbear 109 lewat squid |

nginx menolak permintaan dengan dua baris `Host` (400), karena itu payload
ENHANCED hanya bisa dipakai di 8880, 2083, 2095, dan 9080.

Limit IP disimpan di `/etc/xray/ssh-limit.txt` (ikut backup) dan diperiksa oleh
`katsu-limit watch` dari cron setiap 15 detik selama ada akun yang dibatasi:

- Login dicocokkan dari `/var/log/auth.log` dengan koneksi yang masih hidup (`ss`).
  Unit Dropbear di Debian 12 / Ubuntu 24.04 hanya mencatat ke journal (`-E`), jadi
  `katsu-fix-ssh` menggantinya lewat `dropbear.service.d/katsu-log.conf`.
- Di balik WebSocket, SSH hanya melihat `127.0.0.1`. Proxy mencatat IP aslinya
  di `/run/katsutun-ws/<port proxy>/<port tujuan>-<port asal>`.
- Jalur 222, 777, 2096, SlowDNS, dan OHP tidak punya catatan IP, jadi setiap koneksi
  dihitung satu IP. Pada 2096, client bisa memalsukan IP lewat header `X-Real-IP`.
- Koneksi yang diam lebih dari 45 detik tidak dihitung, dan IP baru diberi waktu
  60 detik, supaya HP yang berganti jaringan tidak terkunci dari akunnya sendiri.
- OpenVPN dan akun Xray tidak dibatasi.

CLI: `katsu-limit set <user> <n>|get <user>|list`.

## SlowDNS (SSH over DNS)

SlowDNS memakai `dnstt-server`: client menyambung lewat DNS (UDP 53), tunnel
diteruskan ke OpenSSH `127.0.0.1:22`. Karena ujungnya SSH yang sama, **satu akun
SSH langsung berlaku untuk SSH dan SlowDNS** — tidak ada akun kedua.

Aktifkan dari `menu` → `01 SSH & OpenVPN` → `08 SlowDNS`:

```
[01] Install / repair                      [05] Show client config
[02] Set nameserver                        [06] Check delegation
[03] Start service                         [07] View log
[04] Stop service                          [08] Restart service
                                             [09] Remove
```

Langkah pasang:

1. **Delegasi NS** di panel domain Anda — buat NS record
   `slow.domainanda.com` → `A` ke IP VPS, lalu delegasikan ke nameserver itu
   sendiri (`slow.domainanda.com NS slow.domainanda.com`). Port **UDP 53** harus
   terbuka.
2. `menu-slowdns` → **02 Set nameserver** → isi `slow.domainanda.com`.
3. **06 Check delegation** untuk memastikan NS sudah menjawab.

Detail teknis:

| Bagian | Nilai |
|---|---|
| Binary | `/usr/local/bin/dnstt-server` (`dnstt.network` build; `SLOWDNS_BIN_URL` untuk override) |
| Keypair | `/etc/slowdns/server.key` + `server.pub` (`-gen-key`, private key mode `600`) |
| Config | `/etc/slowdns/config` (NS, port, upstream, MTU) |
| Service | `slowdns.service` (`Restart=always`) |
| Port | dnstt listen UDP `5300`; `iptables` PREROUTING me-redirect UDP `53` → `5300` |

Setelah aktif, layar akun SSH otomatis menampilkan blok **SLOWDNS** berisi
Server, Nameserver, Port `22`, dan Public key (lewat `ui_copy`, tidak terpotong).
Isi itu ke aplikasi SlowDNS/HTTP Custom dengan username & password akun SSH.

Perintah CLI: `menu-slowdns`, `menu-slowdns install|ns <domain>|start|stop|restart|status|client|check|log|uninstall`.

> SlowDNS **bukan** untuk game: latency tunneling DNS terlalu tinggi. Untuk game
> pakai SSH-WS + UDPGW atau OpenVPN UDP (lihat bagian berikut).
> Tes offline: `bash tests/test-slowdns.sh`.

## Diagnosa game (Mobile Legends, PUBG, Free Fire, dll)

Script ini menyediakan jalur **TCP** (SSH-WS, SSH-SSL, VMess/VLESS/Trojan,
OpenVPN-TCP) dan satu jalur **UDP**: `badvpn-udpgw` di `127.0.0.1:7100-7300`
(UDP-over-TCP) plus OpenVPN UDP `2200`. Game seluler hampir selalu memakai UDP
untuk match/ping, jadi kalau UDPGW mati atau tidak diset di client, game bisa
login tapi akan macet di loading atau "reconnecting".

Periksa VPS dengan diagnostik read-only (tidak mengubah apa pun):

```
menu            -> 11 Server settings -> 11 Game check
katsu-gamecheck              # diagnosa saja (read-only)
katsu-gamecheck --fix        # perbaiki otomatis (minta konfirmasi)
katsu-gamecheck --fix --yes  # perbaiki tanpa konfirmasi
katsu-gamecheck --fix --verbose  # perbaiki + tampilkan semua detail
katsu-gamecheck --plain      # tanpa warna (cocok untuk log)
```

Yang diperiksa: status layanan inti, port UDPGW yang benar-benar hidup
(dibandingkan dengan isi `rc.local` supaya kelihatan mana yang mati setelah
reboot), idle timeout `ws-stunnel`/`ws-dropbear` dan `proxy_read_timeout` nginx,
aturan `squid` (`http_access deny all` bawaan template membuat client luar dapat
403), `ip_forward` + `MASQUERADE` OpenVPN, MTU `tun0`, IP yang diblokir
`fail2ban`/DDos Deflate, throttle `wondershaper`, cron reboot otomatis, status
BBR, dan kesehatan DNS.

Exit code `1` berarti ada temuan `FAIL` yang perlu diperbaiki lebih dulu.
Setiap file yang diubah `--fix` disimpan dulu ke `<file>.gamecheck.bak`.

`--fix` menangani: `proxy_read_timeout 3600s` + `proxy_buffering off` pada blok
SSH-WS nginx (default 60 detik memutus game saat loading), unit systemd
`badvpn-udpgw@` auto-restart untuk 7100-7300 menggantikan `screen` di
`rc.local`, idle timeout `ws-stunnel`/`ws-dropbear`/`ws-ovpn` dari ~3 menit ke
15 menit, config squid panel (bukan template `deny all`), `jail.local` fail2ban
dengan `ignoreip` + ban 1 jam, `tun-mtu 1400` + `mssfix 1360` (+`data-ciphers`
saat OpenVPN 2.6) untuk `tun0`, `ip_forward=1` persisten, dan MSS clamp-to-PMTU.
Semua langkah idempoten — aman dijalankan berkali-kali. Dalam mode `--fix`
hanya baris perubahan dan sisa masalah yang dicetak, lalu dirangkum di bagian
"Sisa temuan"; pakai `--verbose` untuk laporan lengkap.

Kalau unit `openvpn-server@*` berstatus `activating`, penyebab aslinya
ditampilkan dari `journalctl` beserta terjemahannya (mis. `comp-lzo` ditolak
OpenVPN 2.6, `/dev/net/tun` tidak ada di OpenVZ/LXC, port bentrok, plugin PAM
hilang, atau file sertifikat hilang). Kalau jurnalnya kosong, `--fix` memvalidasi
config langsung (`openvpn --test-crypto`) sehingga sebab yang sebenarnya tetap
kelihatan.

Kalau unit OpenVPN berhenti dengan `Options error ... :24: verb`, itu tanda conf
sudah tertambal MTU saat file belum diakhiri newline (`verb 3` + `tun-mtu 1400`
menjadi satu baris). `--fix` merapikannya: newline akhir dipastikan, opsi yang
menempel dipisah ke baris sendiri, dan opsi MTU ganda dibuang.

`--fix` juga memperbaiki OpenVPN yang mati: `comp-lzo` yang ditolak versi
OpenVPN dimatikan di server **dan** di semua client `.ovpn` (`/etc/openvpn/`,
`/home/vps/public_html/`) — client perlu unduh ulang config — path
`openvpn-plugin-auth-pam.so` yang salah dibetulkan mengikuti lokasi paket, dan
pada VPS berpaket OpenVPN 2.4 (template `openvpn@`) config
`/etc/openvpn/server/*.conf` disymlink ke `/etc/openvpn/<nama>.conf`.

Kartu **SERVER STATUS** membaca OpenVPN dari unit yang benar-benar ada
(`openvpn-server@` di 2.5+, `openvpn@` di 2.4) dan dari port `1194`/`2200` yang
listen, jadi label ONLINE/OFFLINE-nya sesuai kenyataan, bukan tebakan.

Tes offline: `bash tests/test-game-check.sh` (skenario rusak, sehat, `--fix`,
OpenVPN `activating`, OVPN mati karena `comp-lzo` + plugin PAM, dan OpenVPN 2.4).

### Setelan client yang benar untuk game

| Mode | Setelan |
|---|---|
| SSH-WS | port `80`/`443`, path `/`, **UDPGW `7300`** |
| SSH-SSL-WS | port `2096`/`443`, **UDPGW `7300`** |
| OpenVPN | `client-udp-2200.ovpn` (UDP native, paling stabil untuk game) |
| SlowDNS | **jangan** untuk game: latency DNS tunneling terlalu tinggi — khusus SSH |

Catatan: `data/squid.conf` mengikuti standar keamanan autoscript SSH/VPN dengan
membatasi akses proxy `3128` **hanya ke alamat IP VPS sendiri** (`acl to_vps` /
`acl SSH`) pada port tunnel resmi (SSH, Dropbear, Stunnel, WS, OpenVPN) dan
menolak seluruh tujuan internet luar (`http_access deny all`). Dengan begitu,
client HTTP Injector/OHP tetap berfungsi tanpa membuka celah *open proxy* yang
dapat menyedot bandwidth oleh bot eksternal.

## Tes

- Offline: `bash tests/*.sh` satu per satu dan `python3 tests/*.py`; jalan otomatis di
  setiap pull request.
- **VPS test** (GitHub Actions): memasang `setup.sh` di Ubuntu 22.04 dan 24.04 kosong lalu
  memakainya. Jalankan manual dari tab Actions → VPS test → Run workflow.
