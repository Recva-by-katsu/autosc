#!/bin/bash
# Identitas repo hanya ada di /etc/katsutun/repo.conf (lihat data/repo.conf).
# katsu-update menulis ulang file itu bila hilang, jadi $RAW selalu terisi.
[ -r /etc/katsutun/repo.conf ] || katsu-update status >/dev/null 2>&1
# shellcheck source=data/repo.conf
. /etc/katsutun/repo.conf
#dateFromServer=$(curl -v --insecure --silent https://google.com/ 2>&1 | grep Date | sed -e 's/< Date: //')
#biji=`date +"%Y-%m-%d" -d "$dateFromServer"`
UI_LIB=/usr/local/lib/katsutun/ui.sh
[ -r "$UI_LIB" ] || { echo "KatsuTun Premium UI library is missing. Run: katsu-update apply --force"; exit 1; }
# shellcheck source=data/katsu-ui.sh
. "$UI_LIB"
ui_init
red="$UI_BAD"; green="$UI_GOOD"; yell="$UI_WARN"; tyblue="$UI_ACCENT"
# Legacy palette names used by the screens below now map onto the shared theme.
NC="$UI_RESET"; RED="$UI_BAD"; GREEN="$UI_GOOD"; YELLOW="$UI_WARN"
COLOR1="$UI_ACCENT"; COLBG1="$UI_BAR"; WH="$UI_TEXT"
###########- KatsuTun Premium -##########
# SlowDNS berbagi akun dengan SSH: satu user, dua jalur. Blok di bawah hanya
# muncul kalau service + keypair sudah siap, jadi akun tetap rapi saat SlowDNS
# belum dipasang.
sd_status() { menu-slowdns status 2>/dev/null; }
sd_ready() {
    command -v menu-slowdns >/dev/null 2>&1 || return 1
    sd_status | grep -q '^installed=yes'
}
sd_account_block() {
    sd_ready || return 0
    menu-slowdns client-block
}
# ssh_card <user> <password> <kedaluwarsa> <limit>   rincian akun siap kirim.
# Hanya port yang benar-benar terbuka di VPS ini yang ditulis.
ssh_card(){
local host ip ns tcp
host=$(cat /etc/xray/domain 2>/dev/null)
ip=$(cat /etc/myipvps 2>/dev/null)
tcp=" $(ss -Hltn 2>/dev/null | awk '{ n = split($4, a, ":"); print a[n] }' | sort -un | tr '\n' ' ') "
ports(){
local p out=''
for p in "$@"; do
[[ "$tcp" == *" $p "* ]] && out+="${out:+, }$p"
done
printf '%s' "${out:--}"
}
ui_card_start "AKUN"
ui_kv "Host" "$host"
[ -z "$ip" ] || ui_kv "IP" "$ip"
ui_kv "Username" "$1"
ui_kv "Password" "$2"
if [ "${4:-0}" -gt 0 ]; then ui_kv "Limit IP" "$4 IP"; else ui_kv "Limit IP" "Tanpa batas"; fi
ui_kv "Expired" "$3"
ui_card_end
ui_card_start "PORT"
ui_kv "TLS (WS)" "$(ports 443 8443)"
ui_kv "Non TLS" "$(ports 80 8080)"
ui_kv "Any payload" "$(ports 8880 2095)"
ui_kv "Any + TLS" "$(ports 2083)"
# Port 22 menolak akun SSH bila pemilik VPS mematikan login password.
if sshd -T -C user=nobody,host=x,addr=127.0.0.1,laddr=127.0.0.1,lport=22 2>/dev/null | grep -qx 'passwordauthentication no'; then ui_kv "OpenSSH" "$(ports 444)"; else ui_kv "OpenSSH" "$(ports 22 444)"; fi
ui_kv "Dropbear" "$(ports 143 109 90)"
ui_kv "SSL direct" "$(ports 222 777)"
ui_kv "OHP + SSH" "$(ports 9080)"
ui_kv "OHP + OVPN" "$(ports 8787)"
ui_kv "Squid" "$(ports 3128)"
ui_kv "OpenVPN" "TCP $(ports 1194), UDP 2200"
ui_kv "BadVPN" "7100-7900"
ui_card_end
ui_copy "SSH WS" "$host:80@$1:$2"
ui_copy "SSH SSL + WS" "$host:443@$1:$2"
if sd_ready; then
ns=$(sd_status | sed -n 's/^ns=//p')
ui_copy "SSH SlowDNS" "$ns:5300@$1:$2"
fi
ui_copy "Payload WS (port 80, 8080, 443, 8443)" "GET / HTTP/1.1[crlf]Host: $host[crlf]Connection: Upgrade[crlf]User-Agent: [ua][crlf]Upgrade: websocket[crlf][crlf]"
ui_copy "Payload Enhanced (port 8880, 2083, 2095)" "PATCH / HTTP/1.1[crlf]Host: [host][crlf]Host: $host[crlf]Connection: Upgrade[crlf]User-Agent: [ua][crlf]Upgrade: websocket[crlf][crlf]"
sd_account_block
}
function addssh(){
clear
ui_title "SSH PANEL MENU"
ui_card_start
IFS= read -r -p "   Username : " Login

if [ -z "$Login" ]; then
ui_line "[Error] Username cannot be empty "
ui_card_end
echo ""
ui_pause
menu-ssh
return
fi

CEKFILE=/etc/xray/ssh.txt
if [ -f "$CEKFILE" ]; then
file001="OK"
else
touch /etc/xray/ssh.txt
fi

if grep -qxF -- "$Login" /etc/xray/ssh.txt || id "$Login" >/dev/null 2>&1; then
ui_line "[Error] Username \e[31m$Login\e[0m already exist"
ui_card_end
echo ""
ui_pause
menu-ssh
return
fi

IFS= read -r -p "   Password : " Pass
if [ -z "$Pass" ]; then
ui_line "[Error] Password cannot be empty "
ui_card_end
echo ""
ui_pause
menu-ssh
return
fi
IFS= read -r -p "   Expired (hari): " masaaktif
if ! [[ "$masaaktif" =~ ^[1-9][0-9]*$ ]]; then
ui_line "[Error] Expired days must be a positive number "
ui_card_end
echo ""
ui_pause
menu-ssh
return
fi

IFS= read -r -p "   Limit IP (0 = tanpa batas): " Limit
Limit=${Limit:-0}
if ! [[ "$Limit" =~ ^[0-9]{1,2}$ ]]; then
ui_line "[Error] Limit IP must be a number 0-99 "
ui_card_end
echo ""
ui_pause
menu-ssh
return
fi
Limit=$((10#$Limit))
sleep 1
clear
if ! useradd -e "$(date -d "$masaaktif days" +"%Y-%m-%d")" -s /bin/false -M "$Login"; then
echo -e "$RED [Error] Could not create SSH user $Login${NC}"
ui_pause
menu-ssh
return
fi
printf '%s\n' "$Login" >> /etc/xray/ssh.txt
exp="$(chage -l "$Login" | grep "Account expires" | awk -F": " '{print $2}')"
# chpasswd -c hashes locally and bypasses PAM pwquality, so short customer
# passwords always apply (passwd rejected them silently). Undo on failure.
if ! printf '%s:%s\n' "$Login" "$Pass" | chpasswd -c SHA512 2>/tmp/katsu-passwd.err; then
userdel "$Login" >/dev/null 2>&1
sed -i "/^$Login\$/d" /etc/xray/ssh.txt
ui_card_start
ui_err "Could not set password for $Login"
ui_line "$(head -c 200 /tmp/katsu-passwd.err)"
ui_card_end
rm -f /tmp/katsu-passwd.err
ui_pause
menu-ssh
return
fi
rm -f /tmp/katsu-passwd.err
if ! katsu-limit set "$Login" "$Limit"; then
Limit=0
ui_warn "Limit IP gagal dipasang"
fi
{ ui_title "SSH ACCOUNT"; ssh_card "$Login" "$Pass" "$exp" "$Limit"; } | tee -a /etc/log-create-user.log
echo -e ""
ui_pause
menu-ssh
}
function sshwss(){
    clear
portdb=`cat ~/log-install.txt | grep -w "Dropbear" | cut -d: -f2|sed 's/ //g' | cut -f2 -d","`
portsshws=`cat ~/log-install.txt | grep -w "SSH Websocket" | cut -d: -f2 | awk '{print $1}'`
if [ -f "/etc/systemd/system/sshws.service" ]; then
clear
else
wget -q -O /usr/bin/proxy3.js "$RAW/data/proxy3.js"
cat <<EOF > /etc/systemd/system/sshws.service
[Unit]
Description=WSenabler
Documentation=By KatsuTun Premium

[Service]
Type=simple
ExecStart=/usr/bin/ssh-wsenabler
KillMode=process
Restart=on-failure
RestartSec=1s

[Install]
WantedBy=multi-user.target
EOF

fi

function start() {
        clear
ui_screen "SSH WEBSOCKET" "enable or disable the WS proxy"
ui_card_start
wget -q -O /usr/bin/ssh-wsenabler "$RAW/data/sshws-true.sh" && chmod +x /usr/bin/ssh-wsenabler
systemctl daemon-reload >/dev/null 2>&1
systemctl enable sshws.service >/dev/null 2>&1
systemctl start sshws.service >/dev/null 2>&1
sed -i "/SSH Websocket/c\   - SSH Websocket           : $portsshws [ON]" /root/log-install.txt
ui_line "${WH}[${COLOR1}INFO${WH}]${NC} ${COLOR1}•${NC} ${green}SSH Websocket Started${NC}"
ui_line "${WH}[${COLOR1}INFO${WH}]${NC} ${COLOR1}•${NC} ${WH}Restart is require for Changes"
ui_line "       to take effect"
ui_card_end
echo -e ""
ui_pause
sshwss
}

function stop() {
        clear
ui_screen "SSH WEBSOCKET" "enable or disable the WS proxy"
ui_card_start
systemctl stop sshws.service >/dev/null 2>&1
tmux kill-session -t sshws >/dev/null 2>&1
sed -i "/SSH Websocket/c\   - SSH Websocket           : $portsshws [OFF]" /root/log-install.txt
ui_line "${WH}[${COLOR1}INFO${WH}] ${COLOR1}•${NC} ${red}SSH Websocket Stopped${NC}"
ui_line "${WH}[${COLOR1}INFO${WH}] ${COLOR1}•${NC} ${WH}Restart is require for Changes"
ui_line "       to take effect"
ui_card_end
echo -e ""
ui_pause
sshwss
}

clear
ui_screen "SSH WEBSOCKET" "enable or disable the WS proxy"
ui_card_start
PID=`ps -ef |grep -v grep | grep sshws |awk '{print $2}'`
if [[ ! -z "${PID}" ]]; then
ui_kv "WebSocket" "$(ui_badge active)"
else
ui_kv "WebSocket" "$(ui_badge inactive)"
fi
ui_blank
ui_options "01:Enable SSH WebSocket" "02:Disable SSH WebSocket"
ui_card_end
ui_back_hint
ui_prompt
read -r opt
case $opt in
01 | 1) clear ; start ;;
02 | 2) clear ; stop ;;
00 | 0 | x | X) clear ; menu ;;
*) clear ; menu-set ;;
esac
}
function cekssh(){

clear
ui_title "SSH ACTIVE USERS"
ui_card_start
echo -e ""

if [ -e "/var/log/auth.log" ]; then
        LOG="/var/log/auth.log";
fi
if [ -e "/var/log/secure" ]; then
        LOG="/var/log/secure";
fi

data=( `ps aux | grep -i dropbear | awk '{print $2}'`);
cat $LOG | grep -i dropbear | grep -i "Password auth succeeded" > /tmp/login-db.txt;
for PID in "${data[@]}"
do
        cat /tmp/login-db.txt | grep "dropbear\[$PID\]" > /tmp/login-db-pid.txt;
        NUM=`cat /tmp/login-db-pid.txt | wc -l`;
        USER=`cat /tmp/login-db-pid.txt | awk '{print $(NF-2)}'`;
        IP=`cat /tmp/login-db-pid.txt | awk '{print $NF}'`;
        if [ $NUM -eq 1 ]; then
                echo "$PID - $USER - $IP";
        fi

done
echo " "
cat $LOG | grep -i sshd | grep -i "Accepted password for" > /tmp/login-db.txt
data=( `ps aux | grep "\[priv\]" | sort -k 72 | awk '{print $2}'`);

for PID in "${data[@]}"
do
        cat /tmp/login-db.txt | grep "sshd\[$PID\]" > /tmp/login-db-pid.txt;
        NUM=`cat /tmp/login-db-pid.txt | wc -l`;
        USER=`cat /tmp/login-db-pid.txt | awk '{print $(NF-5)}'`;
        IP=`cat /tmp/login-db-pid.txt | awk '{print $(NF-3)}'`;
        if [ $NUM -eq 1 ]; then
                echo "$PID - $USER - $IP";
        fi


done
if [ -f "/etc/openvpn/server/openvpn-tcp.log" ]; then
        echo " "

        cat /etc/openvpn/server/openvpn-tcp.log | grep -w "^CLIENT_LIST" | cut -d ',' -f 2,3,8 | sed -e 's/,/      /g' > /tmp/vpn-login-tcp.txt
        cat /tmp/vpn-login-tcp.txt
fi

if [ -f "/etc/openvpn/server/openvpn-udp.log" ]; then
        echo " "

        cat /etc/openvpn/server/openvpn-udp.log | grep -w "^CLIENT_LIST" | cut -d ',' -f 2,3,8 | sed -e 's/,/      /g' > /tmp/vpn-login-udp.txt
        cat /tmp/vpn-login-udp.txt
fi


rm -f /tmp/login-db-pid.txt
rm -f /tmp/login-db.txt
rm -f /tmp/vpn-login-tcp.txt
rm -f /tmp/vpn-login-udp.txt
ui_card_end
echo "";
ui_pause
menu-ssh
}

