#!/bin/bash
# Pasang dan rapikan port SSH KatsuTun. Dipakai installer dan menu `restart`;
# aman dijalankan berulang kali. Setiap bagian dilewati bila sudah benar atau
# bila programnya belum terpasang, dan dibatalkan bila service menolaknya.
DROPBEAR_CONF="${KATSU_DROPBEAR_CONF:-/etc/default/dropbear}"
STUNNEL_CONF="${KATSU_STUNNEL_CONF:-/etc/stunnel/stunnel.conf}"
SSHD_CONF=/etc/ssh/sshd_config
NGINX_CONF=/etc/nginx/conf.d/xray.conf

listening() { ss -Hltn "sport = :$1" 2>/dev/null | grep -q .; }
# Pengaturan sshd yang berlaku di luar port 444. Tanpa -C, `sshd -T` gagal bila
# ada blok `Match LocalPort`; tanpa /run/sshd, gagal bila ssh.service berhenti.
sshd_config() { mkdir -p /run/sshd; sshd -T -C user=nobody,host=x,addr=127.0.0.1,laddr=127.0.0.1,lport=22 2>/dev/null; }
wait_port() { local _; for _ in 1 2 3 4 5 6 7 8 9 10; do listening "$1" && return 0; sleep 0.5; done; return 1; }
warn() { echo "[WARN] $*"; }

restart_service() {
    systemctl reset-failed "$1" >/dev/null 2>&1
    systemctl restart "$1" || warn "$1 gagal start. Cek: journalctl -u $1"
}

# Debian 12 / Ubuntu 24.04 memasang /etc/default/dropbear dengan semua baris
# dikomentari, sehingga Dropbear tetap di port 22, bentrok dengan OpenSSH, dan
# mati.
fix_dropbear() {
    local port
    port=$(sed -n 's/^DROPBEAR_PORT="\{0,1\}\([0-9]*\).*/\1/p' "$DROPBEAR_CONF" 2>/dev/null | tail -n 1)
    if [ "${port:-22}" = 22 ]; then
        touch "$DROPBEAR_CONF"
        sed -i -E '/^#?(NO_START|DROPBEAR_PORT|DROPBEAR_EXTRA_ARGS|DROPBEAR_BANNER)=/d' "$DROPBEAR_CONF"
        cat >> "$DROPBEAR_CONF" <<'END'
NO_START=0
DROPBEAR_PORT=143
DROPBEAR_EXTRA_ARGS="-p 50000 -p 109 -p 110 -p 69 -p 90 -b /etc/issue.net"
END
    elif grep -q '^DROPBEAR_EXTRA_ARGS=.*-p 109' "$DROPBEAR_CONF" \
        && ! grep -q '^DROPBEAR_EXTRA_ARGS=.*-p 90\b' "$DROPBEAR_CONF" && ! listening 90; then
        sed -i '/^DROPBEAR_EXTRA_ARGS=/s/-p 109/-p 109 -p 90/' "$DROPBEAR_CONF"
    else
        return
    fi
    restart_service dropbear
}

# Unit Dropbear di Debian 12 / Ubuntu 24.04 memakai -E, sehingga login hanya
# tercatat di journal. Limit IP, menu user online, dan fail2ban membaca
# auth.log. Koneksi yang sedang berjalan tidak terputus (KillMode=process).
fix_dropbear_log() {
    local unit=/lib/systemd/system/dropbear.service dropin=/etc/systemd/system/dropbear.service.d/katsu-log.conf
    [ ! -e "$dropin" ] && grep -q '^ExecStart=/usr/sbin/dropbear -EF ' "$unit" 2>/dev/null || return
    mkdir -p "${dropin%/*}"
    { echo '[Service]'; echo 'ExecStart='; sed -n 's/^\(ExecStart=.*dropbear\) -EF /\1 -F /p' "$unit"; } > "$dropin"
    systemctl daemon-reload
    restart_service dropbear
}

