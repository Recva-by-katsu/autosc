#!/bin/bash
# Jalankan setup.sh tanpa ditunggui. HANYA untuk VM sekali pakai (CI): installer
# mengganti konfigurasi SSH, PAM, nginx, dan iptables mesin ini.
# Pemakaian: install.sh <commit sha>
set -euo pipefail
[ "${GITHUB_ACTIONS:-}" = true ] || [ "${SUDO_USER:-}" = runner ] || { echo "Hanya untuk runner CI."; exit 1; }
sha=$1
here=$(cd "$(dirname "$0")/../.." && pwd)

export HOME=/root TERM=xterm DEBIAN_FRONTEND=noninteractive NEEDRESTART_MODE=a
export GH_BRANCH="$sha"
# katsu-update menanyakan commit terbaru ke API GitHub; jawab dengan commit yang
# sedang diuji supaya tidak kena rate limit IP bersama milik runner.
export KATSU_GH_API=file:///tmp/gh-api
mkdir -p "/tmp/gh-api/repos/Recva-by-katsu/autosc/commits"
printf %s "$sha" > "/tmp/gh-api/repos/Recva-by-katsu/autosc/commits/$sha"

cd /root
sed 's/^reboot$/echo "reboot dilewati di CI"/' "$here/setup.sh" > /root/setup.sh
# TLD .invalid tidak pernah ada, jadi installer memakai sertifikat self-signed.
start=$SECONDS
report() { echo "::error title=$1::$(tail -n 40 "$2" | tr -d '\r' | sed 's/%/%25/g; s/$/%0A/' | tr -d '\n')"; }
# Biasanya selesai dalam 8 menit. Bila macet, catat perintah yang sedang ditunggu.
(sleep 1200; ps -eo etimes,args --sort=etimes | grep -v '\]$' | head -n 40 > /tmp/stuck; report "Installer macet, proses terbaru" /tmp/stuck) &
watchdog=$!
echo "vps.autosc.invalid" | timeout 1260 bash /root/setup.sh > /root/ci-install.log 2>&1 || {
    report "setup.sh gagal atau macet" /root/ci-install.log; exit 1; }
kill $watchdog 2>/dev/null || true
# Sebagian runner GitHub punya proxy sendiri di 127.0.0.2:443, sehingga nginx
# tidak bisa memakai 0.0.0.0:443. Di VPS biasa ini tidak terjadi.
if ss -Hltnp 'sport = :443' | grep -qv nginx; then
    ss -Hltnp 'sport = :443'
    sed -i 's/listen 443 ssl/listen 127.0.0.1:443 ssl/' /etc/nginx/conf.d/xray.conf
    systemctl restart nginx
fi
echo "Installer selesai dalam $(( (SECONDS - start) / 60 )) menit"
# Kesalahan yang tidak menghentikan installer: tampilkan di log dan halaman PR.
grep -aE 'ERROR|E: |command not found|No such file|Failed to|[Uu]nable to|cannot ' /root/ci-install.log |
    sort | uniq -c | sort -rn | head -n 60 > /tmp/install-errors || true
cat /tmp/install-errors
[ ! -s /tmp/install-errors ] || echo "::warning title=Kesalahan saat instalasi::$(sed 's/%/%25/g; s/\r//g; s/$/%0A/' /tmp/install-errors | tr -d '\n')"
