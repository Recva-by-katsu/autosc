#!/bin/bash
# Backup terenkripsi ke remote rclone. Dijalankan dari menu-backup atau cron,
# jadi tidak boleh bergantung pada terminal maupun direktori kerja.
set -euo pipefail

BACKUP_CONF="${KATSU_CONF_DIR:-/etc/katsutun}/backup.conf"
BACKUP_LOCK="${KATSU_BACKUP_LOCK:-/run/katsu-backup.lock}"
# Test hook: prefix every source path (e.g. KATSU_ROOT=/tmp/fake)
ROOT="${KATSU_ROOT:-}"

if [ ! -r "$BACKUP_CONF" ]; then
    echo "Konfigurasi backup belum tersedia. Jalankan backup_setting terlebih dahulu."
    exit 1
fi
# shellcheck disable=SC1090
. "$BACKUP_CONF"
if [ -z "${RCLONE_REMOTE:-}" ] || [ -z "${BACKUP_EMAIL:-}" ] || [ -z "${BACKUP_ENCRYPTION_PASSWORD:-}" ]; then
    echo "Isi RCLONE_REMOTE, BACKUP_EMAIL, dan BACKUP_ENCRYPTION_PASSWORD di $BACKUP_CONF terlebih dahulu."
    exit 1
fi

# VPS lama punya dua jadwal pada menit yang sama (/etc/crontab dan cron.d).
exec 9>"$BACKUP_LOCK"
if ! flock -n 9; then
    echo "Backup lain sedang berjalan."
    exit 0
fi

umask 077
export BACKUP_ENCRYPTION_PASSWORD
IP=$(wget -qO- -T 10 -t 2 ipinfo.io/ip 2>/dev/null || true)
[[ "$IP" =~ ^[0-9A-Fa-f.:]+$ ]] || IP=$(cat "$ROOT/etc/myipvps" 2>/dev/null || hostname)
date=$(date +"%Y-%m-%d")
echo "Mohon Menunggu , Proses Backup sedang berlangsung !!"

work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
mkdir "$work/backup"
for f in passwd group shadow gshadow crontab; do
    cp "$ROOT/etc/$f" "$work/backup/"
done
cp -r "$ROOT/etc/xray" "$work/backup/xray"
if [ -d "$ROOT/home/vps/public_html" ]; then
    cp -r "$ROOT/home/vps/public_html" "$work/backup/public_html"
fi
if [ -d "$ROOT/var/lib/alexxa-pro" ]; then
    cp -r "$ROOT/var/lib/alexxa-pro" "$work/backup/alexxa-pro"
fi

cd "$work"
archive="$IP-$date.zip"
encrypted_archive="$archive.enc"
zip -qr "$archive" backup
openssl enc -aes-256-cbc -salt -pbkdf2 -iter 200000 \
  -in "$archive" -out "$encrypted_archive" -pass env:BACKUP_ENCRYPTION_PASSWORD
rm -f "$archive"
rclone copy "$work/$encrypted_archive" "$RCLONE_REMOTE:backup/"

# Arsip sudah aman di remote; link dan email hanya pemberitahuan.
link=$(rclone link "$RCLONE_REMOTE:backup/$encrypted_archive" 2>/dev/null || true)
id=$(sed -n 's/^https.*[?&]id=\([^&]*\).*/\1/p' <<< "$link")
if [ -n "$id" ]; then
    link="https://drive.google.com/u/4/uc?id=${id}&export=download"
fi
detail="
Detail Backup 
==================================
IP VPS        : $IP
Link Backup   : ${link:-tidak tersedia, lihat $RCLONE_REMOTE:backup/$encrypted_archive}
Tanggal       : $date
==================================
"
echo "$detail" | mail -s "Backup Data" "$BACKUP_EMAIL" \
    || echo "[WARN] Backup tersimpan, tetapi email ke $BACKUP_EMAIL gagal dikirim."
if [ -t 1 ]; then clear || true; fi
echo "$detail"
echo "BACKUP BERHASIL SILAHKAN SALIN LINK DIATAS"