function delssh(){
clear
ui_title "SSH DELETE USERS"
ui_card_start
read -p "   Username : " Pengguna

if [ -z "$Pengguna" ]; then
echo -e "   [Error] Username cannot be empty "
elif [ "$Pengguna" = "root" ] || [ "$Pengguna" = "nobody" ]; then
echo -e "   [Error] Protected system account "
else
if getent passwd "$Pengguna" > /dev/null 2>&1; then
pkill -KILL -u "$Pengguna" > /dev/null 2>&1 || true
userdel -f "$Pengguna" > /dev/null 2>&1
if [ -f /etc/xray/ssh.txt ]; then
grep -vxF -- "$Pengguna" /etc/xray/ssh.txt > /etc/xray/ssh.txt.tmp || true
mv /etc/xray/ssh.txt.tmp /etc/xray/ssh.txt
fi
katsu-limit set "$Pengguna" 0 >/dev/null 2>&1
echo -e "   ${WH}[${COLOR1}INFO${WH}]${NC} ${WH}User ${COLOR1}$Pengguna ${WH}was removed.${NC}"
else
echo -e "   ${WH}[${COLOR1}INFO${WH}]${NC} ${WH}Failure${COLOR1}: ${WH}User ${COLOR1}$Pengguna ${WH}Not Exist.${NC}"
fi
fi
ui_card_end
echo -e ""
ui_pause
menu-ssh
}

