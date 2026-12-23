# KatsuTun Premium

Ubah VPS kosong menjadi server **SSH, VMess, VLESS, Trojan, Shadowsocks, dan
OpenVPN** dengan satu perintah. Semua dikelola lewat menu, tanpa perlu bisa
coding. Gratis dan open source.

**Isi panduan:** [Persiapan](#1-persiapan) ·
[Pasang](#2-pasang) ·
[Buat akun](#3-buat-akun-pertama) ·
[Isi di HTTP Custom](#4-isi-di-aplikasi-hp) ·
[Daftar port](#daftar-port) ·
[Limit IP](#limit-ip) ·
[Update](#update) ·
[Backup](#backup) ·
[Kalau ada masalah](#kalau-ada-masalah)

---

## 1. Persiapan

| Yang dibutuhkan | Keterangan |
|---|---|
| **VPS baru dan kosong** | Pilih **Ubuntu 22.04**. Ubuntu 20.04/24.04 dan Debian 10/11/12 juga didukung |
| **Domain** | Misalnya `vpn.domainanda.com` |
| **Aplikasi SSH** | Termius atau JuiceSSH di HP, PuTTY di Windows |

**Arahkan domain ke VPS** di tempat Anda mengatur DNS:

| Type | Name | Isi |
|---|---|---|
| `A` | `vpn` | alamat IP VPS Anda |

> Pakai Cloudflare? Klik awan oranye sampai menjadi **abu-abu (DNS only)**
> sebelum memasang.

## 2. Pasang

Login ke VPS sebagai `root`, lalu tempel perintah berikut satu per satu.

**a. Siapkan layar yang tetap jalan walau koneksi Anda putus**
```
apt update && apt install -y screen wget curl && screen -S install
```

**b. Mulai pemasangan**
```
wget -O setup.sh https://raw.githubusercontent.com/Recva-by-katsu/autosc/main/setup.sh && chmod +x setup.sh && ./setup.sh
```

**c.** Saat muncul `Input your domain :`, ketik domain Anda lalu tekan Enter.

**d.** Tunggu sampai selesai. Biasanya 10–20 menit, lalu VPS **restart sendiri**.

> Koneksi terputus di tengah jalan? Login lagi, lalu ketik `screen -r install`.

## 3. Buat akun pertama

1. Login ke VPS, lalu ketik:
   ```
   menu
   ```
2. Pilih **01** (SSH & OpenVPN), lalu **01** (Add account).
3. Isi username, password, masa aktif (hari), dan limit IP (`0` = bebas).

Rincian akun langsung muncul dan siap disalin ke pelanggan. Untuk mencoba dulu,
pilih **02** (Trial account), akun gratis 1 hari.

Akun VMess, VLESS, Trojan, dan Shadowsocks dibuat dari menunya masing-masing
di `menu`.

## 4. Isi di aplikasi HP

Contoh untuk **HTTP Custom**. Ganti dengan domain, username, dan password Anda.

| Mode | Isi kolom SSH |
|---|---|
| SSH WS | `vpn.domainanda.com:80@username:password` |
| SSH SSL + WS | `vpn.domainanda.com:443@username:password` |

**Payload biasa**, untuk port 80, 8080, 443, dan 8443:
```
GET / HTTP/1.1[crlf]Host: vpn.domainanda.com[crlf]Connection: Upgrade[crlf]User-Agent: [ua][crlf]Upgrade: websocket[crlf][crlf]
```

**Payload Enhanced**, untuk port 8880, 2083, dan 2095:
```
PATCH / HTTP/1.1[crlf]Host: [host][crlf]Host: vpn.domainanda.com[crlf]Connection: Upgrade[crlf]User-Agent: [ua][crlf]Upgrade: websocket[crlf][crlf]
```

> **Untuk main game**, isi juga UDPGW dengan port `7300`.

## Daftar port

| Layanan | Port |
|---|---|
| SSH WS tanpa TLS | 80, 8080 |
| SSH WS dengan TLS | 443, 8443 |
| SSH WS semua payload | 8880, 2095, dan 2083 (TLS) |
| OpenSSH | 444, dan 22 bila VPS mengizinkan login password |
| Dropbear | 143, 109, 90 |
| SSL langsung tanpa payload | 222, 777 |
| OHP + SSH | 9080 |
| OHP + OpenVPN | 8787 |
| Squid proxy | 3128 |
| OpenVPN | TCP 1194, UDP 2200 |
| UDPGW (untuk game) | 7100–7900 |
| SlowDNS | 53, 5300 (pasang dulu dari menu) |
| VMess, VLESS, Trojan, Shadowsocks | 443, 8443 (TLS) dan 80, 8080 |

**Belum didukung:** UDP Custom.

## Limit IP

Batasi berapa IP yang boleh memakai satu akun SSH bersamaan, supaya akun tidak
dibagi-bagi.

- **Akun baru:** isi saat membuat akun.
- **Akun lama:** `menu` → **01** → **09**. Di sana juga terlihat IP yang sedang aktif.

Kalau batas terlewati, **IP yang paling baru diputus** dalam 1–2 menit. IP yang
lebih dulu masuk tetap tersambung.

Yang perlu diketahui:
- Beberapa HP di satu WiFi dihitung **satu IP**.
- Lewat SSL langsung, OHP, dan SlowDNS, setiap koneksi dihitung satu IP.
- OpenVPN dan akun Xray (VMess, VLESS, Trojan, Shadowsocks) belum dibatasi.

## Update

VPS mengecek versi baru setiap 5 menit dan memasangnya sendiri. Untuk mengatur
atau mematikannya, buka `menu` → **14**.

**Sudah memasang sebelum versi 1.5.0?** Jalankan sekali untuk membuka port baru:
```
katsu-update apply
katsu-fix-ssh
```
Koneksi SSL bisa terputus sebentar saat perintah ini berjalan.

## Backup

Buka `menu-backup`, atur tempat penyimpanan dan password lewat **Backup
Settings**, lalu nyalakan **Auto backup**. **Simpan password itu baik-baik:**
tanpa password, backup tidak bisa dipulihkan.

## Kalau ada masalah

| Masalah | Yang harus dilakukan |
|---|---|
| Akun tidak bisa connect | Ketik `restart`, tunggu selesai, lalu coba lagi |
| Port ada yang mati | Ketik `katsu-fix-ssh`. Port yang aktif dan mati langsung ditampilkan |
| Payload Enhanced ditolak | Pakai port 8880 atau 2083, bukan 80 atau 443 |
| Game macet di loading | Isi UDPGW `7300` di aplikasi, lalu jalankan `katsu-gamecheck --fix` |
| Bermasalah setelah update | Ketik `katsu-update rollback` |
| Sertifikat domain gagal | Pastikan domain mengarah ke IP VPS dan awan Cloudflare abu-abu |
| Pemasangan sangat lambat di RumahWeb/FCCDCI | [Ganti ke server lokal](#ganti-ke-server-lokal), lalu pasang lagi |

Masih bingung? Kirim tangkapan layar hasil perintah ini ke pengelola:
```
katsu-fix-ssh; systemctl is-active xray nginx dropbear stunnel4 ws-stunnel
```

### Ganti ke server lokal

```
wget https://raw.githubusercontent.com/Recva-by-katsu/autosc/main/data/RepoLocal.sh && bash RepoLocal.sh && rm RepoLocal.sh && apt update
```

## Untuk pengembang

- **REST API:** dokumentasinya terpasang di `https://DOMAIN-ANDA/docs/`. Key dibuat dari `menu` → **13**.
- **Cara kerja, fork, SlowDNS, dan tes:** [docs/TEKNIS.md](docs/TEKNIS.md)

---

© KatsuTun Premium
