#!/bin/bash
#############KatsuTun Premium############
now=$(date +"%Y-%m-%d")
d2=$(date -d "$now" +%s)
xray_changed=0

if [ -f /etc/xray/config.json ]; then
    ##----- Auto Remove Vmess
    mapfile -t data < <(grep '^### ' /etc/xray/config.json | cut -d ' ' -f 2 | sort -u)
    for user in "${data[@]}"; do
        [ -n "$user" ] || continue
        exp=$(grep -w "^### $user" /etc/xray/config.json | cut -d ' ' -f 3 | sort -u | head -n1)
        d1=$(date -d "$exp" +%s 2>/dev/null || continue)
        exp2=$(( (d1 - d2) / 86400 ))
        if [[ "$exp2" -le 0 ]]; then
            sed -i "/^### $user $exp/,/^},{/d" /etc/xray/config.json
            rm -f "/etc/xray/$user-tls.json" "/etc/xray/$user-none.json"
            xray_changed=1
        fi
    done

    #----- Auto Remove Vless
    mapfile -t data < <(grep '^#& ' /etc/xray/config.json | cut -d ' ' -f 2 | sort -u)
    for user in "${data[@]}"; do
        [ -n "$user" ] || continue
        exp=$(grep -w "^#& $user" /etc/xray/config.json | cut -d ' ' -f 3 | sort -u | head -n1)
        d1=$(date -d "$exp" +%s 2>/dev/null || continue)
        exp2=$(( (d1 - d2) / 86400 ))
        if [[ "$exp2" -le 0 ]]; then
            sed -i "/^#& $user $exp/,/^},{/d" /etc/xray/config.json
            xray_changed=1
        fi
    done

    #----- Auto Remove Trojan
    mapfile -t data < <(grep '^#! ' /etc/xray/config.json | cut -d ' ' -f 2 | sort -u)
    for user in "${data[@]}"; do
        [ -n "$user" ] || continue
        exp=$(grep -w "^#! $user" /etc/xray/config.json | cut -d ' ' -f 3 | sort -u | head -n1)
        d1=$(date -d "$exp" +%s 2>/dev/null || continue)
        exp2=$(( (d1 - d2) / 86400 ))
        if [[ "$exp2" -le 0 ]]; then
            sed -i "/^#! $user $exp/,/^},{/d" /etc/xray/config.json
            xray_changed=1
        fi
    done

    #----- Auto Remove Shadowsocks
    mapfile -t data < <(grep '^## ' /etc/xray/config.json | cut -d ' ' -f 2 | sort -u)
    for user in "${data[@]}"; do
        [ -n "$user" ] || continue
        exp=$(grep -w "^## $user" /etc/xray/config.json | cut -d ' ' -f 3 | sort -u | head -n1)
        d1=$(date -d "$exp" +%s 2>/dev/null || continue)
        exp2=$(( (d1 - d2) / 86400 ))
        if [[ "$exp2" -le 0 ]]; then
            sed -i "/^## $user $exp/,/^},{/d" /etc/xray/config.json
            rm -f "/home/vps/public_html/ss-ws/ss-${user}.txt" "/home/vps/public_html/ss-ws/ss-${user}-"*.txt
            xray_changed=1
        fi
    done
fi

if [[ "$xray_changed" -eq 1 ]]; then
    systemctl restart xray >/dev/null 2>&1 || true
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