function renewssh(){
clear
ui_card_start
ui_line "${COLBG1}             ${WH}• RENEW SSH ACCOUNT •              $COLOR1 $NC"
ui_card_end
ui_card_start
read -p "   Username : " User

if getent passwd $User > /dev/null 2>&1; then
ok="ok"
else
ui_line "[INFO] Failure: User $User Not Exist."
ui_card_end
echo ""
ui_pause
menu
fi

if [ -z $User ]; then
ui_line "[Error] Username cannot be empty "
ui_card_end
echo ""
ui_pause
menu
fi

egrep "^$User" /etc/passwd >/dev/null
if [ $? -eq 0 ]; then
read -p "Day Extend : " Days
if [ -z $Days ]; then
Days="1"
fi
Today=`date +%s`
Days_Detailed=$(( $Days * 86400 ))
Expire_On=$(($Today + $Days_Detailed))
Expiration=$(date -u --date="1970-01-01 $Expire_On sec GMT" +%Y/%m/%d)
Expiration_Display=$(date -u --date="1970-01-01 $Expire_On sec GMT" '+%d %b %Y')
passwd -u $User
usermod -e  $Expiration $User
clear
ui_title "RENEW SSH ACCOUNT"
ui_card_start
echo -e "   ${WH}Username   ${COLOR1}: ${WH}$User"
echo -e "   ${WH}Days Added ${COLOR1}: ${WH}$Days Days"
echo -e "   ${WH}Expires on ${COLOR1}: ${WH}$Expiration_Display"
ui_card_end
else
clear
ui_title "RENEW SSH ACCOUNT"
ui_card_start
echo -e "   Username Doesnt Exist      "
ui_card_end
fi
echo ""
ui_pause
menu-ssh
}


