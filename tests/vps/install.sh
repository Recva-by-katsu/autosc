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
# nginx pernah gagal start karena port 443 dipakai; catat siapa pemakainya.
(set +e; while sleep 0.3; do
    now=$(ss -Htanp 'sport = :443' | grep -v '"nginx"' | awk '{$2=$3="";print}' | sort -u)
    [ "$now" = "$last" ] || { [ -z "$now" ] || printf '%s %s\n' "$(date +%T)" "$now"; last=$now; }
done) > /tmp/port443 2>/dev/null &
watcher=$!
echo "vps.autosc.invalid" | bash /root/setup.sh > /root/ci-install.log 2>&1 || {
    echo "setup.sh gagal"; tail -n 100 /root/ci-install.log; exit 1; }
kill $watcher 2>/dev/null || true
{ journalctl -u nginx --no-pager -o short-iso | grep -E 'bind|Started|Failed' | tail -n 15; echo '-- 443:'; tail -n 25 /tmp/port443; } > /tmp/nginx-443 || true
echo "::warning title=Pemakai port 443::$(sed 's/%/%25/g; s/\r//g; s/$/%0A/' /tmp/nginx-443 | tr -d '\n')"
echo "Installer selesai dalam $(( (SECONDS - start) / 60 )) menit"
# Kesalahan yang tidak menghentikan installer: tampilkan di log dan halaman PR.
grep -aE 'ERROR|E: |command not found|No such file|Failed to|[Uu]nable to|cannot ' /root/ci-install.log |
    sort | uniq -c | sort -rn | head -n 60 > /tmp/install-errors || true
cat /tmp/install-errors
[ ! -s /tmp/install-errors ] || echo "::warning title=Kesalahan saat instalasi::$(sed 's/%/%25/g; s/\r//g; s/$/%0A/' /tmp/install-errors | tr -d '\n')"
