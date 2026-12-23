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
(set +eu; last=; while sleep 0.3; do
    now=$(ss -Htanpe 'sport = :443 or dport = :443' | grep -v 'LISTEN.*"nginx"' | grep -E ':443 +[^ ]+:' | awk '$4 ~ /:443$/ {print $1,$4,$5,$6,$7,$8}' | sort -u | head -n 8)
    [ "$now" = "$last" ] || { printf '%s [%s]\n' "$(date +%T)" "$now"; last=$now; }
done) > /tmp/port443 2>&1 &
watcher=$!
echo "vps.autosc.invalid" | bash /root/setup.sh > /root/ci-install.log 2>&1 || {
    echo "setup.sh gagal"; tail -n 100 /root/ci-install.log; exit 1; }
kill $watcher 2>/dev/null || true
{ journalctl -u nginx --no-pager -o short-iso | grep -E 'Started|Stopp|still could' | cut -c12-19,33- | tail -n 20
  echo '-- 443:'; tail -n 40 /tmp/port443
  echo '-- state:'; date +%T; uname -r; sysctl net.ipv4.ip_local_port_range net.ipv4.tcp_tw_reuse
  ss -tanpe 'sport = :443'; grep -i ':01BB ' /proc/net/tcp | head; ls -d /proc/[0-9]*/ns/net | xargs -n1 readlink | sort | uniq -c
  if ! systemctl is-active nginx; then
      lsof -nP -i :443
      for flags in "0 0" "1 0" "1 1"; do python3 -c "
import socket,sys
s=socket.socket(); s.setsockopt(1,socket.SO_REUSEADDR,int(sys.argv[1])); s.setsockopt(1,socket.SO_REUSEPORT,int(sys.argv[2]))
for a in ('0.0.0.0','127.0.0.1'):
    try: s.bind((a,443)); print(sys.argv,a,'ok'); break
    except OSError as e: print(sys.argv,a,e)" $flags; done
      lsof -nP 2>/dev/null | grep -i 'identify protocol' | head -n 5; ss -xlp | head -n 0; systemctl list-sockets --no-pager | grep 443
  fi
  ps -eo pid,ppid,lstart,args | grep -iE 'nginx|acme|socat|openssl' | grep -v grep
  iptables-save -t nat | grep -E '443|REDIRECT|DNAT'
} > /tmp/nginx-443 2>&1 || true
echo "::warning title=Pemakai port 443::$(sed 's/%/%25/g; s/\r//g; s/$/%0A/' /tmp/nginx-443 | tr -d '\n')"
echo "Installer selesai dalam $(( (SECONDS - start) / 60 )) menit"
# Kesalahan yang tidak menghentikan installer: tampilkan di log dan halaman PR.
grep -aE 'ERROR|E: |command not found|No such file|Failed to|[Uu]nable to|cannot ' /root/ci-install.log |
    sort | uniq -c | sort -rn | head -n 60 > /tmp/install-errors || true
cat /tmp/install-errors
[ ! -s /tmp/install-errors ] || echo "::warning title=Kesalahan saat instalasi::$(sed 's/%/%25/g; s/\r//g; s/$/%0A/' /tmp/install-errors | tr -d '\n')"
