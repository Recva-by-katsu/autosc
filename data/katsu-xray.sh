# shellcheck shell=bash
# KatsuTun Premium — operasi akun Xray di config.json (dipakai menu-*.sh dan xp).
# Di-source, bukan dijalankan. Akun ditandai baris "<penanda> <user> <tanggal>"
# lalu satu baris objek client; penanda: ### vmess, #& vless, #! trojan, ## ss.
#
# Semua pencocokan memakai field yang persis sama, bukan pola: "budi" tidak
# pernah ikut mengenai "budi2", dan penanda "##" tidak pernah mengenai "###".

XRAY_CONFIG="${KATSU_XRAY_CONFIG:-/etc/xray/config.json}"
# Kunci yang sama dipakai REST API (CONFIG_LOCK_FILE di autosc-api.py).
XRAY_LOCK="${KATSU_XRAY_LOCK:-/run/katsutun-xray.lock}"

# Ganti config secara atomik tanpa mengubah pemilik/mode: service xray berjalan
# sebagai www-data dan harus tetap bisa membacanya.
_xray_edit() {
    local tmp rc
    tmp=$(mktemp "$XRAY_CONFIG.XXXXXX") || return 1
    (
        flock -w 30 9 || exit 1
        cp -p "$XRAY_CONFIG" "$tmp" || exit 1
        LC_ALL=C awk "$@" "$XRAY_CONFIG" > "$tmp" || exit 1
        [ -s "$tmp" ] || exit 1
        mv -f "$tmp" "$XRAY_CONFIG"
    ) 9>>"$XRAY_LOCK"
    rc=$?
    rm -f "$tmp"
    return $rc
}

# Sama dengan aturan uuid/password di REST API. Karakter lain (tanda kutip, "/",
# "&", spasi) merusak JSON atau link akun.
xray_valid_secret() { [[ "$1" =~ ^[A-Za-z0-9._~-]{1,64}$ ]]; }
# id VMess/VLESS: UUID, atau teks bebas maks 30 karakter. Selain itu Xray menolak
# seluruh config ("invalid UUID") sehingga semua akun ikut mati.
xray_valid_id() {
    xray_valid_secret "$1" || return 1
    [ "${#1}" -le 30 ] || [[ "$1" =~ ^[0-9A-Fa-f]{8}(-?)[0-9A-Fa-f]{4}(-?)[0-9A-Fa-f]{4}(-?)[0-9A-Fa-f]{4}(-?)[0-9A-Fa-f]{12}$ ]]
}
xray_valid_days()   { [[ "$1" =~ ^[1-9][0-9]{0,3}$ ]] && [ "$1" -le 3650 ]; }
xray_valid_date()   { [[ "$1" =~ ^[0-9]{4}-[0-9]{2}-[0-9]{2}$ ]] && date -d "$1" +%s >/dev/null 2>&1; }

# Hapus dulu hitungan restart systemd: lebih dari 5 restart dalam 10 detik
# (misalnya API membuat banyak akun) membuat restart berikutnya ditolak.
xray_restart() {
    systemctl reset-failed xray >/dev/null 2>&1
    systemctl restart xray
}

# xray_exp <penanda> <user>   tanggal kedaluwarsa pertama; gagal bila tidak ada
xray_exp() {
    LC_ALL=C awk -v m="$1" -v u="$2" '$1 == m && $2 == u { print $3; found = 1; exit } END { exit !found }' "$XRAY_CONFIG"
}

# xray_add <vmess|vless|trojan|ss> <user> <tanggal> <uuid/password> [cipher]
xray_add() {
    local marker anchor client
    [[ "$2" =~ ^[A-Za-z0-9_]+$ ]] && xray_valid_date "$3" && xray_valid_secret "$4" || return 1
    case "$1" in vmess|vless) xray_valid_id "$4" || return 1 ;; esac
    case "$1" in
        vmess)  marker='###'; anchor='#vmess #vmessgrpc';     client="},{\"id\": \"$4\",\"alterId\": 0,\"email\": \"$2\"" ;;
        vless)  marker='#&';  anchor='#vless #vlessgrpc';     client="},{\"id\": \"$4\",\"email\": \"$2\"" ;;
        trojan) marker='#!';  anchor='#trojanws #trojangrpc'; client="},{\"password\": \"$4\",\"email\": \"$2\"" ;;
        ss)     marker='##';  anchor='#ssws #ssgrpc';         client="},{\"password\": \"$4\",\"method\": \"${5:-aes-128-gcm}\",\"email\": \"$2\"" ;;
        *) return 1 ;;
    esac
    _xray_edit -v anchors="$anchor" -v head="$marker $2 $3" -v client="$client" '
        BEGIN { n = split(anchors, a, " "); for (i = 1; i <= n; i++) want[a[i]] = 1 }
        { print }
        NF == 1 && ($1 in want) { print head; print client; added = 1 }
        END { exit !added }'
}

# xray_del <penanda> <user> [tanggal]   gagal (dan tidak mengubah apa pun) bila tidak ada
xray_del() {
    _xray_edit -v m="$1" -v u="$2" -v d="${3:-}" '
        skip { skip = 0; if (/^},[{]/) next }
        $1 == m && $2 == u && (d == "" || $3 == d) { skip = 1; found = 1; next }
        { print }
        END { exit !found }'
}

# xray_renew <penanda> <user> <hari>   tambah hari ke sisa masa aktif, cetak tanggal baru
xray_renew() {
    local exp new today
    xray_valid_days "$3" || return 1
    exp=$(xray_exp "$1" "$2") || return 1
    today=$(date +%F)
    # Tanggal rusak dihitung dari hari ini supaya akun bisa diperbaiki lewat renew.
    xray_valid_date "$exp" || exp=$today
    new=$(date -d "$exp +$3 days" +%F) || return 1
    _xray_edit -v m="$1" -v u="$2" -v d="$new" '
        $1 == m && $2 == u { print m " " u " " d; next }
        { print }' || return 1
    echo "$new"
}
