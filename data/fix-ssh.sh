#!/bin/bash
# Pastikan Dropbear dan Stunnel memakai port KatsuTun di semua versi paket.
# Dipakai installer dan menu `restart`; aman dijalankan berulang kali dan tidak
# menyentuh pengaturan yang sudah benar.
#
# Debian 12 / Ubuntu 24.04 memasang /etc/default/dropbear dengan semua baris
# dikomentari, sehingga Dropbear tetap di port 22, bentrok dengan OpenSSH, dan
# mati. Skrip init stunnel di sana juga menolak config tanpa baris `pid`.
DROPBEAR_CONF="${KATSU_DROPBEAR_CONF:-/etc/default/dropbear}"
STUNNEL_CONF="${KATSU_STUNNEL_CONF:-/etc/stunnel/stunnel.conf}"

port=$(sed -n 's/^DROPBEAR_PORT="\{0,1\}\([0-9]*\).*/\1/p' "$DROPBEAR_CONF" 2>/dev/null | tail -n 1)
if [ "${port:-22}" = 22 ]; then
    touch "$DROPBEAR_CONF"
    sed -i -E '/^#?(NO_START|DROPBEAR_PORT|DROPBEAR_EXTRA_ARGS|DROPBEAR_BANNER)=/d' "$DROPBEAR_CONF"
    cat >> "$DROPBEAR_CONF" <<'END'
NO_START=0
DROPBEAR_PORT=143
DROPBEAR_EXTRA_ARGS="-p 50000 -p 109 -p 110 -p 69 -b /etc/issue.net"
END
    systemctl reset-failed dropbear >/dev/null 2>&1
    systemctl restart dropbear || echo "[WARN] Dropbear gagal start. Cek: journalctl -u dropbear"
fi

if [ -s "$STUNNEL_CONF" ] && ! grep -Eq '^[[:space:]]*pid[[:space:]]*=' "$STUNNEL_CONF"; then
    sed -i '1i pid = /run/stunnel4.pid' "$STUNNEL_CONF"
    systemctl stop stunnel4 >/dev/null 2>&1
    # Tanpa pid, proses lama tidak dikenali systemd dan masih memegang port.
    pkill -x stunnel4 >/dev/null 2>&1 && sleep 1
    systemctl reset-failed stunnel4 >/dev/null 2>&1
    systemctl restart stunnel4 || echo "[WARN] Stunnel gagal start. Cek: journalctl -u stunnel4"
fi
exit 0