fix_stunnel() {
    local changed=0
    [ -s "$STUNNEL_CONF" ] || return
    # Skrip init stunnel di Ubuntu 24.04 menolak config tanpa baris `pid`.
    if ! grep -Eq '^[[:space:]]*pid[[:space:]]*=' "$STUNNEL_CONF"; then
        sed -i '1i pid = /run/stunnel4.pid' "$STUNNEL_CONF"
        changed=1
    fi
    # Port 2083 = 8880 dengan TLS. `protocol = proxy` meneruskan IP asli client.
    if systemctl is-active ws-any >/dev/null 2>&1 && ! grep -q '^\[ws-any\]' "$STUNNEL_CONF" && ! listening 2083; then
        printf '\n[ws-any]\naccept = 2083\nconnect = 127.0.0.1:8880\nprotocol = proxy\n' >> "$STUNNEL_CONF"
        changed=1
    fi
    [ $changed -eq 1 ] || return
    systemctl stop stunnel4 >/dev/null 2>&1
    # Tanpa pid, proses lama tidak dikenali systemd dan masih memegang port.
    pkill -x stunnel4 >/dev/null 2>&1 && sleep 1
    restart_service stunnel4
}

# Port 8880: WebSocket SSH tanpa nginx, jadi payload apa pun diterima, termasuk
# dua baris Host yang ditolak nginx di port 80/443.
add_ws_any() {
    [ -s /usr/local/bin/ws-dropbear ] && [ ! -e /etc/systemd/system/ws-any.service ] && ! listening 8880 || return
    cat > /etc/systemd/system/ws-any.service <<'END'
[Unit]
Description=SSH WebSocket untuk semua payload (port 8880) By KatsuTun Premium
After=network.target

[Service]
ExecStart=/usr/bin/python3 -O /usr/local/bin/ws-dropbear 8880
CapabilityBoundingSet=
NoNewPrivileges=true
Restart=always
RestartSec=2

[Install]
WantedBy=multi-user.target
END
    systemctl daemon-reload
    systemctl enable ws-any >/dev/null 2>&1
    restart_service ws-any
    wait_port 8880
}

add_ohp_ssh() {
    [ -s /usr/local/bin/ohp ] && [ ! -e /etc/systemd/system/ohp-ssh.service ] && ! listening 9080 || return
    cat > /etc/systemd/system/ohp-ssh.service <<'END'
[Unit]
Description=OHP untuk SSH (port 9080) By KatsuTun Premium
After=network.target squid.service

[Service]
ExecStart=/usr/local/bin/ohp -port 9080 -proxy 127.0.0.1:3128 -tunnel 127.0.0.1:109
Restart=always
RestartSec=3

[Install]
WantedBy=multi-user.target
END
    systemctl daemon-reload
    systemctl enable ohp-ssh >/dev/null 2>&1
    restart_service ohp-ssh
}

restart_sshd() {
    systemctl daemon-reload
    # Ubuntu 24.04: port dibuka ssh.socket, yang hanya bisa start bila
    # ssh.service berhenti. Sesi yang sedang login tidak terputus.
    if systemctl is-active ssh.socket >/dev/null 2>&1; then
        systemctl stop ssh.service 2>/dev/null
        systemctl restart ssh.socket
    fi
    systemctl restart ssh
}

# Port 444 tambahan. Port lama wajib tetap terbuka; kalau tidak, batalkan
# supaya pemilik VPS tidak terkunci di luar.
add_ssh_port() {
    local old line port ok=1
    [ -s "$SSHD_CONF" ] && ! listening 444 || return
    old=$(sshd_config | awk '$1 == "port" { print $2 }')
    [ -n "$old" ] || { warn "Pengaturan sshd tidak terbaca, port 444 dilewati. Cek: sshd -t"; return; }
    grep -qx 444 <<< "$old" && return
    line='Port 444'
    # Baris Port pertama menggantikan port 22 bawaan, jadi tulis juga port itu.
    grep -rqiE '^[[:space:]]*Port[[:space:]]' "$SSHD_CONF" /etc/ssh/sshd_config.d 2>/dev/null || line="Port $old\nPort 444"
    cp -p "$SSHD_CONF" "$SSHD_CONF.katsu-bak"
    sed -i "1i $line" "$SSHD_CONF"
    if sshd -t 2>/dev/null; then
        restart_sshd
        for port in $old 444; do wait_port "$port" || ok=0; done
    else
        ok=0
    fi
    [ $ok -eq 0 ] || return
    cp -p "$SSHD_CONF.katsu-bak" "$SSHD_CONF"
    restart_sshd
    warn "Port SSH 444 gagal dibuka, pengaturan lama dikembalikan"
}

