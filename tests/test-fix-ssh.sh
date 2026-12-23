#!/bin/bash
# Port 444 dan login password: jalankan katsu-fix-ssh dengan sshd asli pada
# konfigurasi sementara; systemctl dan ss ditiru.
set -u
cd "$(dirname "$0")/.."
PATH=$PATH:/usr/sbin
fails=0
check() { if [ "$2" = "$3" ]; then echo "  ok   $1"; else echo "  FAIL $1: '$2' != '$3'"; fails=1; fi; }
command -v sshd >/dev/null && command -v ssh-keygen >/dev/null || { echo "  skip: sshd tidak terpasang"; exit 0; }

tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
real=$(command -v sshd)
ssh-keygen -q -t ed25519 -N '' -f "$tmp/key"
mkdir "$tmp/bin"
printf '#!/bin/bash\nexec %s -f %s "$@"\n' "$real" "$tmp/conf" > "$tmp/bin/sshd"
printf '#!/bin/bash\nexit 0\n' > "$tmp/bin/systemctl"
# Port terbuka = port yang tertulis di konfigurasi.
printf '#!/bin/bash\ngrep -ix "port ${2##*:}" %s\n' "$tmp/conf" > "$tmp/bin/ss"
chmod +x "$tmp/bin/"*
export PATH="$tmp/bin:$PATH"

{ sed '/^fix_dropbear$/,$d' data/fix-ssh.sh | sed "s#^SSHD_CONF=.*#SSHD_CONF=$tmp/conf#; s#mkdir -p /run/sshd; ##"
  echo 'add_ssh_port; add_ssh_password'; } > "$tmp/fix.sh"
[ -d /run/sshd ] || sudo -n mkdir -p /run/sshd 2>/dev/null
write() { printf '%s\n' "HostKey $tmp/key" "$@" > "$tmp/conf"; }
password() { sshd -T -C "user=$1,host=x,addr=9.9.9.9,laddr=1.1.1.1,lport=$2" | sed -n 's/^passwordauthentication //p'; }
ports() { sshd -T -C user=nobody,host=x,addr=9.9.9.9,laddr=1.1.1.1,lport=22 | sed -n 's/^port //p' | sort -n | xargs; }

echo "== VPS biasa"
write
check "tanpa peringatan" "$(bash "$tmp/fix.sh" 2>&1)" ""
check "22 tetap terbuka" "$(ports)" "22 444"
check "tanpa blok Match" "$(grep -c '^Match' "$tmp/conf")" 0

echo "== image cloud tanpa login password"
write "PasswordAuthentication no"
bash "$tmp/fix.sh"
check "akun SSH boleh di 444" "$(password nobody 444)" yes
check "akun SSH di 22 ikut pemilik" "$(password nobody 22)" no
check "root tetap memakai key" "$(password root 444)" no
before=$(cat "$tmp/conf")
bash "$tmp/fix.sh"
check "idempoten" "$(cat "$tmp/conf")" "$before"

echo "== port 444 hilang, blok Match masih ada"
sed -i '/^Port /d' "$tmp/conf"
bash "$tmp/fix.sh"
check "444 dibuka lagi" "$(ports)" "22 444"

echo "== konfigurasi rusak tidak disentuh"
write "Ngawur ya"
before=$(cat "$tmp/conf")
check "memberi peringatan" "$(bash "$tmp/fix.sh" 2>&1 | grep -c WARN)" 1
check "tidak berubah" "$(cat "$tmp/conf")" "$before"
exit $fails
