#!/bin/bash
#############KatsuTun Premium############
XRAY_LIB="${KATSU_XRAY_LIB:-/usr/local/lib/katsutun/xray.sh}"

if [ -r "$XRAY_LIB" ]; then
    # shellcheck source=data/katsu-xray.sh
    . "$XRAY_LIB"
    today=$(date +%F)
    xray_changed=0

    # Penanda: ### vmess, #& vless, #! trojan, ## shadowsocks
    for marker in '###' '#&' '#!' '##'; do
        [ -f "$XRAY_CONFIG" ] || break
        while read -r user exp; do
            # Tanggal rusak tidak pernah berarti kedaluwarsa: laporkan, jangan hapus.
            if ! xray_valid_date "$exp"; then
                echo "xp: lewati akun $marker $user, tanggal tidak valid: '$exp'" >&2
                continue
            fi
            [[ ! "$exp" > "$today" ]] || continue
            xray_del "$marker" "$user" "$exp" || continue
            xray_changed=1
            case "$marker" in
                '###') rm -f "/etc/xray/$user-tls.json" "/etc/xray/$user-none.json" ;;
                '##')  rm -f "/home/vps/public_html/ss-ws/ss-${user}.txt" "/home/vps/public_html/ss-ws/ss-${user}-"*.txt ;;
            esac
        done < <(LC_ALL=C awk -v m="$marker" '$1 == m && $2 ~ /^[A-Za-z0-9_]+$/ { print $2, $3 }' "$XRAY_CONFIG" | sort -u)
    done

    if [ "$xray_changed" -eq 1 ]; then
        systemctl restart xray >/dev/null 2>&1 || true
    fi
else
    echo "xp: $XRAY_LIB tidak ada, akun Xray dilewati. Jalankan: katsu-update apply --force" >&2
fi

##------ Auto Remove SSH
todaystime=$(date +%s)
while IFS=: read -r username _ _ _ _ _ _ userexp _; do
    [[ -n "$username" && "$userexp" =~ ^[0-9]+$ ]] || continue
    [[ "$username" != "root" && "$username" != "nobody" ]] || continue
    userexpireinseconds=$(( userexp * 86400 ))
    if [ "$userexpireinseconds" -lt "$todaystime" ]; then
        pkill -KILL -u "$username" >/dev/null 2>&1 || true
        userdel --force "$username" >/dev/null 2>&1 || true
        if [ -f /etc/xray/ssh.txt ]; then
            grep -vxF -- "$username" /etc/xray/ssh.txt > /etc/xray/ssh.txt.tmp || true
            mv /etc/xray/ssh.txt.tmp /etc/xray/ssh.txt
        fi
    fi
done < /etc/shadow
