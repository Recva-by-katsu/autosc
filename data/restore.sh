#!/bin/bash
# Pulihkan arsip dari `backup`. Arsip diperiksa lengkap sebelum satu file sistem
# pun ditimpa, dan keadaan sebelum restore disimpan supaya bisa dikembalikan.
set -euo pipefail

# Test hook: prefix every install path (e.g. KATSU_ROOT=/tmp/fake)
ROOT="${KATSU_ROOT:-}"

if [ -t 1 ]; then clear || true; fi
echo "This Feature Can Only Be Used According To Vps Data With This Autoscript"
echo "Please input link to your vps data backup file."
echo "You can check it on your email if you run backup data vps before."
read -rp "Link File: " -e url
read -rsp "Password enkripsi backup: " backup_password
echo
if [ -z "$backup_password" ]; then
    echo "Password enkripsi wajib diisi."
    exit 1
fi
umask 077
export backup_password
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT

fail() { echo "[ERROR] $*"; echo "Tidak ada file sistem yang diubah."; exit 1; }

wget -O "$work/backup.zip.enc" "$url" || fail "Gagal mengunduh backup."
openssl enc -d -aes-256-cbc -pbkdf2 -iter 200000 \
  -in "$work/backup.zip.enc" -out "$work/backup.zip" -pass env:backup_password \
  || fail "Dekripsi gagal: password salah atau file bukan arsip backup."
unzip -q "$work/backup.zip" -d "$work" || fail "Arsip backup rusak."
src="$work/backup"

for f in passwd group shadow gshadow crontab xray/config.json; do
    [ -s "$src/$f" ] || fail "Backup tidak lengkap: $f tidak ada."
done
for f in passwd shadow; do
    grep -q '^root:' "$src/$f" || fail "Backup tidak valid: tidak ada root di $f."
done

echo "Start Restore"
saved="$ROOT/root/pre-restore-$(date +%Y%m%d-%H%M%S)"
mkdir -p "$saved"
for f in passwd group shadow gshadow crontab; do
    cp -p "$ROOT/etc/$f" "$saved/"
done
if [ -d "$ROOT/etc/xray" ]; then cp -rp "$ROOT/etc/xray" "$saved/xray"; fi
echo "Data sebelum restore disimpan di $saved"

# cp ke file yang sudah ada mempertahankan pemilik dan mode aslinya.
umask 022
mkdir -p "$ROOT/etc/xray" "$ROOT/home/vps/public_html" "$ROOT/var/lib"
cp -r "$src/xray/." "$ROOT/etc/xray/"
# Service xray dan nginx harus bisa membaca file ini (lihat ins-xray.sh).
for f in config.json xray.crt xray.key; do
    [ -f "$ROOT/etc/xray/$f" ] || continue
    chown root:www-data "$ROOT/etc/xray/$f"
    chmod 640 "$ROOT/etc/xray/$f"
done
if [ -f "$ROOT/etc/xray/xray.crt" ]; then chmod 644 "$ROOT/etc/xray/xray.crt"; fi
if [ -d "$src/public_html" ]; then
    chmod -R u=rwX,go=rX "$src/public_html"
    cp -r "$src/public_html/." "$ROOT/home/vps/public_html/"
fi
if [ -d "$src/alexxa-pro" ]; then cp -r "$src/alexxa-pro" "$ROOT/var/lib/"; fi
for f in passwd group shadow gshadow crontab; do
    cp "$src/$f" "$ROOT/etc/$f"
done
systemctl reset-failed xray >/dev/null 2>&1
systemctl restart xray >/dev/null 2>&1 || echo "[WARN] Xray gagal restart. Cek: journalctl -u xray"
[ ! -x /usr/bin/katsu-limit ] || /usr/bin/katsu-limit cron   # limit IP ikut dipulihkan
echo "Done"