# Image cloud (AWS, DigitalOcean dengan SSH key) mematikan login password, jadi
# akun SSH ditolak OpenSSH. Izinkan password hanya di port 444 dan bukan untuk
# root/admin; port lama tetap mengikuti pilihan pemilik VPS.
add_ssh_password() {
    local now
    now=$(sshd_config) || return
    grep -qx 'passwordauthentication no' <<< "$now" && grep -qx 'port 444' <<< "$now" || return
    grep -q '^Match LocalPort 444 ' "$SSHD_CONF" && return
    cp -p "$SSHD_CONF" "$SSHD_CONF.katsu-bak"
    cat >> "$SSHD_CONF" <<'END'

# KatsuTun: login password untuk akun SSH, khusus port 444
Match LocalPort 444 User *,!root Group *,!root,!sudo,!admin,!wheel,!adm,!docker
    PasswordAuthentication yes
    AuthenticationMethods any
Match all
END
    if sshd -t 2>/dev/null; then
        systemctl try-reload-or-restart ssh
    else
        cp -p "$SSHD_CONF.katsu-bak" "$SSHD_CONF"
        warn "Login password di port 444 ditolak sshd, pengaturan lama dikembalikan"
    fi
}

# Port 443 yang sedang dipakai sesaat membuat nginx gagal start dan tetap mati.
# systemd mencoba lagi sendiri, juga setelah VPS reboot.
fix_nginx() {
    local dropin=/etc/systemd/system/nginx.service.d/katsu-restart.conf
    [ -s "$NGINX_CONF" ] || return
    if [ ! -e "$dropin" ]; then
        mkdir -p "${dropin%/*}"
        printf '[Unit]\nStartLimitIntervalSec=0\n[Service]\nRestart=on-failure\nRestartSec=3\n' > "$dropin"
        systemctl daemon-reload
    fi
    systemctl is-active nginx >/dev/null 2>&1 || restart_service nginx
}

add_nginx_port() {
    [ -s "$NGINX_CONF" ] && ! grep -q 'listen 8443' "$NGINX_CONF" && ! listening 8443 || return
    cp -p "$NGINX_CONF" "$NGINX_CONF.katsu-bak"
    sed -i 's/^\([[:space:]]*\)listen \[::\]:443 .*/&\n\1listen 8443 ssl http2;\n\1listen [::]:8443 ssl http2;/' "$NGINX_CONF"
    if nginx -t >/dev/null 2>&1; then
        systemctl reload-or-restart nginx
    else
        cp -p "$NGINX_CONF.katsu-bak" "$NGINX_CONF"
        warn "Port 8443 ditolak nginx, pengaturan lama dikembalikan"
    fi
}

# Blokir penebak password juga di port yang baru.
fix_fail2ban() {
    local jail=/etc/fail2ban/jail.local
    [ -f "$jail" ] || return
    grep -Eq '^port = 143,50000,109,110,69$' "$jail" || return
    sed -i -E -e 's/^port = 143,50000,109,110,69$/&,90/' -e 's/^\[sshd\]$/&\nport = ssh,444/' "$jail"
    systemctl restart fail2ban >/dev/null 2>&1
}

fix_dropbear
fix_dropbear_log
add_ws_any
add_ohp_ssh
fix_stunnel
add_ssh_port
add_ssh_password
fix_nginx
add_nginx_port
fix_fail2ban

wait_port 443
for port in 22 444 143 90 80 443 8443 8880 2083 9080; do
    if listening "$port"; then on="$on $port"; else off="$off $port"; fi
done
echo "Port aktif      :${on:- tidak ada}"
[ -z "$off" ] || echo "Port tidak aktif:$off"
exit 0