function memberssh(){
clear
ui_title "RENEW SSH ACCOUNT"
ui_card_start
echo "   USERNAME          EXP DATE          STATUS"
ui_card_end
ui_card_start
while read expired
do
AKUN="$(echo $expired | cut -d: -f1)"
ID="$(echo $expired | grep -v nobody | cut -d: -f3)"
exp="$(chage -l $AKUN | grep "Account expires" | awk -F": " '{print $2}')"
status="$(passwd -S $AKUN | awk '{print $2}' )"
if [[ $ID -ge 1000 ]]; then
if [[ "$status" = "L" ]]; then
printf "%-17s %2s %-17s %2s \n" "   • $AKUN" "$exp     " "LOCKED"
else
printf "%-17s %2s %-17s %2s \n" "   • $AKUN" "$exp     " "UNLOCKED"
fi
fi
done < /etc/passwd
JUMLAH="$(awk -F: '$3 >= 1000 && $1 != "nobody" {print $1}' /etc/passwd | wc -l)"
ui_card_end
ui_card_start
echo "   Total: $JUMLAH User"
ui_card_end
echo ""
ui_pause
menu-ssh
}

function trialssh(){
clear
Login="zenhost-$(</dev/urandom tr -dc 'a-z0-9' | head -c 6)"
hari="1"
Pass="$(</dev/urandom tr -dc 'A-Za-z0-9' | head -c 8)"
echo Ping Host &> /dev/null
echo Create Akun: $Login &> /dev/null
sleep 0.5
echo Setting Password: $Pass &> /dev/null
sleep 0.5
clear
useradd -e "$(date -d "$hari days" +"%Y-%m-%d")" -s /bin/false -M "$Login"
printf '%s\n' "$Login" | tee -a /etc/xray/ssh.txt >/dev/null
exp="$(chage -l "$Login" | grep "Account expires" | awk -F": " '{print $2}')"
printf '%s:%s\n' "$Login" "$Pass" | chpasswd -c SHA512
katsu-limit set "$Login" 0
ui_title "SSH TRIAL ACCOUNT"
ssh_card "$Login" "$Pass" "$exp" 0
echo ""
ui_pause
menu-ssh
}
function limitssh(){
clear
ui_title "LIMIT IP" "jumlah IP yang boleh memakai satu akun"
katsu-limit list
echo ""
IFS= read -r -p "   Username (kosong = kembali) : " Login
if [ -n "$Login" ]; then
IFS= read -r -p "   Limit IP (0 = tanpa batas)  : " Limit
echo ""
if katsu-limit set "$Login" "$Limit"; then
echo "   Limit IP $Login: $Limit"
fi
ui_pause
fi
menu-ssh
}
ui_screen "SSH & OPENVPN" "accounts, trials, online users"
ui_card_start "STATUS"
ui_status_row "SSH WebSocket" "$(systemctl is-active ws-stunnel 2>/dev/null)"
ui_status_row "SlowDNS" "$(sd_status 2>/dev/null | sed -n 's/^active=//p')"
ui_card_end
ui_card_start "ACCOUNTS"
ui_options "01:Add account" "05:Delete account" "02:Trial account" "06:Renew account" "03:Online users" "07:Account list" "04:Enable WebSocket" "08:SlowDNS" "09:Limit IP"
ui_card_end
ui_back_hint
ui_prompt
read -r opt
case $opt in
01 | 1) clear ; addssh ;;
02 | 2) clear ; trialssh ;;
03 | 3) clear ; cekssh ;;
04 | 4) clear ; sshwss ;;
05 | 5) clear ; delssh ;;
06 | 6) clear ; renewssh ;;
07 | 7) clear ; memberssh ;;
08 | 8) clear ; menu-slowdns ;;
09 | 9) clear ; limitssh ;;
00 | 0 | x | X) clear ; menu ;;
*) clear ; menu-ssh ;;
esac
